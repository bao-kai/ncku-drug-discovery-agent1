"""Stated > and >= reach filter_targets unchanged: validation, execution, recompute and rendering."""
from copy import deepcopy

import pytest

import plan_execution as execution
import target_evidence_inventory
from execution_capabilities import runtime_contract_prompt
from filter_assessment import assessed_filters, filter_answer
from operation_registry import NUMERIC_FILTER_OPERATORS
from target_evidence_inventory import filter_inventory, validate_numeric_filters
from test_agent1_new_bindings import entity, payload, row, step


def predicate(operator, value, field='overall_association_score'):
    return dict(field=field, operator=operator, value=value)


def test_executor_comparisons_match_registered_operators():
    assert target_evidence_inventory._COMPARE.keys() == NUMERIC_FILTER_OPERATORS.keys()


@pytest.mark.parametrize(('operator', 'selected'), [('gt', ['C']), ('gte', ['B', 'C'])])
def test_boundary_value_is_excluded_by_gt_and_included_by_gte(operator, selected):
    rows = [row('A', .69), row('B', .7), row('C', .71), row('D', None)]
    result = filter_inventory(rows, {'all': [predicate(operator, .7)]})
    assert [r['target_id'] for r in result['targets']] == selected
    assert [r['target_id'] for r in result['unknown_targets']] == ['D']
    assert result['predicates']['all'][0]['operator'] == operator


def test_integer_boundary_and_mixed_conjunction():
    rows = [row('A', .7, known_drug_count=0), row('B', .7, known_drug_count=1), row('C', .8, known_drug_count=2)]
    result = filter_inventory(rows, {'all': [predicate('gte', .7), predicate('gt', 1, 'known_drug_count')]})
    assert [r['target_id'] for r in result['targets']] == ['C']
    result = filter_inventory(rows, {'all': [predicate('gt', .7), predicate('gte', 1, 'known_drug_count')]})
    assert [r['target_id'] for r in result['targets']] == ['C']
    result = filter_inventory(rows, {'all': [predicate('gte', .7), predicate('gte', 1, 'known_drug_count')]})
    assert [r['target_id'] for r in result['targets']] == ['B', 'C']


@pytest.mark.parametrize('operator', ['ge', '>=', '>', 'GTE', 'lt', 'lte', 'eq', 'is_true', None, ['gt']])
def test_unregistered_numeric_operators_are_rejected(operator):
    with pytest.raises(ValueError):
        validate_numeric_filters({'all': [predicate(operator, .7)]})


def test_boolean_field_still_requires_is_true():
    with pytest.raises(ValueError):
        validate_numeric_filters({'all': [predicate('gte', True, 'small_molecule_pocket_evidence')]})


def test_planner_contract_names_both_operators_and_forbids_substitution():
    prompt = runtime_contract_prompt()
    assert 'gt for strict >' in prompt and 'gte for inclusive >=' in prompt
    assert 'Never turn an inclusive bound into gt or a strict bound into gte' in prompt


def run_filter(monkeypatch, operator, score=.7):
    steps = [step('resolve', 'resolve_disease', ['d'], ['open_targets']),
             step('discover', 'discover_targets', ['d'], ['open_targets'], ['resolve']),
             step('filter', 'filter_targets', ['d'], [], ['discover'])]
    steps[1]['safeguards'] = ['association_score_not_probability', 'association_does_not_imply_efficacy']
    steps[2]['filters'] = {'all': [predicate(operator, .7)]}

    def gql(query, variables):
        if 'associatedTargets' in query:
            rows = [dict(target=dict(id='T', approvedSymbol='TARGET'), score=score, datasourceScores=[])]
            return {'disease': dict(id='D', associatedTargets=dict(count=1, rows=rows))}
        return {'disease': dict(id='D', name='disease')}
    monkeypatch.setattr(execution.ot, '_graphql', gql)
    return execution.PlanExecutor().run(payload([entity('d', 'disease', 'disease', 'D')], steps))


@pytest.mark.parametrize(('operator', 'state', 'qualified', 'text'), [
    ('gte', 'evaluated_matches', 1, '關聯分數大於或等於 0.7'),
    ('gt', 'evaluated_empty', 0, '關聯分數嚴格大於 0.7'),
])
def test_execution_recompute_and_answer_keep_the_stated_operator(monkeypatch, operator, state, qualified, text):
    result = run_filter(monkeypatch, operator)
    assert result['status'] == 'completed', result
    assessment = assessed_filters(result)[0]
    assert assessment['reproduced_from_sources'] and assessment['state'] == state
    assert assessment['qualified_count'] == qualified
    assert assessment['predicate']['all'][0]['operator'] == operator
    answer = filter_answer(result, dict(status='references_validated', assessed_filters=[assessment]), '/x.json')
    assert text in answer and '為 true' not in answer


def test_recompute_rejects_a_saved_result_under_a_different_operator(monkeypatch):
    result = run_filter(monkeypatch, 'gte')
    tampered = deepcopy(result)
    for spec in tampered['manifest']['plan_steps']:
        if spec['operation'] == 'filter_targets':
            spec['filters']['all'][0]['operator'] = 'gt'
    assessment = assessed_filters(tampered)[0]
    assert 'evaluation_error' in assessment and not assessment.get('reproduced_from_sources')


def test_unregistered_operator_stops_before_any_source_call(monkeypatch):
    result = run_filter(monkeypatch, 'lte')
    assert result['status'] == 'not_executable' and result['calls'] == []
    assert any('gt/gte' in str(issue) for issue in result['preflight_issues'])

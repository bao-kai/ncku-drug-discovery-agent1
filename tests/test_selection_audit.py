"""Filter / rank selection audit: per-predicate values, outcomes, sources, origins, ties; recompute + tamper checks."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

import plan_execution as execution
from filter_assessment import assessed_filters, selection_audits
from selection_audit import condition_origins, filter_audit, ranking_audit, verify_audit, verify_value_sources
from test_agent1_new_bindings import entity, payload, row, step

FIXTURES = Path(__file__).parent / 'fixtures'


def p(operator, value, field='overall_association_score'):
    return dict(field=field, operator=operator, value=value)


def pocket(value):
    return {'small_molecule_pocket_evidence': value,
            'pocket_flag_evidence': {'High-Quality Pocket': [dict(value=value, source_ref='tract:1', pointer='/target/tractability/0/value')]}}


def by_id(audit):
    return {r['target_id']: r for r in audit['rows']}


def test_missing_zero_false_and_multi_predicate_outcomes():
    rows = [row('ZERO', 0, **pocket(True)), row('MISS', None, **pocket(True)), row('FALSE', .9, **pocket(False)),
            row('BOTH', .9, **pocket(True)), row('MISSFALSE', None, **pocket(False))]
    audit = filter_audit(rows, {'all': [p('gte', 0), p('is_true', True, 'small_molecule_pocket_evidence')]}, step_id='f')
    rows_ = by_id(audit)
    zero = rows_['ZERO']['predicates'][0]
    assert (zero['actual_value'], zero['comparison'], zero['outcome']) == (0, '0 >= 0', 'match')
    assert rows_['ZERO']['selection'] == 'included'
    miss = rows_['MISS']['predicates'][0]
    assert miss['actual_value'] is None and miss['outcome'] == 'undetermined' and miss['reason'] == 'native_value_missing'
    assert rows_['MISS']['selection'] == 'undetermined'
    flag = rows_['FALSE']['predicates'][1]
    assert flag['actual_value'] is False and flag['outcome'] == 'no_match' and flag['reason'] == 'source_flag_false'
    assert flag['comparison'] == 'false is true'
    assert rows_['FALSE']['selection'] == 'excluded' and rows_['MISSFALSE']['selection'] == 'excluded'
    assert (audit['input_count'], audit['included_count'], audit['excluded_count'], audit['undetermined_count']) == (5, 2, 2, 1)
    assert audit['input_population'] == {'state': 'not_recorded'}


@pytest.mark.parametrize(('operator', 'outcome'), [('gt', 'no_match'), ('gte', 'match')])
def test_boundary_comparison_text_and_sources(operator, outcome):
    audit = filter_audit([row('B', .7)], {'all': [p(operator, .7)]}, step_id='f')
    check = audit['rows'][0]['predicates'][0]
    assert check['outcome'] == outcome and check['comparison'] == f"0.7 {'>' if operator == 'gt' else '>='} 0.7"
    assert check['value_sources'] == [dict(call_id='native-call', json_pointer='/native/rows/B/score')]
    assert audit['rows'][0]['row_source'] == dict(call_id='native-call', json_pointer='/native/rows/B')


def test_empty_input_is_an_empty_audit_not_an_error():
    audit = filter_audit([], {'all': [p('gt', .5)]}, step_id='f', input_population={'state': 'complete_native_collection'})
    assert audit['rows'] == [] and audit['input_count'] == 0 and audit['included_count'] == 0
    assert audit['input_population'] == {'state': 'complete_native_collection'}


def test_drug_count_lower_bound_is_annotated_without_changing_outcome():
    r = row('A', .9, known_drug_count=1, known_drug_count_is_lower_bound=True,
            drug_evidence=[dict(source_ref='drug:1', pointer='/target/drugAndClinicalCandidates', truncated=True)])
    check = filter_audit([r], {'all': [p('gt', 1, 'known_drug_count')]}, step_id='f')['rows'][0]['predicates'][0]
    assert check['outcome'] == 'no_match' and check['value_is_lower_bound'] is True
    assert check['value_sources'] == [dict(call_id='drug:1', json_pointer='/target/drugAndClinicalCandidates/rows', truncated=True)]
    missing = filter_audit([row('B', .9, known_drug_count=None)], {'all': [p('gt', 1, 'known_drug_count')]}, step_id='f')
    assert missing['rows'][0]['predicates'][0]['reason'] == 'drug_material_not_collected'


def test_drug_count_is_reread_as_distinct_ids_from_cited_rows():
    r = row('A', None, known_drug_count=2,
            drug_evidence=[dict(source_ref='drug:1', pointer='/target/drugAndClinicalCandidates', truncated=False)])
    audit = filter_audit([r], {'all': [p('gte', 2, 'known_drug_count')]}, step_id='f')
    rows_ = [dict(drug=dict(id='X')), dict(drug=dict(id='X')), dict(drug=dict(id='Y'))]
    calls = [dict(call_id='drug:1', raw_response={'target': {'drugAndClinicalCandidates': {'rows': rows_}}})]
    assert verify_value_sources(audit, calls) == 1
    calls[0]['raw_response']['target']['drugAndClinicalCandidates']['rows'] = rows_[:1]
    with pytest.raises(ValueError):
        verify_value_sources(audit, calls)
    with pytest.raises(ValueError):
        verify_value_sources(audit, [])


def test_conflicting_pocket_copies_are_undetermined_with_reason():
    r = row('A', .9, small_molecule_pocket_evidence=None, pocket_flag_evidence={'High-Quality Pocket': [
        dict(value=True, source_ref='t:1', pointer='/a'), dict(value=False, source_ref='t:2', pointer='/b')]})
    check = filter_audit([r], {'all': [p('is_true', True, 'small_molecule_pocket_evidence')]}, step_id='f')['rows'][0]['predicates'][0]
    assert check['outcome'] == 'undetermined' and check['reason'] == 'conflicting_source_flags'


def finding(step_id, origin='original_question', status='covered', **extra):
    return dict(rule_id='question_requirement_coverage', requirement_status=status, step_id=step_id,
                requirement_origin=origin, requirement_excerpt='association score > 0.7', **extra)


def test_condition_origin_is_assigned_only_when_the_finding_names_the_predicate():
    filters = {'all': [p('gt', .7, 'association_score'), p('is_true', True, 'small_molecule_pocket_evidence')]}
    named = finding('f', requirement_predicate=p('gt', .70, 'overall_association_score'))
    origins = condition_origins(filters, [finding('other'), named, finding('f', status='violated')], 'f')
    assert origins[0] == dict(state='recorded', findings=[dict(origin='original_question',
        excerpt='association score > 0.7', finding_pointer='/requirement_findings/1')])
    assert origins[1]['state'] == 'step_level_only' and [f['finding_pointer'] for f in origins[1]['findings']] == ['/requirement_findings/1']
    assert condition_origins(filters, [finding('f')], 'f')[0]['state'] == 'step_level_only'
    assert {o['state'] for o in condition_origins(filters, [], 'f')} == {'not_recorded'}
    gte = finding('f', requirement_predicate=p('gte', .7, 'overall_association_score'))
    assert condition_origins(filters, [gte], 'f')[0]['state'] == 'step_level_only'


class R:
    def __init__(self, primary, direction='descending', secondary=()):
        self.primary_metric, self.direction, self.secondary_metrics = primary, direction, list(secondary)


def test_ranking_audit_records_ties_missing_and_deciding_key():
    ranked = [row('B', .9, known_drug_count=1), row('A', .9, known_drug_count=1), row('C', .9, known_drug_count=None),
              row('D', .5, known_drug_count=3), row('E', None, known_drug_count=9), row('F', None, known_drug_count=9)]
    ranked = [ranked[1], ranked[0], *ranked[2:]]  # A before B: equal on every metric -> native ID order
    audit = ranking_audit(ranked, R('association_score', secondary=['known_drug_count']), step_id='r')
    assert [(r['target_id'], r['position'], r['decided_by']) for r in audit['rows']] == [
        ('A', 1, 'first_row'), ('B', 2, 'native_id_tiebreak'), ('C', 3, 'known_drug_count'),
        ('D', 4, 'association_score'), ('E', 5, 'association_score'), ('F', 6, 'native_id_tiebreak')]
    assert by_id(audit)['F']['tied_with_previous'] and not by_id(audit)['D']['tied_with_previous']
    e = by_id(audit)['E']['sort_values'][0]
    assert e['missing'] and e['value'] is None and e['value_sources'][0]['json_pointer'] == '/native/rows/E/score'
    assert 'missing' in audit['missing_rule'].lower() and 'target_id' in audit['tie_rule']


def test_ranking_audit_rejects_a_reordered_saved_list():
    with pytest.raises(ValueError):
        ranking_audit([row('A', .1), row('B', .9)], R('association_score'), step_id='r')


def test_verify_audit_detects_tampering():
    filters = {'all': [p('gt', .5)]}
    audit = filter_audit([row('A', .9)], filters, step_id='f')
    verify_audit(audit, filter_audit([row('A', .9)], filters, step_id='f'))
    forged = deepcopy(audit); forged['rows'][0]['predicates'][0]['actual_value'] = 0.95
    with pytest.raises(ValueError):
        verify_audit(forged, audit)


def native_run(monkeypatch, rank=False):
    steps = [step('resolve', 'resolve_disease', ['d'], ['open_targets']),
             step('discover', 'discover_targets', ['d'], ['open_targets'], ['resolve']),
             step('tract', 'retrieve_tractability', [], ['open_targets'], ['discover']),
             step('filter', 'filter_targets', ['d'], [], ['discover', 'tract'])]
    steps[1]['safeguards'] = ['association_score_not_probability', 'association_does_not_imply_efficacy']
    steps[3]['filters'] = {'all': [p('gte', .7), p('is_true', True, 'small_molecule_pocket_evidence')]}
    if rank:
        steps.append(step('rank', 'rank_targets', ['d'], [], ['discover']))
        steps[4]['ranking'] = dict(primary_metric='association_score', direction='descending', secondary_metrics=[])
    flags = {'A': True, 'B': False, 'C': True, 'Z': True}

    def gql(query, variables):
        if 'associatedTargets' in query:
            native = [dict(target=dict(id=n, approvedSymbol=n), score=s, datasourceScores=[])
                      for n, s in [('A', .7), ('B', .9), ('C', .69), ('Z', .7)]]
            return {'disease': dict(id='D', associatedTargets=dict(count=4, rows=native))}
        if 'tractability' in query:
            t = variables['ensemblId']
            return {'target': dict(id=t, tractability=[dict(label='High-Quality Pocket', modality='SM', value=flags[t])])}
        return {'disease': dict(id='D', name='disease')}
    monkeypatch.setattr(execution.ot, '_graphql', gql)
    result = execution.PlanExecutor().run(payload([entity('d', 'disease', 'disease', 'D')], steps))
    assert result['status'] == 'completed', result
    return result


def test_executed_run_is_audited_and_every_value_reread_from_raw_responses(monkeypatch):
    result = native_run(monkeypatch, rank=True)
    audits = {a['step_id']: a for a in selection_audits(result)}
    f = audits['filter']
    assert f['state'] == 'audited' and f['stored_audit'] == 'absent_recomputed' and f['value_checks'] == 8
    rows = by_id(f['audit'])
    # B: High-Quality false, Med-Quality absent -> pocket unknown under the existing rule, not excluded.
    assert {k: v['selection'] for k, v in rows.items()} == {'A': 'included', 'B': 'undetermined', 'C': 'excluded', 'Z': 'included'}
    assert rows['B']['predicates'][1]['reason'] == 'source_flags_unknown'
    assert rows['B']['predicates'][1]['value_sources'][0]['call_id'].startswith('tract:')
    assert assessed_filters(result)[0]['unknown_count'] == f['audit']['undetermined_count'] == 1
    assert f['audit']['input_population']['state'] == 'complete_native_collection'
    r = audits['rank']
    assert r['state'] == 'audited'
    assert [(x['target_id'], x['decided_by']) for x in r['audit']['rows']] == [
        ('B', 'first_row'), ('A', 'association_score'), ('Z', 'native_id_tiebreak'), ('C', 'association_score')]


def test_raw_value_tampering_is_detected(monkeypatch):
    result = native_run(monkeypatch)
    forged = deepcopy(result)
    call = next(c for c in forged['calls'] if 'associatedTargets' in json.dumps(c.get('raw_response')))
    call['raw_response']['disease']['associatedTargets']['rows'][0]['score'] = .8
    audit = {a['step_id']: a for a in selection_audits(forged)}['filter']
    assert audit['state'] == 'evaluation_error' and 'Association score differs' in audit['evaluation_error']


def test_stored_audit_is_verified_and_tampered_copy_rejected(monkeypatch):
    result = native_run(monkeypatch)
    recomputed = selection_audits(result)[0]['audit']
    stored = deepcopy(result)
    stored['steps'][3]['result']['selection_audit'] = deepcopy(recomputed)
    assert selection_audits(stored)[0]['stored_audit'] == 'verified'
    assert assessed_filters(stored)[0]['reproduced_from_sources']  # annex excluded from the reproduction compare
    stored['steps'][3]['result']['selection_audit']['rows'][1]['selection'] = 'included'
    assert selection_audits(stored)[0]['state'] == 'evaluation_error'
    assert 'evaluation_error' in assessed_filters(stored)[0]


def test_unreproducible_step_is_not_evaluated(monkeypatch):
    result = native_run(monkeypatch)
    failed = deepcopy(result); failed['steps'][2]['status'] = 'failed'
    assert selection_audits(failed)[0]['state'] == 'not_evaluated'


def test_legacy_pre_contract_run_recomputes_without_a_stored_audit():
    run = json.loads((FIXTURES / 'pre_contract_runs/q4_filter/execution.json').read_text(encoding='utf-8'))
    before = assessed_filters(run, True)
    audit = selection_audits(run)[0]
    assert audit['state'] == 'audited' and audit['stored_audit'] == 'absent_recomputed' and audit['value_checks'] == 4
    row_ = audit['audit']['rows'][0]
    assert [c['outcome'] for c in row_['predicates']] == ['no_match', 'no_match'] and row_['selection'] == 'excluded'
    assert audit['audit']['input_population'] == {'state': 'not_recorded'}
    assert {o['condition_origin']['state'] for o in audit['audit']['predicates']} == {'not_recorded'}
    assert assessed_filters(run, True) == before  # assessment shape unchanged for saved organizations

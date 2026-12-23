"""Executor-stored selection_audit on filter/rank steps: exact condition origin per chained step, recompute + tamper."""
from copy import deepcopy
import json

import pytest

import plan_execution as execution
from filter_assessment import assessed_filters, selection_audits
from human_entity_context import HumanResearchClarification
from operation_rules import evaluate_question_requirements
from test_agent1_new_bindings import entity, payload, step

QUESTION = '列出 disease 關聯分數 0.5 以上且具小分子結合口袋的標的'
CLARIFICATION = '納入來源明示的預測口袋，與實驗結構證據分開標示'
SCORES = {'A': .5, 'B': .9, 'C': .49, 'Z': .7}
# B: no tractability rows -> pocket undetermined; Z: every listed SM flag false -> excluded.
FLAGS = {'A': {'High-Quality Pocket': True}, 'B': {}, 'C': {'High-Quality Pocket': True},
         'Z': dict.fromkeys(['High-Quality Pocket', 'Med-Quality Pocket', 'Structure with Ligand'], False)}


def pred(field, operator, value):
    return dict(field=field, operator=operator, value=value)


def chained_plan(question=QUESTION, assoc=pred('association_score', 'gte', .5)):
    steps = [step('resolve', 'resolve_disease', ['d'], ['open_targets']),
             step('discover', 'discover_targets', ['d'], ['open_targets'], ['resolve']),
             step('tract', 'retrieve_tractability', [], ['open_targets'], ['discover']),
             step('score', 'filter_targets', ['d'], [], ['discover', 'tract']),
             step('pocket', 'filter_targets', ['d'], [], ['score']),
             step('rank', 'rank_targets', ['d'], [], ['pocket'])]
    steps[1]['safeguards'] = ['association_score_not_probability', 'association_does_not_imply_efficacy']
    steps[3]['filters'] = {'all': [assoc]}
    steps[4]['filters'] = {'all': [pred('small_molecule_pocket_evidence', 'is_true', True)]}
    steps[5]['ranking'] = dict(primary_metric='association_score', direction='descending', secondary_metrics=[])
    plan = payload([entity('d', 'disease', 'disease', 'D')], steps)
    plan.original_question = question
    return plan


def clarification(question=QUESTION):
    return HumanResearchClarification(original_question=question, confirmation_question='口袋範圍？',
                                      user_response=CLARIFICATION)


@pytest.fixture
def saved_run(monkeypatch, tmp_path):
    def gql(query, variables):
        if 'associatedTargets' in query:
            native = [dict(target=dict(id=n, approvedSymbol=n), score=s, datasourceScores=[]) for n, s in SCORES.items()]
            return {'disease': dict(id='D', associatedTargets=dict(count=len(native), rows=native))}
        if 'tractability' in query:
            t = variables['ensemblId']
            return {'target': dict(id=t, tractability=[dict(label=k, modality='SM', value=v) for k, v in FLAGS[t].items()])}
        return {'disease': dict(id='D', name='disease')}
    monkeypatch.setattr(execution.ot, '_graphql', gql)
    path = tmp_path / 'execution.json'
    report = execution.PlanExecutor().run(chained_plan(), path, research_clarification=clarification())
    assert report['status'] == 'completed', report
    return json.loads(path.read_text(encoding='utf-8'))  # saved file, not the in-memory report


def steps_by_id(run):
    return {s['step_id']: s for s in run['steps']}


def covered(run):
    return {f['requirement_origin']: (i, f) for i, f in enumerate(run['requirement_findings'])
            if f['requirement_status'] == 'covered'}


def test_each_condition_binds_to_the_chained_step_that_applies_it(saved_run):
    found = covered(saved_run)
    q_index, q = found['original_question']
    c_index, c = found['clarification']
    # Stated value is the question's exact number, not the plan's alias field; bool stays bool, never 1.
    assert (q['step_id'], q['requirement_predicate']) == ('score', pred('overall_association_score', 'gte', .5))
    assert type(q['requirement_predicate']['value']) is float
    assert (c['step_id'], c['requirement_predicate']) == ('pocket', pred('small_molecule_pocket_evidence', 'is_true', True))
    assert c['requirement_predicate']['value'] is True
    steps = steps_by_id(saved_run)
    score_origin = steps['score']['result']['selection_audit']['predicates'][0]['condition_origin']
    pocket_origin = steps['pocket']['result']['selection_audit']['predicates'][0]['condition_origin']
    assert score_origin == dict(state='recorded', findings=[dict(
        origin='original_question', excerpt=q['requirement_excerpt'], finding_pointer=f'/requirement_findings/{q_index}')])
    assert pocket_origin == dict(state='recorded', findings=[dict(
        origin='clarification', excerpt=CLARIFICATION, finding_pointer=f'/requirement_findings/{c_index}')])


def test_stored_audits_cover_the_evaluated_rows_and_equal_recomputation(saved_run):
    steps = steps_by_id(saved_run)
    score = steps['score']['result']['selection_audit']
    assert score['step_id'] == 'score' and score['input_population']['state'] == 'complete_native_collection'
    assert score['input_population'] == steps['score']['result']['input_population']
    # 0.5 >= 0.5 matches at the boundary; 0.49 fails.
    assert {r['target_id']: r['selection'] for r in score['rows']} == {
        'A': 'included', 'B': 'included', 'C': 'excluded', 'Z': 'included'}
    assert next(r for r in score['rows'] if r['target_id'] == 'A')['predicates'][0]['comparison'] == '0.5 >= 0.5'
    pocket = steps['pocket']['result']['selection_audit']
    # Second filter evaluates only the first filter's selection, not the whole discovery collection.
    assert [r['target_id'] for r in pocket['rows']] == [r['target_id'] for r in steps['score']['result']['targets']]
    rows = {r['target_id']: r for r in pocket['rows']}
    assert {k: r['selection'] for k, r in rows.items()} == {'A': 'included', 'B': 'undetermined', 'Z': 'excluded'}
    assert rows['B']['predicates'][0]['reason'] == 'tractability_flags_not_returned'
    assert (pocket['included_count'], pocket['undetermined_count'], pocket['excluded_count']) == (1, 1, 1)
    rank = steps['rank']['result']['selection_audit']
    assert [r['target_id'] for r in rank['rows']] == [r['target_id'] for r in steps['rank']['result']['targets']] == ['A']
    call_ids = {c['call_id'] for c in saved_run['calls']}
    assert all(s['call_id'] in call_ids for a in (score, pocket, rank) for r in a['rows']
               for item in r.get('predicates', r.get('sort_values', [])) for s in item['value_sources'])
    audits = selection_audits(saved_run)
    assert [(a['step_id'], a['state'], a['stored_audit']) for a in audits] == [
        ('score', 'audited', 'verified'), ('pocket', 'audited', 'verified'), ('rank', 'audited', 'verified')]
    assert all(a['audit'] == steps[a['step_id']]['result']['selection_audit'] for a in audits)
    assert all(a['reproduced_from_sources'] for a in assessed_filters(saved_run))


@pytest.mark.parametrize('tamper', [
    lambda run: steps_by_id(run)['pocket']['result']['selection_audit']['rows'][1].update(selection='included'),
    lambda run: steps_by_id(run)['rank']['result']['selection_audit']['rows'][0].update(decided_by='native_id_tiebreak'),
    lambda run: covered(run)['original_question'][1]['requirement_predicate'].update(value=.7),
    lambda run: covered(run)['clarification'][1]['requirement_predicate'].update(value=1),
    lambda run: covered(run)['original_question'][1].update(step_id='pocket'),
    lambda run: next(c for c in run['calls'] if 'associatedTargets' in json.dumps(c.get('raw_response')))[
        'raw_response']['disease']['associatedTargets']['rows'][0].update(score=.51),
])
def test_saved_audit_or_its_evidence_changed_is_detected(saved_run, tamper):
    forged = deepcopy(saved_run)
    tamper(forged)
    assert 'evaluation_error' in {a['state'] for a in selection_audits(forged)}


def test_saved_runs_without_audit_or_predicate_are_still_recomputed(saved_run):
    legacy = deepcopy(saved_run)
    for s in legacy['steps']:
        s.get('result', {}).pop('selection_audit', None)
    for f in legacy['requirement_findings']:
        f.pop('requirement_predicate', None)
    audits = selection_audits(legacy)
    assert {(a['state'], a['stored_audit']) for a in audits} == {('audited', 'absent_recomputed')}
    origin = audits[0]['audit']['predicates'][0]['condition_origin']
    assert origin['state'] == 'step_level_only'  # step named, predicate not: listed, never assigned


@pytest.mark.parametrize(('clause', 'value', 'expected'), [
    ('關聯分數 0.5 以上', .5, .5), ('關聯分數不低於 0.50', .5, .5), ('關聯分數至少 1', 1, 1),
    ('關聯分數嚴格大於 .420', .42, .42),
])
def test_stated_value_is_exact_and_typed(clause, value, expected):
    operator = 'gt' if '嚴格' in clause else 'gte'
    question = '列出 disease ' + clause + ' 的標的'
    plan = chained_plan(question, pred('association_score', operator, value))
    plan.plan_steps[4].filters = {'all': [pred('association_score', operator, value)]}
    found = [f for f in evaluate_question_requirements(plan) if f.requirement_status == 'covered']
    assert len(found) == 1 and found[0].step_id == 'score'  # duplicate condition -> first applying step
    stated = found[0].model_dump(mode='json')['requirement_predicate']
    assert stated == pred('overall_association_score', operator, expected) and type(stated['value']) is type(expected)


def test_duplicate_score_in_required_pocket_step_keeps_upstream_origin():
    plan = chained_plan()
    plan.plan_steps[4].filters['all'].append(deepcopy(plan.plan_steps[3].filters['all'][0]))
    findings = evaluate_question_requirements(plan, clarification())
    assert {f.requirement_predicate.field: f.step_id for f in findings if f.requirement_predicate} == {
        'overall_association_score': 'score', 'small_molecule_pocket_evidence': 'pocket'}


def test_non_covered_findings_carry_no_predicate():
    plan = chained_plan(assoc=pred('association_score', 'gte', .4))
    findings = evaluate_question_requirements(plan, clarification())
    assert [f.requirement_status for f in findings if f.requirement_excerpt == '關聯分數 0.5 以上'] == ['violated']
    assert all(f.requirement_predicate is None for f in findings if f.requirement_status != 'covered')

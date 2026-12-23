"""compare_evidence_types: Plan validation, executed request scope, no extra calls, ablation without the step."""
from copy import deepcopy

import pytest

import plan_execution as execution
from execution_capabilities import comparison_scope, runtime_findings
from execution_organization import prepare_execution
from local_material import plan_status
from plan_requirements import assess_plan_requirements
from schemas import QueryManifestV2

QUESTION = '比較 KRAS 與 TP53 在胰臟癌的研究證據'


def _search(step_id, refs, **extra):
    return dict(step_id=step_id, operation='retrieve_publications', description='Literature', entity_refs=refs,
                sources=['europe_pmc'], outputs=[step_id], **extra)


def _compare(depends_on, refs=('disease_1', 'target_1', 'target_2'), **extra):
    return dict(step_id='compare', operation='compare_evidence_types', description='Compare research evidence',
                depends_on=list(depends_on), entity_refs=list(refs), sources=[], outputs=['comparison'], **extra)


def payload(steps=None, question=QUESTION):
    return {
        'schema_version': '2.0', 'manifest_id': '00000000-0000-4000-8000-000000000002',
        'original_question': question, 'research_objective': 'Compare research evidence of two targets.',
        'entities': [
            {'entity_ref': 'disease_1', 'entity_type': 'disease', 'mention': '胰臟癌', 'resolution_status': 'unresolved'},
            {'entity_ref': 'target_1', 'entity_type': 'target', 'mention': 'KRAS', 'resolution_status': 'unresolved'},
            {'entity_ref': 'target_2', 'entity_type': 'target', 'mention': 'TP53', 'resolution_status': 'unresolved',
             'requested_level': 'gene'}],
        'plan_steps': steps if steps is not None else [
            _search('lit_1', ['disease_1', 'target_1']), _search('lit_2', ['disease_1', 'target_2']),
            _compare(['lit_1', 'lit_2'])],
        'evidence_requirements': ['Per-target literature'], 'completion_criteria': ['Each step has outputs'],
        'global_safeguards': ['provenance_pagination_truncation', 'missing_not_negative'],
        'characteristics': {'primary': 'comparison_and_aggregation', 'secondary': []}, 'created_before_retrieval': True,
        'generated_at': '2026-12-24T00:00:00+00:00',
    }


def plan(**kw):
    return QueryManifestV2.model_validate(payload(**kw))


def problems(p):
    return [f['problem'] for f in runtime_findings(p) if f['step_id'] == 'compare']


@pytest.fixture
def sources(monkeypatch):
    calls = []

    def search(**kwargs):
        calls.append(kwargs)
        return {'status': 'success', 'source_url': 'https://www.ebi.ac.uk/europepmc/test', 'total_count': 1,
                'records': [{'pmid': str(len(calls)), 'title': 't'}],
                'truncated': False}

    def uniprot(**kwargs):
        raise RuntimeError('offline test')

    monkeypatch.setattr(execution, 'search_publications', search)
    monkeypatch.setattr(execution.query_uniprot, 'lookup_target', uniprot)
    return calls


def test_valid_plan_passes_runtime_and_question_checks():
    p = plan()
    assert problems(p) == []
    scope = comparison_scope(p, p.plan_steps[2])
    assert scope['own_steps'] == {'target_1': ['lit_1'], 'target_2': ['lit_2']}
    assert scope['shared_conditions'] == [dict(operation='retrieve_publications', sources=['europe_pmc'],
                                               other_entity_refs=['disease_1'], collection=None,
                                               evidence_query=None, filters={})]
    (check,) = [c for c in assess_plan_requirements(p) if c.key == 'evidence_comparison_request']
    assert check.status == 'covered'


def test_execution_saves_request_only_and_adds_no_call(sources):
    report = execution.PlanExecutor().run(plan())
    assert report['status'] == 'completed', report['preflight_issues']
    assert [c['step_id'] for c in report['calls']] == ['lit_1', 'lit_2']
    assert sources == [{'query': '"胰臟癌" AND "KRAS"'}, {'query': '"胰臟癌" AND "TP53"'}]
    result = report['steps'][2]['result']
    request = result['comparison_request']
    assert request['status'] == 'requested_pending_organization'
    assert request['target_refs'] == ['target_1', 'target_2'] and request['disease_refs'] == ['disease_1']
    assert [(t['target_ref'], t['requested_level'], t['upstream_step_ids']) for t in request['compared_targets']] == [
        ('target_1', 'gene', ['lit_1']), ('target_2', 'gene', ['lit_2'])]
    # Nothing classified or counted at execution; no key a target inventory would read as rows.
    assert not {'targets', 'entities', 'counts', 'evidence_types'} & (set(result) | set(request))
    (row,) = [r for r in plan_status(report, prepare_execution(report)) if r['step_id'] == 'compare']
    assert (row['state'], row['completion']) == ('comparison_requested', 'not_met')
    assert 'state:comparison_requested' in row['completion_reasons']


def test_ablation_without_the_step_runs_the_same_calls(sources):
    with_step = execution.PlanExecutor().run(plan())
    steps = payload()['plan_steps'][:2]
    without = execution.PlanExecutor().run(plan(steps=steps))
    assert without['status'] == 'completed'
    strip = lambda r: [(c['step_id'], c['tool'], c['arguments']) for c in r['calls']]
    assert strip(with_step) == strip(without)
    assert all(r['operation'] != 'compare_evidence_types' for r in plan_status(without, prepare_execution(without)))


@pytest.mark.parametrize('steps,message', [
    # One search naming both targets is joint material: evidence of neither.
    ([_search('joint', ['disease_1', 'target_1', 'target_2']), _compare(['joint'])], 'have no upstream'),
    # Only one target named.
    ([_search('lit_1', ['disease_1', 'target_1']), _compare(['lit_1'], refs=['disease_1', 'target_1'])],
     'at least two distinct target'),
    # Own retrieval exists but is not an ancestor of the comparison.
    ([_search('lit_1', ['disease_1', 'target_1']), _search('lit_2', ['disease_1', 'target_2']), _compare(['lit_1'])],
     'have no upstream'),
])
def test_invalid_plans_are_rejected_before_any_call(sources, steps, message):
    p = plan(steps=steps)
    assert any(message in problem for problem in problems(p)), problems(p)
    report = execution.PlanExecutor().run(p)
    assert report['status'] == 'not_executable' and report['calls'] == [] and sources == []


@pytest.mark.parametrize('refs, options', [
    (['target_2'], {}),
    (['disease_1', 'target_2'], {'collection': {'scope': 'bounded', 'limit': 5}}),
])
def test_uneven_conditions_preserve_material_for_comparison(sources, refs, options):
    p = plan(steps=[_search('lit_1', ['disease_1', 'target_1']), _search('lit_2', refs, **options),
                    _compare(['lit_1', 'lit_2'])])
    report = execution.PlanExecutor().run(p)
    assert report['status'] == 'completed' and len(sources) == 2
    assert comparison_scope(p, p.plan_steps[-1])['shared_conditions'] == []


def test_comparison_step_takes_no_sources_or_controls():
    steps = payload()['plan_steps']
    steps[2].update(sources=['europe_pmc'], aggregation={'x': 1})
    found = problems(plan(steps=steps))
    assert any('executable sources' in f for f in found) and any('aggregation' in f for f in found)


def test_question_without_comparison_request_blocks_execution(sources):
    p = plan(question='KRAS 與 TP53 在胰臟癌的文獻')
    (check,) = [c for c in assess_plan_requirements(p) if c.key == 'evidence_comparison_request']
    assert check.status == 'violated'
    report = execution.PlanExecutor().run(p)
    assert report['status'] == 'not_executable' and sources == []


def test_conditional_comparison_request_is_left_for_review():
    p = plan(question='如果可以，比較 KRAS 與 TP53 在胰臟癌的研究證據')
    (check,) = [c for c in assess_plan_requirements(p) if c.key == 'evidence_comparison_request']
    assert check.status == 'uncertain'


def test_english_request_and_no_check_without_the_step():
    p = plan(question='Compare the research evidence for KRAS and TP53 in 胰臟癌')
    assert [c.status for c in assess_plan_requirements(p) if c.key == 'evidence_comparison_request'] == ['covered']
    bare = plan(steps=deepcopy(payload()['plan_steps'][:2]))
    assert not [c for c in assess_plan_requirements(bare) if c.key == 'evidence_comparison_request']

"""Plan collection contract: paged discovery, page-level truncation, completion ledger, all/level checks, follow-up gaps."""
import pytest

import operation_registry
import plan_execution as execution
from automatic_followup import planned_candidates
from execution_organization import prepare_execution
from local_material import plan_gap_followup, plan_status
from operation_rules import evaluate_question_requirements
from schemas import QueryManifestV2
from test_plan_execution import plan

TARGETS = ['ENSG_A', 'ENSG_B', 'ENSG_C', 'ENSG_D', 'ENSG_E']


def discovery_plan(collection=None, filter_collection=None):
    p = plan()
    p['plan_steps'] = p['plan_steps'][:2]
    if collection:
        p['plan_steps'][1]['collection'] = collection
    if filter_collection is not None:
        p['plan_steps'].append({**p['plan_steps'][1], 'step_id': 'step_3', 'operation': 'filter_targets', 'sources': [],
            'depends_on': ['step_2'], 'outputs': ['filtered'], 'description': 'Filter the discovered targets.',
            'filters': {'all': [{'field': 'overall_association_score', 'operator': 'gt', 'value': 0.5}]},
            'collection': filter_collection})
    return p


def pager(total=5, *, fail_on=None, count_change_on=None, pages=None, edit=None):
    """Fake associatedTargets with page-number semantics; `pages` records every (index, size) request;
    `edit(index, rows)` returns the rows page `index` serves instead."""
    def graphql(query, variables):
        if 'DiseaseIdentity' in query:
            return {'disease': {'id': variables['efoId'], 'name': 'PDAC'}}
        index, size = variables['pageIndex'], variables['pageSize']
        if pages is not None:
            pages.append((index, size))
        if index == fail_on:
            raise ConnectionError('network down')
        count = total + (1 if index == count_change_on else 0)
        rows = [{'target': {'id': t, 'approvedSymbol': t[-1]}, 'score': 0.9 - i * 0.1, 'datasourceScores': []}
                for i, t in enumerate(TARGETS[:total])][index * size:(index + 1) * size]
        rows = edit(index, rows) if edit else rows
        return {'disease': {'id': variables['efoId'], 'name': 'PDAC', 'associatedTargets': {'count': count, 'rows': rows}}}
    return graphql


def run(monkeypatch, payload, graphql):
    monkeypatch.setattr(operation_registry, 'OPEN_TARGETS_PAGE_SIZE', 2)
    monkeypatch.setattr(execution.ot, '_graphql', graphql)
    return execution.PlanExecutor().run(QueryManifestV2.model_validate(payload))


def discover_step(report):
    return next(s for s in report['steps'] if s['step_id'] == 'step_2')


def test_complete_scope_pages_to_native_count_and_page_calls_are_not_truncated(monkeypatch):
    pages = []
    report = run(monkeypatch, discovery_plan({'scope': 'complete'}), pager(pages=pages))
    step = discover_step(report)
    (collection,) = step['result']['collections']
    assert pages == [(0, 2), (1, 2), (2, 2)]
    assert (collection['pagination_state'], collection['returned_count'], collection['truncated']) == ('complete', 5, False)
    assert [r['target_id'] for r in step['result']['targets']] == TARGETS
    prepared = prepare_execution(report)
    # Each page has count 5 > its 2 rows; the collection is complete, so no page reports truncation.
    association = [c for c in prepared.query_context['execution_coverage'] if c['material_kind'] == 'association_collection']
    assert len(association) == 3 and not any(c['state'] == 'partial' for c in association)
    assert not any(c['truncated'] for c in prepared.source_collections)
    (row,) = [r for r in plan_status(report, prepared) if r['step_id'] == 'step_2']
    assert (row['collection_state'], row['completion'], row['completion_reasons']) == ('complete', 'met', [])


def test_bounded_limit_drops_page_rows_past_the_limit(monkeypatch):
    report = run(monkeypatch, discovery_plan({'scope': 'bounded', 'limit': 3}), pager())
    (collection,) = discover_step(report)['result']['collections']
    assert (collection['pagination_state'], collection['returned_count']) == ('limit_reached', 3)
    assert [p['rows_used'] for p in collection['pages']] == [2, 1]
    prepared = prepare_execution(report)
    assert sorted(r.raw_record['target']['id'] for r in prepared.source_records) == TARGETS[:3]
    assert all(c['truncated'] for c in prepared.source_collections)
    (row,) = [r for r in plan_status(report, prepared) if r['step_id'] == 'step_2']
    assert (row['collection_state'], row['completion']) == ('limit_reached', 'met')


def test_bounded_limit_still_checks_rows_past_the_limit(monkeypatch):
    # Size 2, limit 3, count 5: page 1's second row lies past the limit and is not kept, yet a repeat of page 0's
    # first target is a contradicting page -> failed, never limit_reached.
    repeat = lambda index, rows: rows[:1] + [dict(rows[1], target={'id': 'ENSG_A', 'approvedSymbol': 'A'})] if index else rows
    step = discover_step(run(monkeypatch, discovery_plan({'scope': 'bounded', 'limit': 3}), pager(edit=repeat)))
    assert step['status'] == 'error' and 'Repeated row ENSG_A' in step['error']
    assert step['partial_result']['collections'][0]['pagination_state'] == 'failed'


def test_bounded_short_page_at_the_limit_is_source_short_page_not_met(monkeypatch):
    # Page 1 holds one row while the count (5) says more follow: the limit (3) is reached on a short page.
    report = run(monkeypatch, discovery_plan({'scope': 'bounded', 'limit': 3}),
                 pager(edit=lambda index, rows: rows[:1] if index else rows))
    (collection,) = discover_step(report)['result']['collections']
    assert (collection['pagination_state'], collection['returned_count'], collection['truncated']) == (
        'source_short_page', 3, True)
    (row,) = [r for r in plan_status(report, prepare_execution(report)) if r['step_id'] == 'step_2']
    assert row['completion'] != 'met'


@pytest.mark.parametrize('kwargs, error', [
    (dict(fail_on=1), 'ConnectionError: network down'),
    (dict(count_change_on=1), 'PaginationError: associatedTargets count changed during pagination: 5 -> 6'),
])
def test_failure_after_first_page_keeps_pages_and_marks_failed_not_running(monkeypatch, kwargs, error):
    report = run(monkeypatch, discovery_plan({'scope': 'complete'}), pager(**kwargs))
    step = discover_step(report)
    assert (step['status'], step['error']) == ('error', error)
    (collection,) = step['partial_result']['collections']
    assert (collection['pagination_state'], collection['complete_native_collection'], collection['truncated']) == (
        'failed', False, True)
    prepared = prepare_execution(report)
    (row,) = [r for r in plan_status(report, prepared) if r['step_id'] == 'step_2']
    assert row['collection_state'] == 'partial_failed' and row['completion'] == 'not_met'


def test_filter_reports_whether_its_input_was_the_complete_native_population(monkeypatch):
    report = run(monkeypatch, discovery_plan({'scope': 'complete'}, {'scope': 'complete'}), pager())
    filtered = next(s for s in report['steps'] if s['step_id'] == 'step_3')['result']
    assert filtered['input_population']['state'] == 'complete_native_collection'
    (row,) = [r for r in plan_status(report, prepare_execution(report)) if r['step_id'] == 'step_3']
    assert (row['source'], row['state'], row['collection_state'], row['completion']) == (None, 'computed', 'complete', 'met')
    bounded = run(monkeypatch, discovery_plan({'scope': 'bounded', 'limit': 3}, {'scope': 'bounded'}), pager())
    filtered = next(s for s in bounded['steps'] if s['step_id'] == 'step_3')['result']
    assert filtered['input_population']['state'] == 'retrieved_subset'


def test_all_request_needs_declared_complete_scope():
    p = discovery_plan(filter_collection={'scope': 'bounded'})
    p['original_question'] = 'List all PDAC targets with association score > 0.5'
    def statuses(payload):
        return {f.step_id: f.requirement_status for f in evaluate_question_requirements(QueryManifestV2.model_validate(payload))
                if f.requirement_excerpt == 'all'}
    assert statuses(p) == {'step_2': 'violated', 'step_3': 'violated'}
    p['plan_steps'][1]['collection'] = {'scope': 'complete'}
    p['plan_steps'][2]['collection'] = {'scope': 'complete'}
    assert statuses(p) == {'step_2': 'covered', 'step_3': 'covered'}


def test_parent_gene_records_never_meet_isoform_level_even_with_uniprot_binding(monkeypatch):
    report = run(monkeypatch, discovery_plan({'scope': 'complete'}), pager())
    report['manifest']['entities'].append(dict(entity_ref='target_1', entity_type='target', mention='GENE isoform 2',
                                               resolution_status='unresolved', requested_level='isoform'))
    report['manifest']['plan_steps'][1]['entity_refs'].append('target_1')
    report['uniprot_targets'] = [dict(entity_ref='target_1', binding=dict(
        status='verified', scope='gene_background_for_specified_isoform', parent_gene='GENE'))]
    (row,) = [r for r in plan_status(report, prepare_execution(report)) if r['step_id'] == 'step_2']
    (scope,) = row['entity_scopes']
    assert (scope['requested_level'], scope['record_level'], scope['identity_check'], scope['level_state']) == (
        'isoform', 'gene', 'gene_background_for_specified_isoform', 'not_met')
    assert row['completion'] == 'not_met' and 'entity_level:target_1:isoform>gene' in row['completion_reasons']


def test_required_field_without_exact_lookup_is_an_unresolved_plan_gap(monkeypatch):
    report = run(monkeypatch, discovery_plan({'scope': 'complete', 'required_fields': ['/datasourceScores']}), pager())
    for call in report['calls']:
        for row in ((call.get('raw_response') or {}).get('disease') or {}).get('associatedTargets', {}).get('rows', []):
            row['datasourceScores'] = []
    ledger = plan_status(report, prepare_execution(report))
    (row,) = [r for r in ledger if r['step_id'] == 'step_2']
    (field,) = row['field_states']
    assert field['observed_states'] == {'empty_array': 5} and field['state'] == 'not_observed_in_every_record'
    assert planned_candidates(report) == []
    (gap,) = plan_gap_followup(ledger, [])
    assert (gap['reason'], gap['followup_route'], gap['state']) == (
        'field:/datasourceScores:not_observed_in_every_record', None, 'unresolved_no_followup_route')


@pytest.mark.parametrize('count', [0, 3])
def test_excess_rows_never_report_complete(monkeypatch, count):
    def inconsistent(query, variables):
        raw = pager()(query, variables)
        if 'pageIndex' in variables:
            raw['disease']['associatedTargets']['count'] = count
        return raw
    report = run(monkeypatch, discovery_plan({'scope': 'complete'}), inconsistent)
    step = discover_step(report)
    assert step['status'] == 'error' and 'exceed the native count' in step['error']
    assert next(r for r in plan_status(report, prepare_execution(report))
                if r['step_id'] == 'step_2')['completion'] == 'not_met'


def test_required_field_preserves_zero_and_false_as_present():
    from types import SimpleNamespace
    from local_material import _field_states
    records = [SimpleNamespace(execution_origin={'call_id': 'c'}, raw_record={'value': v}) for v in (0, False, 1)]
    field, = _field_states(SimpleNamespace(source_records=records), [{'call_id': 'c'}], ['/value'])
    assert field['observed_states'] == {'zero': 1, 'false': 1, 'value': 1}
    assert field['state'] == 'observed'


def test_mixed_bounded_collections_reach_requested_scope():
    from local_material import _collection_state
    collections = [dict(complete_native_collection=state == 'complete', pagination_state=state)
                   for state in ('complete', 'limit_reached')]
    assert _collection_state({'result': {'collections': collections}}, {}, [], 'retrieved') == 'limit_reached'


def test_fixed_search_window_never_claims_a_smaller_limit_was_applied():
    from types import SimpleNamespace
    step = SimpleNamespace(operation='retrieve_publications', sources=['europe_pmc'],
                           collection=SimpleNamespace(scope='bounded', limit=5, required=True, required_fields=[]))
    contract, = operation_registry.effective_collection(step)
    assert contract['requested_limit'] == 5 and contract['applied_limit'] == 20
    assert contract['requirement_state'] == 'limit_unsupported'


def test_plan_declared_fields_replace_the_binding_default():
    spec = dict(operation='retrieve_publications', sources=['europe_pmc'])
    assert operation_registry.plan_required_fields(spec, 'europe_pmc') == (['/abstractText'], 'registered_binding_default')
    spec['collection'] = dict(scope='bounded', required_fields=['/title'])
    assert operation_registry.plan_required_fields(spec, 'europe_pmc') == (['/title'], 'Plan_collection_required_fields')
    assert operation_registry.plan_required_fields(spec, 'chembl') == ([], 'not_executable_binding')

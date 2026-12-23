"""Open Targets single evidence records of one verified disease-target pair (retrieve_datasource_evidence)."""
import pytest
from pydantic import ValidationError

import operation_registry
import plan_execution as execution
from evidence_models import resolve_json_pointer
from execution_organization import prepare_execution
from local_material import plan_status
from schemas import EvidenceQuerySpecV2, QueryManifestV2
from test_plan_execution import fake_graphql, plan

DISEASE, TARGET, CHILD = 'MONDO_PD', 'ENSG_T', 'MONDO_CHILD'


def evidence(n, datasource='chembl', disease=DISEASE, target=TARGET, prefix=None):
    """n native rows in score-descending order; `disease=None` drops the row's disease object."""
    rows = []
    for i in range(n):
        row = {'id': f'{prefix or datasource}-{i}', 'score': round(0.9 - i * 0.01, 2), 'datasourceId': datasource,
               'datatypeId': 'known_drug', 'resourceScore': None, 'target': {'id': target, 'approvedSymbol': 'T'}}
        if disease is not None:
            row['disease'] = {'id': disease, 'name': 'd'}
        rows.append(row)
    return rows


def server(rows, *, calls, fail_on=None, count_change_on=None, stop_cursor_on=None, mutate=None):
    """Fake disease.evidences: offset cursor, datasource + enableIndirect filters, records every request."""
    def graphql(query, variables):
        if 'TargetIdentity' in query:
            return {'target': {'id': variables['ensemblId'], 'approvedSymbol': 'T'}}
        if 'evidences(' not in query:
            return fake_graphql(query, variables)
        calls.append(variables)
        index = len(calls) - 1
        if index == fail_on:
            raise ConnectionError('network down')
        selected = [r for r in rows
                    if (variables['datasourceIds'] is None or r['datasourceId'] in variables['datasourceIds'])
                    and (variables['enableIndirect'] or (r.get('disease') or {}).get('id') == DISEASE)]
        start = int(variables['cursor'] or 0)
        page = [dict(r) for r in selected[start:start + variables['size']]]
        if mutate and index == mutate[0]:
            page = mutate[1](page)
        end = start + len(page)
        return {'disease': {'id': variables['efoId'], 'name': 'PDAC', 'evidences': {
            'count': len(selected) + (1 if index == count_change_on else 0),
            'cursor': None if index == stop_cursor_on or end >= len(selected) else str(end), 'rows': page}}}
    return graphql


def pair_plan(collection=None, evidence_query=None, *, operation='retrieve_datasource_evidence', targets=('t1',)):
    p = plan()
    mentions = {'t1': 'KRAS', 't2': 'TP53'}
    p['original_question'] = 'Underlying Open Targets evidence records for PDAC and ' + ' and '.join(
        mentions[ref] for ref in targets)
    p['entities'][0].update(entity_id=DISEASE)
    for ref in targets:
        p['entities'].append(dict(entity_ref=ref, entity_type='target', mention=mentions[ref],
                                  entity_id=TARGET if ref == 't1' else 'ENSG_U', resolution_status='unresolved'))
    step = dict(step_id='ev', operation=operation, description='Evidence records', depends_on=['resolve'],
                entity_refs=['disease_1', *targets], sources=['open_targets'], outputs=['evidence'])
    if collection:
        step['collection'] = collection
    if evidence_query:
        step['evidence_query'] = evidence_query
    p['plan_steps'] = [dict(step_id='resolve', operation='resolve_disease_targets', description='Resolve IDs',
                            entity_refs=['disease_1', *targets], sources=['open_targets'], outputs=['ids']), step]
    return p


def run(monkeypatch, payload, graphql, page_size=None):
    if page_size:
        monkeypatch.setattr(operation_registry, 'EVIDENCE_PAGE_SIZE', page_size)
    monkeypatch.setattr(execution.ot, '_graphql', graphql)
    return execution.PlanExecutor().run(QueryManifestV2.model_validate(payload))


def step(report):
    return next(s for s in report['steps'] if s['step_id'] == 'ev')


def ledger_row(report):
    (row,) = [r for r in plan_status(report, prepare_execution(report)) if r['step_id'] == 'ev']
    return row


def test_default_is_first_25_direct_rows_with_native_values_and_pointers(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan(), server(evidence(30), calls=calls))
    assert report['status'] == 'completed', report['preflight_issues']
    assert calls == [{'efoId': DISEASE, 'ensemblId': TARGET, 'enableIndirect': False, 'datasourceIds': None,
                      'size': 25, 'cursor': None}]
    result = step(report)['result']
    (collection,) = result['evidence_collections']
    assert (collection['total_count'], collection['returned_count'], collection['truncated'],
            collection['pagination_state'], collection['datasource_id']) == (30, 25, True, 'limit_reached', None)
    assert collection['relation_counts'] == {'direct': 25} and collection['datasource_counts'] == {'chembl': 25}
    assert result['molecular_level'] == 'gene' and result['schema_release'] == 'opentargets/platform-api v26.9.0'
    rows = result['pair_evidence']
    assert [r['evidence_id'] for r in rows] == [f'chembl-{i}' for i in range(25)]
    call = next(c for c in report['calls'] if c['call_id'] == rows[3]['source_ref'])
    native = resolve_json_pointer(call['raw_response'], rows[3]['pointer'])
    assert (rows[3]['native_score'], rows[3]['relation'], rows[3]['relation_basis']) == (
        native['score'], 'direct', 'row_disease_equals_queried_disease')
    assert ledger_row(report)['collection_state'] == 'limit_reached'


def test_complete_scope_follows_cursor_to_native_count(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'complete'}), server(evidence(5), calls=calls), page_size=2)
    assert [(c['cursor'], c['size']) for c in calls] == [(None, 2), ('2', 2), ('4', 2)]
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['pagination_state'], collection['returned_count'], collection['truncated'],
            collection['complete_native_collection']) == ('complete', 5, False, True)
    assert [p['rows_used'] for p in collection['pages']] == [2, 2, 1]
    assert ledger_row(report)['collection_state'] == 'complete'


def test_bounded_limit_pages_past_page_size_and_keeps_extra_rows_only_raw(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 3}), server(evidence(5), calls=calls),
                 page_size=2)
    assert [(c['cursor'], c['size']) for c in calls] == [(None, 2), ('2', 2)]
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['returned_count'], collection['pagination_state'], collection['applied_limit']) == (
        3, 'limit_reached', 3)
    assert step(report)['collection_contract'][0]['requirement_state'] == 'supported'


def test_per_datasource_collections_label_direct_indirect_and_undetermined(monkeypatch):
    rows = (evidence(2, 'eva') + evidence(1, 'eva', disease=CHILD, prefix='eva-child') +
            evidence(1, 'eva', disease=None, prefix='eva-nodisease') + evidence(1, 'chembl'))
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'complete'},
                                        {'datasource_ids': ['eva', 'chembl'], 'relation': 'direct_and_indirect'}),
                 server(rows, calls=calls))
    assert [(c['datasourceIds'], c['enableIndirect']) for c in calls] == [(['eva'], True), (['chembl'], True)]
    eva, chembl = step(report)['result']['evidence_collections']
    assert (eva['datasource_id'], eva['total_count'], eva['relation_counts']) == (
        'eva', 4, {'direct': 2, 'indirect': 1, 'undetermined': 1})
    assert (chembl['datasource_id'], chembl['total_count'], chembl['relation_counts']) == ('chembl', 1, {'direct': 1})
    labels = {r['evidence_id']: (r['relation'], r['relation_basis'], r['row_disease_id'])
              for r in step(report)['result']['pair_evidence']}
    assert labels['eva-child-0'] == ('indirect', 'row_disease_differs_indirect_requested', CHILD)
    assert labels['eva-nodisease-0'] == ('undetermined', 'row_disease_missing', None)


def test_foreign_disease_without_indirect_request_is_undetermined_never_direct(monkeypatch):
    calls = []
    child_rows = lambda page: [{**r, 'disease': {'id': CHILD}} for r in page]  # source ignores enableIndirect
    report = run(monkeypatch, pair_plan(), server(evidence(1), calls=calls, mutate=(0, child_rows)))
    (row,) = step(report)['result']['pair_evidence']
    assert (row['relation'], row['relation_basis']) == ('undetermined', 'row_disease_differs_indirect_not_requested')


def test_failure_keeps_fetched_pages_and_lists_unqueried_datasources(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['chembl', 'eva']}),
                 server(evidence(5) + evidence(2, 'eva'), calls=calls, fail_on=1), page_size=2)
    record = step(report)
    assert (record['status'], record['error']) == ('error', 'ConnectionError: network down')
    chembl, eva = record['partial_result']['evidence_collections']
    assert (chembl['pagination_state'], chembl['truncated'], chembl['returned_count']) == ('failed', True, 2)
    assert (eva['pagination_state'], eva['source_refs']) == ('not_queried', [])
    assert len(record['partial_result']['pair_evidence']) == 2
    assert report['status'] == 'incomplete'
    assert ledger_row(report)['collection_state'] == 'partial_failed'


def test_first_page_failure_keeps_failed_and_not_queried_states(monkeypatch):
    report = run(monkeypatch, pair_plan(None, {'datasource_ids': ['chembl', 'eva']}),
                 server(evidence(1), calls=[], fail_on=0))
    record = step(report)
    assert (record['status'], record['error']) == ('error', 'ConnectionError: network down')
    chembl, eva = record['partial_result']['evidence_collections']
    (failed_call,) = [c for c in report['calls'] if c['step_id'] == 'ev']
    assert (chembl['pagination_state'], chembl['source_refs'], chembl['failed_call_id']) == (
        'failed', [], failed_call['call_id'])
    assert (eva['pagination_state'], eva['failed_call_id']) == ('not_queried', None)
    assert record['partial_result']['pair_evidence'] == []
    row = ledger_row(report)
    assert (row['state'], row['collection_state'], row['call_ids']) == (
        'source_failed', 'partial_failed', [failed_call['call_id']])
    (entry,) = coverage(report)
    assert (entry['subject_ref'], entry['material_kind'], entry['state'], entry['call_id']) == (
        f'pair:{DISEASE}:{TARGET}', 'pair_evidence', 'source_error', failed_call['call_id'])


def coverage(report):
    """Coverage entries of the evidence step's calls."""
    calls = {c['call_id'] for c in report['calls'] if c['step_id'] == 'ev'}
    return [c for c in prepare_execution(report).query_context['execution_coverage'] if c['call_id'] in calls]


def test_coverage_complete_collection_is_pair_evidence_not_disease_identity(monkeypatch):
    report = run(monkeypatch, pair_plan({'scope': 'complete'}), server(evidence(3), calls=[]), page_size=2)
    entries = coverage(report)
    assert [(e['subject_ref'], e['material_kind'], e['json_pointer'], e['state'], e['returned_count'],
             e['total_count']) for e in entries] == [
        (f'pair:{DISEASE}:{TARGET}', 'pair_evidence', '/disease/evidences', 'collected', 2, 3),
        (f'pair:{DISEASE}:{TARGET}', 'pair_evidence', '/disease/evidences', 'collected', 1, 3)]
    assert not any(e['subject_ref'].startswith(('disease:', 'call:')) for e in entries)
    assert ledger_row(report)['state'] == 'retrieved'


def test_coverage_empty_collection(monkeypatch):
    report = run(monkeypatch, pair_plan(), server([], calls=[]))
    (entry,) = coverage(report)
    assert (entry['state'], entry['returned_count'], entry['total_count']) == ('empty_result', 0, 0)
    assert ledger_row(report)['state'] == 'empty_result'


def test_coverage_bounded_limit_counts_only_used_rows(monkeypatch):
    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 3}), server(evidence(10), calls=[]),
                 page_size=2)
    assert [(e['state'], e['returned_count'], e['total_count']) for e in coverage(report)] == [
        ('partial', 2, 10), ('partial', 1, 10)]


def test_coverage_failed_collection_keeps_fetched_pages_partial(monkeypatch):
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['chembl', 'eva']}),
                 server(evidence(5) + evidence(2, 'eva'), calls=[], fail_on=1), page_size=2)
    assert [(e['state'], e['returned_count'], e['total_count']) for e in coverage(report)] == [
        ('partial', 2, 5), ('source_error', 0, None)]


@pytest.mark.parametrize('kwargs, error', [
    (dict(count_change_on=1), 'evidences count changed during pagination: 5 -> 6'),
    (dict(mutate=(1, lambda page: [{**page[0], 'id': 'chembl-0'}] + page[1:])), 'Repeated evidence chembl-0'),
    (dict(mutate=(0, lambda page: [{**page[0], 'target': {'id': 'ENSG_OTHER'}}])),
     'Evidence row target identity mismatch'),
    (dict(mutate=(0, lambda page: [{**page[0], 'id': None}])), 'Evidence row without native id'),
    (dict(mutate=(1, lambda page: [])), 'evidences page returned no rows before the native count'),
    (dict(stop_cursor_on=0), 'evidences cursor ended before the native count'),
])
def test_contradicting_pages_fail_the_complete_collection(monkeypatch, kwargs, error):
    report = run(monkeypatch, pair_plan({'scope': 'complete'}), server(evidence(5), calls=[], **kwargs), page_size=2)
    record = step(report)
    assert record['status'] == 'error' and error in record['error']
    assert record['partial_result']['evidence_collections'][0]['pagination_state'] == 'failed'


def test_datasource_outside_request_is_rejected(monkeypatch):
    other = lambda page: [{**r, 'datasourceId': 'eva'} for r in page]
    report = run(monkeypatch, pair_plan(None, {'datasource_ids': ['chembl']}),
                 server(evidence(2), calls=[], mutate=(0, other)))
    assert "Evidence row datasource 'eva' outside requested 'chembl'" in step(report)['error']


def test_bounded_cursor_end_before_limit_is_source_short_page_not_complete(monkeypatch):
    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 4}),
                 server(evidence(5), calls=[], stop_cursor_on=0), page_size=2)
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['pagination_state'], collection['truncated'], collection['returned_count']) == (
        'source_short_page', True, 2)
    assert ledger_row(report)['collection_state'] == 'truncated'


@pytest.mark.parametrize('change, problem', [
    (lambda p: p['plan_steps'][1].update(operation='retrieve_exact_pair', evidence_query={'datasource_ids': ['eva']}),
     'evidence_query has no executable binding'),
    (lambda p: p['plan_steps'][1]['entity_refs'].append('t2'), 'require exactly one target'),
    (lambda p: p['plan_steps'][1].update(depends_on=[]), 'Exact pair requires upstream resolved_disease'),
])
def test_invalid_pair_evidence_steps_are_rejected_before_any_call(monkeypatch, change, problem):
    payload = pair_plan(targets=('t1', 't2'))
    payload['plan_steps'][1]['entity_refs'].remove('t2')
    change(payload)
    calls = []
    report = run(monkeypatch, payload, server(evidence(1), calls=calls))
    assert report['status'] == 'not_executable' and calls == []
    assert any(problem in issue for issue in report['preflight_issues']), report['preflight_issues']


def test_plans_without_the_operation_send_no_evidence_query(monkeypatch):
    calls = []

    def graphql(query, variables):
        if 'associatedTargets' in query:
            return {'disease': {'id': DISEASE, 'associatedTargets': {'count': 0, 'rows': []}}}
        return server([], calls=calls)(query, variables)

    report = run(monkeypatch, pair_plan(operation='retrieve_exact_pair'), graphql)
    assert report['status'] == 'completed', report['preflight_issues']
    assert calls == [] and not any('evidences(' in c['arguments']['query'] for c in report['calls'])


@pytest.mark.parametrize('ids', [['eva', 'eva'], ['EVA'], ['ot genetics']])
def test_evidence_query_accepts_unique_native_ids_only(ids):
    with pytest.raises(ValidationError):
        EvidenceQuerySpecV2(datasource_ids=ids)

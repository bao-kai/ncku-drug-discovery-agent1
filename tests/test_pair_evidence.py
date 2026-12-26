"""Open Targets single evidence records of one verified disease-target pair (retrieve_datasource_evidence), 26.12.

Fake server = the 26.12 contract (query_opentargets.PAIR_EVIDENCE_QUERY comment): page number x size, one datasource
per request, scope always the disease + its descendants (CHILD rows are served whatever the relation request), a
size-limited datasource fails with the source's Code 62 error. Saved 26.09 runs: tests/test_pair_evidence_legacy_runs.py.
"""
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

import operation_registry
import plan_execution as execution
import query_opentargets as ot
from evidence_models import resolve_json_pointer
from execution_coverage import native_pages
from execution_organization import prepare_execution
from local_material import plan_status
from schemas import EvidenceQuerySpecV2, QueryManifestV2
from test_opentargets_schema import _serve
from test_plan_execution import fake_graphql, plan

DISEASE, TARGET, CHILD = 'MONDO_PD', 'ENSG_T', 'MONDO_CHILD'
FIRST = ot.EVIDENCE_DATASOURCES[0]
FIXTURES = Path(__file__).parent / 'fixtures' / 'opentargets_2612'
# Error text of migration probe 14 (AD/APP, every datasource): ClickHouse max_query_size on the source.
# Pinned-release meta as the live 26.12 server sends it (probe 13): every evidences page of the fake server carries it.
META = json.loads((FIXTURES / 'meta.json').read_text(encoding='utf-8'))['response']['data']['meta']
CODE_62 = ('Open Targets GraphQL error (HTTP 200): bad response: Code: 62. DB::Exception: Max query size exceeded '
           '(can be increased with the `max_query_size` setting)')


def evidence(n, datasource=FIRST, disease=DISEASE, target=TARGET, prefix=None):
    """n native rows in server order; `disease=None` drops the row's disease object."""
    rows = []
    for i in range(n):
        row = {'id': f'{prefix or datasource}-{i}', 'score': round(0.9 - i * 0.01, 2), 'datasourceId': datasource,
               'datatypeId': 'clinical', 'resourceScore': None, 'target': {'id': target, 'approvedSymbol': 'T'}}
        if disease is not None:
            row['disease'] = {'id': disease, 'name': 'd'}
        rows.append(row)
    return rows


def server(rows, *, calls, fail_on=None, count_change_on=None, short_on=None, mutate=None, size_limited=()):
    """Fake 26.12 disease.evidences; records every evidences request's variables."""
    def graphql(query, variables):
        if 'TargetIdentity' in query:
            return {'target': {'id': variables['ensemblId'], 'approvedSymbol': 'T'}}
        if 'evidences(' not in query:
            return fake_graphql(query, variables)
        calls.append(variables)
        index = len(calls) - 1
        if index == fail_on:
            raise ConnectionError('network down')
        (datasource,) = variables['datasourceIds']
        if datasource in size_limited:
            raise ot.OpenTargetsQuerySizeError(CODE_62)
        selected = [r for r in rows if r['datasourceId'] == datasource]
        start = variables['pageIndex'] * variables['pageSize']
        page = [dict(r) for r in selected[start:start + variables['pageSize']]]
        if index == short_on:
            page = page[:-1]
        if mutate and index == mutate[0]:
            page = mutate[1](page)
        return {'meta': META, 'disease': {'id': variables['efoId'], 'name': 'PDAC', 'evidences': {
            'count': len(selected) + (1 if index == count_change_on else 0), 'rows': page}}}
    return graphql


def pair_plan(collection=None, evidence_query=None, *, operation='retrieve_datasource_evidence', targets=('t1',),
              disease=DISEASE, target=TARGET):
    p = plan()
    mentions = {'t1': 'KRAS', 't2': 'TP53'}
    p['original_question'] = 'Underlying Open Targets evidence records for PDAC and ' + ' and '.join(
        mentions[ref] for ref in targets)
    p['entities'][0].update(entity_id=disease)
    for ref in targets:
        p['entities'].append(dict(entity_ref=ref, entity_type='target', mention=mentions[ref],
                                  entity_id=target if ref == 't1' else 'ENSG_U', resolution_status='unresolved'))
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
        monkeypatch.setattr(operation_registry, 'OPEN_TARGETS_PAGE_SIZE', page_size)
    monkeypatch.setattr(execution.ot, '_graphql', graphql)
    return execution.PlanExecutor().run(QueryManifestV2.model_validate(payload))


def step(report):
    return next(s for s in report['steps'] if s['step_id'] == 'ev')


def ledger_row(report):
    (row,) = [r for r in plan_status(report, prepare_execution(report)) if r['step_id'] == 'ev']
    return row


def request(datasource, index, size):
    return {'efoId': DISEASE, 'ensemblId': TARGET, 'datasourceIds': [datasource], 'pageIndex': index, 'pageSize': size}


def records(report):
    """call_id -> [(json_pointer, record_id, relation)] of every verified evidence page (None = no records)."""
    return {ref: None if page is None else [(r['json_pointer'], r['record_id'], r['relation']) for r in page['records']]
            for ref, page in native_pages(report).items()}


def test_default_is_first_25_direct_rows_of_every_release_datasource(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan(), server(evidence(30) + evidence(2, 'impc'), calls=calls))
    assert report['status'] == 'completed', report['preflight_issues']
    assert calls == [request(datasource, 0, 25) for datasource in ot.EVIDENCE_DATASOURCES]
    result = step(report)['result']
    collections = result['evidence_collections']
    assert [c['datasource_id'] for c in collections] == list(ot.EVIDENCE_DATASOURCES)
    first, impc = collections[0], collections[-1]
    assert (first['total_count'], first['returned_count'], first['truncated'], first['pagination_state'],
            first['count_scope'], first['relation_request']) == (
        30, 25, True, 'limit_reached', 'disease_and_descendants', 'direct')
    assert first['relation_counts'] == {'direct': 25} and first['datasource_counts'] == {FIRST: 25}
    assert first['pages'] == [{'call_id': first['source_ref'], 'page_index': 0, 'rows_used': 25,
                               'row_offsets': list(range(25))}]
    assert (impc['pagination_state'], impc['returned_count'], impc['complete_native_collection']) == ('complete', 2, True)
    assert all((c['pagination_state'], c['total_count']) == ('complete', 0) for c in collections[1:-1])
    assert result['molecular_level'] == 'gene' and 'schema_release' not in result
    rows = result['pair_evidence']
    assert [r['evidence_id'] for r in rows] == [f'{FIRST}-{i}' for i in range(25)] + ['impc-0', 'impc-1']
    call = next(c for c in report['calls'] if c['call_id'] == rows[3]['source_ref'])
    native = resolve_json_pointer(call['raw_response'], rows[3]['pointer'])
    assert (rows[3]['native_score'], rows[3]['relation'], rows[3]['relation_basis']) == (
        native['score'], 'direct', 'row_disease_equals_queried_disease')
    assert call['api_contract'] == ot.API_CONTRACT and call['arguments']['query'] == ot.PAIR_EVIDENCE_QUERY
    assert ledger_row(report)['collection_state'] == 'limit_reached'


def test_one_evidences_field_and_one_datasource_per_request(monkeypatch):
    # Sibling evidences fields share one source batch: one failing key fails all (migration probe 05).
    assert len(re.findall(r'\bevidences\(', ot.PAIR_EVIDENCE_QUERY)) == 1
    calls = []
    run(monkeypatch, pair_plan(None, {'datasource_ids': ['eva', 'impc']}), server(evidence(3, 'eva'), calls=calls))
    assert [c['datasourceIds'] for c in calls] == [['eva'], ['impc']]


def test_complete_scope_pages_by_page_number_to_native_count(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva']}),
                 server(evidence(5, 'eva'), calls=calls), page_size=2)
    assert calls == [request('eva', 0, 2), request('eva', 1, 2), request('eva', 2, 2)]
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['pagination_state'], collection['returned_count'], collection['truncated'],
            collection['complete_native_collection']) == ('complete', 5, False, True)
    assert [(p['rows_used'], p['row_offsets']) for p in collection['pages']] == [(2, [0, 1]), (2, [0, 1]), (1, [0])]
    assert ledger_row(report)['collection_state'] == 'complete'


def test_bounded_limit_pages_past_page_size_and_keeps_extra_rows_only_raw(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 3}, {'datasource_ids': ['eva']}),
                 server(evidence(5, 'eva'), calls=calls), page_size=2)
    assert calls == [request('eva', 0, 2), request('eva', 1, 2)]
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['returned_count'], collection['pagination_state'], collection['applied_limit']) == (
        3, 'limit_reached', 3)
    assert [p['row_offsets'] for p in collection['pages']] == [[0, 1], [0]]
    assert step(report)['collection_contract'][0]['requirement_state'] == 'supported'


def test_direct_request_skips_other_disease_rows_and_still_honours_the_bounded_limit(monkeypatch):
    # Server order d0 c0 | u0 d1 | d2 d3: the limit of 3 counts direct rows only; d3 stays raw-only.
    d = evidence(4, 'eva', prefix='d')
    rows = [d[0], *evidence(1, 'eva', disease=CHILD, prefix='c'), *evidence(1, 'eva', disease=None, prefix='u'),
            d[1], d[2], d[3]]
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 3}, {'datasource_ids': ['eva']}),
                 server(rows, calls=calls), page_size=2)
    assert calls == [request('eva', i, 2) for i in range(3)]
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['returned_count'], collection['pagination_state'], collection['complete_native_collection'],
            collection['total_count']) == (3, 'limit_reached', False, 6)
    assert collection['relation_counts'] == {'direct': 3}
    assert collection['excluded_relation_counts'] == {'indirect': 1, 'undetermined': 1}
    assert [(p['rows_used'], p['row_offsets']) for p in collection['pages']] == [(1, [0]), (1, [1]), (1, [0])]
    refs = [p['call_id'] for p in collection['pages']]
    rows_ = '/disease/evidences/rows/'
    assert records(report) == {refs[0]: [(rows_ + '0', 'd-0', 'direct')], refs[1]: [(rows_ + '1', 'd-1', 'direct')],
                               refs[2]: [(rows_ + '0', 'd-2', 'direct')]}
    prepared = prepare_execution(report)
    assert [(r.execution_origin['call_id'], r.execution_origin['json_pointer'], r.record_id)
            for r in prepared.source_records if r.execution_origin['call_id'] in refs] == [
        (refs[0], rows_ + '0', 'd-0'), (refs[1], rows_ + '1', 'd-1'), (refs[2], rows_ + '0', 'd-2')]
    assert ledger_row(report)['collection_state'] == 'limit_reached'


def test_direct_complete_collection_examines_every_row_and_counts_only_direct(monkeypatch):
    rows = evidence(2, 'eva') + evidence(2, 'eva', disease=CHILD, prefix='c')
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva']}),
                 server(rows, calls=[]), page_size=2)
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['pagination_state'], collection['complete_native_collection'], collection['returned_count'],
            collection['total_count'], collection['excluded_relation_counts']) == ('complete', True, 2, 4, {'indirect': 2})
    # A valid page whose rows are all of another relation is a zero-record page, not a failed one.
    second = collection['pages'][1]
    assert (second['rows_used'], second['row_offsets'], records(report)[second['call_id']]) == (0, [], [])
    assert ledger_row(report)['collection_state'] == 'complete'


def test_direct_and_indirect_keeps_the_page_prefix_with_relation_labels(monkeypatch):
    rows = (evidence(2, 'eva') + evidence(1, 'eva', disease=CHILD, prefix='eva-child') +
            evidence(1, 'eva', disease=None, prefix='eva-nodisease') + evidence(1, 'impc'))
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'complete'},
                                        {'datasource_ids': ['eva', 'impc'], 'relation': 'direct_and_indirect'}),
                 server(rows, calls=calls))
    assert [c['datasourceIds'] for c in calls] == [['eva'], ['impc']]
    eva, impc = step(report)['result']['evidence_collections']
    assert (eva['total_count'], eva['relation_counts'], eva['excluded_relation_counts'], eva['pages'][0]['row_offsets']) == (
        4, {'direct': 2, 'indirect': 1, 'undetermined': 1}, {}, [0, 1, 2, 3])
    assert (impc['total_count'], impc['relation_counts']) == (1, {'direct': 1})
    labels = {r['evidence_id']: (r['relation'], r['relation_basis'], r['row_disease_id'])
              for r in step(report)['result']['pair_evidence']}
    assert labels['eva-child-0'] == ('indirect', 'row_disease_differs_scope_includes_descendants', CHILD)
    assert labels['eva-nodisease-0'] == ('undetermined', 'row_disease_missing', None)


def test_source_size_limit_keeps_later_datasources_and_fails_the_step(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva', 'europepmc', 'impc']}),
                 server(evidence(1, 'eva') + evidence(1, 'impc'), calls=calls, size_limited={'europepmc'}))
    record = step(report)
    assert record['status'] == 'error' and record['error'] == 'OpenTargetsQuerySizeError: ' + CODE_62
    assert [c['datasourceIds'] for c in calls] == [['eva'], ['europepmc'], ['impc']]  # no retry, no narrower fallback
    eva, europepmc, impc = record['partial_result']['evidence_collections']
    failed_call = report['calls'][-2]
    assert (eva['pagination_state'], eva['failure_reason']) == ('complete', None)
    assert (europepmc['pagination_state'], europepmc['failure_reason'], europepmc['failed_call_id'],
            europepmc['source_refs'], europepmc['truncated']) == (
        'failed', 'source_query_size_limit', failed_call['call_id'], [], True)
    assert impc['pagination_state'] == 'complete'
    assert records(report) == {eva['source_ref']: [('/disease/evidences/rows/0', 'eva-0', 'direct')],
                               impc['source_ref']: [('/disease/evidences/rows/0', 'impc-0', 'direct')],
                               failed_call['call_id']: None}
    assert report['status'] == 'incomplete' and ledger_row(report)['collection_state'] == 'partial_failed'


def test_failure_keeps_fetched_pages_and_lists_unqueried_datasources(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva', 'impc']}),
                 server(evidence(5, 'eva') + evidence(2, 'impc'), calls=calls, fail_on=1), page_size=2)
    record = step(report)
    assert (record['status'], record['error']) == ('error', 'ConnectionError: network down')
    eva, impc = record['partial_result']['evidence_collections']
    assert (eva['pagination_state'], eva['truncated'], eva['returned_count'], eva['failure_reason']) == (
        'failed', True, 2, None)
    assert (impc['pagination_state'], impc['source_refs']) == ('not_queried', [])
    assert len(record['partial_result']['pair_evidence']) == 2
    assert report['status'] == 'incomplete'
    assert ledger_row(report)['collection_state'] == 'partial_failed'


def test_first_page_failure_keeps_failed_and_not_queried_states(monkeypatch):
    report = run(monkeypatch, pair_plan(None, {'datasource_ids': ['eva', 'impc']}),
                 server(evidence(1, 'eva'), calls=[], fail_on=0))
    record = step(report)
    assert (record['status'], record['error']) == ('error', 'ConnectionError: network down')
    eva, impc = record['partial_result']['evidence_collections']
    (failed_call,) = [c for c in report['calls'] if c['step_id'] == 'ev']
    assert (eva['pagination_state'], eva['source_refs'], eva['failed_call_id']) == (
        'failed', [], failed_call['call_id'])
    assert (impc['pagination_state'], impc['failed_call_id']) == ('not_queried', None)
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
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva']}),
                 server(evidence(3, 'eva'), calls=[]), page_size=2)
    entries = coverage(report)
    assert [(e['subject_ref'], e['material_kind'], e['json_pointer'], e['state'], e['returned_count'],
             e['total_count']) for e in entries] == [
        (f'pair:{DISEASE}:{TARGET}', 'pair_evidence', '/disease/evidences', 'collected', 2, 3),
        (f'pair:{DISEASE}:{TARGET}', 'pair_evidence', '/disease/evidences', 'collected', 1, 3)]
    assert not any(e['subject_ref'].startswith(('disease:', 'call:')) for e in entries)
    assert ledger_row(report)['state'] == 'retrieved'


def test_coverage_empty_collection(monkeypatch):
    report = run(monkeypatch, pair_plan(None, {'datasource_ids': ['eva']}), server([], calls=[]))
    (entry,) = coverage(report)
    assert (entry['state'], entry['returned_count'], entry['total_count']) == ('empty_result', 0, 0)
    assert ledger_row(report)['state'] == 'empty_result'


def test_coverage_bounded_limit_counts_only_used_rows(monkeypatch):
    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 3}, {'datasource_ids': ['eva']}),
                 server(evidence(10, 'eva'), calls=[]), page_size=2)
    assert [(e['state'], e['returned_count'], e['total_count']) for e in coverage(report)] == [
        ('partial', 2, 10), ('partial', 1, 10)]


def test_coverage_failed_collection_keeps_fetched_pages_partial(monkeypatch):
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva', 'impc']}),
                 server(evidence(5, 'eva') + evidence(2, 'impc'), calls=[], fail_on=1), page_size=2)
    assert [(e['state'], e['returned_count'], e['total_count']) for e in coverage(report)] == [
        ('partial', 2, 5), ('source_error', 0, None)]


@pytest.mark.parametrize('kwargs, error', [
    (dict(count_change_on=1), 'evidences count changed during pagination: 5 -> 6'),
    (dict(mutate=(1, lambda page: [{**page[0], 'id': 'eva-0'}] + page[1:])), 'Repeated row eva-0 across evidences'),
    (dict(mutate=(0, lambda page: [{**page[0], 'target': {'id': 'ENSG_OTHER'}}])),
     'Evidence row target identity mismatch'),
    (dict(mutate=(0, lambda page: [{**page[0], 'id': None}])), 'Evidence row without native id'),
    (dict(mutate=(1, lambda page: [])), 'evidences page returned no rows before the native count'),
    (dict(short_on=0), 'evidences short page before the native count'),
    (dict(mutate=(0, lambda page: page + page[:1])), 'Invalid evidences page'),  # more rows than the page size
])
def test_contradicting_pages_fail_the_complete_collection(monkeypatch, kwargs, error):
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva']}),
                 server(evidence(5, 'eva'), calls=[], **kwargs), page_size=2)
    record = step(report)
    assert record['status'] == 'error' and error in record['error']
    assert record['partial_result']['evidence_collections'][0]['pagination_state'] == 'failed'
    native_pages(report)  # the replay reproduces the failure: the saved copy verifies


def test_datasource_outside_request_is_rejected(monkeypatch):
    other = lambda page: [{**r, 'datasourceId': 'impc'} for r in page]
    report = run(monkeypatch, pair_plan(None, {'datasource_ids': ['eva']}),
                 server(evidence(2, 'eva'), calls=[], mutate=(0, other)))
    assert "Evidence row datasource 'impc' outside requested 'eva'" in step(report)['error']


def test_bounded_short_page_before_limit_is_source_short_page_not_complete(monkeypatch):
    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 4}, {'datasource_ids': ['eva']}),
                 server(evidence(5, 'eva'), calls=[], short_on=0), page_size=2)
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['pagination_state'], collection['truncated'], collection['returned_count']) == (
        'source_short_page', True, 1)
    assert ledger_row(report)['collection_state'] == 'truncated'


@pytest.mark.parametrize('change, problem', [
    (lambda p: p['plan_steps'][1].update(operation='retrieve_exact_pair', evidence_query={'datasource_ids': ['eva']}),
     'evidence_query has no executable binding'),
    (lambda p: p['plan_steps'][1]['entity_refs'].append('t2'), 'require exactly one target'),
    (lambda p: p['plan_steps'][1].update(depends_on=[]), 'Exact pair requires upstream resolved_disease'),
    # Migration probe 08: the source rejects the whole request for a value outside its Datasource enum.
    (lambda p: p['plan_steps'][1].update(evidence_query={'datasource_ids': ['eva', 'ot_crispr_validation']}),
     "evidence_query.datasource_ids ['ot_crispr_validation'] are not Open Targets 26.12 datasources"),
    (lambda p: p['plan_steps'][1].update(evidence_query={'datasource_ids': ['chembl']}),  # a 26.09 datasource
     "evidence_query.datasource_ids ['chembl'] are not Open Targets 26.12 datasources"),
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


# --- recorded 26.12 responses (tests/fixtures/opentargets_2612/evidences_*.json = migration probes 06, 07, 08, 14) ---

def _probe(name):
    return json.loads((FIXTURES / f'evidences_{name}.json').read_text(encoding='utf-8'))


def test_recorded_eva_pages_filter_direct_rows_by_row_disease(monkeypatch):
    # Probe 06 (AD/APP, eva, page size 3): p0 = descendant, AD, descendant; p1 = three AD rows. The probe selected no
    # target object, so the requested target is added to each row here.
    probe = _probe('eva_paging_indirect')
    disease, target = probe['request']['variables']['efoId'], probe['request']['variables']['ensemblId']
    pages = probe['response']['data']['disease']
    calls = []

    def graphql(query, variables):
        if 'evidences(' not in query:
            return server([], calls=[])(query, variables)
        calls.append(variables)
        page = pages[('p0', 'p1')[variables['pageIndex']]]
        rows = [{**row, 'target': {'id': target}} for row in page['rows']]
        return {'meta': probe['response']['data']['meta'], 'disease': {'id': disease, 'evidences': {
            'count': page['count'], 'rows': rows}}}

    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 3}, {'datasource_ids': ['eva']},
                                        disease=disease, target=target), graphql, page_size=3)
    assert [(c['pageIndex'], c['pageSize']) for c in calls] == [(0, 3), (1, 3)]
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['total_count'], collection['returned_count'], collection['pagination_state'],
            collection['excluded_relation_counts']) == (450, 3, 'limit_reached', {'indirect': 2})
    assert [p['row_offsets'] for p in collection['pages']] == [[1], [0, 1]]
    assert [r['evidence_id'] for r in step(report)['result']['pair_evidence']] == [
        pages['p0']['rows'][1]['id'], pages['p1']['rows'][0]['id'], pages['p1']['rows'][1]['id']]
    refs = set(collection['source_refs'])
    assert [r.record_id for r in prepare_execution(report).source_records if r.execution_origin['call_id'] in refs] == [
        r['evidence_id'] for r in step(report)['result']['pair_evidence']]


def test_recorded_full_row_selection_was_served_whole():
    # Probe 07: PAIR_EVIDENCE_ROW_FIELDS returned every field on the live 26.12 server, without errors.
    probe = _probe('pair_full_rows')
    assert 'rows { ' + ot.PAIR_EVIDENCE_ROW_FIELDS + ' }' in probe['request']['query']
    assert probe['http_status'] == 200 and 'errors' not in probe['response']
    assert ot.meta_release(probe['response']['data']['meta']) == (ot.DATA_VERSION, ot.DATA_NAMESPACE)
    (row, *_) = probe['response']['data']['disease']['evidences']['rows']
    assert set(row) == set(re.sub(r'\{[^}]*\}', '', ot.PAIR_EVIDENCE_ROW_FIELDS).split())


def test_recorded_code_62_response_is_the_size_error(monkeypatch):
    _serve(monkeypatch, _probe('unfiltered_alone')['response'])
    with pytest.raises(ot.OpenTargetsQuerySizeError, match='Code: 62'):
        ot._graphql(ot.PAIR_EVIDENCE_QUERY, {})


def test_recorded_unknown_datasource_response_is_an_ordinary_source_error(monkeypatch):
    _serve(monkeypatch, _probe('unknown_datasource')['response'])
    with pytest.raises(ot.OpenTargetsError, match='does not contain the value "ot_crispr_validation"') as error:
        ot._graphql(ot.PAIR_EVIDENCE_QUERY, {})
    assert not isinstance(error.value, ot.OpenTargetsQuerySizeError)


@pytest.mark.parametrize('rows, excluded', [
    ([], {}),                                                                    # empty source
    (evidence(3, 'eva', disease=CHILD, prefix='c'), {'indirect': 3}),           # every row of a descendant
], ids=['empty-source', 'all-descendant'])
def test_direct_collection_without_a_direct_row_is_empty_result_and_met(monkeypatch, rows, excluded):
    report = run(monkeypatch, pair_plan(None, {'datasource_ids': ['eva']}), server(rows, calls=[]), page_size=2)
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['complete_native_collection'], collection['returned_count']) == (True, 0)
    entries = coverage(report)
    assert {(e['state'], e['returned_count'], e['total_count']) for e in entries} == {('empty_result', 0, len(rows))}
    assert [e['excluded_relation_counts'] for e in entries] == [excluded] * len(entries)
    row = ledger_row(report)
    assert (row['state'], row['collection_state'], row['completion']) == ('empty_result', 'complete', 'met')


def test_excluded_last_row_neither_truncates_nor_escapes_counting(monkeypatch):
    # Limit 2, server order direct child | direct child: both direct rows kept, every row fetched; the last (child)
    # row is no requested-relation row past the limit.
    d, c = evidence(2, 'eva', prefix='d'), evidence(2, 'eva', disease=CHILD, prefix='c')
    report = run(monkeypatch, pair_plan({'scope': 'bounded', 'limit': 2}, {'datasource_ids': ['eva']}),
                 server([d[0], c[0], d[1], c[1]], calls=[]))
    (collection,) = step(report)['result']['evidence_collections']
    assert (collection['returned_count'], collection['pagination_state'], collection['complete_native_collection'],
            collection['truncated'], collection['excluded_relation_counts']) == (2, 'complete', True, False,
                                                                                 {'indirect': 2})
    assert [p['row_offsets'] for p in collection['pages']] == [[0], [0]]  # page size = limit 2
    assert [e['state'] for e in coverage(report)] == ['collected', 'collected']
    assert ledger_row(report)['collection_state'] == 'complete'


def test_pre_isolation_size_failure_replays_without_querying_later_source(monkeypatch):
    # Reproduce the pre-change writer: raise immediately after the failed call, no policy field.
    executor = execution.PlanExecutor
    original = executor._evidence_pages
    with monkeypatch.context() as patch:
        def old_pages(self, *args, **kwargs):
            return original(self, *args, continue_on_size=False)
        patch.setattr(executor, '_evidence_pages', old_pages)
        report = run(patch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva', 'impc']}),
                     server([], calls=[], size_limited={'eva'}))
    partial = step(report)['partial_result']
    partial.pop('size_limit_policy')
    first, last = partial['evidence_collections']
    assert last['pagination_state'] == 'not_queried'
    assert records(report) == {first['failed_call_id']: None}
    partial['size_limit_policy'] = 'continue_other_datasources'
    with pytest.raises(ValueError, match='Saved evidence collections end'):
        records(report)


def test_multiple_size_failures_preserve_later_pages(monkeypatch):
    calls = []
    report = run(monkeypatch, pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva','europepmc','impc']}),
                 server(evidence(3, 'impc'), calls=calls, size_limited={'eva','europepmc'}), page_size=2)
    assert [c['pageIndex'] for c in calls] == [0, 0, 0, 1]
    collections = step(report)['partial_result']['evidence_collections']
    assert [c['pagination_state'] for c in collections] == ['failed','failed','complete']
    assert [None if page is None else len(page) for page in records(report).values()] == [None,None,2,1]
    assert ledger_row(report)['collection_state'] == 'partial_failed'

"""Offline: execution_coverage.native_pages -- Organizer pages of pair-evidence and on-demand ChEMBL calls, re-derived
from the saved raw calls; edited step copies are detected, never trusted."""
import json

import pytest

import execution_organization
from evidence_models import resolve_json_pointer
from execution_coverage import EditedCopyError, native_pages
from execution_organization import prepare_execution
import test_chembl_query_execution as cq
import test_pair_evidence as pe
from test_pair_evidence import CHILD, DISEASE, TARGET


def saved(report):
    """The report as saved to disk: in memory, step copies alias raw rows (and shared fixtures)."""
    return json.loads(json.dumps(report))


def ev_calls(report):
    return [c for c in report['calls'] if c['step_id'] == 'ev']


def ev_result(report):
    record = pe.step(report)
    return record.get('result') or record['partial_result']


def page_shape(page):
    """(pointers, total, truncated) of one native page, None for an excluded call."""
    if page is None:
        return None
    pointer, rows, total = page['native']
    assert [r['json_pointer'] for r in page['records']] == [f'{pointer}/{i}' for i in range(len(rows))]
    return [r['json_pointer'] for r in page['records']], total, page['truncated']


# --- Open Targets pair evidence ---------------------------------------------------------------------------------

def test_complete_collection_pages_carry_every_used_row(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}), pe.server(pe.evidence(5), calls=[]), page_size=2)
    pages = native_pages(report)
    shapes = [page_shape(pages[c['call_id']]) for c in ev_calls(report)]
    rows = '/disease/evidences/rows/'
    assert shapes == [([rows + '0', rows + '1'], 5, False), ([rows + '0', rows + '1'], 5, False), ([rows + '0'], 5, False)]
    first = pages[ev_calls(report)[0]['call_id']]
    assert (first['material_kind'], first['subject_ref']) == ('pair_evidence', f'pair:{DISEASE}:{TARGET}')
    assert first['records'][1] == dict(
        json_pointer=rows + '1', record_id='chembl-1', evidence_id='chembl-1', datasource_id='chembl',
        datatype_id='known_drug', target_id=TARGET, requested_disease_id=DISEASE, row_disease_id=DISEASE,
        relation_request='direct', relation='direct', relation_basis='row_disease_equals_queried_disease')
    call = ev_calls(report)[0]
    assert first['native'][1][1] is resolve_json_pointer(call['raw_response'], rows + '1')


def test_bounded_limit_keeps_rows_past_the_limit_raw_only(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'bounded', 'limit': 3}), pe.server(pe.evidence(10), calls=[]),
                    page_size=2)
    first, second = (native_pages(report)[c['call_id']] for c in ev_calls(report))
    assert len(ev_calls(report)[1]['raw_response']['disease']['evidences']['rows']) == 2
    assert page_shape(second) == (['/disease/evidences/rows/0'], 10, True)
    assert [r['record_id'] for r in first['records'] + second['records']] == ['chembl-0', 'chembl-1', 'chembl-2']


def test_empty_collection_is_a_valid_zero_row_page(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan(), pe.server([], calls=[]))
    (call,) = ev_calls(report)
    assert page_shape(native_pages(report)[call['call_id']]) == ([], 0, False)


def test_failed_calls_are_excluded_and_fetched_pages_kept_partial(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, {'datasource_ids': ['chembl', 'eva']}),
                    pe.server(pe.evidence(5) + pe.evidence(2, 'eva'), calls=[], fail_on=1), page_size=2)
    fetched, failed = ev_calls(report)
    pages = native_pages(report)
    assert page_shape(pages[fetched['call_id']])[1:] == (5, True)
    assert pages[failed['call_id']] is None and failed['status'] == 'error'


def test_first_page_failure_yields_no_material(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan(), pe.server(pe.evidence(1), calls=[], fail_on=0))
    (failed,) = ev_calls(report)
    assert native_pages(report) == {failed['call_id']: None}


@pytest.mark.parametrize('kwargs, used', [
    # Bad row after a valid one: the valid prefix of the page stays, the foreign-target row never does.
    (dict(mutate=(0, lambda page: [page[0], {**page[1], 'target': {'id': 'ENSG_OTHER'}}])), [['chembl-0']]),
    (dict(mutate=(1, lambda page: [{**page[0], 'target': {'id': 'ENSG_OTHER'}}])), [['chembl-0', 'chembl-1'], None]),
    (dict(mutate=(1, lambda page: [{**page[0], 'id': 'chembl-0'}] + page[1:])), [['chembl-0', 'chembl-1'], None]),
    (dict(count_change_on=1), [['chembl-0', 'chembl-1'], None]),
    (dict(mutate=(1, lambda page: [])), [['chembl-0', 'chembl-1'], None]),
])
def test_invalid_page_keeps_only_its_validated_rows(monkeypatch, kwargs, used):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}), pe.server(pe.evidence(5), calls=[], **kwargs),
                    page_size=2)
    assert pe.step(report)['status'] == 'error'
    pages = native_pages(report)
    assert [None if pages[c['call_id']] is None else [r['record_id'] for r in pages[c['call_id']]['records']]
            for c in ev_calls(report)] == used
    assert all(p is None or p['truncated'] for p in pages.values())


def test_relation_and_requested_vs_row_disease_never_count_indirect_as_direct(monkeypatch):
    rows = pe.evidence(1, 'eva') + pe.evidence(1, 'eva', disease=CHILD, prefix='child') + pe.evidence(
        1, 'eva', disease=None, prefix='nodisease')
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva'],
                                                                      'relation': 'direct_and_indirect'}),
                    pe.server(rows, calls=[]))
    (page,) = native_pages(report).values()
    assert [(r['record_id'], r['requested_disease_id'], r['row_disease_id'], r['relation'], r['relation_request'])
            for r in page['records']] == [
        ('eva-0', DISEASE, DISEASE, 'direct', 'direct_and_indirect'),
        ('child-0', DISEASE, CHILD, 'indirect', 'direct_and_indirect'),
        ('nodisease-0', DISEASE, None, 'undetermined', 'direct_and_indirect')]


def test_foreign_disease_without_indirect_request_is_undetermined(monkeypatch):
    child = lambda page: [{**r, 'disease': {'id': CHILD}} for r in page]
    report = pe.run(monkeypatch, pe.pair_plan(), pe.server(pe.evidence(1), calls=[], mutate=(0, child)))
    ((record,),) = [p['records'] for p in native_pages(report).values()]
    assert (record['row_disease_id'], record['relation']) == (CHILD, 'undetermined')


def _first_page(report):
    return ev_result(report)['evidence_collections'][0]


@pytest.mark.parametrize('edit', [
    lambda r: ev_result(r)['pair_evidence'][1].update(relation='direct'),            # indirect relabelled direct
    lambda r: ev_result(r)['pair_evidence'][1].update(row_disease_id=DISEASE),       # actual disease rewritten
    lambda r: ev_result(r)['pair_evidence'].pop(),                                   # index row dropped
    lambda r: ev_calls(r)[0]['raw_response']['disease']['evidences']['rows'][1]['disease'].update(id=DISEASE),
    lambda r: _first_page(r).update(enable_indirect=False),
    lambda r: _first_page(r)['relation_counts'].update(indirect=0, direct=2),
    lambda r: ev_calls(r)[0]['arguments']['variables'].update(ensemblId='ENSG_OTHER'),  # foreign ID in request
    lambda r: ev_calls(r)[0].update(status='error'),
])
def test_edited_evidence_copy_is_detected(monkeypatch, edit):
    rows = pe.evidence(1, 'eva') + pe.evidence(1, 'eva', disease=CHILD, prefix='child')
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva'],
                                                                      'relation': 'direct_and_indirect'}),
                    pe.server(rows, calls=[]))
    report = saved(report)
    assert native_pages(report)
    edit(report)
    with pytest.raises(EditedCopyError):
        native_pages(report)


def test_rows_used_raised_past_the_limit_is_detected(monkeypatch):
    report = saved(pe.run(monkeypatch, pe.pair_plan({'scope': 'bounded', 'limit': 3}),
                          pe.server(pe.evidence(10), calls=[]), page_size=2))
    collection = _first_page(report)
    second = ev_calls(report)[1]
    extra = {**ev_result(report)['pair_evidence'][-1], 'evidence_id': 'chembl-3',
             'pointer': '/disease/evidences/rows/1', 'native_score': 0.87}
    ev_result(report)['pair_evidence'].append(extra)  # copies edited consistently; the Plan limit is not
    collection['pages'][1]['rows_used'] = 2
    collection['returned_count'] = 4
    collection['relation_counts'] = {'direct': 4}
    collection['datasource_counts'] = {'chembl': 4}
    assert second['raw_response']['disease']['evidences']['rows'][1]['id'] == 'chembl-3'
    with pytest.raises(EditedCopyError):
        native_pages(report)


# --- ChEMBL on-demand ----------------------------------------------------------------------------------------------

def on_demand(report, key='result'):
    return cq.material(report, key)['on_demand']


def test_success_pages_carry_native_identity_and_truncation(monkeypatch):
    report = cq.run(monkeypatch, cq.query_plan(['activities', 'assays', 'drug_indications']), cq.chembl_server([]))
    pages = native_pages(report)
    entries = on_demand(report)
    act, assays, ind = (pages[entries[k]['source_ref']] for k in ('activities', 'assays', 'drug_indications'))
    assert len(pages) == 3
    assert page_shape(act) == (['/activities/0', '/activities/1'], 45, True)
    assert page_shape(assays) == (['/assays/0', '/assays/1'], 2, False)
    assert (act['material_kind'], act['subject_ref']) == ('chembl_activities', 'call:' + entries['activities']['source_ref'])
    assert act['records'][1] == dict(json_pointer='/activities/1', record_id='2', identity_field='activity_id',
                                     activity_id=2, molecule_chembl_id='CHEMBL11', target_chembl_id='CHEMBL5',
                                     assay_chembl_id='CHEMBL101')
    assert [r['record_id'] for r in assays['records']] == ['CHEMBL100', 'CHEMBL101']
    assert ind['records'] == [dict(json_pointer='/drug_indications/0', record_id='7', identity_field='drugind_id',
                                   drugind_id=7, molecule_chembl_id='CHEMBL10')]


def test_empty_page_is_a_zero_row_page(monkeypatch):
    get = cq.chembl_server([], mechanisms=[cq.MECHANISMS[0]],
                           overrides={'drug_indication.json': {'drug_indications': [], 'page_meta': cq.meta(0)}})
    report = cq.run(monkeypatch, cq.query_plan(['drug_indications']), get)
    (page,) = native_pages(report).values()
    assert page_shape(page) == ([], 0, False)


def test_unqueried_kinds_make_no_page(monkeypatch):
    report = cq.run(monkeypatch, cq.query_plan(['activities', 'drug_indications']),
                    cq.chembl_server([], mechanisms=[]))
    assert native_pages(report) == {}


def test_transport_failure_keeps_fetched_kind_only(monkeypatch):
    report = cq.run(monkeypatch, cq.query_plan(['activities', 'assays', 'drug_indications']),
                    cq.chembl_server([], fail='assay.json'))
    entries = on_demand(report, 'partial_result')
    pages = native_pages(report)
    assert set(pages) == {entries['activities']['source_ref'], entries['assays']['failed_call_id']}
    assert pages[entries['assays']['failed_call_id']] is None
    assert page_shape(pages[entries['activities']['source_ref']])[1:] == (45, True)


def test_record_outside_requested_ids_yields_no_material(monkeypatch):
    foreign = {'drug_indications': [{'drugind_id': 8, 'molecule_chembl_id': 'CHEMBL999'}], 'page_meta': cq.meta(1)}
    report = cq.run(monkeypatch, cq.query_plan(['drug_indications']),
                    cq.chembl_server([], overrides={'drug_indication.json': foreign}))
    ref = on_demand(report, 'partial_result')['drug_indications']['source_ref']
    assert native_pages(report) == {ref: None}


def _call(report, kind):
    ref = on_demand(report)[kind]['source_ref']
    return next(c for c in report['calls'] if c['call_id'] == ref)


@pytest.mark.parametrize('edit', [
    lambda r: on_demand(r)['activities']['records'][0].update(standard_value='1'),
    lambda r: _call(r, 'activities')['raw_response']['activities'][0].update(standard_value='1'),
    lambda r: on_demand(r)['activities'].update(truncated=False, total_count=2),
    lambda r: on_demand(r)['drug_indications'].update(status='failed'),           # valid page reported failed
    lambda r: cq.material(r)['records'][0].update(parent_molecule_chembl_id='CHEMBL999'),
    lambda r: (on_demand(r)['drug_indications'].update(request_ids={'molecule_chembl_id': ['CHEMBL999']}),
               _call(r, 'drug_indications')['arguments']['params'].update(molecule_chembl_id__in='CHEMBL999')),
    lambda r: _call(r, 'assays')['arguments']['params'].update(assay_chembl_id__in='CHEMBL100,CHEMBL101,CHEMBL7'),
    lambda r: _call(r, 'assays').update(tool='get_activities'),
])
def test_edited_chembl_copy_is_detected(monkeypatch, edit):
    report = saved(cq.run(monkeypatch, cq.query_plan(['activities', 'assays', 'drug_indications']),
                          cq.chembl_server([])))
    assert native_pages(report)
    edit(report)
    with pytest.raises(EditedCopyError):
        native_pages(report)


# --- Handoff to prepare_execution (this test's monkeypatch only) ---------------------------------------------------

def _wire(monkeypatch, report):
    """Integration as proposed for prepare_execution: verified pages replace _native_rows for their calls."""
    pages = native_pages(report)
    original = execution_organization._native_rows
    monkeypatch.setattr(execution_organization, '_native_rows', lambda call: (
        (pages[call['call_id']] or {}).get('native') if call['call_id'] in pages else original(call)))
    return pages


def test_handoff_feeds_only_verified_used_rows_to_the_organizer(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'bounded', 'limit': 3}), pe.server(pe.evidence(10), calls=[]),
                    page_size=2)
    pages = _wire(monkeypatch, report)
    preparation = prepare_execution(report)  # verify_execution_preparation included
    by_call = {}
    for record in preparation.source_records:
        by_call.setdefault(record.execution_origin['call_id'], []).append(record)
    for call in ev_calls(report):
        records = by_call[call['call_id']]
        assert [r.execution_origin['json_pointer'] for r in records] == [
            r['json_pointer'] for r in pages[call['call_id']]['records']]
        assert [r.record_id for r in records] == [r['record_id'] for r in pages[call['call_id']]['records']]
    coverage = [c for c in preparation.query_context['execution_coverage'] if c['material_kind'] == 'pair_evidence']
    assert [(c['state'], c['returned_count'], c['total_count']) for c in coverage] == [('partial', 2, 10),
                                                                                        ('partial', 1, 10)]
    assert all(c['snapshot_ids'] for c in coverage)


def test_handoff_chembl_pages_reach_the_organizer(monkeypatch):
    report = cq.run(monkeypatch, cq.query_plan(['activities', 'assays', 'drug_indications']), cq.chembl_server([]))
    pages = _wire(monkeypatch, report)
    preparation = prepare_execution(report)
    ref = on_demand(report)['activities']['source_ref']
    records = [r for r in preparation.source_records if r.execution_origin['call_id'] == ref]
    assert [r.execution_origin['json_pointer'] for r in records] == ['/activities/0', '/activities/1']
    # Current record_id fallback reads molecule_chembl_id; the native identity is in pages[...]['records'].
    assert [r['record_id'] for r in pages[ref]['records']] == ['1', '2']
    (collection,) = [c for c in preparation.source_collections if c['datasource_id'] == ref]
    assert (collection['total_evidence_count'], collection['fetched_evidence_count'], collection['truncated']) == (
        45, 2, True)


def test_missing_mapping_does_not_require_a_mechanism_call(monkeypatch):
    calls = []
    get = cq.chembl_server(calls, overrides={'target.json': {'targets': [], 'page_meta': cq.meta(0)}})
    report = cq.run(monkeypatch, cq.query_plan(['activities', 'drug_indications']), get)
    assert [path for path, _ in calls] == ['target.json']
    assert native_pages(report) == {}
    assert all(row['status'] == 'no_source_ids' for row in on_demand(report).values())


def test_relation_request_must_match_the_plan(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan(), pe.server(pe.evidence(1), calls=[]))
    ev_result(report)['evidence_collections'][0]['relation_request'] = 'direct_and_indirect'
    with pytest.raises(EditedCopyError):
        native_pages(report)

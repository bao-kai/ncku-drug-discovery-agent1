"""Offline: execution_coverage.native_pages -- Organizer pages of pair-evidence and on-demand ChEMBL calls, re-derived
from the saved raw calls; edited step copies are detected, never trusted."""
import json

import pytest

from evidence_models import resolve_json_pointer
from execution_coverage import EditedCopyError, native_pages
from execution_organization import prepare_execution, verify_execution_preparation
from agent2_material import Agent2MaterialReader
from test_run_layout import manifest_run
import test_chembl_query_execution as cq
import test_pair_evidence as pe
import test_pair_evidence_legacy_runs as legacy
from test_pair_evidence import CHILD, DISEASE, TARGET
from test_pair_evidence_legacy_runs import LEGACY_URL

EVA = {'datasource_ids': ['eva']}  # one collection: omitted datasources = every 26.12 datasource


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
    # Records name their own rows (26.12 row_offsets): increasing offsets inside the native page, not always a prefix.
    offsets = [int(r['json_pointer'].removeprefix(pointer + '/')) for r in page['records']]
    assert offsets == sorted(set(offsets)) and all(0 <= o < len(rows) for o in offsets)
    return [r['json_pointer'] for r in page['records']], total, page['truncated']


# --- Open Targets pair evidence ---------------------------------------------------------------------------------

def test_complete_collection_pages_carry_every_used_row(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, EVA), pe.server(pe.evidence(5, 'eva'), calls=[]), page_size=2)
    pages = native_pages(report)
    shapes = [page_shape(pages[c['call_id']]) for c in ev_calls(report)]
    rows = '/disease/evidences/rows/'
    assert shapes == [([rows + '0', rows + '1'], 5, False), ([rows + '0', rows + '1'], 5, False), ([rows + '0'], 5, False)]
    first = pages[ev_calls(report)[0]['call_id']]
    assert (first['material_kind'], first['subject_ref']) == ('pair_evidence', f'pair:{DISEASE}:{TARGET}')
    assert first['records'][1] == dict(
        json_pointer=rows + '1', record_id='eva-1', evidence_id='eva-1', datasource_id='eva',
        datatype_id='clinical', target_id=TARGET, requested_disease_id=DISEASE, row_disease_id=DISEASE,
        relation_request='direct', relation='direct', relation_basis='row_disease_equals_queried_disease')
    call = ev_calls(report)[0]
    assert first['native'][1][1] is resolve_json_pointer(call['raw_response'], rows + '1')


def test_bounded_limit_keeps_rows_past_the_limit_raw_only(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'bounded', 'limit': 3}, EVA), pe.server(pe.evidence(10, 'eva'), calls=[]),
                    page_size=2)
    first, second = (native_pages(report)[c['call_id']] for c in ev_calls(report))
    assert len(ev_calls(report)[1]['raw_response']['disease']['evidences']['rows']) == 2
    assert page_shape(second) == (['/disease/evidences/rows/0'], 10, True)
    assert [r['record_id'] for r in first['records'] + second['records']] == ['eva-0', 'eva-1', 'eva-2']


def test_empty_collection_is_a_valid_zero_row_page(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan(None, EVA), pe.server([], calls=[]))
    (call,) = ev_calls(report)
    assert page_shape(native_pages(report)[call['call_id']]) == ([], 0, False)


def test_failed_calls_are_excluded_and_fetched_pages_kept_partial(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva', 'impc']}),
                    pe.server(pe.evidence(5, 'eva') + pe.evidence(2, 'impc'), calls=[], fail_on=1), page_size=2)
    fetched, failed = ev_calls(report)
    pages = native_pages(report)
    assert page_shape(pages[fetched['call_id']])[1:] == (5, True)
    assert pages[failed['call_id']] is None and failed['status'] == 'error'


def test_first_page_failure_yields_no_material(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan(None, EVA), pe.server(pe.evidence(1, 'eva'), calls=[], fail_on=0))
    (failed,) = ev_calls(report)
    assert native_pages(report) == {failed['call_id']: None}


@pytest.mark.parametrize('kwargs, used', [
    # Bad row after a valid one: the valid prefix of the page stays, the foreign-target row never does.
    (dict(mutate=(0, lambda page: [page[0], {**page[1], 'target': {'id': 'ENSG_OTHER'}}])), [['eva-0']]),
    (dict(mutate=(1, lambda page: [{**page[0], 'target': {'id': 'ENSG_OTHER'}}])), [['eva-0', 'eva-1'], None]),
    (dict(mutate=(1, lambda page: [{**page[0], 'id': 'eva-0'}] + page[1:])), [['eva-0', 'eva-1'], None]),
    (dict(count_change_on=1), [['eva-0', 'eva-1'], None]),
    (dict(mutate=(1, lambda page: [])), [['eva-0', 'eva-1'], None]),
])
def test_invalid_page_keeps_only_its_validated_rows(monkeypatch, kwargs, used):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, EVA), pe.server(pe.evidence(5, 'eva'), calls=[], **kwargs),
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


def test_direct_request_never_delivers_another_disease_row(monkeypatch):
    rows = pe.evidence(1, 'eva', disease=CHILD, prefix='child') + pe.evidence(1, 'eva')
    report = pe.run(monkeypatch, pe.pair_plan(None, EVA), pe.server(rows, calls=[]))
    ((record,),) = [p['records'] for p in native_pages(report).values()]
    assert (record['json_pointer'], record['row_disease_id'], record['relation']) == (
        '/disease/evidences/rows/1', DISEASE, 'direct')


def _first_page(report):
    return ev_result(report)['evidence_collections'][0]


@pytest.mark.parametrize('edit', [
    lambda r: ev_result(r)['pair_evidence'][1].update(relation='direct'),            # indirect relabelled direct
    lambda r: ev_result(r)['pair_evidence'][1].update(row_disease_id=DISEASE),       # actual disease rewritten
    lambda r: ev_result(r)['pair_evidence'].pop(),                                   # index row dropped
    lambda r: ev_calls(r)[0]['raw_response']['disease']['evidences']['rows'][1]['disease'].update(id=DISEASE),
    lambda r: _first_page(r).update(count_scope='disease'),
    lambda r: _first_page(r)['pages'][0].update(row_offsets=[1, 0]),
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
    report = saved(pe.run(monkeypatch, pe.pair_plan({'scope': 'bounded', 'limit': 3}, EVA),
                          pe.server(pe.evidence(10, 'eva'), calls=[]), page_size=2))
    collection = _first_page(report)
    second = ev_calls(report)[1]
    extra = {**ev_result(report)['pair_evidence'][-1], 'evidence_id': 'eva-3',
             'pointer': '/disease/evidences/rows/1', 'native_score': 0.87}
    ev_result(report)['pair_evidence'].append(extra)  # copies edited consistently; the Plan limit is not
    collection['pages'][1].update(rows_used=2, row_offsets=[0, 1])
    collection['returned_count'] = 4
    collection['relation_counts'] = {'direct': 4}
    collection['datasource_counts'] = {'eva': 4}
    assert second['raw_response']['disease']['evidences']['rows'][1]['id'] == 'eva-3'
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


# --- prepare_execution: verified pages are the Organizer records ----------------------------------------------------

PAIR_IDENTITY = {'material_kind', 'subject_ref', 'record_id', 'evidence_id', 'datasource_id', 'datatype_id', 'target_id',
                 'requested_disease_id', 'row_disease_id', 'relation_request', 'relation', 'relation_basis'}


def by_call(preparation):
    records = {}
    for record in preparation.source_records:
        records.setdefault(record.execution_origin['call_id'], []).append(record)
    return records


def coverage(preparation, kind):
    return [c for c in preparation.query_context['execution_coverage'] if c['material_kind'] == kind]


def assert_page_records(preparation, report, pages):
    """Every verified page = exactly its rows as records: pointer, native record ID, raw row, identity copy."""
    records, identities = by_call(preparation), preparation.query_context['native_record_identities']
    calls = {c['call_id']: c for c in report['calls']}
    for ref, page in pages.items():
        rows = records.get(ref, [])
        if page is None:
            assert rows == []
            continue
        assert [r.execution_origin['json_pointer'] for r in rows] == [r['json_pointer'] for r in page['records']]
        assert [r.record_id for r in rows] == [r['record_id'] for r in page['records']]
        for record, row in zip(rows, page['records']):
            assert record.raw_record == resolve_json_pointer(calls[ref]['raw_response'], row['json_pointer'])
            assert identities[record.snapshot_id] == dict(
                material_kind=page['material_kind'], subject_ref=page['subject_ref'],
                **{k: v for k, v in row.items() if k != 'json_pointer'})


def test_bounded_pair_evidence_prepares_only_used_rows(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'bounded', 'limit': 3}, EVA), pe.server(pe.evidence(10, 'eva'), calls=[]),
                    page_size=2)
    preparation = prepare_execution(report)  # verify_execution_preparation included
    assert_page_records(preparation, report, native_pages(report))
    assert [r.record_id for c in ev_calls(report) for r in by_call(preparation)[c['call_id']]] == [
        'eva-0', 'eva-1', 'eva-2']
    assert [(c['state'], c['returned_count'], c['total_count']) for c in coverage(preparation, 'pair_evidence')] == [
        ('partial', 2, 10), ('partial', 1, 10)]
    assert all(c['snapshot_ids'] for c in coverage(preparation, 'pair_evidence'))
    collections = [c for c in preparation.source_collections if c['datasource_id'] in {
        c['call_id'] for c in ev_calls(report)}]
    assert [(c['fetched_evidence_count'], c['total_evidence_count'], c['truncated']) for c in collections] == [
        (2, 10, True), (1, 10, True)]


def test_complete_pair_evidence_prepares_every_row_with_identity(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, EVA), pe.server(pe.evidence(5, 'eva'), calls=[]), page_size=2)
    preparation = prepare_execution(report)
    assert_page_records(preparation, report, native_pages(report))
    identities = preparation.query_context['native_record_identities']
    pair = [identities[r.snapshot_id] for c in ev_calls(report) for r in by_call(preparation)[c['call_id']]]
    assert len(pair) == 5 and all(set(i) == PAIR_IDENTITY for i in pair)
    assert {c['state'] for c in coverage(preparation, 'pair_evidence')} == {'collected'}
    # Native target ID groups pair evidence with the target's other Open Targets material.
    assert {preparation.query_context['native_target_scopes'][r.snapshot_id]
            for c in ev_calls(report) for r in by_call(preparation)[c['call_id']]} == {TARGET}


def test_failed_pair_page_prepares_nothing_and_keeps_fetched_rows_partial(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva', 'impc']}),
                    pe.server(pe.evidence(5, 'eva') + pe.evidence(2, 'impc'), calls=[], fail_on=1), page_size=2)
    preparation = prepare_execution(report)
    fetched, failed = ev_calls(report)
    assert_page_records(preparation, report, native_pages(report))
    assert failed['call_id'] not in by_call(preparation) and len(by_call(preparation)[fetched['call_id']]) == 2
    states = {c['call_id']: c['state'] for c in coverage(preparation, 'pair_evidence')}
    assert states == {fetched['call_id']: 'partial', failed['call_id']: 'source_error'}


def test_invalid_pair_page_keeps_its_validated_prefix_only(monkeypatch):
    bad = lambda page: [page[0], {**page[1], 'target': {'id': 'ENSG_OTHER'}}]
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, EVA), pe.server(pe.evidence(5, 'eva'), calls=[], mutate=(0, bad)),
                    page_size=2)
    preparation = prepare_execution(report)
    (call,) = ev_calls(report)
    assert [r.record_id for r in by_call(preparation)[call['call_id']]] == ['eva-0']
    assert 'ENSG_OTHER' not in json.dumps([r.raw_record for r in preparation.source_records])


def test_indirect_and_undetermined_rows_keep_their_relation_in_the_preparation(monkeypatch):
    rows = pe.evidence(1, 'eva') + pe.evidence(1, 'eva', disease=CHILD, prefix='child') + pe.evidence(
        1, 'eva', disease=None, prefix='nodisease')
    report = pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva'],
                                                                      'relation': 'direct_and_indirect'}),
                    pe.server(rows, calls=[]))
    preparation = prepare_execution(report)
    identities = preparation.query_context['native_record_identities']
    (call,) = ev_calls(report)
    assert [(r.record_id, identities[r.snapshot_id]['requested_disease_id'], identities[r.snapshot_id]['row_disease_id'],
             identities[r.snapshot_id]['relation']) for r in by_call(preparation)[call['call_id']]] == [
        ('eva-0', DISEASE, DISEASE, 'direct'), ('child-0', DISEASE, CHILD, 'indirect'),
        ('nodisease-0', DISEASE, None, 'undetermined')]


def test_chembl_records_use_the_native_identity_field_including_zero(monkeypatch):
    activities = [cq.activity(0), cq.activity(2, 'CHEMBL11', 'CHEMBL101')]
    report = cq.run(monkeypatch, cq.query_plan(['activities', 'assays', 'drug_indications']),
                    cq.chembl_server([], activities=activities))
    preparation = prepare_execution(report)
    pages = native_pages(report)
    assert_page_records(preparation, report, pages)
    records, identities = by_call(preparation), preparation.query_context['native_record_identities']
    entries = on_demand(report)
    act, assays, ind = (records[entries[k]['source_ref']] for k in ('activities', 'assays', 'drug_indications'))
    assert [r.record_id for r in act] == ['0', '2']  # never molecule_chembl_id, also for activity_id 0
    assert identities[act[0].snapshot_id] == dict(
        material_kind='chembl_activities', subject_ref='call:' + entries['activities']['source_ref'], record_id='0',
        identity_field='activity_id', activity_id=0, molecule_chembl_id='CHEMBL10', target_chembl_id='CHEMBL5',
        assay_chembl_id='CHEMBL100')
    assert [r.record_id for r in assays] == ['CHEMBL100', 'CHEMBL101'] and [r.record_id for r in ind] == ['7']
    assert identities[ind[0].snapshot_id]['identity_field'] == 'drugind_id'
    (collection,) = [c for c in preparation.source_collections if c['datasource_id'] == entries['activities']['source_ref']]
    assert (collection['total_evidence_count'], collection['fetched_evidence_count'], collection['truncated']) == (
        45, 2, True)
    assert [(c['state'], c['returned_count']) for c in coverage(preparation, 'chembl_activities')] == [('partial', 2)]
    # Mechanism records keep the existing (non-verified-page) path and get no identity copy.
    mechanisms = [r for r in preparation.source_records if r.execution_origin['json_pointer'].startswith('/mechanisms/')]
    assert mechanisms and not set(identities) & {r.snapshot_id for r in mechanisms}


def test_chembl_page_outside_requested_ids_prepares_nothing(monkeypatch):
    foreign = {'drug_indications': [{'drugind_id': 8, 'molecule_chembl_id': 'CHEMBL999'}], 'page_meta': cq.meta(1)}
    report = cq.run(monkeypatch, cq.query_plan(['drug_indications']),
                    cq.chembl_server([], overrides={'drug_indication.json': foreign}))
    preparation = prepare_execution(report)
    ref = on_demand(report, 'partial_result')['drug_indications']['source_ref']
    assert ref not in by_call(preparation)
    assert [c['state'] for c in coverage(preparation, 'chembl_drug_indications')] == ['source_error']


def test_chembl_transport_failure_prepares_fetched_kinds_only(monkeypatch):
    report = cq.run(monkeypatch, cq.query_plan(['activities', 'assays', 'drug_indications']),
                    cq.chembl_server([], fail='assay.json'))
    preparation = prepare_execution(report)
    entries = on_demand(report, 'partial_result')
    assert [r.record_id for r in by_call(preparation)[entries['activities']['source_ref']]] == ['1', '2']
    assert entries['assays']['failed_call_id'] not in by_call(preparation)
    assert any('partial' in w for c in preparation.source_collections for w in c['collection_warnings']
               if c['datasource_id'] == entries['activities']['source_ref'])


def _pair_and_preparation(monkeypatch):
    rows = pe.evidence(1, 'eva') + pe.evidence(1, 'eva', disease=CHILD, prefix='child')
    report = saved(pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva'],
                                                                            'relation': 'direct_and_indirect'}),
                          pe.server(rows, calls=[])))
    return report, prepare_execution(report)


def _evidence_record(report, preparation, index):
    return by_call(preparation)[ev_calls(report)[0]['call_id']][index]


@pytest.mark.parametrize('edit', [
    lambda r, p: p.query_context['native_record_identities'][_evidence_record(r, p, 1).snapshot_id].update(
        relation='direct'),                                                          # indirect relabelled direct
    lambda r, p: p.query_context['native_record_identities'][_evidence_record(r, p, 1).snapshot_id].update(
        row_disease_id=DISEASE),
    lambda r, p: p.query_context['native_record_identities'].pop(_evidence_record(r, p, 0).snapshot_id),
    lambda r, p: setattr(_evidence_record(r, p, 0), 'record_id', 'other'),
    lambda r, p: p.source_records.remove(_evidence_record(r, p, 1)),                 # verified row dropped
])
def test_reverification_rejects_edited_identity_or_records(monkeypatch, edit):
    report, preparation = _pair_and_preparation(monkeypatch)
    edit(report, preparation)
    with pytest.raises(ValueError):
        verify_execution_preparation(preparation, report)


def test_prepare_refuses_an_edited_step_copy(monkeypatch):
    report, _ = _pair_and_preparation(monkeypatch)
    ev_result(report)['pair_evidence'][1]['relation'] = 'direct'
    with pytest.raises(EditedCopyError):
        prepare_execution(report)


# --- Saved run -> Agent2MaterialReader ---------------------------------------------------------------------------

def test_agent2_reader_delivers_traceable_pair_evidence_with_relation(monkeypatch, tmp_path):
    report, _ = _pair_and_preparation(monkeypatch)
    reader = Agent2MaterialReader(manifest_run(report, tmp_path / 'run'))
    view = reader.select(target_id=TARGET)
    saved_execution = json.loads((tmp_path / 'run' / 'execution.json').read_text(encoding='utf-8'))
    calls = {c['call_id']: c for c in saved_execution['calls']}
    ref = ev_calls(report)[0]['call_id']
    evidence = {sid: m for sid, m in view['materials'].items() if view['references'][sid]['call_id'] == ref}
    assert [(m['native_identity']['record_id'], m['native_identity']['row_disease_id'], m['native_identity']['relation'])
            for m in evidence.values()] == [('eva-0', DISEASE, 'direct'), ('child-0', CHILD, 'indirect')]
    for sid, material in evidence.items():
        reference = view['references'][sid]
        assert reference['native_identity'] == material['native_identity']
        assert material['raw_record'] == resolve_json_pointer(calls[ref]['raw_response'], reference['native_pointer'])
        assert material['native_identity']['requested_disease_id'] == DISEASE
    (entry,) = [c for c in view['context']['collections'] if c['datasource_id'] == ref]
    assert (entry['fetched_evidence_count'], entry['total_evidence_count'], entry['truncated']) == (2, 2, False)
    # Records outside verified pages carry no identity copy.
    assert all('native_identity' not in m for sid, m in view['materials'].items()
               if view['references'][sid]['call_id'] != ref)


def test_agent2_reader_delivers_bounded_scope_only(monkeypatch, tmp_path):
    report = saved(pe.run(monkeypatch, pe.pair_plan({'scope': 'bounded', 'limit': 3}, EVA),
                          pe.server(pe.evidence(10, 'eva'), calls=[]), page_size=2))
    view = Agent2MaterialReader(manifest_run(report, tmp_path / 'run')).select(target_id=TARGET)
    refs = {c['call_id'] for c in ev_calls(report)}
    ids = [m['native_identity']['record_id'] for sid, m in view['materials'].items()
           if view['references'][sid]['call_id'] in refs]
    assert ids == ['eva-0', 'eva-1', 'eva-2']
    assert [c['truncated'] for c in view['context']['collections'] if c['datasource_id'] in refs] == [True, True]


def test_agent2_reader_delivers_chembl_native_ids(monkeypatch, tmp_path):
    report = saved(cq.run(monkeypatch, cq.query_plan(['activities', 'assays', 'drug_indications']),
                          cq.chembl_server([], activities=[cq.activity(0), cq.activity(2, 'CHEMBL11', 'CHEMBL101')])))
    view = Agent2MaterialReader(manifest_run(report, tmp_path / 'run')).select(source='chembl')
    found = sorted((m['native_identity']['material_kind'], m['native_identity']['record_id'])
                   for m in view['materials'].values() if 'native_identity' in m)
    assert found == [('chembl_activities', '0'), ('chembl_activities', '2'), ('chembl_assays', 'CHEMBL100'),
                     ('chembl_assays', 'CHEMBL101'), ('chembl_drug_indications', '7')]


def _record_references(view):
    return [r for r in view['references'].values() if 'snapshot_id' in r]


def test_agent2_references_carry_the_release_their_call_recorded(monkeypatch, tmp_path):
    report, _ = _pair_and_preparation(monkeypatch)
    view = Agent2MaterialReader(manifest_run(report, tmp_path / 'run')).select()
    calls = {c['call_id']: c for c in report['calls']}
    references = _record_references(view)
    assert references and {calls[r['call_id']]['source'] for r in references} == {'open_targets'}
    assert [(r['data_release'], calls[r['call_id']]['data_release']) for r in references] == [('26.12', '26.12')] * len(references)


@pytest.mark.parametrize('case', ['bounded_default_direct', 'complete_two_datasources_indirect'])
def test_saved_legacy_references_record_no_release_and_infer_none(monkeypatch, tmp_path, case):
    """Absent, not null: a saved run's view (and the Agent 2 output-dir identity digested from it) stays unchanged."""
    report = legacy.load(monkeypatch, case)
    references = _record_references(Agent2MaterialReader(manifest_run(report, tmp_path / 'run')).select())
    assert references and not any('data_release' in r for r in references)


def test_references_of_calls_without_a_release_carry_none(monkeypatch, tmp_path):
    report = saved(cq.run(monkeypatch, cq.query_plan(['activities']),
                          cq.chembl_server([], activities=[cq.activity(0)])))
    references = _record_references(Agent2MaterialReader(manifest_run(report, tmp_path / 'run')).select())
    chembl = [r for r in references if r['source'] == 'chembl']
    assert chembl and not any('data_release' in r for r in chembl)
    assert {r.get('data_release') for r in references if r['source'] == 'open_targets'} == {'26.12'}


def test_agent2_reader_rejects_a_saved_identity_edit(monkeypatch, tmp_path):
    report, _ = _pair_and_preparation(monkeypatch)
    summary = manifest_run(report, tmp_path / 'run')
    path = tmp_path / 'run' / 'organization.1.preparation.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    for identity in data['query_context']['native_record_identities'].values():
        identity['relation'] = 'direct'
    # Bypass write-once for the test: the sealed file is edited after the run was committed.
    path.chmod(0o644)
    path.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError):
        Agent2MaterialReader(summary)


def test_missing_mapping_does_not_require_a_mechanism_call(monkeypatch):
    calls = []
    get = cq.chembl_server(calls, overrides={'target.json': {'targets': [], 'page_meta': cq.meta(0)}})
    report = cq.run(monkeypatch, cq.query_plan(['activities', 'drug_indications']), get)
    assert [path for path, _ in calls] == ['target.json']
    assert native_pages(report) == {}
    assert all(row['status'] == 'no_source_ids' for row in on_demand(report).values())


def test_relation_request_must_match_the_plan(monkeypatch):
    report = pe.run(monkeypatch, pe.pair_plan(None, EVA), pe.server(pe.evidence(1, 'eva'), calls=[]))
    ev_result(report)['evidence_collections'][0]['relation_request'] = 'direct_and_indirect'
    with pytest.raises(EditedCopyError):
        native_pages(report)


# --- S3 review: the replay is bound to the run, its contract and its ledger ------------------------------------------

def test_replay_binds_the_pair_to_upstream_resolution_not_the_saved_collection(monkeypatch):
    # Run B queried the descendant CHILD, so its rows are direct there. Its evidence step + calls pasted into run A,
    # whose upstream resolution still binds DISEASE, would deliver CHILD rows as DISEASE's direct evidence.
    report = saved(pe.run(monkeypatch, pe.pair_plan(None, EVA), pe.server(pe.evidence(1, 'eva'), calls=[])))
    other = saved(pe.run(monkeypatch, pe.pair_plan(None, EVA, disease=CHILD),
                         pe.server(pe.evidence(2, 'eva', disease=CHILD, prefix='child'), calls=[])))
    assert [r.record_id for r in prepare_execution(other).source_records if r.record_id.startswith('child')]
    report['steps'] = [pe.step(other) if s['step_id'] == 'ev' else s for s in report['steps']]
    report['calls'] = [c for c in report['calls'] if c['step_id'] != 'ev'] + ev_calls(other)
    with pytest.raises(EditedCopyError, match='differs from its saved call'):
        prepare_execution(report)


def _with_meta(report, **change):
    meta = ev_calls(report)[0]['raw_response']['meta']
    ev_calls(report)[0]['raw_response']['meta'] = {**meta, **change}


@pytest.mark.parametrize('edit', [
    lambda r: ev_calls(r)[0]['arguments'].update(query=ev_calls(r)[0]['arguments']['query'] + ' '),
    lambda r: ev_calls(r)[0].update(source_url=LEGACY_URL),
    lambda r: ev_calls(r)[0].update(data_release='26.09'),
    lambda r: ev_calls(r)[0].pop('data_release'),
    lambda r: _with_meta(r, dataNamespace='platform2609'),
    lambda r: _with_meta(r, dataVersion={'year': '26', 'month': '09', 'revision': ''}),
    lambda r: ev_calls(r)[0]['raw_response'].pop('meta'),
    lambda r: ev_calls(r)[1].update(api_contract=None, data_release=None, source_url=LEGACY_URL),  # mixed
], ids=['query', 'endpoint', 'release', 'no-release', 'meta-namespace', 'meta-version', 'no-meta', 'mixed'])
def test_replay_checks_every_marker_of_the_claimed_contract(monkeypatch, edit):
    report = saved(pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, EVA),
                          pe.server(pe.evidence(3, 'eva'), calls=[]), page_size=2))
    assert native_pages(report)
    edit(report)
    with pytest.raises(EditedCopyError):
        native_pages(report)


@pytest.mark.parametrize('edit', [
    lambda r: ev_result(r).update(evidence_collections=[]),
    lambda r: ev_result(r).pop('evidence_collections'),
    lambda r: ev_result(r).update(evidence_collections=[], pair_evidence=[]),
], ids=['cleared', 'removed', 'cleared-with-index'])
def test_every_pair_evidence_call_needs_a_verified_collection(monkeypatch, edit):
    report = saved(pe.run(monkeypatch, pe.pair_plan(None, EVA), pe.server(pe.evidence(2, 'eva'), calls=[])))
    edit(report)
    with pytest.raises(EditedCopyError, match='without a verified evidence collection'):
        prepare_execution(report)


@pytest.mark.parametrize('edit', [
    lambda r: _first_page(r)['pages'][0].update(row_offsets=[False, True]),
    lambda r: _first_page(r)['pages'][0].update(page_index=False),
    lambda r: _first_page(r).update(complete_native_collection=1),
    lambda r: ev_calls(r)[0]['arguments']['variables'].update(pageIndex=False),
    lambda r: ev_calls(r)[0]['arguments']['variables'].update(pageSize=float(r['calls'][-1]['arguments']['variables']
                                                                              ['pageSize'])),
], ids=['row-offsets', 'page-index', 'complete-flag', 'request-page-index', 'request-page-size'])
def test_replay_compares_json_types_strictly(monkeypatch, edit):
    rows = pe.evidence(1, 'eva') + pe.evidence(1, 'eva', disease=CHILD, prefix='child')
    report = saved(pe.run(monkeypatch, pe.pair_plan({'scope': 'complete'}, {'datasource_ids': ['eva'],
                                                                             'relation': 'direct_and_indirect'}),
                          pe.server(rows, calls=[])))
    assert _first_page(report)['pages'][0]['row_offsets'] == [0, 1]
    edit(report)
    with pytest.raises(EditedCopyError):
        native_pages(report)

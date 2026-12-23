"""Offline: ChEMBL on-demand activity / assay / drug_indication page contract."""
from types import SimpleNamespace

import pytest
import requests

import plan_execution as execution
import query_chembl as chembl


def page(key, rows, total, offset=0, limit=20, next_url=None):
    return {key: rows, 'page_meta': {'total_count': total, 'offset': offset, 'limit': limit,
                                     'next': next_url, 'previous': None}}


def activity(n, molecule='CHEMBL25', assay='CHEMBL100'):
    return {'activity_id': n, 'molecule_chembl_id': molecule, 'assay_chembl_id': assay,
            'standard_type': 'IC50', 'standard_relation': '=', 'standard_value': '12.0',
            'standard_units': 'nM', 'type': 'IC50', 'value': '0.012', 'units': 'uM',
            'data_validity_comment': None, 'potential_duplicate': 0, 'document_chembl_id': 'CHEMBL9'}


def test_request_uses_resolved_ids_and_one_bounded_page():
    args = chembl.page_request('activities', {'molecule_chembl_id': ['CHEMBL25', 'CHEMBL2', 'CHEMBL25'],
                                              'target_chembl_id': ['CHEMBL203']}, offset=20)
    assert args == {'path': 'activity.json', 'params': {
        'molecule_chembl_id__in': 'CHEMBL2,CHEMBL25', 'target_chembl_id__in': 'CHEMBL203',
        'order_by': 'activity_id', 'limit': 20, 'offset': 20, 'format': 'json'}}
    assert chembl.page_request('drug_indications', {'molecule_chembl_id': ['CHEMBL25']})['path'] == 'drug_indication.json'
    assert chembl.page_request('assays', {'assay_chembl_id': ['CHEMBL100']})['params']['order_by'] == 'assay_chembl_id'


@pytest.mark.parametrize('kind,ids', [
    ('activities', {}),                                   # no filter -> unrelated global page
    ('activities', {'molecule_chembl_id': []}),
    ('activities', {'molecule_chembl_id': ['aspirin']}),  # name, not a resolved ID
    ('assays', {'molecule_chembl_id': ['CHEMBL25']}),     # filter not offered for kind
    ('drug_indications', {'molecule_chembl_id': [None]}),
])
def test_request_refuses_unresolved_or_unscoped_queries(kind, ids):
    with pytest.raises(ValueError):
        chembl.page_request(kind, ids)


def test_page_keeps_native_records_and_reports_truncation():
    args = chembl.page_request('activities', {'molecule_chembl_id': ['CHEMBL25']})
    rows = [activity(n) for n in range(1, 21)]
    raw = page('activities', rows, 45, next_url='/chembl/api/data/activity.json?limit=20&offset=20')
    result = chembl.read_page('activities', args, raw)
    assert result['records'] is rows and result['records'][0]['units'] == 'uM'
    assert (result['status'], result['total_count'], result['returned'], result['truncated'],
            result['next_offset']) == ('success', 45, 20, True, 20)
    last = chembl.read_page('activities', chembl.page_request('activities', {'molecule_chembl_id': ['CHEMBL25']}, 40),
                            page('activities', rows[:5], 45, offset=40))
    assert (last['truncated'], last['next_offset']) == (False, None)


def test_empty_is_distinct_from_past_end():
    args = chembl.page_request('drug_indications', {'molecule_chembl_id': ['CHEMBL25']})
    assert chembl.read_page('drug_indications', args, page('drug_indications', [], 0))['status'] == 'empty'
    end = chembl.page_request('drug_indications', {'molecule_chembl_id': ['CHEMBL25']}, 3)
    result = chembl.read_page('drug_indications', end, page('drug_indications', [], 3, offset=3))
    assert (result['status'], result['total_count']) == ('past_end', 3)


@pytest.mark.parametrize('raw', [
    None, {'activities': []}, {'page_meta': {'total_count': 0, 'offset': 0, 'limit': 20}},
    page('activities', [], 'many'),
    page('activities', [], 2),                                      # empty before the end
    page('activities', [activity(1)], 1, next_url='another-page'),  # continuation past the total
    page('activities', [activity(1)], 1, offset=20),                 # offset not the requested one
    page('activities', [activity(n) for n in range(21)], 21),        # more rows than the page bound
    page('activities', [activity(1), activity(2)], 1),               # more rows than total
    page('activities', [{'molecule_chembl_id': 'CHEMBL25'}], 1),     # no identity field
    page('activities', [activity(1, molecule='CHEMBL999')], 1),      # record outside requested IDs
])
def test_malformed_or_wrong_id_page_is_an_error_not_empty(raw):
    args = chembl.page_request('activities', {'molecule_chembl_id': ['CHEMBL25']})
    with pytest.raises(ValueError):
        chembl.read_page('activities', args, raw)


def test_native_ids_come_from_source_records_only():
    rows = [activity(1, assay='CHEMBL7'), activity(2, assay='CHEMBL3'), activity(3, assay='CHEMBL7'),
            {'activity_id': 4, 'assay_chembl_id': None}, {'activity_id': 5, 'assay_chembl_id': 'free text'}]
    assert chembl.native_ids(rows, 'assay_chembl_id') == ['CHEMBL3', 'CHEMBL7']


def _executor():
    ex = execution.PlanExecutor()
    ex.report = {'calls': []}
    return ex, SimpleNamespace(step_id='s1')


def test_executor_call_preserves_page_url_and_raw_response(monkeypatch):
    raw = page('assays', [{'assay_chembl_id': 'CHEMBL100', 'confidence_score': 9,
                           'relationship_type': 'D', 'assay_type': 'B'}], 1)
    monkeypatch.setattr(execution.chembl, '_get', lambda path, params=None: raw)
    ex, step = _executor()
    args = chembl.page_request('assays', {'assay_chembl_id': ['CHEMBL100']})
    got, ref = ex._call(step, 'chembl', chembl.ON_DEMAND['assays']['tool'], args, chembl._get)
    call = ex.report['calls'][0]
    assert ref == call['call_id'] and call['status'] == 'success' and call['raw_response'] is raw
    assert call['tool'] == 'get_assays'
    assert call['source_url'] == ('https://www.ebi.ac.uk/chembl/api/data/assay.json?assay_chembl_id__in=CHEMBL100'
                                  '&order_by=assay_chembl_id&limit=20&offset=0&format=json')
    assert chembl.read_page('assays', args, got)['records'][0]['confidence_score'] == 9


def test_executor_call_records_transport_failure(monkeypatch):
    def fail(path, params=None):
        raise requests.ConnectionError('down')
    monkeypatch.setattr(execution.chembl, '_get', fail)
    ex, step = _executor()
    args = chembl.page_request('activities', {'target_chembl_id': ['CHEMBL203']})
    with pytest.raises(requests.ConnectionError):
        ex._call(step, 'chembl', 'get_activities', args, chembl._get)
    call = ex.report['calls'][0]
    assert call['status'] == 'error' and 'ConnectionError' in call['error'] and 'raw_response' not in call

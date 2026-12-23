"""Offline: retrieve_target_drugs + chembl_query wires on-demand ChEMBL activities / assays / drug_indications."""
import pytest
import requests
from pydantic import ValidationError

import plan_execution as execution
from execution_capabilities import runtime_findings
from execution_organization import prepare_execution
from local_material import plan_status
from schemas import ChemblQuerySpecV2, QueryManifestV2
from test_plan_execution import fake_graphql, plan

# m0: salt form with a confirmed parent; m1: no parent ID in the source record.
MECHANISMS = [
    {'mec_id': 1, 'molecule_chembl_id': 'CHEMBL11', 'parent_molecule_chembl_id': 'CHEMBL10',
     'target_chembl_id': 'CHEMBL5', 'action_type': 'INHIBITOR'},
    {'mec_id': 2, 'molecule_chembl_id': 'CHEMBL20', 'parent_molecule_chembl_id': None,
     'target_chembl_id': 'CHEMBL5', 'action_type': 'INHIBITOR'},
]


def meta(total, offset=0):
    return {'total_count': total, 'offset': offset, 'limit': 20, 'next': None, 'previous': None}


def activity(n, molecule='CHEMBL10', assay='CHEMBL100'):
    return {'activity_id': n, 'molecule_chembl_id': molecule, 'target_chembl_id': 'CHEMBL5',
            'assay_chembl_id': assay, 'standard_type': 'IC50', 'standard_relation': '>', 'standard_value': '10000',
            'standard_units': 'nM', 'pchembl_value': None, 'data_validity_comment': 'Outside typical range'}


def chembl_server(calls, *, mechanisms=MECHANISMS, activities=None, fail=None, overrides=None):
    activities = activities if activities is not None else [activity(1), activity(2, 'CHEMBL11', 'CHEMBL101')]
    pages = {
        'target.json': {'targets': [{'target_chembl_id': 'CHEMBL5', 'target_type': 'SINGLE PROTEIN',
                                     'target_components': [{'accession': 'P12345'}]}], 'page_meta': meta(1)},
        'mechanism.json': {'mechanisms': mechanisms, 'page_meta': meta(len(mechanisms))},
        'activity.json': {'activities': activities, 'page_meta': meta(45)},
        'assay.json': {'assays': [{'assay_chembl_id': 'CHEMBL100', 'confidence_score': 9, 'assay_type': 'B'},
                                  {'assay_chembl_id': 'CHEMBL101', 'confidence_score': 4, 'assay_type': 'F'}],
                       'page_meta': meta(2)},
        'drug_indication.json': {'drug_indications': [
            {'drugind_id': 7, 'molecule_chembl_id': 'CHEMBL10', 'max_phase_for_ind': 2, 'mesh_id': 'D010190',
             'efo_id': 'EFO_1', 'indication_refs': [{'ref_type': 'ClinicalTrials', 'ref_id': 'NCT1'}]}],
            'page_meta': meta(1)},
        **(overrides or {})}

    def get(path, params=None):
        calls.append((path, params))
        if path == fail:
            raise requests.ConnectionError('down')
        return pages[path]
    return get


def query_plan(records=None, sources=('chembl',), operation='retrieve_target_drugs'):
    p = plan()
    step = p['plan_steps'][2]
    step.update(sources=list(sources), operation=operation)
    if records is not None:
        step['chembl_query'] = {'records': records}
    return p


def run(monkeypatch, payload, get):
    def gql(query, variables):
        if 'proteinIds' in query:
            return {'target': {'id': variables['id'], 'proteinIds': [{'id': 'P12345', 'source': 'uniprot_swissprot'}]}}
        return fake_graphql(query, variables)
    monkeypatch.setattr(execution.ot, '_graphql', gql)
    monkeypatch.setattr(execution.chembl, '_get', get)
    return execution.PlanExecutor().run(QueryManifestV2.model_validate(payload))


def material(report, key='result'):
    return report['steps'][2][key]['chembl_material']


def chembl_row(report):
    (row,) = [r for r in plan_status(report, prepare_execution(report))
              if r['step_id'] == report['steps'][2]['step_id'] and r['source'] == 'chembl']
    return row


def test_default_step_sends_no_extra_request(monkeypatch):
    calls = []
    report = run(monkeypatch, query_plan(), chembl_server(calls))
    assert report['status'] == 'completed', report['preflight_issues']
    assert [path for path, _ in calls] == ['target.json', 'mechanism.json']
    assert 'on_demand' not in material(report)


def test_requested_kinds_use_only_returned_native_ids(monkeypatch):
    calls = []
    report = run(monkeypatch, query_plan(['drug_indications', 'assays', 'activities']), chembl_server(calls))
    assert report['status'] == 'completed', report['preflight_issues']
    assert [path for path, _ in calls] == ['target.json', 'mechanism.json', 'activity.json', 'assay.json',
                                           'drug_indication.json']
    params = {path: p for path, p in calls}
    assert params['activity.json']['molecule_chembl_id__in'] == 'CHEMBL10,CHEMBL11,CHEMBL20'
    assert params['activity.json']['target_chembl_id__in'] == 'CHEMBL5'
    assert params['assay.json']['assay_chembl_id__in'] == 'CHEMBL100,CHEMBL101'
    # Parent IDs only: the salt CHEMBL11 and the parent-less CHEMBL20 are never sent.
    assert params['drug_indication.json']['molecule_chembl_id__in'] == 'CHEMBL10'
    on_demand = material(report)['on_demand']
    act, assays, ind = on_demand['activities'], on_demand['assays'], on_demand['drug_indications']
    assert (act['status'], act['total_count'], act['returned_count'], act['truncated'], act['next_offset']) == (
        'success', 45, 2, True, 2)
    assert act['records'][0]['standard_relation'] == '>' and act['records'][0]['pchembl_value'] is None
    assert 'truncated' in assays['id_basis']
    assert [a['confidence_score'] for a in assays['records']] == [9, 4]
    assert ind['records'][0]['max_phase_for_ind'] == 2 and ind['records'][0]['indication_refs'][0]['ref_id'] == 'NCT1'
    assert ind['parent_gaps'] == [{'molecule_chembl_id': 'CHEMBL20', 'source_ref': material(report)['source_ref'],
                                   'pointer': '/mechanisms/1',
                                   'reason': 'parent_molecule_chembl_id absent or not a ChEMBL ID'}]
    call = next(c for c in report['calls'] if c['call_id'] == act['source_ref'])
    assert call['tool'] == 'get_activities' and call['raw_response']['activities'] == act['records']
    assert 'offset=0' in call['source_url']
    row = chembl_row(report)
    assert row['completion'] == 'not_met'
    assert 'chembl_query:drug_indications:parent_unconfirmed:1' in row['completion_reasons']
    coverage = {c['material_kind']: c for c in prepare_execution(report).query_context['execution_coverage']
                if c['material_kind'].startswith('chembl_') and c['material_kind'] != 'chembl_mechanisms'}
    assert (coverage['chembl_activities']['state'], coverage['chembl_activities']['total_count'],
            coverage['chembl_activities']['json_pointer']) == ('partial', 45, '/activities')
    assert coverage['chembl_drug_indications']['state'] == 'collected'


def test_no_confirmed_parent_is_a_gap_not_an_empty_result(monkeypatch):
    calls = []
    orphan = [dict(MECHANISMS[1])]
    report = run(monkeypatch, query_plan(['drug_indications']), chembl_server(calls, mechanisms=orphan))
    assert report['status'] == 'completed'
    assert [path for path, _ in calls] == ['target.json', 'mechanism.json']
    ind = material(report)['on_demand']['drug_indications']
    assert (ind['status'], ind['request_ids'], len(ind['parent_gaps'])) == ('parent_unconfirmed', None, 1)
    reasons = chembl_row(report)['completion_reasons']
    assert 'chembl_query:drug_indications:parent_unconfirmed' in reasons


def test_empty_indication_page_is_empty_not_gap(monkeypatch):
    calls = []
    get = chembl_server(calls, mechanisms=[MECHANISMS[0]],
                        overrides={'drug_indication.json': {'drug_indications': [], 'page_meta': meta(0)}})
    report = run(monkeypatch, query_plan(['drug_indications']), get)
    ind = material(report)['on_demand']['drug_indications']
    assert (ind['status'], ind['total_count'], ind['parent_gaps']) == ('empty', 0, [])
    assert not [r for r in chembl_row(report)['completion_reasons'] if r.startswith('chembl_query')]


def test_no_mechanisms_means_no_source_ids_and_no_query(monkeypatch):
    calls = []
    report = run(monkeypatch, query_plan(['activities', 'drug_indications']), chembl_server(calls, mechanisms=[]))
    assert [path for path, _ in calls] == ['target.json', 'mechanism.json']
    on_demand = material(report)['on_demand']
    assert {k: v['status'] for k, v in on_demand.items()} == {'activities': 'no_source_ids',
                                                              'drug_indications': 'no_source_ids'}


def test_transport_failure_keeps_fetched_kinds_and_marks_later_not_queried(monkeypatch):
    calls = []
    report = run(monkeypatch, query_plan(['activities', 'assays', 'drug_indications']),
                 chembl_server(calls, fail='assay.json'))
    step = report['steps'][2]
    assert step['status'] == 'error' and 'ConnectionError' in step['error']
    on_demand = material(report, 'partial_result')['on_demand']
    assert on_demand['activities']['status'] == 'success'
    failed = on_demand['assays']
    (failed_call,) = [c for c in report['calls'] if c['status'] == 'error']
    assert failed['status'] == 'failed' and failed['failed_call_id'] == failed_call['call_id']
    assert failed_call['tool'] == 'get_assays'
    assert on_demand['drug_indications']['status'] == 'not_queried'
    assert material(report, 'partial_result')['records'] == MECHANISMS
    row = chembl_row(report)
    assert row['state'] == 'source_failed'
    assert {'chembl_query:assays:failed', 'chembl_query:drug_indications:not_queried'} <= set(row['completion_reasons'])


def test_record_outside_requested_ids_is_source_error_not_empty(monkeypatch):
    calls = []
    foreign = {'drug_indications': [{'drugind_id': 8, 'molecule_chembl_id': 'CHEMBL999'}], 'page_meta': meta(1)}
    report = run(monkeypatch, query_plan(['drug_indications']),
                 chembl_server(calls, overrides={'drug_indication.json': foreign}))
    assert report['steps'][2]['status'] == 'error'
    ind = material(report, 'partial_result')['on_demand']['drug_indications']
    assert ind['status'] == 'failed' and 'outside requested IDs' in ind['error'] and ind['source_ref']
    (entry,) = [c for c in prepare_execution(report).query_context['execution_coverage']
                if c['call_id'] == ind['source_ref']]
    assert (entry['material_kind'], entry['state']) == ('chembl_drug_indications', 'source_error')


@pytest.mark.parametrize('payload', [
    query_plan(['activities'], sources=('open_targets',)),
    query_plan(['activities'], operation='retrieve_tractability', sources=('open_targets',)),
])
def test_chembl_query_outside_its_binding_is_rejected_before_any_call(monkeypatch, payload):
    findings = runtime_findings(QueryManifestV2.model_validate(payload))
    assert any('chembl_query has no executable binding' in f['problem'] for f in findings)
    calls = []
    report = run(monkeypatch, payload, chembl_server(calls))
    assert report['calls'] == [] and calls == []


@pytest.mark.parametrize('records', [[], ['assays'], ['activities', 'activities'], ['mechanisms']])
def test_chembl_query_spec_validation(records):
    with pytest.raises(ValidationError):
        ChemblQuerySpecV2(records=records)


@pytest.mark.parametrize('operation,source,field', [
    ('retrieve_trial_terminations', 'clinicaltrials_gov', '/protocolSection/statusModule/whyStopped'),
    ('retrieve_clinical_trials', 'clinicaltrials_gov', '/resultsSection/outcomeMeasuresModule'),
    ('retrieve_publications', 'europe_pmc', '/pubTypeList'),
    ('retrieve_publications', 'europe_pmc', '/fullTextUrlList'),
])
def test_existing_search_records_accept_native_optional_fields(operation, source, field):
    p = plan()
    p['plan_steps'] = p['plan_steps'][:1] + [dict(
        step_id='s', operation=operation, description='Search', depends_on=[p['plan_steps'][0]['step_id']],
        entity_refs=['disease_1'], sources=[source], outputs=['records'],
        collection={'scope': 'bounded', 'required_fields': [field]})]
    findings = runtime_findings(QueryManifestV2.model_validate(p))
    assert not [f for f in findings if 'required_fields' in f['problem']], findings

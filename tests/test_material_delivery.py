"""Saved Plan material is delivered independently of Organizer selection; no APIs."""
import json
from pathlib import Path
import pytest
import agent1_workflow as workflow
import execution_organization as bridge
import evidence_organizer
import plan_execution
from evidence_models import resolve_json_pointer
from test_execution_organization import execution, fake_stream
from test_executable_inventory import runtime_payload
from test_plan_execution import fake_graphql


@pytest.mark.parametrize('invalid',[False,True])
def test_saved_material_delivery_keeps_unselected_native_data_and_collection_states(monkeypatch,tmp_path,invalid):
    e=execution()
    e['calls'][0]['raw_response']['disease']['associatedTargets']['rows'][0]['score']=0
    e['calls'][1]['raw_response']['target']['tractability'][0]['value']=False
    if invalid:
        def model(*args,**kwargs):
            return dict(status='response_received',finish_reason='stop',response_text='{"claims":[{"question_id":"Q1","evidence_ids":["UNKNOWN"]}],"review_flags":[]}')
    else:model=fake_stream
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',model)
    report=bridge.organize_execution(e,object(),tmp_path/'organization.json')
    delivery=report['material_delivery']
    saved=json.loads(Path(delivery['preparation_file']).read_text(encoding='utf-8'))
    rows=resolve_json_pointer(saved,delivery['source_records_pointer'])
    assert len(rows)==delivery['source_record_count']==5
    assert len(delivery['basic_records'])==len(rows)
    assert {r['snapshot_id'] for r in delivery['basic_records']}=={r['snapshot_id'] for r in rows}
    for basic in delivery['basic_records']:
        native=resolve_json_pointer(saved,basic['fields_pointer'])
        assert native==next(r['raw_record'] for r in rows if r['snapshot_id']==basic['snapshot_id'])
        assert basic['requirement_basis']=='unknown'  # Fixture has no Plan-step schema; do not invent requirements.
    calls={c['call_id']:c for c in e['calls']}
    for row in rows:
        origin=row['execution_origin']
        assert row['raw_record']==resolve_json_pointer(calls[origin['call_id']]['raw_response'],origin['json_pointer'])
    assert any(r['raw_record'].get('score')==0 for r in rows)
    assert any(r['raw_record'].get('tractability',[{}])[0].get('value') is False for r in rows)
    assert any(c['truncated'] for c in resolve_json_pointer(saved,delivery['source_collections_pointer']))
    assert resolve_json_pointer(saved,delivery['source_context_pointer'])['execution_coverage']
    assert report['status']==('incomplete' if invalid else 'references_validated')
    if not invalid:
        selected={sid for g in report['groups'] for sid in g['result']['structured_output']['sources']}
        assert selected<{r['snapshot_id'] for r in rows}


@pytest.mark.parametrize('failure',['source','organizer'])
def test_partial_sources_or_organizer_exception_keep_available_delivery(monkeypatch,tmp_path,failure):
    payload=runtime_payload();payload['plan_steps'][2]['sources']=['open_targets']
    monkeypatch.setattr(workflow,'stream_nim_completion',lambda *args:{'status':'response_received','finish_reason':'stop','response_text':json.dumps(payload)})
    def source(query,variables):
        if 'queryString' in variables:return {'search':{'hits':[{'id':'D','name':payload['entities'][0]['mention']}]}}
        if failure=='source':raise RuntimeError('source failed')
        return fake_graphql(query,variables)
    monkeypatch.setattr(plan_execution.ot,'_graphql',source)
    def interrupted(*args,**kwargs):raise RuntimeError('Organizer interrupted')
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',interrupted)
    monkeypatch.setattr(workflow,'diagnose_failure',lambda *args:{'status':'not_called_external','adopted':False})
    path=tmp_path/'run'
    if failure=='organizer':
        with pytest.raises(RuntimeError,match='Organizer interrupted'):
            workflow.run_query(payload['original_question'],object(),path, legacy_organizer=True)
        result=json.loads((path/'summary.json').read_text(encoding='utf-8'))
        assert result['status']=='workflow_error'
        # The Organizer attempt committed its base pair before the error; the run manifest names it.
        preparation=json.loads((path/result['material']['preparation']).read_text(encoding='utf-8'))
        assert preparation['source_records']
    else:
        result=workflow.run_query(payload['original_question'],object(),path)
        assert result['status']=='incomplete' and result['material']['preparation']
        assert result['delivery']['plan_material_status']
    assert json.loads((path/result['material']['execution']).read_text(encoding='utf-8'))['calls']


def test_followup_raw_delivery_is_saved_even_when_preparation_cannot_finish(monkeypatch,tmp_path):
    from test_automatic_followup import trial_execution, organizer, publication
    import automatic_followup
    e=trial_execution();original_prepare=bridge.prepare_execution
    def prepare(execution):
        if len(execution['calls'])>len(e['calls']):raise ValueError('Follow-up preparation interrupted')
        return original_prepare(execution)
    monkeypatch.setattr(bridge,'prepare_execution',prepare)
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',organizer)
    monkeypatch.setitem(automatic_followup.TOOLS,'get_publication_by_pmid',publication)
    path=tmp_path/'organization.json'
    with pytest.raises(ValueError,match='Follow-up preparation interrupted'):
        bridge.organize_execution(e,object(),path)
    saved=json.loads(path.read_text(encoding='utf-8'))
    augmented=json.loads(Path(saved['material_delivery']['execution_file']).read_text(encoding='utf-8'))
    assert len(augmented['calls'])>len(e['calls'])
    assert saved['material_delivery']['execution_file']==saved['followup']['execution_file']
    assert Path(saved['material_delivery']['preparation_file']).is_file()

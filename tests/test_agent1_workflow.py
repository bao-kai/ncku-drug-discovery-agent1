import json
from pathlib import Path

import pytest

import agent1_workflow
import plan_execution
import evidence_organizer
from test_executable_inventory import runtime_payload
from test_plan_execution import fake_graphql
from test_execution_organization import fake_stream


def test_natural_language_to_final_delivery_uses_runtime_contract(monkeypatch, tmp_path):
    payload = runtime_payload()
    payload['plan_steps'][2]['sources'] = ['open_targets']
    def planner(client, role, messages):
        assert role == 'planner'
        assert 'source_evidence_inventory_v1' in json.dumps(messages)
        return {'status': 'response_received', 'finish_reason': 'stop',
                'response_text': json.dumps(payload, ensure_ascii=False)}
    def source(query, variables):
        if 'queryString' in variables:
            return {'search': {'hits': [{'id': 'D', 'name': payload['entities'][0]['mention']}]}}
        return fake_graphql(query, variables)
    monkeypatch.setattr(agent1_workflow, 'stream_nim_completion', planner)
    monkeypatch.setattr(plan_execution.ot, '_graphql', source)
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', fake_stream)
    monkeypatch.setattr(agent1_workflow, 'diagnose_failure', lambda *a: (_ for _ in ()).throw(
        AssertionError('Successful workflow must not invoke diagnosis')))
    result = agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'run')
    assert result['status'] == 'references_validated'
    assert 'diagnosis' not in result
    assert result['stages']['planner']['execution_checked'] is True
    assert result['stages']['organization']['followup']['status'] == 'not_needed'
    assert result['delivery']['analysis_step_ids'] == ['step_5', 'step_6']
    material=result['delivery']['material_delivery']
    assert material['source_records_pointer']=='/source_records'
    assert material['source_record_count']==len(json.loads(Path(material['preparation_file']).read_text(encoding='utf-8'))['source_records'])
    saved = json.loads((tmp_path/'run'/'execution.json').read_text(encoding='utf-8'))
    assert saved['steps'][-1]['result']['targets'][0]['known_drug_count'] == 1
    assert (tmp_path/'run'/'planner_call_1.input.json').exists()


def test_unexecutable_natural_language_plan_stops_before_any_source_call(monkeypatch, tmp_path):
    payload = runtime_payload()
    payload['plan_steps'][5]['ranking']['secondary_metrics'] = ['tractability_score']
    monkeypatch.setattr(agent1_workflow, 'stream_nim_completion', lambda *a: {
        'status': 'response_received', 'finish_reason': 'stop', 'response_text': json.dumps(payload)})
    def forbidden(*a, **kw):
        raise AssertionError('Unexecutable Plan must not reach tools')
    monkeypatch.setattr(plan_execution.ot, '_graphql', forbidden)
    diagnoses = []
    def diagnosis(summary, output, exception):
        diagnoses.append(summary['status'])
        return {'status': 'pending_human_review', 'adopted': False}
    monkeypatch.setattr(agent1_workflow, 'diagnose_failure', diagnosis)
    result = agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'failed')
    assert result['status'] == 'blocked_at_planner'
    assert 'execution' not in result['stages']
    assert not (tmp_path/'failed'/'execution.json').exists()
    assert diagnoses == ['blocked_at_planner']


def test_blocked_run_returns_its_saved_status_when_the_diagnosis_summary_write_fails(monkeypatch, tmp_path):
    # As main (6206aad): the diagnosis rewrite of summary.json is best effort; an OSError keeps the saved checkpoint.
    payload = runtime_payload()
    payload['plan_steps'][5]['ranking']['secondary_metrics'] = ['tractability_score']
    monkeypatch.setattr(agent1_workflow, 'stream_nim_completion', lambda *a: {
        'status': 'response_received', 'finish_reason': 'stop', 'response_text': json.dumps(payload)})
    monkeypatch.setattr(agent1_workflow, 'diagnose_failure', lambda *a: {'status': 'pending_human_review'})
    real_save = agent1_workflow.save_summary
    def deny_diagnosis_write(summary, path):
        if 'diagnosis' in summary:
            raise PermissionError(13, 'denied', str(path))
        return real_save(summary, path)
    monkeypatch.setattr(agent1_workflow, 'save_summary', deny_diagnosis_write)
    result = agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'run')
    assert result['status'] == 'blocked_at_planner'
    saved = json.loads((tmp_path/'run'/'summary.json').read_text(encoding='utf-8'))
    assert saved['status'] == 'blocked_at_planner' and 'diagnosis' not in saved


def test_a_padded_question_run_loads_for_agent2_and_a_changed_question_does_not(monkeypatch, tmp_path):
    # The planner trims the question; summary keeps it raw. 6206aad's reader read this run: 3 records.
    from agent2_material import Agent2MaterialReader
    payload = runtime_payload()
    payload['plan_steps'][2]['sources'] = ['open_targets']
    monkeypatch.setattr(agent1_workflow, 'stream_nim_completion', lambda *a: {
        'status': 'response_received', 'finish_reason': 'stop', 'response_text': json.dumps(payload)})
    monkeypatch.setattr(plan_execution.ot, '_graphql', lambda query, variables: (
        {'search': {'hits': [{'id': 'D', 'name': payload['entities'][0]['mention']}]}} if 'queryString' in variables
        else fake_graphql(query, variables)))
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', fake_stream)
    result = agent1_workflow.run_query(payload['original_question'] + ' ', object(), tmp_path/'run')
    assert result['status'] == 'references_validated' and result['question'].endswith(' ')
    summary = tmp_path/'run'/'summary.json'
    assert len(Agent2MaterialReader(summary).records) == 3
    saved = json.loads(summary.read_text(encoding='utf-8'))
    summary.write_text(json.dumps(dict(saved, question=' ' + saved['question'] + 'x')), encoding='utf-8')
    with pytest.raises(ValueError, match='execution question differs from the summary question'):
        Agent2MaterialReader(summary)

import contextlib
import json
import os
import sys
from pathlib import Path

import pytest

import agent
import agent1_workflow
import model_roles
import plan_execution
import evidence_organizer
from agent2_material import Agent2MaterialReader
from run_layout import RunDirectory
from stage_artifacts import load_manifest
from test_executable_inventory import runtime_payload
from test_legacy_runs import materialize
from test_plan_execution import fake_graphql
from test_execution_organization import fake_stream


class HardStop(BaseException):
    """Process killed: no `except Exception` path runs."""


def runtime_run(monkeypatch, payload=None):
    """Planner answers `payload` (runtime_payload with Open Targets ranking); sources and Organizer mocked."""
    payload = payload or runtime_payload()
    payload['plan_steps'][2]['sources'] = ['open_targets']
    monkeypatch.setattr(agent1_workflow, 'stream_nim_completion', lambda *a: {
        'status': 'response_received', 'finish_reason': 'stop', 'response_text': json.dumps(payload)})
    monkeypatch.setattr(plan_execution.ot, '_graphql', lambda query, variables: (
        {'search': {'hits': [{'id': 'D', 'name': payload['entities'][0]['mention']}]}} if 'queryString' in variables
        else fake_graphql(query, variables)))
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', fake_stream)
    return payload


def sealed_manifest(run):
    """The run's manifest, every name it makes effective a regular file in the run directory."""
    manifest = load_manifest(run/'summary.json')
    for name in manifest.effective_names():
        assert (run/name).is_file() and not (run/name).is_symlink(), name
    return manifest


def outcome(run):
    """What Agent 2 reads: 'error', 'partial' (no preparation) or the record count."""
    try:
        reader = Agent2MaterialReader(run/'summary.json')
    except Exception:
        return 'error'
    return 'partial' if reader.preparation is None else len(reader.records)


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
    assert result['status'] == 'completed'
    assert 'diagnosis' not in result
    assert result['stages']['planner']['execution_checked'] is True
    assert result['delivery']['followup']['status'] == 'not_needed'
    assert result['delivery']['analysis_step_ids'] == ['step_5', 'step_6']
    saved = json.loads((tmp_path/'run'/'execution.json').read_text(encoding='utf-8'))
    assert saved['steps'][-1]['result']['targets'][0]['known_drug_count'] == 1
    assert (tmp_path/'run'/'planner_call_1.input.json').exists()


def test_run_query_writes_a_layout_1_1_run_whose_manifest_names_only_sealed_files(monkeypatch, tmp_path):
    payload = runtime_run(monkeypatch)
    result = agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'run', legacy_organizer=True)
    manifest = sealed_manifest(tmp_path/'run')
    assert manifest.document() == result and manifest.schema_version == '1.1'
    assert result['files'] == dict(planner_report='planner.report.json', plan='plan.json', execution='execution.json',
                                   organization='organization.1.json')
    assert result['material'] == dict(execution='execution.json', preparation='organization.1.preparation.json')
    assert result['working'] == {}
    assert 'output_dir' not in result and 'material_delivery' not in json.dumps(result)  # no absolute path, no copy
    preparation = json.loads((tmp_path/'run'/'organization.1.preparation.json').read_text(encoding='utf-8'))
    assert outcome(tmp_path/'run') == len(preparation['source_records']) > 0


@pytest.mark.parametrize('phase,working,expected', [
    ('planner', {'planner_report'}, 'partial'),  # first commit: no material yet
    ('executor', {'execution'}, 'partial'),  # planner commit: plan sealed, execution working
    ('organizer', {'organization'}, 3),  # attempt 1 start commit: base pair, organization working
])
def test_hard_stop_inside_a_phase_leaves_the_previous_commit_effective(monkeypatch, tmp_path, phase, working, expected):
    payload = runtime_run(monkeypatch)
    commits, real_commit = [], RunDirectory.commit
    def spy(self, document):
        manifest = real_commit(self, document)
        commits.append(manifest.document())
        return manifest
    monkeypatch.setattr(RunDirectory, 'commit', spy)
    def stop(*args, **kwargs):
        raise HardStop
    target = {'planner': (agent1_workflow, 'stream_nim_completion'), 'executor': (plan_execution.ot, '_graphql'),
              'organizer': (evidence_organizer, 'stream_nim_completion')}[phase]
    monkeypatch.setattr(*target, stop)
    monkeypatch.setattr(agent1_workflow, 'diagnose_failure', lambda *a: pytest.fail('a hard stop runs no diagnosis'))
    with pytest.raises(HardStop):
        agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'run', legacy_organizer=True)
    manifest = sealed_manifest(tmp_path/'run')
    assert manifest.document() == commits[-1] and manifest.status == 'running'
    assert set(commits[-1]['working']) == working
    assert outcome(tmp_path/'run') == expected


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
        diagnoses.append((summary['status'], summary['files'], summary['working']))
        return {'status': 'pending_human_review', 'adopted': False}
    monkeypatch.setattr(agent1_workflow, 'diagnose_failure', diagnosis)
    result = agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'failed')
    assert result['status'] == 'blocked_at_planner'
    assert 'execution' not in result['stages']
    assert not (tmp_path/'failed'/'execution.json').exists()
    assert diagnoses == [('blocked_at_planner', {'planner_report': 'planner.report.json'}, {})]
    assert sealed_manifest(tmp_path/'failed').document() == result


def test_blocked_run_returns_its_saved_status_when_the_diagnosis_commit_fails(monkeypatch, tmp_path):
    # The diagnosis commit is best effort; an OSError keeps the last phase commit effective.
    payload = runtime_payload()
    payload['plan_steps'][5]['ranking']['secondary_metrics'] = ['tractability_score']
    monkeypatch.setattr(agent1_workflow, 'stream_nim_completion', lambda *a: {
        'status': 'response_received', 'finish_reason': 'stop', 'response_text': json.dumps(payload)})
    monkeypatch.setattr(agent1_workflow, 'diagnose_failure', lambda *a: {'status': 'pending_human_review'})
    real_commit = RunDirectory.commit
    def deny_diagnosis_commit(self, document):
        if 'diagnosis' in document:
            raise PermissionError(13, 'denied', 'summary.json')
        return real_commit(self, document)
    monkeypatch.setattr(RunDirectory, 'commit', deny_diagnosis_commit)
    result = agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'run', legacy_organizer=True)
    assert result['status'] == 'blocked_at_planner'
    saved = json.loads((tmp_path/'run'/'summary.json').read_text(encoding='utf-8'))
    assert saved['status'] == 'blocked_at_planner' and 'diagnosis' not in saved


def test_organizer_error_commits_workflow_error_and_diagnoses_the_working_attempt(monkeypatch, tmp_path):
    payload = runtime_run(monkeypatch)
    def interrupted(*args, **kwargs):
        raise RuntimeError('Organizer interrupted')
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', interrupted)
    seen = []
    def diagnosis(summary, output, exception):
        from compact_error_diagnosis import run_files
        seen.append(run_files(summary))
        return {'status': 'not_called', 'adopted': False}
    monkeypatch.setattr(agent1_workflow, 'diagnose_failure', diagnosis)
    with pytest.raises(RuntimeError, match='Organizer interrupted'):
        agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'run', legacy_organizer=True)
    manifest = sealed_manifest(tmp_path/'run')
    assert manifest.status == 'workflow_error' and manifest.original_error['type'] == 'RuntimeError'
    assert manifest.diagnosis == {'status': 'not_called', 'adopted': False}
    assert manifest.working.organization == 'organization.1.json'
    assert seen[0]['organization'] == 'organization.1.json' and seen[0]['execution'] == 'execution.json'
    assert outcome(tmp_path/'run') == 3  # the attempt's committed base pair stays deliverable


def test_a_padded_question_run_loads_for_agent2_and_a_changed_question_does_not(monkeypatch, tmp_path):
    # The planner trims the question; the manifest keeps it raw.
    payload = runtime_run(monkeypatch)
    result = agent1_workflow.run_query(payload['original_question'] + ' ', object(), tmp_path/'run')
    assert result['status'] == 'completed' and result['question'].endswith(' ')
    summary = tmp_path/'run'/'summary.json'
    assert len(Agent2MaterialReader(summary).records) == 3
    saved = json.loads(summary.read_text(encoding='utf-8'))
    summary.write_text(json.dumps(dict(saved, question=' ' + saved['question'] + 'x')), encoding='utf-8')
    with pytest.raises(ValueError, match='question differs from the (summary|run) question'):
        Agent2MaterialReader(summary)


def cli(monkeypatch, *argv):
    monkeypatch.setattr(sys, 'argv', ['agent.py', *map(str, argv)])
    monkeypatch.setattr(model_roles, 'nim_client', lambda roles, key: contextlib.nullcontext(object()))
    monkeypatch.setitem(os.environ, 'NVIDIA_API_KEY', 'test-key')
    agent.main()


def test_organize_evidence_run_commits_a_new_attempt_and_leaves_the_first_untouched(monkeypatch, tmp_path):
    payload = runtime_run(monkeypatch)
    run = tmp_path/'run'
    agent1_workflow.run_query(payload['original_question'], object(), run, legacy_organizer=True)
    first = {p.name: p.read_bytes() for p in run.glob('organization.1*')}
    cli(monkeypatch, 'organize-evidence', '--run', run)
    manifest = sealed_manifest(run)
    assert manifest.stages.organization.attempt == 2 and manifest.files.organization == 'organization.2.json'
    assert manifest.material.preparation == 'organization.2.preparation.json'
    assert {p.name: p.read_bytes() for p in run.glob('organization.1*')} == first
    assert outcome(run) == 3


def test_execute_plan_run_organizes_a_saved_plan_as_a_layout_1_1_run(monkeypatch, tmp_path):
    payload = runtime_run(monkeypatch)
    plan = tmp_path/'plan.json'
    plan.write_text(json.dumps(payload), encoding='utf-8')
    cli(monkeypatch, 'execute-plan', '--plan', plan, '--run', tmp_path/'run', '--organize')
    manifest = sealed_manifest(tmp_path/'run')
    assert manifest.question == payload['original_question'] and manifest.status == 'completed'
    assert manifest.stages.organization.status == 'references_validated'
    assert manifest.files.plan == 'plan.json' and manifest.files.organization == 'organization.1.json'
    assert outcome(tmp_path/'run') == 3


def test_execute_plan_run_trims_a_padded_plan_question_so_agent2_loads_the_run(monkeypatch, tmp_path):
    # A saved Plan need not come from the planner (which trims): the entry trims, as the planner does.
    payload = runtime_run(monkeypatch)
    question = payload['original_question']
    plan = tmp_path/'plan.json'
    plan.write_text(json.dumps(dict(payload, original_question=question + '  ')), encoding='utf-8')
    cli(monkeypatch, 'execute-plan', '--plan', plan, '--run', tmp_path/'run', '--organize')
    manifest = sealed_manifest(tmp_path/'run')
    saved = json.loads((tmp_path/'run'/'plan.json').read_text(encoding='utf-8'))
    assert manifest.question == saved['original_question'] == question
    assert outcome(tmp_path/'run') == 3


def test_execute_plan_run_without_organize_ends_completed(monkeypatch, tmp_path):
    # Bare execute-plan records the execution's own status 'completed'; no finished run reads as running.
    payload = runtime_run(monkeypatch)
    plan = tmp_path/'plan.json'
    plan.write_text(json.dumps(payload), encoding='utf-8')
    cli(monkeypatch, 'execute-plan', '--plan', plan, '--run', tmp_path/'run')
    manifest = sealed_manifest(tmp_path/'run')
    assert (manifest.status, manifest.stages.execution.status) == ('completed', 'completed')
    assert manifest.working.model_dump(exclude_none=True) == {} and manifest.stages.organization is None
    assert outcome(tmp_path/'run') == 3
    cli(monkeypatch, 'organize-evidence', '--run', tmp_path/'run')
    after = sealed_manifest(tmp_path/'run')
    assert after.status == 'completed' and after.material == manifest.material
    assert after.stages.organization.status == 'references_validated'


def test_no_commit_after_the_organizer_success_can_turn_it_into_workflow_error(monkeypatch, tmp_path):
    """R2 §3.1 step 5: the attempt's final commit carries the run's elapsed_seconds; any later commit fails here."""
    payload = runtime_run(monkeypatch)
    real_commit = RunDirectory.commit
    committed = []
    def commit(self, document):
        if committed and committed[-1]['status'] == 'references_validated':
            raise PermissionError(13, 'denied', 'summary.json')
        result = real_commit(self, document)
        committed.append(document)
        return result
    monkeypatch.setattr(RunDirectory, 'commit', commit)
    result = agent1_workflow.run_query(payload['original_question'], object(), tmp_path/'run', legacy_organizer=True)
    manifest = sealed_manifest(tmp_path/'run')
    assert result['status'] == manifest.status == 'references_validated'
    assert manifest.elapsed_seconds >= manifest.stages.organization.elapsed_seconds
    assert outcome(tmp_path/'run') == 3


def test_organize_evidence_run_converts_a_legacy_run_then_organizes_attempt_1(monkeypatch, tmp_path):
    from interrupt_flows import _common_mocks
    run = materialize('error-summary-base', tmp_path)
    before = {p.name: p.read_bytes() for p in run.iterdir()}
    monkeypatch.setattr(sys, 'argv', ['agent.py', 'organize-evidence', '--run', str(run)])
    with contextlib.ExitStack() as stack:  # NIM client and key mocked here: cli's monkeypatch would outlive them
        _common_mocks(stack, 'fixed', 'success', 0)
        agent.main()
    manifest = sealed_manifest(run)
    assert (run/'summary.legacy.json').read_bytes() == before.pop('summary.json')
    assert {n: (run/n).read_bytes() for n in before} == before  # legacy files stay as written
    assert (manifest.files.converted_from, manifest.files.execution) == ('summary.legacy.json', 'execution.json')
    assert manifest.stages.organization.attempt == 1
    assert manifest.material.preparation == 'organization.1.followup.preparation.json'
    assert outcome(run) == 2

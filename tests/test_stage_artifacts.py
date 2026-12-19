"""Typed stage artifacts: real writers round-trip through the gate; prior versions load or fail by version; no APIs."""
import json
from pathlib import Path

import pytest

import agent1_workflow as workflow
import automatic_followup as followup
import evidence_organizer
import execution_organization as bridge
import plan_execution
from agent2_material import Agent2MaterialReader
from run_records import same_json
from stage_artifacts import (
    ArtifactVersionError, check_execution, load_agent2_report, load_execution, load_linked_run, load_organization,
    load_summary, save_execution, save_organization, save_summary,
)
from test_automatic_followup import organizer, publication, trial_execution
from test_executable_inventory import runtime_payload
from test_execution_organization import fake_stream
from test_plan_execution import fake_graphql


def _raw(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _round_trip(loader, path):
    model = loader(path)
    assert model.source_version == '1.0'
    assert same_json(model.document(), _raw(path))
    return model


def _workflow(monkeypatch, tmp_path, case):
    payload = runtime_payload()
    payload['plan_steps'][2]['sources'] = ['open_targets']
    path = tmp_path / 'run'
    seen = []

    def planner(*args):
        seen.append((path / 'summary.json').read_text(encoding='utf-8'))  # summary while the planner runs
        return {'status': 'response_received', 'finish_reason': 'stop', 'response_text': json.dumps(payload)}
    monkeypatch.setattr(workflow, 'stream_nim_completion', planner)

    def source(query, variables):
        if 'queryString' in variables:
            return {'search': {'hits': [{'id': 'D', 'name': payload['entities'][0]['mention']}]}}
        if case == 'source_only':
            raise RuntimeError('source failed')
        return fake_graphql(query, variables)
    monkeypatch.setattr(plan_execution.ot, '_graphql', source)

    def interrupted(*args, **kwargs):
        raise RuntimeError('Organizer interrupted')
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', interrupted if case == 'failed' else fake_stream)
    monkeypatch.setattr(workflow, 'diagnose_failure', lambda *args: {'status': 'not_called_external', 'adopted': False})
    if case == 'failed':
        with pytest.raises(RuntimeError, match='Organizer interrupted'):
            workflow.run_query(payload['original_question'], object(), path)
    else:
        workflow.run_query(payload['original_question'], object(), path)
    return path, seen


def test_running_summary_is_current_version(monkeypatch, tmp_path):
    path, seen = _workflow(monkeypatch, tmp_path, 'complete')
    running = tmp_path / 'running_summary.json'
    running.write_text(seen[0], encoding='utf-8')
    summary = _round_trip(load_summary, running)
    assert summary.status == 'running' and summary.stages.planner is None and summary.delivery is None


def test_complete_run_links_summary_execution_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'complete')
    summary = _round_trip(load_summary, path / 'summary.json')
    assert summary.status == 'references_validated' and summary.stages.organization is not None
    _round_trip(load_execution, path / 'execution.json')
    organization = _round_trip(load_organization, path / 'organization.json')
    run = load_linked_run(path / 'summary.json')
    assert run.organization.status == organization.status and run.execution['run_id'] == summary.run_id
    assert Path(run.preparation_path) == (path / 'organization.preparation.json').resolve()
    assert Agent2MaterialReader(path / 'summary.json').preparation is not None


def test_source_only_run_keeps_execution_without_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'source_only')
    summary = _round_trip(load_summary, path / 'summary.json')
    assert summary.status == 'blocked_at_execution' and not (path / 'organization.json').exists()
    run = load_linked_run(path / 'summary.json')
    assert run.organization is None and run.preparation_path is None and run.execution['calls']
    assert Agent2MaterialReader(path / 'summary.json').preparation is None


def test_failed_run_keeps_original_error_and_interrupted_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'failed')
    organization = _round_trip(load_organization, path / 'organization.json')
    assert organization.status == 'running' and organization.groups == []  # interrupted before the first group
    summary = _round_trip(load_summary, path / 'summary.json')
    assert summary.status == 'workflow_error'
    assert summary.original_error['type'] == 'RuntimeError'
    assert summary.original_error['causes'][0]['message'] == 'Organizer interrupted'
    # The error path copies the saved delivery verbatim.
    assert same_json(summary.document()['delivery']['material_delivery'],
                     _raw(path / 'organization.json')['material_delivery'])
    assert load_linked_run(path / 'summary.json').organization.status == 'running'


@pytest.fixture
def followup_run(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    e = trial_execution()
    save_execution(e, tmp_path / 'execution.json')
    report = bridge.organize_execution(e, object(), tmp_path / 'organization.json',
                                       execution_path=tmp_path / 'execution.json')
    assert report['followup'].get('execution_file')
    save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                      status=report['status'], output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test',
                                    organization_file=str((tmp_path / 'organization.json').resolve()),
                                    material_delivery=report['material_delivery'])), tmp_path / 'summary.json')
    return tmp_path, report


def test_followup_run_uses_effective_pair_and_preserves_original_values(followup_run):
    path, report = followup_run
    _round_trip(load_organization, path / 'organization.json')
    augmented = _round_trip(load_execution, report['followup']['execution_file'])
    run = load_linked_run(path / 'summary.json')
    assert Path(run.execution_path) == Path(report['followup']['execution_file']).resolve()
    assert Path(run.preparation_path) == Path(report['followup']['prepared_input_file']).resolve()
    assert len(augmented.calls) > len(load_execution(path / 'execution.json').calls)
    Agent2MaterialReader(path / 'summary.json')


@pytest.mark.parametrize('damage', ['original_value', 'delivery_pair', 'question', 'clarification', 'run'])
def test_linked_run_rejects_inconsistent_files(followup_run, damage):
    path, report = followup_run
    target = {'original_value': report['followup']['execution_file'], 'question': path / 'summary.json',
              'delivery_pair': path / 'summary.json', 'clarification': path / 'summary.json',
              'run': path / 'organization.json'}[damage]
    data = _raw(target)
    if damage == 'original_value':
        data['calls'][0]['arguments']['edited'] = True
    elif damage == 'delivery_pair':
        data['delivery']['material_delivery']['execution_file'] = str(path / 'execution.json')
    elif damage == 'question':
        data['question'] += ' (edited)'
    elif damage == 'clarification':
        data['research_clarification'] = {'edited': True}
    else:
        data['source_run_id'] = 'other'
    Path(target).write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Linked run'):
        load_linked_run(path / 'summary.json')


def test_prior_unversioned_artifacts_load_through_adapters(tmp_path):
    summary = tmp_path / 'summary.json'
    summary.write_text(json.dumps(dict(question='Q', run_id='r', status='blocked_at_planner', stages={})), 'utf-8')
    assert load_summary(summary).source_version == '0' and 'schema_version' not in load_summary(summary).document()
    organization = tmp_path / 'organization.json'
    organization.write_text(json.dumps(dict(source_run_id='r', status='incomplete', groups=[],
                                            initial_groups=[], initial_prepared_input_file='p')), 'utf-8')
    assert load_organization(organization).source_version == '0'
    with pytest.raises(ValueError, match='prior-generation'):  # never written by the current writer
        save_organization(dict(_raw(organization), schema_version='1.0'), tmp_path / 'new.json')


@pytest.mark.parametrize('loader,document', [
    (load_summary, dict(question='Q', status='incomplete')),  # predates run_id
    (load_summary, dict(schema_version='2.0', question='Q', run_id='r', status='incomplete')),
    (load_organization, dict(schema_version=1.0, source_run_id='r', status='incomplete')),
    (load_execution, dict(run_id='r', manifest={'original_question': 'Q'}, status='completed', calls=[], steps=[])),
    (load_agent2_report, dict(schema_version='0.9')),
])
def test_unsupported_versions_fail_with_version_error(tmp_path, loader, document):
    path = tmp_path / 'artifact.json'
    path.write_text(json.dumps(document), encoding='utf-8')
    with pytest.raises(ArtifactVersionError, match='artifact.json'):
        loader(path)


def test_writers_cannot_save_unversioned_or_coerced_documents(tmp_path):
    with pytest.raises(ArtifactVersionError):
        save_summary(dict(question='Q', run_id='r', status='running'), tmp_path / 'summary.json')
    e = trial_execution()
    e['calls'][0]['http_request_attempt_count'] = '1'  # strict: no str -> int coercion
    with pytest.raises(ValueError):
        check_execution(e)
    assert not (tmp_path / 'summary.json').exists()

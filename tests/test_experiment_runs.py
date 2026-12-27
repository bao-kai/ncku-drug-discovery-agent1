"""Experiment CLI isolation, results and failure records without model/source requests."""
from contextlib import nullcontext
import json
from pathlib import Path
import sys

import pytest

import agent
import agent1_workflow
import agent2_nim
import agent2_workflow
import model_roles


def run(monkeypatch, root, group, *args):
    monkeypatch.setenv('NVIDIA_API_KEY', 'private-key')
    monkeypatch.setattr(model_roles, 'nim_client', lambda *a: nullcontext(None))
    monkeypatch.setattr(sys, 'argv', ['agent.py', *args, '--output-dir', str(root), '--experiment-group', group])
    agent.main()


def test_query_records_settings_and_partial_result(monkeypatch, tmp_path):
    def query(question, client, out):
        path = Path(out)
        assert not path.exists()
        path.mkdir()
        (path/'summary.json').write_text('{}')
        return {'status': 'blocked_at_planner'}

    monkeypatch.setattr(agent1_workflow, 'run_query', query)
    with pytest.raises(SystemExit) as stop:
        run(monkeypatch, tmp_path, 'G1', 'run-query', '--question', 'example')
    assert stop.value.code == 1
    record, = (tmp_path/'G1').glob('*/experiment.json')
    data = json.loads(record.read_text())
    assert data['group'] == 'G1' and data['inputs'] == {'question': 'example'}
    assert data['status'] == 'blocked_at_planner'
    assert data['models']['planner']['model'] == model_roles.role('planner').model
    assert (record.parent/data['result']).is_file()
    assert 'private-key' not in record.read_text()


def test_agent2_groups_and_repeats_do_not_share_cache(monkeypatch, tmp_path):
    def analyze(self, summary, out):
        cache = Path(out)/'completed_cards'
        cache.mkdir(parents=True)
        artifacts = Path(out)/'run_001'/'feedback'/'analysis'/'run_001'
        artifacts.mkdir(parents=True)
        (artifacts/'report.json').write_text('{}')
        return {'status': 'completed_selected_scope', 'artifacts': str(artifacts)}

    monkeypatch.setattr(agent2_nim, 'NimAgent2Adapter', lambda *a, **kw: object())
    monkeypatch.setattr(agent2_workflow.Agent2EvidenceWorkflow, 'run_saved', analyze)
    for group in ('G1', 'G2', 'G1'):
        flags = ['--research-classification'] if group == 'G2' else []
        run(monkeypatch, tmp_path, group, 'agent2', '--summary', 'summary.json', '--output-mode', 'ordinary_json', *flags)
    records = list(tmp_path.glob('*/*/experiment.json'))
    assert len(records) == 3
    for record in records:
        data = json.loads(record.read_text())
        assert data['group'] == record.parent.parent.name
        assert data['models']['agent2']['output_mode'] == 'ordinary_json'
        assert data['inputs']['summary'] == str(Path('summary.json').resolve())
        if data['group'] == 'G2':
            assert data['inputs']['research_classification'] is True
        else:
            assert 'research_classification' not in data['inputs']
        assert (record.parent/data['result']).is_file()


def test_failure_record_and_group_path(monkeypatch, tmp_path):
    def fail(*args):
        raise RuntimeError('private-key')

    monkeypatch.setattr(agent1_workflow, 'run_query', fail)
    with pytest.raises(ValueError, match='Experiment group'):
        run(monkeypatch, tmp_path, '../G2', 'run-query', '--question', 'example')
    with pytest.raises(RuntimeError):
        run(monkeypatch, tmp_path, 'G2', 'run-query', '--question', 'example')
    record, = (tmp_path/'G2').glob('*/experiment.json')
    data = json.loads(record.read_text())
    assert data['status'] == 'failed' and data['error_type'] == 'RuntimeError'
    assert 'private-key' not in record.read_text()

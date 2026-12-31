import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from agent import Agent1EvidenceInputError, load_agent1_evidence


SAMPLE = {
    "disease_query": "PDAC",
    "target_query": "KRAS",
    "disease_id": "MONDO_0005184",
    "disease_name": "PDAC",
    "target_id": "ENSG00000133703",
    "target_symbol": "KRAS",
    "target_name": "KRAS",
    "overall_association_score": 0.5,
    "datasource_scores": [],
    "rank_within_fetched_targets": 1,
    "fetched_target_count": 10,
    "limitations": [],
}


METADATA = {
    "producer": "agent1",
    "run_id": "f7db8184-cba8-4a45-b101-39c659f2209a",
    "generated_at": "2026-08-06T00:00:00+00:00",
}


def test_agent2_loader_rejects_raw_evidence_without_agent1_metadata(tmp_path):
    path = tmp_path / "agent1.json"
    path.write_text(json.dumps(SAMPLE), encoding="utf-8")
    with pytest.raises(Agent1EvidenceInputError):
        load_agent1_evidence(str(path))


def test_agent2_loader_accepts_strict_agent1_output(tmp_path):
    path = tmp_path / "agent1.json"
    path.write_text(
        json.dumps({**METADATA, "agent_1_evidence": SAMPLE}), encoding="utf-8"
    )
    assert load_agent1_evidence(str(path)).disease_id == "MONDO_0005184"


def test_agent2_loader_rejects_wrong_producer(tmp_path):
    path = tmp_path / "wrong-producer.json"
    path.write_text(
        json.dumps(
            {**METADATA, "producer": "manual", "agent_1_evidence": SAMPLE}
        ),
        encoding="utf-8",
    )
    with pytest.raises(Agent1EvidenceInputError):
        load_agent1_evidence(str(path))


LEGACY = {'langchain', 'langgraph', 'agent1', 'agent2', 'evidence_synthesizer', 'evidence_pipeline', 'expert_review',
          'model_factory', 'natural_language_planner', 'planner_acceptance', 'research_planner', 'staged_planner',
          'query_opentargets', 'tools', 'schemas'}
_HELP = """
import sys
import agent
sys.argv = ['agent.py', '--help']
try:
    agent.main()
except SystemExit:
    pass
print('LOADED:' + ' '.join(sorted(m for m in sys.modules if m.split('.')[0] in %r)))
"""


def test_help_imports_no_legacy_generation():
    """Legacy modules load only when their command runs (manager decision D1=c)."""
    result = subprocess.run([sys.executable, '-c', _HELP % LEGACY], cwd=Path(__file__).parents[1], capture_output=True,
                            text=True, check=True, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    assert 'run-query' in result.stdout
    assert result.stdout.splitlines()[-1] == 'LOADED:'


class _Workflow:
    """Stands in for Agent2EvidenceWorkflow: records the adapter and run_saved arguments, no model call."""
    seen = {}

    def __init__(self, adapter, *, research_classification=False, question_coverage=False, question_feedback=False, subject_grounding=True, material_inventory=True, batch_scope=True, field_checks=True, direction_checks=True, link_checks=True, synthesis_context=True):
        _Workflow.seen["question_feedback"] = question_feedback
        _Workflow.seen['question_coverage'] = question_coverage
        _Workflow.seen['research_classification'] = research_classification
        _Workflow.seen['material_inventory'] = material_inventory
        _Workflow.seen['batch_scope'] = batch_scope
        _Workflow.seen['subject_grounding'] = subject_grounding
        _Workflow.seen['link_checks'] = link_checks
        _Workflow.seen['synthesis_context'] = synthesis_context
        _Workflow.seen['adapter'] = adapter

    def run_saved(self, summary_path, output_dir):
        _Workflow.seen.update(summary=summary_path, output_dir=output_dir)
        return {'status': self.status, 'artifacts': str(Path(output_dir) / 'run_001')}


def _run_agent2(monkeypatch, tmp_path, *extra, status='completed_selected_scope'):
    import agent
    import agent2_nim
    import agent2_workflow
    real_adapter = agent2_nim.NimAgent2Adapter
    # counter=len: no tokenizer file needed; the real adapter still validates the mode and builds its role.
    monkeypatch.setattr(agent2_nim, 'NimAgent2Adapter', lambda client, **kw: real_adapter(client, counter=len, **kw))
    monkeypatch.setattr(agent2_workflow, 'Agent2EvidenceWorkflow', _Workflow)
    monkeypatch.setattr(_Workflow, 'status', status, raising=False)
    monkeypatch.setenv('NVIDIA_API_KEY', 'test-key')
    _Workflow.seen = {}
    summary, out = tmp_path / 'run' / 'summary.json', tmp_path / 'a2'
    monkeypatch.setattr(sys, 'argv', ['agent.py', 'agent2', '--summary', str(summary), '--output-dir', str(out), *extra])
    agent.main()
    return summary, out


def test_agent2_runs_complete_evidence_workflow_with_role_default_mode(monkeypatch, tmp_path, capsys):
    summary, out = _run_agent2(monkeypatch, tmp_path)
    assert (_Workflow.seen['summary'], _Workflow.seen['output_dir']) == (str(summary), str(out))
    assert _Workflow.seen['research_classification'] is False
    assert _Workflow.seen['question_coverage'] is False
    assert _Workflow.seen['material_inventory'] and _Workflow.seen['batch_scope']
    assert _Workflow.seen['subject_grounding'] is True
    assert _Workflow.seen['adapter'].role.output_mode == 'hosted_json_schema'
    printed = capsys.readouterr().out.replace('\n', '')  # rich wraps long paths at the console width
    assert 'completed_selected_scope' in printed and 'report.json' in printed


def test_question_coverage_is_independent(monkeypatch, tmp_path):
    _run_agent2(monkeypatch, tmp_path, '--question-coverage')
    assert _Workflow.seen['question_coverage'] is True
    assert _Workflow.seen['question_feedback'] is False
    assert _Workflow.seen['research_classification'] is False


def test_question_feedback_is_independent(monkeypatch, tmp_path):
    _run_agent2(monkeypatch, tmp_path, '--question-feedback')
    assert _Workflow.seen['question_feedback'] is True
    assert _Workflow.seen['research_classification'] is False


def test_agent2_inventory_baseline(monkeypatch, tmp_path):
    _run_agent2(monkeypatch, tmp_path, '--no-material-inventory', '--no-batch-scope')
    assert not _Workflow.seen['material_inventory'] and not _Workflow.seen['batch_scope']


def test_agent2_synthesis_context_baseline(monkeypatch, tmp_path):
    _run_agent2(monkeypatch, tmp_path, '--no-synthesis-context')
    assert _Workflow.seen['synthesis_context'] is False
    assert _Workflow.seen['link_checks'] is True


def test_agent2_link_baseline(monkeypatch, tmp_path):
    _run_agent2(monkeypatch, tmp_path, '--no-link-checks')
    assert _Workflow.seen['link_checks'] is False
    assert _Workflow.seen['subject_grounding'] is True


def test_agent2_subject_grounding_baseline(monkeypatch, tmp_path):
    _run_agent2(monkeypatch, tmp_path, '--no-subject-grounding')
    assert _Workflow.seen['subject_grounding'] is False


def test_agent2_native_classification_is_opt_in(monkeypatch, tmp_path):
    _run_agent2(monkeypatch, tmp_path, '--research-classification')
    assert _Workflow.seen['research_classification'] is True


def test_agent2_prints_bracketed_paths_verbatim(monkeypatch, tmp_path, capsys):
    """Paths are not Rich markup: a `[bold]` style tag in a directory name is printed as text, not consumed."""
    _run_agent2(monkeypatch, tmp_path / 'x[bold]y')
    printed = capsys.readouterr().out.replace('\n', '')
    assert printed.count('x[bold]y') == 2  # output dir + report path



def test_agent2_output_mode_ordinary_json_reaches_adapter(monkeypatch, tmp_path):
    _run_agent2(monkeypatch, tmp_path, '--output-mode', 'ordinary_json')
    adapter = _Workflow.seen['adapter']
    assert adapter.role.output_mode == 'ordinary_json'
    assert adapter.contract['protocol'] == 'ordinary_messages_strict_json_links_v3'


def test_agent2_incomplete_report_exits_nonzero(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as exc:
        _run_agent2(monkeypatch, tmp_path, status='incomplete')
    assert exc.value.code == 1


@pytest.mark.parametrize('old', [['--evidence', 'agent1.json', '--output', 'out.json'],
                                 ['--output', 'out.json', '--evidence', 'agent1.json'], ['--evidence', 'agent1.json']])
def test_agent2_former_interpreter_form_points_to_agent2_legacy(monkeypatch, capsys, old):
    import agent
    monkeypatch.setattr(sys, 'argv', ['agent.py', 'agent2', *old])
    with pytest.raises(SystemExit) as exc:
        agent.main()
    assert exc.value.code == 2
    assert 'agent2-legacy --evidence' in capsys.readouterr().err


def test_agent2_legacy_keeps_interpreter_output(monkeypatch, tmp_path):
    import agent
    import agent2

    class Interpretation:
        def model_dump_json(self, indent):
            return json.dumps({'interpreted': True}, indent=indent)

    class Interpreter:
        def run(self, evidence):
            assert evidence.disease_id == 'MONDO_0005184'
            return Interpretation()

    monkeypatch.setattr(agent2, 'TargetEvidenceInterpreterAgent', Interpreter)
    evidence, output = tmp_path / 'agent1.json', tmp_path / 'out' / 'agent2.json'
    evidence.write_text(json.dumps({**METADATA, 'agent_1_evidence': SAMPLE}), encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['agent.py', 'agent2-legacy', '--evidence', str(evidence), '--output', str(output)])
    agent.main()
    assert output.read_text(encoding='utf-8') == json.dumps({'interpreted': True}, indent=2) + '\n'


def test_agent2_legacy_rejects_non_agent1_evidence(monkeypatch, tmp_path):
    import agent
    path = tmp_path / 'raw.json'
    path.write_text(json.dumps(SAMPLE), encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['agent.py', 'agent2-legacy', '--evidence', str(path)])
    with pytest.raises(SystemExit) as exc:
        agent.main()
    assert exc.value.code == 2

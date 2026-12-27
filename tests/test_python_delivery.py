"""Offline checks for Python delivery and the isolated Organizer appendix."""
import json
import sys
from time import perf_counter

import pytest

import agent
import agent1_workflow as workflow
import automatic_followup
import evidence_organizer
import execution_organization as bridge
from agent2_material import Agent2MaterialReader, analysis_context
from test_agent2_complete_evidence import NIM, runner
from local_material import plan_lookup_gaps
from run_layout import RunDirectory
from test_agent1_workflow import HardStop, runtime_run, sealed_manifest
from test_automatic_followup import publication, trial_execution
from test_compare_evidence_types import payload, sources


@pytest.mark.parametrize('mode', ['valid', 'duplicate', 'error'])
def test_appendix_cannot_change_delivery(monkeypatch, tmp_path, mode):
    question = runtime_run(monkeypatch)['original_question']
    path = tmp_path/'run'
    with monkeypatch.context() as patch:
        patch.setattr(bridge, 'selection_input', lambda *a: pytest.fail('unexpected prompt'))
        patch.setattr(evidence_organizer, 'stream_nim_completion', lambda *a, **k: pytest.fail('unexpected model'))
        before = workflow.run_query(question, object(), path)
        reader = Agent2MaterialReader(path/'summary.json')
        assert len(reader.records) == before['delivery']['record_count'] == 3
        assert reader.preparation.model_inputs == []
        assert before['delivery']['status'] == 'ready'
        assert 'organization' not in before['stages']
    def fail(*args, **kwargs):
        if mode == 'error':
            raise RuntimeError('offline error')
        return dict(status='response_received', finish_reason='stop', response_text='{"claims":[],"claims":[]}')
    if mode != 'valid':
        monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', fail)
    report = bridge.organize_execution(RunDirectory.open(path), object())
    after = sealed_manifest(path).document()
    assert report['status'] == ('references_validated' if mode == 'valid' else 'incomplete')
    assert after['stages']['organization']['status'] == report['status']
    for key in ('material', 'delivery', 'status'):
        assert before[key] == after[key]
    assert Agent2MaterialReader(path/'summary.json').select() == reader.select()


@pytest.mark.parametrize('outcome', ['success', 'timeout', 'not_found', 'unavailable', 'interrupt'])
def test_plan_followup_after_base_commit(monkeypatch, tmp_path, outcome):
    path = tmp_path/'run'
    run = RunDirectory.create(path)
    e = trial_execution()
    e['steps'][0]['operation'] = 'retrieve_trials'
    started = perf_counter()
    workflow.begin_run(run, e['manifest']['original_question'], e['run_id'], started,
                       working={'execution': 'execution.json'})
    def execute(*a, **kw):
        run.ckpt('execution.json', bridge.execution_text(e))
        return e
    monkeypatch.setattr(workflow.PlanExecutor, 'run', execute)
    calls = []
    def fetch(pmid):
        calls.append((pmid, len(Agent2MaterialReader(path/'summary.json').records)))
        if outcome == 'interrupt':
            raise HardStop()
        if outcome == 'timeout':
            raise TimeoutError()
        if outcome in ('not_found', 'unavailable'):
            return dict(status=outcome, source='europe_pmc', source_url='https://example.org/456')
        return publication(pmid)
    monkeypatch.setitem(automatic_followup.TOOLS, 'get_publication_by_pmid', fetch)
    if outcome == 'interrupt':
        with pytest.raises(HardStop):
            workflow.execute_run(run, None, started)
    else:
        workflow.execute_run(run, None, started)
    assert calls == [('456', 1)]
    manifest = sealed_manifest(path)
    assert len(Agent2MaterialReader(path/'summary.json').records) == (2 if outcome == 'success' else 1)
    assert manifest.delivery.followup['network_calls'] == int(outcome != 'interrupt')
    reader = Agent2MaterialReader(path/'summary.json')
    gaps = manifest.delivery.followup['plan_gaps']
    context = analysis_context(reader, reader.select())
    if outcome in ('success', 'interrupt'):
        assert not gaps and 'plan_lookup_gaps' not in context
        return
    gap, = gaps
    assert gap['status'] == ('error' if outcome == 'timeout' else outcome)
    assert gap['arguments'] == {'pmid': '456'}
    assert gap['call_id'] == reader.execution['calls'][-1]['call_id']
    assert gap['origin_step_ids'] == ['trials']
    assert gap['from_original_question'] is True
    assert context['plan_lookup_gaps'] == gaps
    scoped = reader.select(source='clinicaltrials_gov')
    assert 'plan_lookup_gaps' not in analysis_context(reader, scoped)
    if outcome == 'timeout':
        assert manifest.status == 'incomplete'
    client = NIM()
    runner(client).run_saved(path/'summary.json', tmp_path/'analysis')
    payloads = [json.loads(request['messages'][1]['content']) for request in client.requests]
    assert any('nodes' in data for data in payloads)
    for data in payloads:
        if 'nodes' in data:
            assert data['python_availability'].pop('plan_lookup_gaps') == gaps
        remaining = json.dumps(data)
        for marker in ('plan_lookup_gaps', 'unresolved_lookup', gap['call_id'], 'from_original_question'):
            assert marker not in remaining


def test_lookup_gap_keeps_distinct_base_steps_only():
    lookup = dict(call_id='lookup', step_id='followup_1', followup_round=1, status='error',
                  source='europe_pmc', tool='get_publication_by_pmid', arguments={'pmid': '456'},
                  origin_flags=[dict(flag_source='planned_material_gaps')],
                  origin_locators=[dict(call_id=k) for k in ('a', 'b', 'c', 'missing', 'lookup')])
    calls = [dict(call_id='a', step_id='first'), dict(call_id='b', step_id='first'),
             dict(call_id='c', step_id='second'), lookup]
    gap, = plan_lookup_gaps(dict(calls=calls))
    assert gap['step_id'] == 'followup_1'
    assert gap['origin_step_ids'] == ['first', 'second']
    assert gap['from_original_question'] is False


@pytest.mark.parametrize('comparison', [False, True])
def test_failed_followup_still_runs_requested_appendix(monkeypatch, tmp_path, sources, comparison):
    plan = payload()
    plan['original_question'] += ' PMID 456.'
    if not comparison:
        plan['plan_steps'].pop()
    p, path = tmp_path/'plan.json', tmp_path/'run'
    p.write_text(json.dumps(plan), encoding='utf-8')
    def timeout(pmid):
        raise TimeoutError(pmid)
    monkeypatch.setitem(automatic_followup.TOOLS, 'get_publication_by_pmid', timeout)
    reports = []
    monkeypatch.setattr(agent, '_organize_with_nim', lambda fn, output: reports.append(fn(object())))
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', lambda *a: dict(status='offline'))
    argv = ['agent.py', 'execute-plan', '--plan', str(p), '--run', str(path)]
    monkeypatch.setattr(sys, 'argv', argv if comparison else argv + ['--organize'])
    with pytest.raises(SystemExit) as exc:
        agent.main()
    assert exc.value.code == 1
    report, = reports
    assert bool(report.get('target_comparisons')) == comparison
    manifest = sealed_manifest(path)
    assert manifest.status == 'incomplete' and manifest.stages.execution.status == 'completed'
    assert manifest.delivery.followup['network_calls'] == 1
    gap, = [g for g in manifest.delivery.followup['plan_gaps'] if g['state'] == 'unresolved_lookup']
    assert gap['origin_step_ids'] == [] and gap['from_original_question'] is True
    assert len(Agent2MaterialReader(path/'summary.json').records) == 2


def test_saved_plan_no_model_key(monkeypatch, tmp_path):
    plan = runtime_run(monkeypatch)
    monkeypatch.delenv('NVIDIA_API_KEY', raising=False)
    p = tmp_path/'plan.json'
    p.write_text(json.dumps(plan), encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['agent.py', 'execute-plan', '--plan', str(p), '--run', str(tmp_path/'run')])
    agent.main()
    assert len(Agent2MaterialReader(tmp_path/'run'/'summary.json').records) == 3


def test_explicit_comparison_after_delivery(monkeypatch, tmp_path, sources):
    plan = payload()
    monkeypatch.setattr(workflow, 'stream_nim_completion', lambda *a: dict(
        status='response_received', finish_reason='stop', response_text=json.dumps(plan)))
    path = tmp_path/'run'
    counts = []
    def fail(*args, **kwargs):
        counts.append(len(Agent2MaterialReader(path/'summary.json').records))
        raise RuntimeError('offline failure')
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', fail)
    result = workflow.run_query(plan['original_question'], object(), path)
    assert result['status'] == 'completed'
    assert result['stages']['organization']['status'] == 'incomplete'
    report = json.loads((path/result['files']['organization']).read_bytes())
    assert counts and set(counts) == {2}
    assert report['target_comparisons'][0]['step_id'] == 'compare'
    assert len(sources) == 2

"""Agent 1 writer flows hard-stopped after any file write; shared by test_interrupt_matrix and the 6206aad fixture run.

Imports nothing from stage_artifacts at module level, so the same code runs against 6206aad (writer 'main') and HEAD
(writer 'head'). The real agent1_workflow._run_query runs every flow; planner, executor, Organizer, PMID tool, diagnosis
and NIM client are mocked; no network. A file write = Path.write_text (6206aad's writers) or the Path.replace of a
`~` temp file that completes run_records.write_text (HEAD's atomic writers; literal prefix: 6206aad lacks TEMP_PREFIX): a hard stop after the k-th write of a
flow's last phase is a BaseException raised from it, which no `except Exception` path catches.
"""
import contextlib
import hashlib
import json
import os
import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import agent
import agent1_workflow as workflow
import automatic_followup as followup
import evidence_organizer
import execution_organization as bridge
import model_roles
from test_automatic_followup import organizer, publication, trial_execution

# flow -> (setup failure or None, last phase); the setup run's caught error saves a workflow_error summary.
FLOWS = {
    'initial': (None, 'run_query'),  # run_query from its first write (summary) on
    'a': ('first_organizer_call', 'organize_evidence'),  # Organizer fails, then organize-evidence in place
    'b': ('execute_followups', 'finish_followup'),  # follow-up execution raises after save 3, then the retry
    'c': (None, 'organize_evidence'),  # finished follow-up run re-organized in place
    'd': ('after_save_5', 'finish_followup'),  # caught error after the follow-up preparation save, then the retry
}
# PMID 456 follow-up tool behaviour, the same on every attempt; 'success' = publication fixture.
PMID = {
    'success': lambda **kw: publication(**kw),
    'timeout': lambda **kw: (_ for _ in ()).throw(TimeoutError('read timed out')),
    'not_found': lambda pmid: dict(source='europe_pmc', source_url=f'https://example.org/{pmid}', record_id=pmid,
                                   status='not_found', retrieved_at='2026-11-08T00:00:00+00:00', raw_record=None),
}


class HardStop(BaseException):
    """Process killed."""


def _clock(kind):
    ticks = iter(range(10 ** 6))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            step = 0 if kind == 'fixed' else next(ticks)
            return datetime(2027, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=step)
    return Clock


def _raising(message):
    def fail(*args, **kwargs):
        raise RuntimeError(message)
    return fail


def _execution_writer(writer):
    if writer == 'head':
        from stage_artifacts import save_execution
        return save_execution

    def save_execution(document, path):  # 6206aad's PlanExecutor save
        Path(path).write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding='utf-8')
    return save_execution


def _agent1(e, writer):
    """Patches for the real _run_query: uuid4 -> e's run id; planner = one checkpoint write, then e's Plan accepted
    (no model call); executor = one save of e (its 'running' checkpoints precede any summary delivery)."""
    save_execution = _execution_writer(writer)
    plan = SimpleNamespace(model_dump_json=lambda indent=None: json.dumps(e['manifest'], indent=indent))

    def run_with_report(question, *, checkpoint_path, **kwargs):
        Path(checkpoint_path).write_text(json.dumps({'status': 'accepted'}), encoding='utf-8')
        return SimpleNamespace(status='accepted', execution_checked=True, total_duration_seconds=0.0, attempts=[],
                               final_plan=plan)

    def run(final_plan, output_path, *, run_id, **kwargs):
        document = dict(deepcopy(e), run_id=run_id)
        save_execution(document, output_path)
        return document
    return [(workflow, 'uuid4', lambda: e['run_id']),
            (workflow, 'NaturalLanguageResearchPlanner', lambda **kw: SimpleNamespace(run_with_report=run_with_report)),
            (workflow, 'PlanExecutor', lambda: SimpleNamespace(run=run))]


def _setup_failure(stack, failure):
    if failure == 'first_organizer_call':
        stack.enter_context(mock.patch.object(evidence_organizer, 'stream_nim_completion',
                                              _raising('first Organizer call failed')))
    elif failure == 'execute_followups':
        stack.enter_context(mock.patch.object(bridge, 'execute_followups', _raising('follow-up execution failed')))
    elif failure == 'after_save_5':  # fifth organization.json write
        saves = []

        def failing(path):
            if path.name == 'organization.json':
                saves.append(path)
                if len(saves) == 5:
                    raise RuntimeError('Organizer failed after save 5')
        _after_each_write(stack, failing)


def _after_each_write(stack, callback):
    """callback(path) after each completed file write (module docstring)."""
    real_write, real_replace = Path.write_text, Path.replace

    def write_text(self, *args, **kwargs):
        result = real_write(self, *args, **kwargs)
        callback(self)
        return result

    def replace(self, target):
        result = real_replace(self, target)
        if self.name.startswith('~'):
            callback(Path(target))
        return result
    stack.enter_context(mock.patch.object(Path, 'write_text', write_text))
    stack.enter_context(mock.patch.object(Path, 'replace', replace))


def generate(flow, clock, stop, root, writer, pmid='success'):
    """Writes the run `root/run` of `flow` with follow-up clock 'fixed' or 'ticking' and PMID tool behaviour `pmid`;
    `stop`: None = last phase runs to completion, k = hard stop right after its k-th file write (0 = not started).
    Returns the phase's write count."""
    failure, phase = FLOWS[flow]
    e, run = trial_execution(), Path(root) / 'run'
    e['steps'] = [dict(s, operation='search_trials') for s in e['steps']]  # as PlanExecutor saves steps
    question = e['manifest']['original_question']
    with contextlib.ExitStack() as stack:
        enter = stack.enter_context
        enter(mock.patch.object(evidence_organizer, 'stream_nim_completion', organizer))
        enter(mock.patch.dict(followup.TOOLS, {'get_publication_by_pmid': PMID[pmid]}))
        enter(mock.patch.object(followup, 'datetime', _clock(clock)))
        enter(mock.patch.object(workflow, 'diagnose_failure', lambda *a: {'status': 'not_called', 'adopted': False}))
        for target, name, value in _agent1(e, writer):
            enter(mock.patch.object(target, name, value))
        enter(mock.patch.object(model_roles, 'nim_client', lambda roles, key: contextlib.nullcontext(object())))
        enter(mock.patch.dict(os.environ, {'NVIDIA_API_KEY': 'test-key'}))
        if phase != 'run_query':
            with contextlib.ExitStack() as broken:
                _setup_failure(broken, failure)
                try:
                    workflow.run_query(question, object(), run)
                except RuntimeError:
                    pass  # the caught error saved the workflow_error summary
        if stop == 0:
            return 0
        writes = []

        def written(path):
            writes.append(path)
            if len(writes) == stop:
                raise HardStop
        _after_each_write(stack, written)
        try:
            if phase == 'run_query':
                workflow.run_query(question, object(), run)
            elif phase == 'organize_evidence':
                enter(mock.patch.object(sys, 'argv', ['agent.py', 'organize-evidence', '--execution',
                                                      str(run / 'execution.json'), '--output',
                                                      str(run / 'organization.json')]))
                agent.main()
            else:
                report = json.loads((run / 'organization.json').read_text(encoding='utf-8'))
                bridge.finish_followup(e, report, object(), run / 'organization.json')
        except HardStop:
            pass
    return len(writes)


def outcome(summary_path):
    """What Agent 2's reader reads: 'error', 'partial' (no preparation) or '<record count>:<digest of record ids>'."""
    from agent2_material import Agent2MaterialReader
    try:
        reader = Agent2MaterialReader(summary_path)
    except Exception:
        return 'error'
    if reader.preparation is None:
        return 'partial'
    digest = hashlib.sha256(json.dumps(sorted(reader.records)).encode()).hexdigest()[:8]
    return f'{len(reader.records)}:{digest}'


def as_main_wrote(run):
    """6206aad's writer output from HEAD's: no schema_version (checked against a real 6206aad run)."""
    for name in ('summary.json', 'organization.json'):
        path = Path(run) / name
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding='utf-8'))
        data.pop('schema_version', None)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

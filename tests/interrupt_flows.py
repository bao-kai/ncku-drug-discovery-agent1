"""Agent 1 writer flows hard-stopped after any file write; shared by test_interrupt_matrix and the 6206aad fixture run.

Imports nothing from stage_artifacts, so the same code runs against 6206aad (writer 'main') and HEAD (writer 'head').
Every writer of both revisions writes through Path.write_text: a hard stop after the k-th write of a flow's last phase
is a BaseException raised from it, which no `except Exception` error path catches. Organizer, PMID tool, diagnosis and
NIM client are mocked; no network.
"""
import contextlib
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
    'initial': (None, 'run_query'),  # run_query from the execution write on
    'a': ('first_organizer_call', 'organize_evidence'),  # Organizer fails, then organize-evidence in place
    'b': ('execute_followups', 'finish_followup'),  # follow-up execution raises after save 3, then the retry
    'c': (None, 'organize_evidence'),  # finished follow-up run re-organized in place
    'd': ('after_save_5', 'finish_followup'),  # caught error after the follow-up preparation save, then the retry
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


def _body(e, writer):
    """agent1_workflow._run_query from the execution write on, with each revision's own summary/execution writer."""
    if writer == 'head':
        from stage_artifacts import save_execution, save_summary
    else:
        def save_execution(document, path):
            Path(path).write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding='utf-8')
        save_summary = save_execution

    def body(question, client, output_dir, **kwargs):
        output_dir.mkdir(parents=True)
        save_execution(e, output_dir / 'execution.json')
        summary = {'question': question, 'status': 'running', 'stages': {}, 'output_dir': str(output_dir.resolve()),
                   'run_id': e['run_id'], 'elapsed_seconds': 0.0}
        if writer == 'head':
            summary = {'schema_version': '1.0', **summary}
        summary['delivery'] = {'execution_file': str((output_dir / 'execution.json').resolve()),
                               'analysis_step_ids': [], 'scope': 'test'}
        save_summary(summary, output_dir / 'summary.json')
        result = workflow.organize_execution(e, client, output_dir / 'organization.json',
                                             execution_path=output_dir / 'execution.json')
        summary['status'] = result['status']
        summary['delivery']['organization_file'] = str((output_dir / 'organization.json').resolve())
        if result.get('material_delivery'):
            summary['delivery']['material_delivery'] = result['material_delivery']
        save_summary(summary, output_dir / 'summary.json')
        return summary
    return body


def _setup_failure(stack, failure):
    if failure == 'first_organizer_call':
        stack.enter_context(mock.patch.object(evidence_organizer, 'stream_nim_completion',
                                              _raising('first Organizer call failed')))
    elif failure == 'execute_followups':
        stack.enter_context(mock.patch.object(bridge, 'execute_followups', _raising('follow-up execution failed')))
    elif failure == 'after_save_5':  # fifth organization.json write (both revisions write it with Path.write_text)
        real, saves = Path.write_text, []

        def failing(self, *args, **kwargs):
            result = real(self, *args, **kwargs)
            if self.name == 'organization.json':
                saves.append(self)
                if len(saves) == 5:
                    raise RuntimeError('Organizer failed after save 5')
            return result
        stack.enter_context(mock.patch.object(Path, 'write_text', failing))


def generate(flow, clock, stop, root, writer):
    """Writes the run `root/run` of `flow` with follow-up clock 'fixed' or 'ticking'; `stop`: None = last phase runs
    to completion, k = hard stop right after its k-th file write (0 = not started). Returns the phase's write count."""
    failure, phase = FLOWS[flow]
    e, run = trial_execution(), Path(root) / 'run'
    question = e['manifest']['original_question']
    with contextlib.ExitStack() as stack:
        enter = stack.enter_context
        enter(mock.patch.object(evidence_organizer, 'stream_nim_completion', organizer))
        enter(mock.patch.dict(followup.TOOLS, {'get_publication_by_pmid': lambda **kw: publication(**kw)}))
        enter(mock.patch.object(followup, 'datetime', _clock(clock)))
        enter(mock.patch.object(workflow, 'diagnose_failure', lambda *a: {'status': 'not_called', 'adopted': False}))
        enter(mock.patch.object(workflow, '_run_query', _body(e, writer)))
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
        real, writes = Path.write_text, []

        def write_text(self, *args, **kwargs):
            result = real(self, *args, **kwargs)
            writes.append(self)
            if len(writes) == stop:
                raise HardStop
            return result
        enter(mock.patch.object(Path, 'write_text', write_text))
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
    """6206aad's writer output from HEAD's: no schema_version, no content hashes (checked against a real 6206aad run)."""
    for name in ('summary.json', 'organization.json'):
        path = Path(run) / name
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding='utf-8'))
        data.pop('schema_version', None)
        data.pop('content_sha256', None)
        if isinstance(data.get('delivery'), dict):
            data['delivery'].pop('content_sha256', None)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

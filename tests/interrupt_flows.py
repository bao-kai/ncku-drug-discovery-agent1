"""Legacy writers (bare-file organize-evidence, finish_followup) hard-stopped after any file write; used by
test_interrupt_matrix.

Each flow seeds the run from an S0 legacy fixture (test_legacy_runs: the state a pre-1.1 run_query left), then runs
its legacy writer with Organizer, PMID tool, diagnosis and NIM client mocked; no network. A file write = Path.write_text
or the Path.replace of a `~` temp file that completes run_records.write_text: a hard stop after the k-th write is a
BaseException raised from it, which no `except Exception` path catches.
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
import automatic_followup as followup
import evidence_organizer
import execution_organization as bridge
import model_roles
from test_automatic_followup import organizer, publication, trial_execution
from test_legacy_runs import materialize

# flow -> (S0 seed fixture per PMID tool behaviour, legacy writer)
FLOWS = {
    'a': ({'success': 'error-summary-base'}, 'organize_evidence'),  # Organizer failed, then organize-evidence in place
    'c': ({'success': 'summary-followup-complete'}, 'organize_evidence'),  # finished follow-up run re-organized
    # caught error after the follow-up preparation save, then the finish_followup retry
    'd': ({'success': 'error-summary-followup', 'timeout': 'error-summary-followup-timeout-retry'}, 'finish_followup'),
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


def generate(flow, clock, stop, root, pmid='success'):
    """Seeds the run `root/run` of `flow`, then runs its legacy writer with follow-up clock 'fixed' or 'ticking' and
    PMID tool behaviour `pmid`; `stop`: None = runs to completion, k = hard stop right after its k-th file write
    (0 = not started). Returns the writer's write count."""
    seeds, phase = FLOWS[flow]
    run = materialize(seeds[pmid], root)
    e = trial_execution()
    e['steps'] = [dict(s, operation='search_trials') for s in e['steps']]  # as PlanExecutor saves steps
    if stop == 0:
        return 0
    writes = []
    with contextlib.ExitStack() as stack:
        enter = stack.enter_context
        enter(mock.patch.object(evidence_organizer, 'stream_nim_completion', organizer))
        enter(mock.patch.dict(followup.TOOLS, {'get_publication_by_pmid': PMID[pmid]}))
        enter(mock.patch.object(followup, 'datetime', _clock(clock)))
        enter(mock.patch.object(model_roles, 'nim_client', lambda roles, key: contextlib.nullcontext(object())))
        enter(mock.patch.dict(os.environ, {'NVIDIA_API_KEY': 'test-key'}))

        def written(path):
            writes.append(path)
            if len(writes) == stop:
                raise HardStop
        _after_each_write(stack, written)
        try:
            if phase == 'organize_evidence':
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

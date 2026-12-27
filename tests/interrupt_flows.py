"""Writers hard-stopped at file writes: legacy writers for test_interrupt_matrix, layout 1.1 runs for test_run_interrupts.

Legacy (`generate`): bare-file organize-evidence and finish_followup, still in product (decision Q2 b). Each flow seeds
the run from an S0 legacy fixture (test_legacy_runs: the state a pre-1.1 run_query left), then runs its legacy writer
with Organizer, PMID tool, diagnosis and NIM client mocked; no network. A file write = Path.write_text or the
Path.replace of a `~` temp file that completes run_records.write_text: a hard stop after the k-th write is a
BaseException raised from it, which no `except Exception` path catches.

Layout 1.1 (`run_flow`): the real run_query / organize-evidence --run / resume_organization / execute-plan --run with
the same mocks plus planner model (runtime_payload, real planner) and PlanExecutor (saves trial_execution as the base
execution, run id fixed -> same snapshot ids as the legacy flows). Converted flows (FLOWS_CONVERTED): the setup is an S0
legacy fixture; organize-evidence --run / resume_organization convert it on touch (decision Q3 a), then run attempt 1. `guarded` hooks run_records.write_text, the one
atomic-write helper: its Path.replace of its own temp is write k, stop points (k, 'temp') = temp written, not
replaced, and (k, 'replaced'). Helper temps = the names run_records' own tempfile.mkstemp returned (tracked, never a
name prefix: a plain write to `~x` + os.replace would otherwise overwrite summary.json unseen). Bypass guard: while
guarded, the write primitives every Python file write reaches (builtins / io open for writing, os.open with a write
flag, os rename / replace / remove / unlink / mkdir / rmdir / link / symlink / truncate; Path methods and tempfile call
them by module attribute) are patched; a call inside the run directory not on a tracked helper temp (nor the helper's
mkstemp creating one) nor made by run_records.make_directory / run_records.journal (no temp, no stop point) -> Bypass
(a BaseException, recorded). Scoped patches, not sys.addaudithook: an audit hook cannot be
removed and slowed the rest of the suite by ~13 s of 59 s. Not seen: a primitive bound before the patch (`from os import
replace`; none in product) and C-level writes. After the stop the process is dead: any further write or removal there
raises HardStop, so the temp of a 'temp' stop stays, as after a kill.
"""
import contextlib
import hashlib
import json
import os
import shutil
import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import builtins
import io

import agent
import agent1_workflow as workflow
import automatic_followup as followup
import evidence_organizer
import execution_organization as bridge
import model_roles
from run_layout import RunDirectory
import run_records
from stage_artifacts import save_execution
from test_automatic_followup import organizer, publication, trial_execution
from test_executable_inventory import runtime_payload
from test_legacy_runs import materialize

# flow -> (S0 seed fixture per PMID tool behaviour, legacy writer)
FLOWS = {
    'a': ({'success': 'error-summary-base'}, 'organize_evidence'),  # Organizer failed, then organize-evidence in place
    'b': ({'success': 'error-summary-first-pass'}, 'finish_followup'),  # follow-up execution raised, then the retry
    'c': ({'success': 'summary-followup-complete'}, 'organize_evidence'),  # finished follow-up run re-organized
    # caught error after the follow-up preparation save, then the finish_followup retry
    'd': ({'success': 'error-summary-followup', 'timeout': 'error-summary-followup-timeout-retry',
           'not_found': 'error-summary-followup-not-found-retry'}, 'finish_followup'),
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


EPOCH = datetime(2027, 1, 1, tzinfo=timezone.utc)


def _clock(kind, start=0):
    """Follow-up clock: 'fixed' -> EPOCH; 'ticking' -> EPOCH + n s at call n, counted from `start`. A later attempt
    continues the earlier attempt's clock (Clock.ticks = next n): restarting it made both attempts' follow-up
    executions byte-identical, so a ticking row tested nothing a fixed row does not. Every rerun of one attempt (reference,
    each stop) starts at the same offset -> the same bytes."""
    class Clock(datetime):
        ticks = start

        @classmethod
        def now(cls, tz=None):
            if kind == 'fixed':
                return EPOCH
            Clock.ticks += 1
            return EPOCH + timedelta(seconds=Clock.ticks - 1)
    return Clock


def followup_times(run):
    """started_at and finished_at of every follow-up call in the run's follow-up executions (all attempts, both
    layouts)."""
    return [c[key] for path in sorted(Path(run).glob('*followup.execution.json'))
            for c in json.loads(path.read_bytes())['calls'] if c.get('followup_round')
            for key in ('started_at', 'finished_at')]


def seed_ticks(run):
    """Ticks a seed's writer used: 1 s past its latest follow-up timestamp (0 without one); the legacy writer continues
    from there, as 861c5a1's single-process flow (setup and writer under one clock) did."""
    return max((int((datetime.fromisoformat(t) - EPOCH).total_seconds()) + 1 for t in followup_times(run)), default=0)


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


def _common_mocks(stack, clock, pmid, start):
    """Organizer, PMID 456 tool, follow-up clock from tick `start`, NIM client: every flow, both layouts. Returns the
    clock."""
    enter = stack.enter_context
    enter(mock.patch.object(evidence_organizer, 'stream_nim_completion', organizer))
    enter(mock.patch.dict(followup.TOOLS, {'get_publication_by_pmid': PMID[pmid]}))
    enter(mock.patch.object(followup, 'datetime', ticking := _clock(clock, start)))
    enter(mock.patch.object(model_roles, 'nim_client', lambda roles, key: contextlib.nullcontext(object())))
    enter(mock.patch.dict(os.environ, {'NVIDIA_API_KEY': 'test-key'}))
    return ticking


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
        _common_mocks(stack, clock, pmid, seed_ticks(run))

        def written(path):
            writes.append(path)
            if len(writes) == stop:
                raise HardStop
        _after_each_write(stack, written)
        try:
            if phase == 'organize_evidence':
                stack.enter_context(mock.patch.object(sys, 'argv', [
                    'agent.py', 'organize-evidence', '--execution', str(run / 'execution.json'), '--output',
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


# --- Layout 1.1 ---

# flow -> (setup failure or None, last phase). Setup = run_query to its end; its caught error commits workflow_error.
FLOWS_1_1 = {
    'initial': (None, 'run_query'),  # run_query from its first write on
    'a': ('first_organizer_call', 'organize_evidence'),  # attempt 1's Organizer fails, then organize-evidence --run
    'b': ('execute_followups', 'resume'),  # follow-up execution raises, then resume_organization
    'c': (None, 'organize_evidence'),  # finished run re-organized (Q4 b: new attempt)
    'd': ('after_followup_commit', 'resume'),  # caught error after the follow-up pair commit, then resume
    'execute-plan': (None, 'execute_plan'),  # execute-plan --plan P --run DIR --organize
}
# Legacy run converted on touch: flow -> (S0 seed fixture per PMID 456 behaviour, last phase).
FLOWS_CONVERTED = {
    'legacy-a': ({'success': 'error-summary-base'}, 'organize_evidence'),  # caught Organizer error, base pair
    'legacy-b': ({'success': 'error-summary-first-pass'}, 'resume'),  # first pass done, follow-up execution raised
    'legacy-c': ({'success': 'summary-followup-complete'}, 'organize_evidence'),  # finished run re-organized
    'legacy-d': ({'success': 'error-summary-followup', 'timeout': 'error-summary-followup-timeout-retry'}, 'resume'),
    'legacy-p': ({'success': 'preparation-unlinked'}, 'organize_evidence'),  # base execution, no preparation linked
}
RUN_ID = trial_execution()['run_id']  # snapshot ids hash the run id: the legacy flows' record digests need it
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


class Bypass(BaseException):
    """A write inside a guarded run directory outside run_records.write_text: escapes the hook, can tear a file."""


def _plain(path):
    """Absolute normcased path without the extended-length prefix run_records.write_text opens its temp by."""
    text = os.fsdecode(path)
    if text.startswith('\\\\?\\UNC\\'):
        text = '\\\\' + text[8:]
    elif text.startswith('\\\\?\\'):
        text = text[4:]
    return os.path.normcase(os.path.abspath(text))


def _opened(file, mode='r', *args, **kwargs):
    return ([file], file) if any(c in mode for c in 'wax+') else ([], None)


# (module, primitive) -> its arguments -> (paths it writes or removes, the path that must be a tracked helper temp for
# the call to be helper work, or None: never helper work)
_PRIMITIVES = {
    (builtins, 'open'): _opened,
    (io, 'open'): _opened,
    (os, 'open'): lambda path, flags, *a, **k: ([path], path) if flags & _WRITE_FLAGS else ([], None),
    **{(os, name): (lambda src, dst, *a, **k: ([src, dst], src)) for name in ('rename', 'replace')},
    **{(os, name): (lambda path, *a, **k: ([path], path)) for name in ('remove', 'unlink')},
    **{(os, name): (lambda path, *a, **k: ([path], None)) for name in ('mkdir', 'rmdir', 'truncate')},
    **{(os, name): (lambda src, dst, *a, **k: ([dst], None)) for name in ('link', 'symlink')},
}


# run_records helpers that write without a temp (exclusive mkdir, append journal): helper work, never a stop point.
# Recognized by code object on the call stack -> works whatever name the caller imported them under.
_UNHOOKED_HELPERS = {run_records.make_directory.__code__, run_records.journal.__code__}


def _in_unhooked_helper():
    frame = sys._getframe(1)
    while frame is not None:
        if frame.f_code in _UNHOOKED_HELPERS:
            return True
        frame = frame.f_back
    return False


class RunWrites:
    """Helper writes into one run directory (`names`: target names in order), bypass writes (`bypass`) and the helper
    temps alive now (`temps`, plain paths)."""

    def __init__(self, directory, stop):
        directory = Path(directory)
        self.roots = {_plain(directory), _plain(os.path.realpath(directory))}
        self.stop, self.names, self.bypass, self.dead = stop, [], [], False
        self.temps, self.creating = set(), False

    def helper(self, path):
        return path is not None and not isinstance(path, int) and (self.creating or _plain(path) in self.temps)

    def mkstemp(self, real):
        """run_records' tempfile.mkstemp: its exclusive create is helper work; the name it returns is a helper temp."""
        def mkstemp(*args, **kwargs):
            self.creating = True
            try:
                descriptor, name = real(*args, **kwargs)
            finally:
                self.creating = False
            self.temps.add(_plain(name))
            return descriptor, name
        return mkstemp

    def inside(self, path):
        if isinstance(path, int):
            return False
        path = _plain(path)
        return any(path.startswith(root + os.sep) for root in self.roots)

    def check(self, event, paths, temp):
        if not any(self.inside(p) for p in paths):
            return
        if self.dead:
            raise HardStop
        if not (self.helper(temp) or _in_unhooked_helper()):
            self.bypass.append((event, [os.path.basename(_plain(p)) for p in paths]))
            raise Bypass(f'{event} {paths}: run file written outside run_records.write_text')

    def _die(self):
        self.dead = True
        raise HardStop

    def hook(self, real):
        def replace(path, target):
            if self.dead or not (self.helper(path) and self.inside(target)):
                return real(path, target)  # dead or not a helper temp: the os.replace guard stops it
            self.names.append(Path(target).name)
            if self.stop == (len(self.names), 'temp'):
                self._die()
            result = real(path, target)
            self.temps.discard(_plain(path))
            if self.stop == (len(self.names), 'replaced'):
                self._die()
            return result
        return replace

    def guard(self, event, real, written):
        def call(*args, **kwargs):
            paths, temp = written(*args, **kwargs)
            if paths:
                self.check(event, paths, temp)
            return real(*args, **kwargs)
        return call


@contextlib.contextmanager
def guarded(directory, stop=None):
    """Hook + bypass guard over `directory` (module docstring); stop = (k, 'temp' | 'replaced') or None."""
    writes = RunWrites(directory, stop)
    with contextlib.ExitStack() as stack:
        for (module, name), written in _PRIMITIVES.items():
            real = getattr(module, name)
            stack.enter_context(mock.patch.object(module, name, writes.guard(f'{module.__name__}.{name}', real, written)))
        stack.enter_context(mock.patch.object(Path, 'replace', writes.hook(Path.replace)))
        stack.enter_context(mock.patch.object(run_records, 'tempfile', SimpleNamespace(
            mkstemp=writes.mkstemp(run_records.tempfile.mkstemp))))  # run_records' own temps only
        yield writes


def _payload():
    payload = runtime_payload()
    payload['plan_steps'][2]['sources'] = ['open_targets']
    payload['original_question'] += ' Retrieve PMID 456.'  # as trial_execution's: the follow-up's PMID request
    return payload


class _Executor:
    """PlanExecutor stand-in: one save of trial_execution through the product save, bound to the run and plan."""

    def run(self, plan, output_path, *, run_id, **kwargs):
        document = trial_execution()
        document['steps'] = [dict(s, operation='search_trials') for s in document['steps']]  # as PlanExecutor saves
        document.update(run_id=run_id, preflight_issues=[])
        document['manifest'] = dict(document['manifest'], original_question=plan.original_question)
        save_execution(document, output_path)
        return deepcopy(document)


def _layout_mocks(stack, clock, pmid, start):
    """Returns (planner payload, follow-up clock)."""
    payload = _payload()
    ticking = _common_mocks(stack, clock, pmid, start)
    enter = stack.enter_context
    enter(mock.patch.object(workflow, 'stream_nim_completion', lambda *a: {
        'status': 'response_received', 'finish_reason': 'stop', 'response_text': json.dumps(payload)}))
    enter(mock.patch.object(workflow, 'uuid4', lambda: RUN_ID))
    enter(mock.patch.object(workflow, 'PlanExecutor', _Executor))
    enter(mock.patch.object(workflow, 'diagnose_failure', lambda *a: {'status': 'not_called', 'adopted': False}))
    return payload, ticking


def _raising(message):
    def fail(*args, **kwargs):
        raise RuntimeError(message)
    return fail


def _setup_failure(stack, failure):
    if failure == 'first_organizer_call':
        stack.enter_context(mock.patch.object(evidence_organizer, 'stream_nim_completion',
                                              _raising('first Organizer call failed')))
    elif failure == 'execute_followups':
        stack.enter_context(mock.patch.object(bridge, 'execute_followups', _raising('follow-up execution failed')))
    elif failure == 'after_followup_commit':
        real, raised = RunDirectory.commit, []

        def commit(self, document):
            manifest = real(self, document)
            preparation = manifest.material and manifest.material.preparation
            if not raised and preparation and preparation.endswith('.followup.preparation.json'):
                raised.append(True)
                raise RuntimeError('Organizer failed after the follow-up pair commit')
            return manifest
        stack.enter_context(mock.patch.object(RunDirectory, 'commit', commit))


def _phase(phase, root, payload, stack):
    run = root / 'run'
    argv = lambda *args: stack.enter_context(mock.patch.object(sys, 'argv', ['agent.py', *args]))
    if phase == 'run_query':
        workflow.run_query(payload['original_question'], object(), run, legacy_organizer=True)
    elif phase == 'organize_evidence':
        argv('organize-evidence', '--run', str(run))
        agent.main()
    elif phase == 'resume':
        bridge.resume_organization(RunDirectory.open(run), object())
    else:
        argv('execute-plan', '--plan', str(root / 'plan.json'), '--run', str(run), '--organize')
        agent.main()


def setup_flow(flow, clock, pmid, root):
    """root/run as the flow's setup leaves it (none for initial / execute-plan; root/plan.json for execute-plan).
    Returns (the setup's RunWrites (bypass list), follow-up clock ticks it used: run_flow's `start`)."""
    from schemas import QueryManifestV2
    root.mkdir(parents=True, exist_ok=True)
    if flow in FLOWS_CONVERTED:  # the fixture as a pre-1.1 writer left it; no 1.1 write in the setup
        run = materialize(FLOWS_CONVERTED[flow][0][pmid], root)
        return RunWrites(run, None), seed_ticks(run)
    failure, phase = FLOWS_1_1[flow]
    if phase == 'execute_plan':
        (root / 'plan.json').write_text(QueryManifestV2.model_validate(_payload()).model_dump_json(indent=2),
                                        encoding='utf-8')
    with contextlib.ExitStack() as stack, guarded(root / 'run') as writes:
        payload, ticking = _layout_mocks(stack, clock, pmid, 0)
        if phase in ('run_query', 'execute_plan'):
            return writes, ticking.ticks
        _setup_failure(stack, failure)
        try:
            workflow.run_query(payload['original_question'], object(), root / 'run', legacy_organizer=True)
        except RuntimeError:
            assert failure is not None  # the caught error committed workflow_error
    return writes, ticking.ticks


def run_flow(flow, clock, pmid, setup, root, stop=None, on_commit=None, *, start):
    """Copies the setup state `setup` to `root` (a converted flow's fixture materialized at `root`), then runs the flow's last phase under `guarded(root/'run', stop)`,
    follow-up clock from tick `start` (setup_flow's); on_commit(writes, manifest) after each completed
    RunDirectory.commit. Returns the RunWrites."""
    if flow in FLOWS_CONVERTED:  # materialized here, not copied: a legacy run's absolute links name its own directory
        root.mkdir(parents=True)
        materialize(FLOWS_CONVERTED[flow][0][pmid], root)
    else:
        shutil.copytree(setup, root)
    with contextlib.ExitStack() as stack, guarded(root / 'run', stop) as writes:
        payload, _ = _layout_mocks(stack, clock, pmid, start)
        if on_commit is not None:
            real = RunDirectory.commit

            def commit(self, document):
                manifest = real(self, document)
                on_commit(writes, manifest)
                return manifest
            stack.enter_context(mock.patch.object(RunDirectory, 'commit', commit))
        try:
            _phase((FLOWS_1_1.get(flow) or FLOWS_CONVERTED[flow])[1], root, payload, stack)
        except HardStop:
            assert writes.dead, 'HardStop raised by no stop point'
    return writes

"""Layout 1.1 hard-stop property (R2 §7.1): at either side of every atomic write of a flow, the run is a committed state.

Rows (flow, follow-up clock, PMID 456 tool behaviour): interrupt_flows.FLOWS_1_1 through the real run_query,
organize-evidence --run, resume_organization and execute-plan --run; interrupt_flows.FLOWS_CONVERTED: an S0 legacy run
converted on touch by organize-evidence --run / resume_organization (Q3 a), stops across the conversion writes too. Per row the uninterrupted last phase is measured
first -- helper write count W and commit list C (RunDirectory.commit spy), never frozen -- then rerun with a hard stop at
each of the 2W stop points (k, 'temp' | 'replaced') of interrupt_flows.guarded:
- P1: summary.json is absent or equals the last commit whose replace completed before the stop (elapsed times aside);
- P2: every file the manifest makes effective is sealed, loads through its gate and binds to the run;
- P3: Agent2MaterialReader loads it, partial iff no preparation is committed (both directions), else the base or the
  follow-up record set;
- P4: the outcome tokens over the stop points follow the flow's spec (R2 §5): N = no summary, P = partial, else the
  record set (B, F) + the organizer attempt whose pair the manifest names (organization.<n>.* names; 0 = a converted
  run's legacy pair): successive attempts with the same record set are told apart, so a pair switch that never happens
  fails. A legacy summary still effective (stop before the conversion commit) -> L + what the legacy pair rule reads
  (P, B, F): conversion keeps Agent 2's record set (LB -> B0, LF -> F0, LP -> P).
Follow-up clock: the last phase continues the setup's ticking clock (interrupt_flows._clock), so in a ticking row the
setup's and the last attempt's follow-up executions differ; a fixed row's are identical.
Every run, setup included, writes run files only through run_records.write_text (bypass guard).
Record sets: sorted snapshot-id digests (sha256 of the JSON list, first 8 hex) of test_automatic_followup.trial_execution's
base call (B, 1 record) and of base + the PMID 456 follow-up record (F, 2 records); kept as literals, never derived by
calling the reader (the same pins as test_legacy_runs and test_interrupt_matrix).
"""
import hashlib
import json
import os
import re
from pathlib import Path

import pytest

from agent2_material import Agent2MaterialReader
from evidence_models import EvidencePreparation
from interrupt_flows import (EPOCH, Bypass, FLOWS_1_1, FLOWS_CONVERTED, HardStop, followup_times, guarded, run_flow,
                             setup_flow)
from natural_language_planner import PlannerRunReport
from schemas import QueryManifestV2
from stage_artifacts import is_run_manifest, load_execution, load_manifest, load_organization_attempt, sealed_run_file

RECORD_SETS = {(1, '939d0bc7'): 'B', (2, '5b7d6ed5'): 'F'}
# flow[-pmid] -> outcome tokens over the stop points in order (R2 §5; Q4 b: an organized run switches its pair to the
# attempt's own files only when the attempt ends). Setup of a / b / c / d leaves attempt 1, the last phase is attempt 2.
# PMID 456 timeout / not_found on both attempts: the follow-up pair holds the base record only.
SPEC = {
    'initial': 'N+P+(B1)+(F1)+', 'execute-plan': 'N+P+(B1)+(F1)+',
    'a': '(B1)+(F2)+', 'b': '(B1)+(F2)+', 'c': '(F1)+(F2)+', 'd': '(F1)+(F2)+',
    'd-timeout': '(B1)+(B2)+', 'd-not_found': '(B1)+(B2)+',
    # Converted: legacy summary, conversion commit (legacy pair, same record set), attempt 1 (Q4 b as any organized run).
    'legacy-a': '(LB)+(B0)+(F1)+', 'legacy-b': '(LB)+(B0)+(F1)+', 'legacy-c': '(LF)+(F0)+(F1)+',
    'legacy-d': '(LF)+(F0)+(F1)+', 'legacy-d-timeout': '(LB)+(B0)+(B1)+', 'legacy-p': '(LP)+P+(B1)+(F1)+',
}
ATTEMPT = re.compile(r'organization\.(\d+)\.')  # R2 name grammar: an attempt's derived files
ROWS = [('initial', 'fixed', 'success'), ('initial', 'ticking', 'success'), ('a', 'fixed', 'success'),
        ('a', 'ticking', 'success'), ('b', 'fixed', 'success'), ('b', 'ticking', 'success'),
        ('c', 'fixed', 'success'), ('c', 'ticking', 'success'), ('d', 'fixed', 'success'), ('d', 'ticking', 'success'),
        ('d', 'ticking', 'timeout'), ('d', 'ticking', 'not_found'), ('execute-plan', 'fixed', 'success'),
        ('legacy-a', 'fixed', 'success'), ('legacy-b', 'fixed', 'success'), ('legacy-c', 'fixed', 'success'),
        ('legacy-d', 'fixed', 'success'), ('legacy-d', 'ticking', 'timeout'), ('legacy-p', 'fixed', 'success')]


def _timeless(value):
    """Manifest document without elapsed times: they differ per process run."""
    if isinstance(value, dict):
        return {k: _timeless(v) for k, v in value.items() if k != 'elapsed_seconds'}
    return [_timeless(v) for v in value] if isinstance(value, list) else value


def _on_disk(run):
    """summary.json without elapsed times; a legacy summary's absolute links with the run directory as {RUN}."""
    path = run / 'summary.json'
    text = path.read_text(encoding='utf-8').replace(json.dumps(str(run))[1:-1], '{RUN}') if path.exists() else None
    return _timeless(json.loads(text)) if text else None


def _gated(run):
    """P2: each effective file sealed, loaded by its gate, bound to the run id and question."""
    manifest = load_manifest(run / 'summary.json')
    question, files = manifest.question.strip(), manifest.files
    for name in manifest.effective_names():
        assert sealed_run_file(run / name), name
    for name in {files.execution, manifest.material and manifest.material.execution} - {None}:
        execution = load_execution(run / name)
        assert (execution.run_id, execution.manifest['original_question']) == (manifest.run_id, question), name
    if files.organization:
        organization = load_organization_attempt(run / files.organization)
        assert (organization.source_run_id, organization.research_question) == (manifest.run_id, question)
    if manifest.material and manifest.material.preparation:
        preparation = EvidencePreparation.model_validate_json((run / manifest.material.preparation).read_bytes())
        assert (preparation.source_run_id, preparation.research_question) == (manifest.run_id, question)
    if files.plan:
        assert QueryManifestV2.model_validate_json((run / files.plan).read_bytes()).original_question == question
    if files.planner_report:
        report = PlannerRunReport.model_validate_json((run / files.planner_report).read_bytes())
        assert (report.question.strip(), report.status) in {(question, 'passed'), (question, 'failed')}
    if files.answer:
        assert (run / files.answer).read_text(encoding='utf-8').strip()
    return manifest


def _record_set(reader):
    return RECORD_SETS[(len(reader.records), hashlib.sha256(json.dumps(sorted(reader.records)).encode()).hexdigest()[:8])]


def _outcome(run):
    """P2 + P3 -> outcome token N, P or record set + pair attempt (B1, F2, B0, ...); L + P / record set while a legacy
    summary is effective."""
    if not (run / 'summary.json').exists():
        return 'N'
    if not is_run_manifest(json.loads((run / 'summary.json').read_bytes())):
        reader = Agent2MaterialReader(run / 'summary.json')
        return 'L' + ('P' if reader.preparation is None else _record_set(reader))
    manifest = _gated(run)
    reader = Agent2MaterialReader(run / 'summary.json')
    partial = manifest.material is None or manifest.material.preparation is None
    assert (reader.preparation is None) == partial and bool(reader.records) != partial  # P3, both directions
    if partial:
        return 'P'
    attempt = ATTEMPT.match(manifest.material.preparation)
    return _record_set(reader) + (attempt.group(1) if attempt else '0')


@pytest.mark.parametrize('flow,clock,pmid', ROWS, ids=['-'.join(r) for r in ROWS])
def test_hard_stop_at_any_write_leaves_a_committed_run(tmp_path, flow, clock, pmid):
    setup = tmp_path / 'setup'
    setup_writes, ticks = setup_flow(flow, clock, pmid, setup)
    assert setup_writes.bypass == []
    commits = []  # (write count when the commit's replace completed, manifest)
    reference = run_flow(flow, clock, pmid, setup, tmp_path / 'reference', start=ticks,
                         on_commit=lambda writes, m: commits.append((len(writes.names), _timeless(m.document()))))
    names, before = reference.names, _on_disk(setup / 'run') if (setup / 'run').exists() else None
    assert reference.bypass == [] and commits and not reference.dead
    times = followup_times(tmp_path / 'reference' / 'run')
    assert times and (len(set(times)) == len(times) if clock == 'ticking'
                      else set(times) == {EPOCH.isoformat()})  # each attempt's follow-up at its own ticks
    assert all(names[at - 1] == 'summary.json' for at, _ in commits)  # a commit's last write is the manifest
    classes = []
    for k in range(1, len(names) + 1):
        for side in ('temp', 'replaced'):
            run = tmp_path / f'{k}-{side}'
            writes = run_flow(flow, clock, pmid, setup, run, (k, side), start=ticks)
            assert writes.dead and writes.names == names[:k] and writes.bypass == [], (k, side)
            done = [m for at, m in commits if at < k or (side == 'replaced' and at == k)]
            assert _on_disk(run / 'run') == (done[-1] if done else before), (k, side, names[k - 1])  # P1
            classes.append(_outcome(run / 'run'))  # P2, P3
    spec = SPEC.get(f'{flow}-{pmid}', SPEC[flow])
    assert re.fullmatch(spec, ''.join(classes)), (spec, ''.join(classes))  # P4


def test_bypass_guard_refuses_every_write_outside_the_helper(tmp_path):
    """Each write kind inside a guarded run directory outside run_records.write_text is refused and recorded; a file
named like a helper temp (`~`) but not created by the helper is no exception."""
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'kept.json').write_text('{}', encoding='utf-8')
    (run / '~kept').write_text('{}', encoding='utf-8')
    attempts = {
        'write-tilde': lambda: (run / '~foo').write_text('{}', encoding='utf-8'),
        'replace-tilde': lambda: os.replace(run / '~kept', run / 'summary.json'),
        'Path.replace-tilde': lambda: (run / '~kept').replace(run / 'summary.json'),
        'write_text': lambda: (run / 'a.json').write_text('{}', encoding='utf-8'),
        'open-append': lambda: open(run / 'kept.json', 'a').close(),
        'os.open': lambda: os.close(os.open(run / 'b.json', os.O_WRONLY | os.O_CREAT)),
        'replace': lambda: os.replace(run / 'kept.json', run / 'c.json'),
        'remove': lambda: os.remove(run / 'kept.json'),
        'mkdir': lambda: (run / 'diagnosis').mkdir(),
    }
    with guarded(run) as writes:
        for label, attempt in attempts.items():
            with pytest.raises(Bypass):
                attempt()
            assert len(writes.bypass) == list(attempts).index(label) + 1, label
        (tmp_path / 'outside.json').write_text('{}', encoding='utf-8')  # outside the run: not guarded
    assert sorted(p.name for p in run.iterdir()) == ['kept.json', '~kept'] and (run / 'kept.json').read_text() == '{}'
    assert writes.names == []


def test_after_the_stop_no_write_reaches_the_run(tmp_path):
    """A 'temp' stop leaves the helper's temp (its cleanup is refused, as after a kill) and the target unwritten;
    after a 'replaced' stop further writes are refused too."""
    from run_records import write_text
    run = tmp_path / 'run'
    run.mkdir()
    with guarded(run, (1, 'temp')) as writes:
        with pytest.raises(HardStop):
            write_text(run / 'a.json', '{}')
        with pytest.raises(HardStop):
            write_text(run / 'b.json', '{}')
    assert writes.names == ['a.json'] and [p.name[:1] for p in run.iterdir()] == ['~']
    with guarded(tmp_path / 'other', (1, 'replaced')) as writes:
        (tmp_path / 'other').mkdir()
        with pytest.raises(HardStop):
            write_text(tmp_path / 'other' / 'a.json', '{}')
        with pytest.raises(HardStop):
            write_text(tmp_path / 'other' / 'a.json', '[]')
    assert (tmp_path / 'other' / 'a.json').read_text() == '{}' and writes.names == ['a.json']


def test_every_flow_has_a_row_and_a_spec():
    assert {r[0] for r in ROWS} == set(FLOWS_1_1) | set(FLOWS_CONVERTED) <= set(SPEC)

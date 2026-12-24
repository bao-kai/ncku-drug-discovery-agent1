"""Legacy run states (writers before layout 1.1) -> outcome of the legacy pair rule (stage_artifacts.load_linked_run).

Fixtures tests/fixtures/legacy_runs/<case>/: run directories written by main 861c5a1's Agent 1 writers, hard-stopped
after a file write (tests/interrupt_flows.generate; source cell `flow-clock[-pmid]-k-writer` beside each case, writer
`main` = unversioned summary + organization as 6206aad wrote them). One state per reader rule: the HEAD-written states
grouped by (outcome, summary version and status, pair the summary names, pair the organization names), one case per
group, plus unversioned variants. `{RUN}` = absolute path of the run directory, materialized under tmp_path: absolute
links stay absolute, so the reader anchors them exactly as in the written run. No 861c5a1 writer records a relative
link (0 of the 231 captured states), so relative-link anchoring is pinned in test_stage_artifacts only.

Outcome: B = base pair, 1 record; F = follow-up pair, 2 records; P = no preparation (source-only partial); E = rejected.
Record digests = sha256 of the sorted snapshot ids, first 8 hex: 939d0bc7 = test_automatic_followup.trial_execution's
base call; 5b7d6ed5 = base + the PMID 456 follow-up record.
"""
import hashlib
import json
from pathlib import Path

import pytest

from agent2_material import Agent2MaterialReader
from stage_artifacts import load_linked_run

FIXTURES = Path(__file__).parent / 'fixtures' / 'legacy_runs'
RECORDS = {'B': (1, '939d0bc7'), 'F': (2, '5b7d6ed5'), 'P': (0, None)}
MISMATCH = 'Agent 2 preparation source_records differs from source execution'
EXECUTION, PREPARATION = 'execution.json', 'organization.preparation.json'
FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION = 'organization.followup.execution.json', 'organization.followup.preparation.json'
# case -> (outcome, (execution, preparation) file names load_linked_run picks); source cell in the comment.
EXPECTED = {
    'summary-only': ('P', (None, None)),  # initial-fixed-1-head: summary is the first write
    'preparation-unlinked': ('P', (EXECUTION, None)),  # initial-fixed-6-head: preparation saved, organization not yet
    'organization-base': ('B', (EXECUTION, PREPARATION)),  # initial-fixed-7-head: no summary delivery -> organization's
    # initial-fixed-11-head: E window, organization names the follow-up execution before its preparation exists
    'organization-followup-execution-only': ('E', (FOLLOWUP_EXECUTION, PREPARATION)),
    'organization-followup': ('F', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # initial-fixed-13-head
    'summary-followup-complete': ('F', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # initial-fixed-17-head
    # Re-organize in place (organize-evidence): summary names the follow-up pair and wins over the organization's.
    'reorganize-organization-base': ('F', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # c-fixed-2-head
    'reorganize-organization-mixed': ('F', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # c-fixed-6-head
    # Ticking clock: the re-organize rewrote the follow-up execution with new timestamps under the older preparation.
    'reorganize-ticking-organization-base': ('E', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # c-ticking-5-head
    'reorganize-ticking-organization-mixed': ('E', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # c-ticking-6-head
    # workflow_error summary (caught Organizer error) names the base pair; organize-evidence then rewrites the
    # organization in place, which the summary's pair outranks.
    'error-summary-base': ('B', (EXECUTION, PREPARATION)),  # a-fixed-0-head
    'error-summary-base-organization-mixed': ('B', (EXECUTION, PREPARATION)),  # a-fixed-6-head
    'error-summary-base-organization-followup': ('B', (EXECUTION, PREPARATION)),  # a-fixed-8-head
    # workflow_error summary after the follow-up preparation save; finish_followup retry rewrites in place.
    'error-summary-followup': ('F', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # d-fixed-0-head
    'error-summary-followup-ticking-retry': ('E', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # d-ticking-1-head
    # PMID 456 timed out / not found on both attempts: the follow-up pair holds the base record only.
    'error-summary-followup-timeout-retry': ('B', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # d-ticking-timeout-0-head
    'error-summary-followup-not-found-retry': ('B', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # d-ticking-not_found-0-head
    # workflow_error summary after the first pass, follow-up execution raised before any follow-up file.
    'error-summary-first-pass': ('B', (EXECUTION, PREPARATION)),  # b-fixed-0-head (= b-ticking-0-head)
    'unversioned-organization-base': ('B', (EXECUTION, PREPARATION)),  # initial-fixed-7-main
    'unversioned-organization-followup-execution-only': ('E', (FOLLOWUP_EXECUTION, PREPARATION)),  # initial-fixed-11-main
    'unversioned-summary-followup-complete': ('F', (FOLLOWUP_EXECUTION, FOLLOWUP_PREPARATION)),  # initial-fixed-17-main
}


def materialize(case, root):
    """Fixture `case` as a run directory under `root`, `{RUN}` -> its absolute path (JSON-escaped)."""
    run = Path(root) / 'run'
    run.mkdir()
    for source in (FIXTURES / case).glob('*.json'):
        text = source.read_text(encoding='utf-8').replace('{RUN}', json.dumps(str(run))[1:-1])
        (run / source.name).write_text(text, encoding='utf-8')
    return run


def test_every_fixture_has_an_expected_outcome():
    assert sorted(p.name for p in FIXTURES.iterdir()) == sorted([*EXPECTED, 'no-summary'])


def test_run_without_summary_is_rejected(tmp_path):
    run = materialize('no-summary', tmp_path)
    with pytest.raises(FileNotFoundError):
        Agent2MaterialReader(run / 'summary.json')


@pytest.mark.parametrize('case', EXPECTED)
def test_legacy_pair_rule(tmp_path, case):
    code, pair = EXPECTED[case]
    summary = materialize(case, tmp_path) / 'summary.json'
    linked = load_linked_run(summary)
    assert tuple(p and Path(p).name for p in (linked.execution_path, linked.preparation_path)) == pair
    if code == 'E':
        with pytest.raises(ValueError, match=MISMATCH):
            Agent2MaterialReader(summary)
        return
    reader = Agent2MaterialReader(summary)
    count, digest = RECORDS[code]
    assert (reader.preparation is None) == (code == 'P')
    assert len(reader.records) == count
    if digest:
        assert hashlib.sha256(json.dumps(sorted(reader.records)).encode()).hexdigest()[:8] == digest


# --- Conversion on touch (decision Q3 a, R2 §6): RunDirectory.open by a writer ---

def _dir(path):
    path.mkdir()
    return path


def _files(run):
    return {p.name: p.read_bytes() for p in Path(run).iterdir()}


def _read(summary):
    """Agent 2's outcome: E (mismatch), P, or the record set (count, digest)."""
    try:
        reader = Agent2MaterialReader(summary)
    except ValueError as exc:
        assert MISMATCH in str(exc)
        return 'E'
    if reader.preparation is None:
        return 'P'
    return len(reader.records), hashlib.sha256(json.dumps(sorted(reader.records)).encode()).hexdigest()[:8]


@pytest.mark.parametrize('case', [c for c in EXPECTED if c != 'summary-only'])
def test_conversion_keeps_what_agent2_reads(tmp_path, case):
    from run_layout import RunDirectory
    run = materialize(case, tmp_path)
    before, read = _files(run), _read(run / 'summary.json')
    assert _files(run) == before  # reading never converts
    manifest = RunDirectory.open(run).manifest
    assert _read(run / 'summary.json') == read  # same outcome and record set as the legacy pair rule's
    assert (run / 'summary.legacy.json').read_bytes() == before.pop('summary.json')  # the old bytes
    assert {n: b for n, b in _files(run).items() if n not in ('summary.json', 'summary.legacy.json')} == before
    assert (manifest.files.converted_from, manifest.working.organization, manifest.stages.organization) == (
        'summary.legacy.json', None, None)
    assert (manifest.material.execution, manifest.material.preparation) == EXPECTED[case][1]  # the rule's pair
    converted = _files(run)
    assert RunDirectory.open(run).manifest == manifest and _files(run) == converted  # converted once


def test_conversion_refuses_without_writing(tmp_path):
    from run_layout import RunDirectory
    run = materialize('summary-only', _dir(tmp_path / 'a'))  # no base execution: nothing to organize
    before = _files(run)
    with pytest.raises(ValueError, match='no base execution'):
        RunDirectory.open(run)
    assert _files(run) == before
    run = materialize('error-summary-base', _dir(tmp_path / 'b'))
    moved = tmp_path / 'moved'
    run.rename(moved)  # absolute links still name the old directory
    (tmp_path / 'b' / 'run').mkdir()  # the old directory again, without a summary
    for name in ('execution.json', 'organization.preparation.json'):
        (tmp_path / 'b' / 'run' / name).write_bytes((moved / name).read_bytes())
    before = _files(moved)
    with pytest.raises(ValueError, match='not a run file of this directory'):
        RunDirectory.open(moved)
    assert _files(moved) == before


def test_conversion_after_a_stop_reuses_the_sealed_legacy_summary(tmp_path):
    from run_layout import RunDirectory
    run = materialize('error-summary-base', _dir(tmp_path / 'a'))
    (run / 'summary.legacy.json').write_bytes((run / 'summary.json').read_bytes())  # stop after the seal
    assert RunDirectory.open(run).manifest.files.converted_from == 'summary.legacy.json'
    run = materialize('error-summary-base', _dir(tmp_path / 'b'))
    (run / 'summary.legacy.json').write_text('{}', encoding='utf-8')
    before = _files(run)
    with pytest.raises(FileExistsError, match='not this legacy summary'):
        RunDirectory.open(run)
    assert _files(run) == before


def _resume(run, fail=False):
    import contextlib
    from unittest import mock
    import execution_organization as bridge
    from interrupt_flows import _common_mocks
    from run_layout import RunDirectory
    with contextlib.ExitStack() as stack:
        _common_mocks(stack, 'fixed', 'success', 0)
        if fail:
            stack.enter_context(mock.patch.object(bridge, 'execute_followups', mock.Mock(side_effect=RuntimeError)))
        return bridge.resume_organization(RunDirectory.open(run), object())


def test_resume_continues_the_legacy_checkpoint_through_a_new_attempt(tmp_path):
    from stage_artifacts import load_manifest, load_organization_attempt
    run = materialize('error-summary-first-pass', tmp_path)
    checkpoint = (run / 'organization.json').read_bytes()
    with pytest.raises(RuntimeError):
        _resume(run, fail=True)  # attempt 1 committed as working, follow-up raised
    assert load_organization_attempt(run / 'organization.1.json').resumed_from == 'organization.json'
    _resume(run)  # attempt 2 resumes attempt 1, which sealed its own first-pass preparation
    manifest = load_manifest(run / 'summary.json')
    assert load_organization_attempt(run / 'organization.2.json').resumed_from == 'organization.1.json'
    assert manifest.material.preparation == 'organization.2.followup.preparation.json'
    assert (run / 'organization.json').read_bytes() == checkpoint  # the legacy checkpoint is never written
    assert _read(run / 'summary.json') == RECORDS['F']


@pytest.mark.parametrize('change,message', [
    (lambda o, p: o.pop('schema_version') and o.update(initial_groups=[]), 'cannot be resumed'),  # unversioned
    (lambda o, p: o.update(status='running'), 'no finished first pass'),
    (lambda o, p: p['source_records'].clear(), 'not organized from the base execution'),
])
def test_resume_refuses_a_legacy_checkpoint_it_cannot_continue(tmp_path, change, message):
    run = materialize('error-summary-first-pass', tmp_path)
    organization, preparation = (json.loads((run / n).read_text(encoding='utf-8'))
                                 for n in ('organization.json', 'organization.preparation.json'))
    change(organization, preparation)
    for name, document in (('organization.json', organization), ('organization.preparation.json', preparation)):
        (run / name).write_text(json.dumps(document), encoding='utf-8')
    with pytest.raises(ValueError, match=message):
        _resume(run)
    assert not list(run.glob('organization.1*'))

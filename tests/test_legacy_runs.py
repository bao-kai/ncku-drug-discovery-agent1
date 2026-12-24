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

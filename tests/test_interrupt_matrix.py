"""Legacy writers still in product after layout 1.1 (Q2 b), hard-stopped at any file write: HEAD's Agent 2 reads what
6206aad's read.

Rows `flow-clock[-pmid]`: interrupt_flows.FLOWS x follow-up clock (x PMID tool behaviour, default success) x hard stop
after write k of the flow's legacy writer, files written by HEAD's writer and as 6206aad's writer wrote them
(interrupt_flows.as_main_wrote). Each row's setup is the S0 fixture 861c5a1's run_query left for it (test_legacy_runs).
EXPECTED = 6206aad's Agent2MaterialReader on each state, run in a 6206aad checkout on states its own writer produced
and on HEAD-written states (identical outcomes): B = base pair, 1 record (ids digest 939d0bc7); F = follow-up pair,
2 records (5b7d6ed5); P = no preparation (source-only partial); E = rejected. Character k of a row = stop after write
k. A ticking row reuses its fixed-clock seed, except d-ticking-timeout and d-ticking-not_found (seeds written with the
ticking clock); the clock acts on the legacy writer's follow-up, continuing from 1 s past the seed's latest follow-up
timestamp (interrupt_flows.seed_ticks), as 861c5a1's one-process setup + writer did. Layout 1.1 writers (run_query, organize-evidence --run, resume_organization,
execute-plan --run): test_run_interrupts.
"""
import pytest

from interrupt_flows import FLOWS, as_main_wrote, followup_times, generate, outcome
from test_legacy_runs import materialize

OUTCOMES = {'B': '1:939d0bc7', 'F': '2:5b7d6ed5', 'P': 'partial', 'E': 'error'}
EXPECTED = {
    'a-fixed': 'BBBBBBBBBBBB',
    'a-ticking': 'BBBBBBBBBBBB',
    'b-fixed': 'BBBBBBB',
    'b-ticking': 'BBBBBBB',
    'c-fixed': 'FFFFFFFFFFFF',
    'c-ticking': 'FFFFFEEFFFFF',
    'd-fixed': 'FFFFFFF',
    'd-ticking': 'FEEFFFF',
    # Same PMID failure on both attempts: the retry rewrites the follow-up execution with new timestamps only.
    'd-ticking-timeout': 'BBBBB',
    'd-ticking-not_found': 'BBBBB',
}
CELLS = [(row, k) for row, codes in EXPECTED.items() for k in range(len(codes))]


def test_each_row_covers_every_write_of_its_last_phase(tmp_path):
    for row, codes in EXPECTED.items():
        flow, clock, *pmid = row.split('-')
        (tmp_path / row).mkdir()
        assert generate(flow, clock, None, tmp_path / row, *pmid) == len(codes) - 1, row
        if clock == 'ticking':  # the writer continues its seed's clock: its follow-up call is later than the seed's
            (tmp_path / f'{row}-seed').mkdir()
            seed = materialize(FLOWS[flow][0][pmid[0] if pmid else 'success'], tmp_path / f'{row}-seed')
            written = followup_times(tmp_path / row / 'run')
            assert written and max(followup_times(seed), default='') < min(written), row


@pytest.mark.parametrize('row,k', CELLS, ids=[f'{row}-{k}' for row, k in CELLS])
def test_head_reads_what_6206aad_read_after_a_hard_stop(tmp_path, row, k):
    flow, clock, *pmid = row.split('-')
    generate(flow, clock, k, tmp_path, *pmid)
    expected = OUTCOMES[EXPECTED[row][k]]
    assert outcome(tmp_path / 'run' / 'summary.json') == expected
    as_main_wrote(tmp_path / 'run')
    assert outcome(tmp_path / 'run' / 'summary.json') == expected

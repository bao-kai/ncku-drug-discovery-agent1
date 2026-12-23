"""Opt-in selection audits through prepare_execution, verify_execution_preparation and Agent2MaterialReader."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from agent2_material import Agent2MaterialReader
from evidence_models import resolve_json_pointer
from execution_organization import prepare_execution, verify_execution_preparation
from filter_assessment import selection_audits
from test_agent2_complete_evidence import NIM, runner
from test_agent2_material import _edit, _prep_path, persist_material_run
from test_selection_audit import native_run


def stored(result):
    """Executor contract (synthesised): result.selection_audit = the step's filter_audit / ranking_audit output."""
    run = deepcopy(result)
    index = {s['step_id']: i for i, s in enumerate(run['steps'])}
    for entry in selection_audits(result):
        run['steps'][index[entry['step_id']]]['result']['selection_audit'] = deepcopy(entry['audit'])
    return run


def audit_results(view):
    return [r for r in view['context']['python_results'] if r['reference_id'].startswith('python:selection_audit:')]


def test_ledger_is_compact_verified_and_rows_stay_in_the_execution(monkeypatch):
    run = stored(native_run(monkeypatch, rank=True))
    p = prepare_execution(run)
    ledger = {e['step_id']: e for e in p.query_context['selection_audits']}
    f, r = ledger['filter'], ledger['rank']
    assert f['state'] == r['state'] == 'audited' and f['stored_audit'] == r['stored_audit'] == 'verified'
    # Fixture: A .7/pocket true, B .9/unknown, C .69, Z .7/true against >= .7 AND pocket.
    assert (f['input_count'], f['included_count'], f['excluded_count'], f['undetermined_count']) == (4, 2, 1, 1)
    assert r['row_count'] == 4 and r['method'] == 'rank_order_audit_v1'
    assert resolve_json_pointer(run, f['audit_pointer']) is run['steps'][3]['result']['selection_audit']
    context = json.dumps(p.query_context)
    assert '"value_sources"' not in context  # no per-row audit data in the context every model packet receives
    assert '"row_source"' not in context
    assert all('selection_audit' not in e['result'] for e in p.query_context['executed_filters'])
    assert all('"value_sources"' not in m.model_dump_json() for m in p.model_inputs)
    assert verify_execution_preparation(p, run)['status'] == 'passed'


def test_legacy_run_without_the_key_keeps_the_old_preparation(monkeypatch):
    run = native_run(monkeypatch, rank=True)
    p = prepare_execution(run)
    assert 'selection_audits' not in p.query_context
    assert [e['result'] for e in p.query_context['executed_filters']] == [run['steps'][3]['result']]
    with_key = prepare_execution(stored(run))
    with_key.query_context.pop('selection_audits')
    # Only the ledger is added (model inputs carry it, recomputed): every other field is the legacy copy.
    def rest(prep):
        return {k: v for k, v in json.loads(prep.model_dump_json()).items() if k not in ('model_inputs', 'generated_at')}
    assert rest(with_key) == rest(p)


def test_tampered_stored_audit_is_an_error_entry_never_counts(monkeypatch):
    run = stored(native_run(monkeypatch))
    run['steps'][3]['result']['selection_audit']['rows'][1]['selection'] = 'included'
    (entry,) = prepare_execution(run).query_context['selection_audits']
    assert entry['state'] == 'evaluation_error' and 'audit_pointer' not in entry and 'included_count' not in entry


def test_edited_ledger_copy_is_rejected(monkeypatch):
    run = stored(native_run(monkeypatch))
    p = prepare_execution(run)
    p.query_context['selection_audits'][0]['included_count'] = 4
    with pytest.raises(ValueError, match='Selection audit ledger'):
        verify_execution_preparation(p, run)
    p.query_context.pop('selection_audits')
    with pytest.raises(ValueError, match='Selection audit ledger'):
        verify_execution_preparation(p, run)


@pytest.fixture
def audited_run(monkeypatch, tmp_path):
    return persist_material_run(stored(native_run(monkeypatch, rank=True)), tmp_path)


def test_saved_run_reads_back_scoped_rows_with_resolvable_pointers(audited_run):
    view = Agent2MaterialReader(audited_run).select(target_id='A')
    results = {r['result']['method']: r for r in audit_results(view)}
    assert set(results) == {'filter_predicate_audit_v1', 'rank_order_audit_v1'}
    assert {row['target_id'] for r in results.values() for row in r['result']['rows']} == {'A'}  # other targets withheld
    execution = json.loads(Path(view['material_delivery']['execution_file']).read_text(encoding='utf8'))
    for r in results.values():
        ref = view['references'][r['reference_id']]
        assert [resolve_json_pointer(execution, q) for q in ref['row_pointers']] == r['result']['rows']
        assert r['result']['rows'][0]['row_source']['call_id'] in {c['call_id'] for c in execution['calls']}
    rank = results['rank_order_audit_v1']['result']
    assert rank['row_count'] == 4 and [row['position'] for row in rank['rows']] == [2]  # full-order position kept
    whole = audit_results(Agent2MaterialReader(audited_run).select())
    assert {len(r['result']['rows']) for r in whole} == {4}


def test_scoped_card_cites_full_order_index(audited_run, tmp_path):
    workflow = runner(NIM())
    workflow.run_saved(audited_run, tmp_path / 'cards-run', target_id='A')
    card, = [c for c in workflow.cards.values() if c['anchors'].get('method') == 'rank_order_audit_v1']
    entry, = card['native_entries']
    assert entry['pointer'].endswith('/rows/1')
    execution = json.loads(Path(card['reference']['execution_file']).read_text(encoding='utf8'))
    assert resolve_json_pointer(execution, entry['pointer']) == entry['value']


def test_forged_saved_ledger_is_rejected_by_the_reader(audited_run):
    _edit(_prep_path(audited_run), lambda d: d['query_context']['selection_audits'][0].update(included_count=4))
    with pytest.raises(ValueError, match='selection_audits'):
        Agent2MaterialReader(audited_run)


def test_omitted_saved_ledger_is_rejected_by_the_reader(audited_run):
    _edit(_prep_path(audited_run), lambda d: d['query_context'].pop('selection_audits'))
    with pytest.raises(ValueError, match='selection_audits'):
        Agent2MaterialReader(audited_run)


def test_tampered_execution_serves_status_only(monkeypatch, tmp_path):
    run = stored(native_run(monkeypatch))
    run['steps'][3]['result']['selection_audit']['rows'][0]['predicates'][0]['actual_value'] = 0.99
    (result,) = audit_results(Agent2MaterialReader(persist_material_run(run, tmp_path)).select(target_id='A'))
    assert result['result']['state'] == 'evaluation_error' and 'rows' not in result['result']
    assert 'row_pointers' not in result['result'] and 'not a valid audit' in \
        Agent2MaterialReader(persist_material_run(run, tmp_path)).select(target_id='A')['references'][result['reference_id']]['validation_scope']


def test_legacy_saved_run_has_no_audit_results(monkeypatch, tmp_path):
    view = Agent2MaterialReader(persist_material_run(native_run(monkeypatch, rank=True), tmp_path)).select()
    assert audit_results(view) == []

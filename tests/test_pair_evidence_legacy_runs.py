"""Saved 26.09 pair-evidence runs (cursor contract) still re-verify and organize.

Fixtures tests/fixtures/pair_evidence_2609/<case>.json: execution reports written by the cursor-paged executor
(f32553b) through tests/test_pair_evidence.py's fake server, calls rewritten to a saved 26.09 call's shape (legacy
source_url, no data_release / api_contract). Cases 2-3 were written with evidence page size 2, not the 500 of real
26.09 runs: the legacy verifier's own page size is patched to 2 for them.
"""
import json
from pathlib import Path

import pytest

import execution_coverage
import operation_registry
import query_opentargets as ot
from execution_coverage import EditedCopyError, native_pages
from execution_organization import prepare_execution

FIXTURES = Path(__file__).parent / 'fixtures' / 'pair_evidence_2609'
LEGACY_URL = 'https://api.platform.opentargets.org/api/v4/graphql'
PAGE_SIZE = {'bounded_default_direct': None, 'complete_two_datasources_indirect': 2, 'failed_second_page': 2}


def load(monkeypatch, case):
    if PAGE_SIZE[case]:
        monkeypatch.setattr(execution_coverage, 'LEGACY_EVIDENCE_PAGE_SIZE', PAGE_SIZE[case])
    return json.loads((FIXTURES / f'{case}.json').read_text(encoding='utf-8'))


def relations(pages):
    return {ref: None if page is None else [(r['record_id'], r['relation']) for r in page['records']]
            for ref, page in pages.items()}


@pytest.mark.parametrize('case', sorted(PAGE_SIZE))
def test_fixture_is_a_saved_legacy_run(monkeypatch, case):
    report = load(monkeypatch, case)
    calls = [c for c in report['calls'] if c['source'] == 'open_targets']
    assert {c['source_url'] for c in calls} == {LEGACY_URL}
    assert not any('api_contract' in c or 'data_release' in c for c in calls)
    assert all('cursor' in c['arguments']['variables'] for c in calls if c['step_id'] == 'ev')


def test_bounded_default_run_verifies_its_25_direct_rows(monkeypatch):
    report = load(monkeypatch, 'bounded_default_direct')
    pages = native_pages(report)
    assert relations(pages) == {'ev:call_3': [(f'chembl-{i}', 'direct') for i in range(25)]}
    assert pages['ev:call_3']['truncated'] is True
    assert len(prepare_execution(report).source_records) == 25


def test_complete_cursor_pages_verify_with_relation_labels(monkeypatch):
    report = load(monkeypatch, 'complete_two_datasources_indirect')
    assert relations(native_pages(report)) == {
        'ev:call_3': [('eva-0', 'direct'), ('eva-1', 'direct')],
        'ev:call_4': [('eva-2', 'direct'), ('eva-child-0', 'indirect')],
        'ev:call_5': [('eva-nodisease-0', 'undetermined')],
        'ev:call_6': [('chembl-0', 'direct')]}
    assert len(prepare_execution(report).source_records) == 6


def test_failed_run_keeps_its_fetched_page_only(monkeypatch):
    report = load(monkeypatch, 'failed_second_page')
    assert relations(native_pages(report)) == {'ev:call_3': [('chembl-0', 'direct'), ('chembl-1', 'direct')],
                                               'ev:call_4': None}
    assert len(prepare_execution(report).source_records) == 2


@pytest.mark.parametrize('case', sorted(PAGE_SIZE))
def test_legacy_replay_ignores_the_current_registry_page_size(monkeypatch, case):
    report = load(monkeypatch, case)
    expected = native_pages(report)
    monkeypatch.setattr(operation_registry, 'OPEN_TARGETS_PAGE_SIZE', 7)
    assert native_pages(report) == expected


def test_saved_plan_keeps_a_required_field_the_release_retired():
    spec = {'operation': 'retrieve_datasource_evidence',
            'collection': {'scope': 'bounded', 'limit': 25, 'required_fields': ['/id', '/pubMedCentralIds', '/unknown']}}
    assert operation_registry.plan_required_fields(spec, 'open_targets') == (
        ['/id', '/pubMedCentralIds'], 'Plan_collection_required_fields')
    capability = operation_registry.collection_capability('retrieve_datasource_evidence', 'open_targets')
    assert '/pubMedCentralIds' not in capability.fields  # a new Plan still may not require it


def test_edited_legacy_copy_is_still_detected(monkeypatch):
    report = load(monkeypatch, 'complete_two_datasources_indirect')
    step = next(s for s in report['steps'] if s['step_id'] == 'ev')
    step['result']['evidence_collections'][0]['pages'][0]['rows_used'] = 1
    with pytest.raises(EditedCopyError):
        native_pages(report)


@pytest.mark.parametrize('marker', [
    lambda c: c.update(source_url=ot.ENDPOINT),
    lambda c: c.update(data_release=ot.DATA_RELEASE),
    lambda c: c.update(api_contract='opentargets/platform-api v26.09'),
    lambda c: c['raw_response'].update(meta={'dataVersion': {'year': '26', 'month': '12', 'revision': ''},
                                             'dataNamespace': ot.DATA_NAMESPACE}),
    lambda c: c['arguments'].update(query=ot.PAIR_EVIDENCE_QUERY),
], ids=['endpoint', 'release', 'unknown-contract', 'meta', 'query'])
def test_legacy_call_carrying_a_later_contract_marker_is_refused(monkeypatch, marker):
    report = load(monkeypatch, 'complete_two_datasources_indirect')
    marker(next(c for c in report['calls'] if c['call_id'] == 'ev:call_4'))
    with pytest.raises(EditedCopyError, match='no single verifiable contract'):
        native_pages(report)

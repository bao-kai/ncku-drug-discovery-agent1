import json
from pathlib import Path
from unittest.mock import patch

import pytest

import query_opentargets as ot
from query_opentargets import EntityResolutionError, resolve_entity


@patch("query_opentargets._graphql")
@patch("query_opentargets.search_entity_candidates")
def test_ambiguous_disease_requires_explicit_id(search, graphql):
    search.return_value = [
        {"id": "MONDO_0005192", "name": "exocrine pancreatic carcinoma"},
        {"id": "EFO_OTHER", "name": "pancreatic neoplasm"},
    ]
    graphql.side_effect = lambda query, variables: {'disease': {
        'id': variables['efoId'], 'name': 'Nonmatching disease', 'synonyms': []}}
    try:
        resolve_entity("pancreatic cancer", "disease")
    except EntityResolutionError as exc:
        assert len(exc.candidates) == 2
    else:
        raise AssertionError("Ambiguous disease was selected automatically")


@patch("query_opentargets.search_entity_candidates")
def test_exact_target_name_can_resolve(search):
    search.return_value = [
        {"id": "ENSG00000133703", "name": "KRAS"},
        {"id": "OTHER", "name": "KRAS-related protein"},
    ]
    result = resolve_entity("KRAS", "target")
    assert result["id"] == "ENSG00000133703"
    assert result["symbol"] == "KRAS"


# --- 26.12 responses (tests/fixtures/opentargets_2612/identity.json, probe 03) through the real ot._graphql ---------

def _identity_response(**data):
    probe = json.loads((Path(__file__).parent / 'fixtures/opentargets_2612/identity.json').read_text(encoding='utf-8'))
    native = probe['response']['data']
    return {'data': {'meta': native['meta'], **{k: native[v] for k, v in data.items()}}}


def _serve(monkeypatch, payload):
    class Response:
        status_code, text = 200, ''
        def json(self):
            return payload
        def raise_for_status(self):
            pass
    monkeypatch.setattr(ot, 'request', lambda *args, **kwargs: Response())


def test_disease_and_target_ids_resolve_on_the_pinned_release(monkeypatch):
    _serve(monkeypatch, _identity_response(disease='disease'))
    assert resolve_entity('ignored', 'disease', 'MONDO_0004975') == {
        'id': 'MONDO_0004975', 'name': 'Alzheimer disease', 'symbol': ''}
    _serve(monkeypatch, _identity_response(target='target'))
    assert resolve_entity('ignored', 'target', 'ENSG00000142192') == {
        'id': 'ENSG00000142192', 'name': 'amyloid beta precursor protein', 'symbol': 'APP'}


def test_missing_id_is_not_found_on_the_pinned_release(monkeypatch):
    _serve(monkeypatch, _identity_response(disease='missingDisease'))
    with pytest.raises(ot.OpenTargetsError, match='Disease ID not found: MONDO_9999999'):
        resolve_entity('ignored', 'disease', 'MONDO_9999999')


def test_identity_from_another_release_is_refused(monkeypatch):
    payload = _identity_response(disease='disease')
    payload['data']['meta'] = {**payload['data']['meta'], 'dataNamespace': 'platform2703'}
    _serve(monkeypatch, payload)
    with pytest.raises(ot.OpenTargetsError, match='data release mismatch'):
        resolve_entity('ignored', 'disease', 'MONDO_0004975')

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

import query_opentargets as ot
from query_opentargets import (
    DISEASE_TARGET_PAIR_QUERY,
    get_disease_target_evidence,
    get_datasource_evidence_records,
)

FIXTURES = Path(__file__).parent / 'fixtures' / 'opentargets_2612'
AD, APP = 'MONDO_0004975', 'ENSG00000142192'


def _probe(name):
    return json.loads((FIXTURES / f'{name}.json').read_text(encoding='utf-8'))


class _Response:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


def _serve_pages(monkeypatch, count=None, rows=None, edit=None):
    """Page-aware fake of the 26.12 server over probe 07 (AD/APP clinical_precedence, count 137, 2 recorded rows).

    Serves rows[index*size:(index+1)*size] of `rows` (default: the 2 recorded rows) with `count` (default: the recorded
    137); `edit(page_index, data)` alters a served page. Returns the sent (query, variables) list."""
    probe = _probe('evidences_pair_full_rows')['response']
    recorded = probe['data']['disease']['evidences']
    rows = recorded['rows'] if rows is None else rows
    count = recorded['count'] if count is None else count
    sent = []

    def request(method, verb, url, audit=None, **kwargs):
        query, variables = kwargs['json']['query'], kwargs['json']['variables']
        sent.append((query, variables))
        index, size = variables['pageIndex'], variables['pageSize']
        data = json.loads(json.dumps(probe['data']))
        data['disease']['evidences'] = {'count': count, 'rows': json.loads(json.dumps(rows[index * size:(index + 1) * size]))}
        if edit:
            edit(index, data)
        return _Response({'data': data})
    monkeypatch.setattr(ot, 'request', request)
    return sent


def test_clinical_precedence_records_page_the_pinned_query_and_keep_count_and_size_estimate(monkeypatch):
    # Recorded 26.12 rows (probe 07): bounded at 2 of 137 -> one page of 2, truncated, scope count kept.
    sent = _serve_pages(monkeypatch)
    result = get_datasource_evidence_records(AD, APP, 'clinical_precedence', max_records=2)
    assert sent == [(ot.PAIR_EVIDENCE_QUERY, {'efoId': AD, 'ensemblId': APP, 'datasourceIds': ['clinical_precedence'],
                                              'pageIndex': 0, 'pageSize': 2})]
    assert set(result) == {'datasource_id', 'total_evidence_count', 'fetched_evidence_count', 'truncated',
                           'estimated_complete_size_bytes', 'evidence_fields', 'collection_warnings', 'records'}
    assert (result['total_evidence_count'], result['fetched_evidence_count'], result['truncated']) == (137, 2, True)
    assert result['estimated_complete_size_bytes'] > 0
    assert result['collection_warnings'] == []
    first = result['records'][0]
    # Fields the legacy consumers read (expert_review, evidence_preparation) exist on 26.12 rows.
    assert (first['clinicalStage'], first['drugFromSource'], first['clinicalReportId']) == ('PHASE_4', 'lecanemab',
                                                                                           'nct07604896')
    assert first['disease'] == {'id': AD, 'name': 'Alzheimer disease'}
    fields = result['evidence_fields']
    assert {'id', 'clinicalStage', 'drugFromSource', 'disease', 'drug', 'urls'} <= set(fields)
    assert not {'name', 'approvedSymbol', 'niceName', 'pubMedCentralIds'} & set(fields)  # top level only


def test_clinical_precedence_records_page_by_page_number_to_the_native_count(monkeypatch):
    # Synthetic count: the 2 recorded rows as a whole collection (count 2), page size 1 -> 2 pages, complete.
    monkeypatch.setattr(ot, 'LEGACY_TOOL_PAGE_SIZE', 1)
    sent = _serve_pages(monkeypatch, count=2)
    result = get_datasource_evidence_records(AD, APP, 'clinical_precedence')
    assert [v['pageIndex'] for _, v in sent] == [0, 1] and {v['pageSize'] for _, v in sent} == {1}
    assert (result['total_evidence_count'], result['fetched_evidence_count'], result['truncated']) == (2, 2, False)
    assert [r['id'] for r in result['records']] == [r['id'] for r in
                                                    _probe('evidences_pair_full_rows')['response']['data']['disease'][
                                                        'evidences']['rows']]


def test_bounded_limit_inside_a_page_returns_only_the_limit(monkeypatch):
    # Synthetic: the 2 recorded rows + 2 copies with new ids (count 4), page size 2, limit 3 -> the second page is
    # checked whole but only its first row is returned.
    recorded = _probe('evidences_pair_full_rows')['response']['data']['disease']['evidences']['rows']
    rows = recorded + [dict(row, id=row['id'] + '-copy') for row in recorded]
    monkeypatch.setattr(ot, 'LEGACY_TOOL_PAGE_SIZE', 2)
    sent = _serve_pages(monkeypatch, count=4, rows=rows)
    result = get_datasource_evidence_records(AD, APP, 'clinical_precedence', max_records=3)
    assert [v['pageIndex'] for _, v in sent] == [0, 1]
    assert [r['id'] for r in result['records']] == [r['id'] for r in rows[:3]]
    assert (result['fetched_evidence_count'], result['truncated']) == (3, True)


def _second(edit):
    return lambda index, data: edit(data) if index == 1 else None


# Synthetic edits of the recorded rows/pages; page size 1 over the 2 recorded rows (count 2) unless stated.
@pytest.mark.parametrize('edit, error', [
    (lambda i, d: d['disease'].update(id='MONDO_OTHER'), "disease identity mismatch ('MONDO_OTHER')"),
    (lambda i, d: d.update(disease=None), 'disease identity mismatch (None)'),
    (lambda i, d: d['disease']['evidences']['rows'][0].update(id=''), 'row without native id'),
    (lambda i, d: d['disease']['evidences']['rows'][0].pop('id'), 'row without native id'),
    (lambda i, d: d['disease']['evidences']['rows'][0]['target'].update(id='ENSG_OTHER'), 'row target identity mismatch'),
    (lambda i, d: d['disease']['evidences']['rows'][0].update(datasourceId='eva'), "row datasource 'eva' outside"),
    (lambda i, d: d['disease']['evidences'].update(rows='x'), 'Invalid evidences page'),
    (lambda i, d: d['disease']['evidences'].update(count=None), 'Invalid evidences page'),
    (lambda i, d: d['disease'].pop('evidences'), 'Invalid evidences page'),
    (_second(lambda d: d['disease']['evidences'].update(count=3)), 'evidences count changed during pagination: 2 -> 3'),
    (_second(lambda d: d['disease']['evidences']['rows'][0].update(
        id=_probe('evidences_pair_full_rows')['response']['data']['disease']['evidences']['rows'][0]['id'])),
     'Repeated row'),
    (_second(lambda d: d['disease']['evidences'].update(rows=[])), 'page returned no rows before the native count'),
])
def test_contradicting_page_or_row_fails_closed(monkeypatch, edit, error):
    monkeypatch.setattr(ot, 'LEGACY_TOOL_PAGE_SIZE', 1)
    _serve_pages(monkeypatch, count=2, edit=edit)
    with pytest.raises(ot.OpenTargetsError, match=re.escape(error)):
        get_datasource_evidence_records(AD, APP, 'clinical_precedence')


def test_rows_past_the_count_and_short_page_fail_closed(monkeypatch):
    monkeypatch.setattr(ot, 'LEGACY_TOOL_PAGE_SIZE', 2)
    _serve_pages(monkeypatch, count=1)  # synthetic: 2 rows served under count 1
    with pytest.raises(ot.OpenTargetsError, match='evidences rows exceed the native count'):
        get_datasource_evidence_records(AD, APP, 'clinical_precedence')
    _serve_pages(monkeypatch, count=3)  # synthetic: count 3, 2 rows, then a short page claims more
    with pytest.raises(ot.OpenTargetsError, match='page returned no rows before the native count'):
        get_datasource_evidence_records(AD, APP, 'clinical_precedence')
    monkeypatch.setattr(ot, 'LEGACY_TOOL_PAGE_SIZE', 3)
    _serve_pages(monkeypatch, count=5)  # synthetic: short page (2 of size 3) before the count
    with pytest.raises(ot.OpenTargetsError, match='evidences short page before the native count'):
        get_datasource_evidence_records(AD, APP, 'clinical_precedence')


@pytest.mark.parametrize('page', [[{'id': 'e1'}], 'rows'])
def test_page_that_is_not_an_object_raises_the_pager_error(page):
    with pytest.raises(ot.OpenTargetsError, match='Invalid evidences page'):
        ot.check_page('evidences', page, 500, None)


def test_unknown_datasource_is_refused_before_any_call(monkeypatch):
    sent = _serve_pages(monkeypatch)
    with pytest.raises(ValueError, match="datasource 'ot_crispr_validation'"):
        get_datasource_evidence_records(AD, APP, 'ot_crispr_validation')
    assert sent == []


def test_source_query_size_failure_propagates_explicitly(monkeypatch):
    # Probe 14: AD/APP all-datasource scope fails on the source with Code 62 (recorded error response).
    payload = _probe('evidences_unfiltered_alone')['response']
    monkeypatch.setattr(ot, 'request', lambda *a, **k: _Response(payload))
    with pytest.raises(ot.OpenTargetsQuerySizeError, match='Max query size exceeded'):
        get_datasource_evidence_records(AD, APP, 'europepmc')


def test_pair_output_states_the_evidence_scope(monkeypatch):
    pair = json.loads(json.dumps(_probe('evidences_pair_full_rows')['response']['data']))
    pair['disease'] = {'id': AD, 'name': 'Alzheimer disease', 'associatedTargets': {'count': 1, 'rows': [{
        'target': {'id': APP, 'approvedSymbol': 'APP', 'approvedName': 'amyloid beta precursor protein'},
        'score': 0.8, 'datasourceScores': [{'id': 'clinical_precedence', 'score': 0.9}]}]}}  # synthetic pair row
    sent = _serve_pages(monkeypatch)
    inner = ot.request

    def request(method, verb, url, audit=None, **kwargs):
        if kwargs['json']['query'] == DISEASE_TARGET_PAIR_QUERY:
            return _Response({'data': pair})
        return inner(method, verb, url, audit=audit, **kwargs)
    monkeypatch.setattr(ot, 'request', request)
    monkeypatch.setattr(ot, '_search', lambda name, entity: {'id': AD if entity == 'disease' else APP, 'name': name})
    result = get_disease_target_evidence('Alzheimer disease', 'APP', max_evidence_records=2)
    [clinical] = result['datasource_evidence']
    assert clinical['aggregated_score'] == 0.9 and clinical['total_evidence_count'] == 137
    assert any('disease and its ontology descendants' in item for item in result['limitations'])
    assert any('truncated at 2 records' in item for item in result['limitations'])
    assert len(sent) == 1


@patch("query_opentargets._graphql")
@patch("query_opentargets._search")
def test_pai1_pair_query_uses_verified_ids_instead_of_top_100(search, graphql):
    search.side_effect = [
        {"id": "MONDO_0005192", "name": "exocrine pancreatic carcinoma"},
        {"id": "ENSG00000106366", "name": "PAI-1"},
    ]
    graphql.return_value = {
        "disease": {
            "id": "MONDO_0005192",
            "name": "exocrine pancreatic carcinoma",
            "associatedTargets": {
                "count": 1,
                "rows": [
                    {
                        "target": {
                            "id": "ENSG00000106366",
                            "approvedSymbol": "SERPINE1",
                            "approvedName": "serpin family E member 1",
                        },
                        "score": 0.09136039591803091,
                        "datasourceScores": [
                            {"id": "europepmc", "score": 0.7399592256178349}
                        ],
                    }
                ],
            },
        }
    }

    result = get_disease_target_evidence("Pancreatic cancer", "PAI-1")

    graphql.assert_called_once_with(
        DISEASE_TARGET_PAIR_QUERY,
        {"efoId": "MONDO_0005192", "ensemblId": "ENSG00000106366"},
    )
    assert result["target_symbol"] == "SERPINE1"
    assert result["overall_association_score"] == 0.09136039591803091
    assert result["datasource_scores"][0]["datasource_id"] == "europepmc"
    assert result["fetched_target_count"] == 1
    assert result["rank_within_fetched_targets"] is None
    assert "exact pair" in result["limitations"][0]

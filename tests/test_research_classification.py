"""Organizer research-content classification: model labels, Python-verified quotes, legacy mode for ablation."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

import research_classification as rc
from evidence_models import EvidencePreparation, record_field_inventory, record_scalar_counts
from evidence_organizer import assemble_organizer_selection, run_prepared_group
from evidence_preparation import selection_input
from evidence_verification import verify_evidence_result
from organizer_wire import decode_selected_references, prepare_selection_request

RUN = 'run-rc'
TITLE = 'KRAS G12D mutation drives tumour growth in mice'
ABSTRACT = 'We sequenced 40 tumours and  measured RNA expression in each sample.'
RAWS = [
    dict(id='111', source='MED', pmid='111', title=TITLE, abstractText=ABSTRACT,
         pubTypeList=dict(pubType=['research-article', 'Journal Article'])),
    dict(id='222', source='MED', pmid='222', title='Inhibitors of KRAS: a narrative review',
         pubTypeList=dict(pubType=['review'])),
    dict(id='333', source='MED', pmid='333'),
]


def preparation(setting=...):
    records = [dict(snapshot_id=f's{i}', source='europe_pmc', record_id=raw['pmid'], source_run_id=RUN,
                    source_url=f'https://example.org/{raw["pmid"]}', retrieved_at='2026-12-01T00:00:00Z', raw_record=raw,
                    execution_origin=dict(run_id=RUN, call_id='c1', json_pointer=f'/result/records/{i}'))
               for i, raw in enumerate(RAWS)]
    context = dict(manifest={'entities': []},
                   execution_calls=[dict(call_id='c1', source='europe_pmc', tool='search', arguments=dict(query='KRAS mutation'))])
    if setting is not ...:
        context[rc.SETTING] = setting
    p = EvidencePreparation.model_validate(dict(
        model_input_contract='references_v1', research_question='KRAS 有哪些研究證據？', source_run_id=RUN,
        source_records=records, source_collections=[], query_context=context, source_field_claims=[],
        collection_review_flags=[], supplemental_requests=[], model_inputs=[], limitations=[],
        groups=[dict(group_id='g1', source='europe_pmc', datasource_id=None, disease_id='', target_id='',
                     drug_name_key=None, drug_name_variants=[], snapshot_ids=['s0', 's1', 's2'],
                     context_snapshot_ids=[], record_count=3, field_inventory={})]))
    p.groups[0].field_inventory = record_field_inventory(p.source_records, set())
    p.groups[0].scalar_value_counts = record_scalar_counts(p.source_records)
    return p


def key(units, sid, pointer):
    return next(k for k, u in units.items() if u['json_pointer'] == pointer and sid in u['snapshot_ids'])


def support(units, sid, pointer, quote):
    return dict(evidence_id=key(units, sid, pointer), quote=quote)


def raw_selection(units, classifications):
    return dict(claims=[dict(question_id='Q1', evidence_ids=[key(units, 's0', '/title')])], review_flags=[],
                research_classifications=classifications)


def assemble(p, classifications):
    model, units = selection_input(p, p.groups[0], p.research_question)
    out = assemble_organizer_selection(raw_selection(units, classifications(units)), p, p.groups[0], units,
                                       research_classification=rc.CONTRACT)
    return out['research_classifications'], units


def test_default_schema_and_prompt_carry_classification_and_ablation_restores_legacy():
    new, _ = selection_input(preparation(), preparation().groups[0], 'q')
    old, _ = selection_input(preparation(None), preparation(None).groups[0], 'q')
    assert 'research_classifications' in new.response_schema['properties'] and rc.PROMPT in new.messages[0]['content']
    assert new.response_schema['$defs']['ResearchClassification']['properties']['record_index']['enum'] == [0, 1, 2]
    assert 'research_classifications' not in old.response_schema['properties']
    assert rc.PROMPT not in old.messages[0]['content'] and 'ResearchClassification' not in old.messages[0]['content']
    # The setting is a run switch, never model input.
    assert rc.SETTING not in old.messages[1]['content']
    with pytest.raises(ValueError, match='Unknown research classification'):
        rc.configured_contract(preparation('v0'))


def test_verified_labels_keep_record_field_quote_and_origin_pointers():
    out, _ = assemble(preparation(), lambda u: [dict(
        record_index=0, study_type='original_research',
        study_type_support=[support(u, 's0', '/abstractText', 'We sequenced 40 tumours and measured RNA expression')],
        evidence_types=[dict(evidence_type='mutation', support=[support(u, 's0', '/title', 'KRAS G12D mutation drives tumour growth')]),
                        dict(evidence_type='rna', support=[support(u, 's0', '/abstractText', 'measured RNA expression')])])])
    first = out[0]
    assert first['data_source'] == dict(record_index=0, snapshot_id='s0', record_id='111', adapter='europe_pmc', datasource_id=None,
                                        source_run_id=RUN, source_url='https://example.org/111', call_id='c1',
                                        origin_pointer='/result/records/0')
    assert first['study_type']['label'] == 'original_research' and first['study_type']['undetermined_reason'] is None
    # Whitespace-normalised verbatim match: the native abstract has a double space.
    assert first['study_type']['support'][0]['quote_pointers'] == ['/abstractText']
    assert first['study_type']['support'][0]['origin_quote_pointers'] == ['/result/records/0/abstractText']
    assert [l['evidence_type'] for l in first['evidence_types']['labels']] == ['mutation', 'rna']
    assert first['rejected_model_labels'] == [] and first['classification_basis'] == 'organizer_model_interpretation'


def test_source_identity_is_distinct_from_call_and_identifiers_are_not_quotes():
    record = preparation().source_records[0]
    record.datasource_id = 'c1'
    assert rc._data_source(0, record)['datasource_id'] is None
    record.raw_record.update(datasourceId='native_source', literature=['111'])
    source = rc._data_source(0, record)
    assert (source['datasource_id'], source['call_id']) == ('native_source', 'c1')
    for pointer in ('/literature', '/literature/0'):
        assert not rc._eligible_leaves(record, {'json_pointer': pointer})


def test_nested_list_quote_resolves_to_leaf_pointer():
    out, _ = assemble(preparation(), lambda u: [dict(
        record_index=1, study_type='review', study_type_support=[support(u, 's1', '/pubTypeList', 'review')],
        evidence_types=[], evidence_types_undetermined_reason='摘要未提供')])
    review = out[1]
    assert review['study_type']['support'][0]['quote_pointers'] == ['/pubTypeList/pubType/0']
    assert review['evidence_types']['undetermined_reason'] == dict(code='model_reported_undetermined', model_text='摘要未提供')


@pytest.mark.parametrize('pointer,quote,sid,reason', [
    ('/source', 'MED', 's0', 'quote_only_in_source_name_or_identifier'),
    ('/title', 'KRAS', 's0', 'quote_only_repeats_search_terms'),
    ('/title', 'KRAS mutations drive growth', 's0', 'quote_not_verbatim_in_cited_field'),
    ('/title', 'narrative review', 's1', 'cited_field_belongs_to_another_record'),
    ('/title', '  ...  ', 's0', 'quote_has_no_text'),
])
def test_unsupported_labels_are_demoted_with_reason(pointer, quote, sid, reason):
    out, _ = assemble(preparation(), lambda u: [dict(
        record_index=0, study_type='original_research', study_type_support=[support(u, sid, pointer, quote)],
        evidence_types=[dict(evidence_type='mutation', support=[support(u, sid, pointer, quote)])])])
    first = out[0]
    assert first['study_type'] == dict(label='undetermined', support=[],
                                       undetermined_reason=dict(code='support_failed_verification', model_text=None))
    assert first['evidence_types']['labels'] == []
    assert first['evidence_types']['undetermined_reason']['code'] == 'support_failed_verification'
    assert {r['reason'] for r in first['rejected_model_labels']} == {reason}


def test_label_without_support_and_support_on_undetermined_are_not_kept():
    out, u = assemble(preparation(), lambda u: [
        dict(record_index=0, study_type='review'),
        dict(record_index=1, study_type='undetermined', study_type_support=[support(u, 's1', '/title', 'narrative review')])])
    assert out[0]['study_type']['undetermined_reason']['code'] == 'model_label_without_support'
    assert out[1]['study_type']['label'] == 'undetermined'
    assert out[1]['rejected_model_labels'][0]['reason'] == 'support_given_for_undetermined'


def test_every_group_record_gets_an_entry_with_python_reason():
    out, _ = assemble(preparation(), lambda u: [])
    assert [e['study_type']['undetermined_reason']['code'] for e in out] == [
        'not_classified_by_model', 'not_classified_by_model', 'no_quotable_native_text_in_packet']
    assert all(e['classification_basis'] == 'python_default_no_model_label' for e in out)
    assert out[2]['evidence_types']['unlabeled_meaning'].startswith('not_established')


@pytest.mark.parametrize('items,message', [
    ([dict(record_index=0, study_type='undetermined'), dict(record_index=0, study_type='undetermined')], 'Duplicate classification'),
    ([dict(record_index=5, study_type='undetermined')], 'outside this packet'),
])
def test_structural_errors_reject_the_response(items, message):
    with pytest.raises(ValueError, match=message):
        assemble(preparation(), lambda u: items)


def test_duplicate_evidence_type_rejected():
    with pytest.raises(ValueError, match='Duplicate evidence type'):
        assemble(preparation(), lambda u: [dict(record_index=0, study_type='undetermined', evidence_types=[
            dict(evidence_type='rna', support=[support(u, 's0', '/abstractText', 'measured RNA expression')])] * 2)])


def test_legacy_assembly_rejects_classification_field():
    p = preparation(None)
    _, units = selection_input(p, p.groups[0], p.research_question)
    with pytest.raises(ValidationError):
        assemble_organizer_selection(raw_selection(units, []), p, p.groups[0], units)


def refs_closed(schema):
    text = json.dumps(schema)
    return all(name in schema['$defs'] for name in
               {part.split('"')[0] for part in text.split('"$ref": "#/$defs/')[1:]})


def stream(text):
    response = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text, reasoning_content=None),
                                                        finish_reason='stop')], usage=None)
    client = Mock()
    client.chat.completions.create.return_value = FakeStream([response])
    return client


class FakeStream:
    def __init__(self, chunks):
        self.chunks, self.close = chunks, Mock()

    def __iter__(self):
        yield from self.chunks


def checks(report):
    return {c['check']: c['status'] for c in report['automated_checks']}


def wire_answer(units):
    title = key(units, 's0', '/title')
    return json.dumps(dict(claims={'Q1': {title: True}}, review_flags={}, content_annotations=[],
        research_classifications=[dict(record_index=0, study_type='original_research',
            study_type_support=[dict(evidence_id=key(units, 's0', '/abstractText'), quote='We sequenced 40 tumours')],
            evidence_types=[dict(evidence_type='mutation', support=[dict(evidence_id=title, quote='G12D mutation')])])]))


def test_organizer_path_classifies_through_wire_and_verification_replays_it():
    p = preparation()
    model, units = selection_input(p, p.groups[0], p.research_question)
    _, wire = prepare_selection_request(model.messages, model.response_schema)
    assert refs_closed(wire) and wire['$defs']['QuotedSupport']['properties']['evidence_id']['$ref'] == '#/$defs/NativeKey'
    assert decode_selected_references(wire_answer(units), wire)['research_classifications'][0]['record_index'] == 0
    result = run_prepared_group(p, 'g1', stream(wire_answer(units)))
    assert result['status'] == 'references_validated' and result['research_classification_contract'] == rc.CONTRACT
    entries = result['structured_output']['research_classifications']
    assert entries[0]['study_type']['label'] == 'original_research'
    assert entries[0]['evidence_types']['labels'][0]['evidence_type'] == 'mutation'
    report = verify_evidence_result(p, result)
    assert checks(report)['source_facts_match'] == 'passed' and checks(report)['response_schema'] == 'passed'
    tampered = json.loads(json.dumps(result))
    tampered['structured_output']['research_classifications'][0]['study_type']['label'] = 'review'
    report = verify_evidence_result(p, tampered)
    assert checks(report)['source_facts_match'] == 'failed'


def test_ablation_run_has_no_classification_and_replays_as_legacy():
    p = preparation(None)
    model, units = selection_input(p, p.groups[0], p.research_question)
    answer = json.dumps(dict(claims={'Q1': {key(units, 's0', '/title'): True}}, review_flags={}, content_annotations=[]))
    result = run_prepared_group(p, 'g1', stream(answer))
    assert result['status'] == 'references_validated' and 'research_classification_contract' not in result
    assert 'research_classifications' not in result['structured_output']
    report = verify_evidence_result(p, result)
    assert checks(report)['source_facts_match'] == 'passed'


def test_execution_organization_path_saves_verified_classifications(monkeypatch, tmp_path):
    import evidence_organizer
    import execution_organization
    from evidence_packet import unpack_input

    paper = {'id': '123', 'source': 'MED', 'title': 'Target evidence', 'abstractText': 'Patients carrying the variant were sequenced.'}
    execution = dict(schema_version='1.0', run_id='run-path', status='completed',
                     manifest={'original_question': 'What source material was collected for KRAS?'},
                     calls=[dict(call_id='papers', step_id='papers', source='europe_pmc', tool='test',
                                 arguments={'query': 'KRAS'}, source_url='https://example.org/papers', status='success',
                                 finished_at='2026-11-08T00:00:00+00:00',
                                 raw_response={'records': [paper], 'total_count': 1, 'truncated': False})],
                     steps=[{'step_id': 'papers', 'status': 'success'}])

    def fake_stream(client, role, messages, response_schema=None):
        assert 'ResearchClassification' in response_schema['$defs']
        catalog = unpack_input(json.loads(messages[1]['content']))['catalog']
        abstract = next(k for k, u in catalog.items() if u['json_pointer'] == '/abstractText')
        return dict(status='response_received', finish_reason='stop', reasoning_text='', response_text=json.dumps(dict(
            claims=[dict(question_id='Q1', evidence_ids=[abstract])], review_flags=[],
            research_classifications=[dict(record_index=0, study_type='original_research',
                study_type_support=[dict(evidence_id=abstract, quote='Patients carrying the variant were sequenced')],
                evidence_types=[dict(evidence_type='clinical', support=[dict(evidence_id=abstract, quote='Patients carrying')])])])))

    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', fake_stream)
    report = execution_organization.organize_execution(execution, object(), tmp_path / 'organized.json')
    group = report['groups'][0]
    assert group['result']['research_classification_contract'] == rc.CONTRACT
    assert group['verification']['status'] != 'failed', group['verification']
    entry = group['result']['structured_output']['research_classifications'][0]
    assert entry['study_type']['label'] == 'original_research'
    assert entry['study_type']['support'][0]['origin_quote_pointers'] == [entry['data_source']['origin_pointer'] + '/abstractText']
    prepared = json.loads((tmp_path / 'organized.preparation.json').read_text(encoding='utf-8'))
    record = next(r for r in prepared['source_records'] if r['snapshot_id'] == entry['data_source']['snapshot_id'])
    assert (entry['data_source']['record_id'], entry['data_source']['call_id']) == (record['record_id'], 'papers')
    saved = json.loads((tmp_path / 'organized.json').read_text(encoding='utf-8'))
    assert saved['groups'][0]['result']['structured_output']['research_classifications'] == [entry]

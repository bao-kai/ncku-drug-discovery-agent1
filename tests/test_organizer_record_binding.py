"""Saved wrong-reference cases: deterministic links, not repaired interpretation."""
from copy import deepcopy
import json
import socket
from pathlib import Path

import pytest
from pydantic import ValidationError
from evidence_models import EvidencePreparation, record_field_inventory, record_scalar_counts
from evidence_preparation import selection_input
from evidence_selection import OrganizerSelection, build_catalog
from evidence_organizer import assemble_organizer_selection
from evidence_verification import verify_evidence_result
from execution_coverage import bind_coverage_selections
import evidence_organizer


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('Saved-case verification must not use the network')
    monkeypatch.setattr(socket.socket,'connect',forbidden)
    monkeypatch.setattr(socket,'create_connection',forbidden)


def saved():
    return json.loads((Path(__file__).parent/'fixtures/organizer_binding_saved_cases.json').read_text(encoding='utf-8'))


def prepared():
    f=saved();records=f['records'];run=f['provenance']['source_run_id']
    collections=[dict(datasource_id=r['datasource_id'],source=r['source'],total_evidence_count=1,
        fetched_evidence_count=1,truncated=True,collection_warnings=['Saved-case excerpt only']) for r in records]
    p=EvidencePreparation.model_validate(dict(model_input_contract='references_v1',research_question=f['research_question'],
        source_run_id=run,source_records=records,source_collections=collections,
        query_context=dict(manifest={'entities':[]},native_target_scopes=f['native_target_scopes'],execution_coverage=f['coverage']),
        source_field_claims=[],collection_review_flags=[],supplemental_requests=[],model_inputs=[],limitations=['Historical excerpt'],
        groups=[dict(group_id=f['provenance']['original_group_id'],source='open_targets',datasource_id=None,disease_id='MONDO_0005184',
            target_id=f['native_target_scopes'][records[0]['snapshot_id']],drug_name_key=None,drug_name_variants=[],
            snapshot_ids=[records[0]['snapshot_id']],context_snapshot_ids=[records[1]['snapshot_id']],record_count=1,field_inventory={})]))
    p.groups[0].field_inventory=record_field_inventory(p.source_records[:1],set())
    p.groups[0].scalar_value_counts=record_scalar_counts(p.source_records[:1])
    model,units=selection_input(p,p.groups[0],p.research_question)
    return f,p,p.groups[0],model,units


def choice(key,interpretation='Model interpretation',scope='gene_level'):
    return dict(claims=[dict(question_id='Q1',evidence_ids=[key])],review_flags=[],content_annotations=[dict(
        evidence_ids=[key],content_types=['other'],subject_scope=scope,interpretation=interpretation)])


def test_saved_pole_wrong_reference_now_binds_actual_kras_record_without_rewriting_text():
    f,p,g,_,units=prepared()
    original=f['scope_error'];sid=original['unit']['snapshot_ids'][0]
    key=next(k for k,u in units.items() if u['snapshot_ids']==[sid] and u['json_pointer']=='/drug')
    raw=choice(key,original['annotation']['interpretation'])
    output=assemble_organizer_selection(raw,p,g,units)
    a=output['content_annotations'][0]
    assert a['source_subject_binding']['native_target_id']=='ENSG00000133703'
    assert a['source_subject_ref']!=original['annotation']['source_subject_ref']
    assert a['interpretation']==original['annotation']['interpretation']  # POLE wording is still a model error.
    assert a['classification_basis']=='organizer_model_interpretation'
    assert a['canonical_isoform_identity_verified'] is False
    assert output['sources'][sid]['execution_origin']==f['records'][0]['execution_origin']
    assert raw==choice(key,original['annotation']['interpretation'])


def test_saved_field_choice_has_its_own_coverage_not_a_second_free_tuple():
    f,p,g,_,units=prepared();bad=f['field_error']['actual_reference']
    selected=bad['field_id'];bound=bind_coverage_selections([selected],f['coverage'])[0]
    assert bound['coverage_id']!=bad['coverage_id']
    assert bound['subject_ref']=='disease:MONDO_0005184'
    assert bound['field_id']==selected and bound['required_pointer'] is None
    correct=f['field_error']['selected_coverage']['field_options'][0]['field_id']
    assert bind_coverage_selections([correct],f['coverage'])[0]['coverage_id']==bad['coverage_id']
    raw=dict(claims=[],review_flags=[dict(question_id='Q1',evidence_ids=[],missing_material='Model gap',coverage_refs=[selected])])
    output=assemble_organizer_selection(raw,p,g,units)
    assert output['review_flags'][0]['coverage_refs']==[{k:v for k,v in bound.items() if v is not None}]


def test_wire_does_not_accept_repeated_entity_or_coverage_tuple():
    _,p,g,model,units=prepared();key=next(k for k,u in units.items() if u['reference_scope']=='raw_record')
    props=model.response_schema['$defs']['OrganizerAnnotation']['properties']
    assert 'entity_ref' not in props and 'source_subject_ref' not in props
    raw=choice(key);raw['content_annotations'][0].update(entity_ref='t',source_subject_ref='s')
    with pytest.raises(ValidationError):OrganizerSelection.model_validate(raw)
    raw=choice(key);raw['review_flags']=[dict(question_id='Q1',evidence_ids=[],missing_material='gap',coverage_refs=[dict(coverage_id='c',source='x')])]
    with pytest.raises(ValidationError):OrganizerSelection.model_validate(raw)


def test_multiple_selected_record_subjects_are_preserved_not_forced_into_one():
    _,p,g,_,units=prepared();keys=[next(k for k,u in units.items() if u['snapshot_ids']==[r.snapshot_id]
        and u['reference_scope']=='raw_record' and u['field_state']=='populated') for r in p.source_records]
    raw=choice(keys[0]);raw['content_annotations'][0]['evidence_ids']=keys
    a=assemble_organizer_selection(raw,p,g,units)['content_annotations'][0]
    assert {b['native_target_id'] for b in a['source_subject_bindings']}==set(p.query_context['native_target_scopes'].values())
    assert 'source_subject_ref' not in a and a['entity_ref'] is None


def test_unknown_subject_stays_unconfirmed_without_name_or_isoform_inference():
    _,p,g,_,units=prepared();p.query_context['native_target_scopes']={}
    key=next(k for k,u in units.items() if u['reference_scope']=='raw_record')
    a=assemble_organizer_selection(choice(key,scope='unconfirmed'),p,g,units)['content_annotations'][0]
    assert a['source_subject_bindings']==[] and a['entity_ref'] is None
    assert a['subject_scope']=='unconfirmed' and not a['canonical_isoform_identity_verified']


def test_invalid_choices_and_metadata_still_rejected():
    _,p,g,_,units=prepared()
    with pytest.raises(ValueError,match='Unknown evidence ID'):assemble_organizer_selection(choice('E0'),p,g,units)
    full=build_catalog(g,{r.snapshot_id:r for r in p.source_records},p.source_collections,p.source_run_id)
    key=next(k for k,u in full.items() if u['reference_scope']!='raw_record')
    assert key not in units
    with pytest.raises(ValueError,match='Unknown evidence ID'):assemble_organizer_selection(choice(key),p,g,units)
    with pytest.raises(ValueError,match='Unknown coverage selection'):bind_coverage_selections(['invented'],p.query_context['execution_coverage'])
    key=next(k for k,u in units.items() if u['reference_scope']=='raw_record' and u['snapshot_ids'])
    with pytest.raises(ValueError,match='isoform'):assemble_organizer_selection(choice(key,scope='source_explicit_isoform'),p,g,units)


def test_new_output_rebuild_detects_tampered_derived_binding(monkeypatch):
    _,p,g,_,units=prepared();key=next(k for k,u in units.items() if u['reference_scope']=='raw_record' and u['snapshot_ids'])
    raw=choice(key)
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',lambda *a,**k:dict(status='response_received',finish_reason='stop',response_text=json.dumps(raw)))
    result=evidence_organizer.run_prepared_group(p,g.group_id,object())
    assert result['status']=='references_validated'
    assert verify_evidence_result(p,result)['status']=='needs_review'
    altered=deepcopy(result);altered['structured_output']['content_annotations'][0]['source_subject_bindings'][0]['native_target_id']='WRONG'
    assert verify_evidence_result(p,altered)['status']=='failed'


def test_seven_saved_singleton_failures_normalize_without_changing_id_or_input():
    fixture=json.loads((Path(__file__).parent/'fixtures/organizer_singleton_coverage_cases.json').read_text(encoding='utf-8'))
    assert len(fixture['cases'])==7
    for case in fixture['cases']:
        raw=dict(claims=[],review_flags=deepcopy(case['review_flags']))
        before=deepcopy(raw)
        selected=OrganizerSelection.model_validate(raw)
        assert raw==before
        for original,bound in zip(raw['review_flags'],selected.review_flags):
            assert bound.coverage_refs==[original['coverage_refs']]
            assert bound.missing_material==original['missing_material']
            assert bind_coverage_selections(bound.coverage_refs,fixture['coverage'])==bind_coverage_selections([original['coverage_refs']],fixture['coverage'])


@pytest.mark.parametrize('value',[None,[],['one'],['one','two']])
def test_canonical_coverage_values_keep_their_original_meaning(value):
    raw=dict(claims=[],review_flags=[dict(question_id='Q1',evidence_ids=[],missing_material='gap',coverage_refs=value)])
    assert OrganizerSelection.model_validate(raw).review_flags[0].coverage_refs==value


@pytest.mark.parametrize('value',[42,True,{'field_id':'one'},[['one']],[{'field_id':'one'}]])
def test_singleton_normalization_does_not_guess_other_types(value):
    raw=dict(claims=[],review_flags=[dict(question_id='Q1',evidence_ids=[],missing_material='gap',coverage_refs=value)])
    with pytest.raises(ValidationError):OrganizerSelection.model_validate(raw)


@pytest.mark.parametrize('value',['invented','','one,two','["one"]'])
def test_normalized_string_still_requires_an_exact_known_id(value):
    f,_,_,_,_=prepared()
    raw=dict(claims=[],review_flags=[dict(question_id='Q1',evidence_ids=[],missing_material='gap',coverage_refs=value)])
    selected=OrganizerSelection.model_validate(raw)
    assert selected.review_flags[0].coverage_refs==[value]
    with pytest.raises(ValueError,match='Unknown coverage selection'):
        bind_coverage_selections(selected.review_flags[0].coverage_refs,f['coverage'])

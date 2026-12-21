"""Finite selectors and exact open-gap context roundtrips; no semantic deduplication."""
import json
import pytest
from test_organizer_wire import fixture
from organizer_wire import KEY_DOMAINS, decode_selected_references

def test_literal_reason_and_separate_contexts_roundtrip():
    *_,schema=fixture()
    ids=schema['$defs']['EvidenceId']['enum'][:2]
    reason='  literal "quoted" / \\ reason\nnext line  '
    contexts=[{'evidence_ids':{key:True},'coverage_refs':coverage} for key,coverage in zip(ids,[None,{}])]
    raw={'claims':{},'review_flags':{'Q1':{reason:contexts}},'content_annotations':[]}
    result=decode_selected_references(json.dumps(raw),schema)
    assert [g['missing_material'] for g in result['review_flags']]==[reason,reason]
    assert [g['evidence_ids'] for g in result['review_flags']]==[[key] for key in ids]
    assert [g['coverage_refs'] for g in result['review_flags']]==[None,[]]

def test_duplicate_context_rejected_independent_of_selector_order():
    *_,schema=fixture()
    ids=schema['$defs']['EvidenceId']['enum'][:2]
    a={'evidence_ids':{k:True for k in ids}}
    b={'evidence_ids':{k:True for k in reversed(ids)},'coverage_refs':None,'subject_ref':None,'followup_request_id':None}
    with pytest.raises(ValueError,match='Duplicate gap context'):
        decode_selected_references(json.dumps({'claims':{},'review_flags':{'Q1':{'same':[a,b]}}}),schema)

@pytest.mark.parametrize('types',[['other','other'],{'other':False},{'made_up':True},{}])
def test_invalid_or_old_annotation_selectors_rejected(types):
    *_,schema=fixture();key=schema['$defs']['EvidenceId']['enum'][0]
    annotation={'evidence_ids':{key:True},'content_types':types,'subject_scope':'unconfirmed','interpretation':'separate meaning'}
    with pytest.raises(ValueError):decode_selected_references(json.dumps({'claims':{},'review_flags':{},'content_annotations':[annotation]}),schema)

def test_raw_duplicate_type_key_rejected_before_parse_discards_it():
    *_,schema=fixture()
    with pytest.raises(ValueError,match='Duplicate JSON key'):
        decode_selected_references('{"claims":{},"review_flags":{},"content_annotations":[{"content_types":{"other":true,"other":true}}]}',schema)

def test_multiple_questions_keep_same_reason_context_distinct():
    *_,schema=fixture()
    schema['properties']['review_flags']['properties']['Q2']=schema['properties']['review_flags']['properties']['Q1']
    context={'evidence_ids':{}}
    result=decode_selected_references(json.dumps({'claims':{},'review_flags':{'Q1':{'need':[context]},'Q2':{'need':[context]}}}),schema)
    assert [g['question_id'] for g in result['review_flags']]==['Q1','Q2']

def test_finite_namespaces_are_shared_without_per_question_tables():
    *_,schema=fixture()
    assert schema['$defs']['ClaimKey']=={'$ref':'#/$defs/EvidenceId'}
    assert {schema['properties']['claims']['properties'][q]['$ref'] for q in schema['properties']['claims']['properties']}=={'#/$defs/ClaimReferenceSet'}
    for name,domain in KEY_DOMAINS.items():
        if name in schema['$defs']:assert schema['$defs'][name]['description']=='Keys: values of $defs/'+domain+'.'

@pytest.mark.parametrize('raw',[{'claims':{}},{'claims':{},'review_flags':{},'content_annotations':[None]}])
def test_required_gaps_and_object_annotations(raw):
    *_,schema=fixture()
    with pytest.raises(ValueError):decode_selected_references(json.dumps(raw),schema)

def test_duplicate_annotations_rejected_but_distinct_interpretations_survive():
    *_,schema=fixture();ids=schema['$defs']['EvidenceId']['enum'][:2]
    a=dict(evidence_ids={k:True for k in ids},content_types={'other':True,'expression':True},subject_scope='unconfirmed',interpretation='A')
    b={**a,'evidence_ids':{k:True for k in reversed(ids)},'content_types':{'expression':True,'other':True}}
    raw=dict(claims={},review_flags={},content_annotations=[a,b])
    with pytest.raises(ValueError,match='Duplicate annotation'):decode_selected_references(json.dumps(raw),schema)
    b['interpretation']='B'
    assert len(decode_selected_references(json.dumps(raw),schema)['content_annotations'])==2

def test_compact_prompt_has_no_old_array_instructions():
    import re
    *_,messages,schema=fixture()
    prefix=messages[0]['content'].split('\nResponse schema:\n')[0]
    assert not re.search(r'\b(claims|review_flags)\s*[:=]\s*\[\]',prefix)

def test_no_native_items_or_coverage_builds_resolvable_empty_schema():
    from organizer_wire import prepare_selection_request
    p,g,prepared,units,_,_=fixture()
    schema=prepared.response_schema
    schema['$defs'].pop('NativeEvidenceId')
    schema['$defs']['OrganizerAnnotation']['properties']['evidence_ids']['items']=False
    schema['$defs']['OrganizerGap']['properties'].pop('coverage_refs')
    _,wire=prepare_selection_request(prepared.messages,schema)
    assert wire['$defs']['NativeReferenceSet']['additionalProperties'] is False and wire['$defs']['NativeKey']['enum']==[]
    assert 'CoverageReferenceSet' not in wire['$defs']
    assert decode_selected_references('{"claims":{},"review_flags":{}}',wire)['review_flags']==[]

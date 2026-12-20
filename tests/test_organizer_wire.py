"""Wire choices preserve source relations and reject ambiguous raw JSON; no network."""
import json
import re
import pytest
from evidence_preparation import prepare_evidence, selection_input
from evidence_organizer import assemble_organizer_selection
from organizer_wire import ENUMERATED_SETS, prepare_selection_request, decode_selected_references
from test_lossless_evidence_packet import prepared as compact_prepared


def fixture():
    _,p,g,prepared,units=compact_prepared()
    messages,schema=prepare_selection_request(prepared.messages,prepared.response_schema)
    return p,g,prepared,units,messages,schema


def test_wire_can_select_every_native_id_without_changing_fields_or_sources():
    p,g,prepared,units,messages,schema=fixture()
    old={'claims':[{'question_id':'Q1','evidence_ids':list(units)[:1]},
                   {'question_id':'Q1','evidence_ids':list(units)}], 'review_flags':[], 'content_annotations':[]}
    raw={**old,'claims':{'Q1':{key:True for key in units}},'review_flags':{}}
    normalized=decode_selected_references(json.dumps(raw),schema)
    before=assemble_organizer_selection(old,p,g,units)
    after=assemble_organizer_selection(normalized,p,g,units)
    links=lambda out:{(c['question_id'],c['source_form'],eid) for c in out['claims'] for eid in c['evidence_ids']}
    assert links(before)==links(after)
    assert {k:v for k,v in before.items() if k!='claims'}=={k:v for k,v in after.items() if k!='claims'}
    assert schema['properties']['claims']['properties']['Q1']=={'$ref':'#/$defs/ClaimReferenceSet'}
    assert messages[1:]==prepared.messages[1:]
    assert schema['$defs']['EvidenceId']==prepared.response_schema['$defs']['EvidenceId']
    assert schema['properties']['review_flags']['type']=='object'


@pytest.mark.parametrize('claims',[
    '{"Q1":{"E1":true,"E1":true}}',
    '{"Q1":{"E1":true},"Q1":{"E1":true}}',
    '{"unknown":{"E1":true}}',
    '{"Q1":{"not-supplied":true}}',
    '{"Q1":{"E1":false}}',
    '{"Q1":{"E1":1}}',
    '{"Q1":{}}',
])
def test_ambiguous_or_unknown_selection_is_rejected_before_assembly(claims):
    *_,schema=fixture()
    with pytest.raises(ValueError):
        decode_selected_references('{"claims":'+claims+',"review_flags":[]}',schema)


def test_no_claim_remains_subject_to_original_unanswered_material_validation():
    p,g,_,units,_,schema=fixture()
    raw=decode_selected_references('{"claims":{},"review_flags":{}}',schema)
    assert raw['claims']==[]
    with pytest.raises(ValueError,match='Represent unanswered'):
        assemble_organizer_selection(raw,p,g,units)


def test_actual_production_path_uses_wire_but_source_verifier_rechecks_raw():
    from unittest.mock import Mock
    from test_nim_evidence import FakeStream, chunk
    from evidence_organizer import run_prepared_group
    from evidence_verification import verify_evidence_result
    p,g,prepared,units,messages,schema=fixture()
    key=next(iter(units))
    text=json.dumps({'claims':{'Q1':{key:True}},'review_flags':{}})
    client=Mock();client.chat.completions.create.return_value=FakeStream([chunk(text,finish='stop')])
    result=run_prepared_group(p,g.group_id,client)
    request=client.chat.completions.create.call_args.kwargs
    assert request['messages']==messages
    assert request['response_format']['json_schema']['schema']==schema
    assert result['response_text']==text  # Preserve actual model bytes.
    assert result['selection_output']['claims']==[{'question_id':'Q1','evidence_ids':[key]}]
    assert result['status']=='references_validated'
    assert verify_evidence_result(p,result)['status']=='needs_review'
    result['response_text']='{"claims":{"Q1":{"'+key+'":true,"'+key+'":true}},"review_flags":[]}'
    assert verify_evidence_result(p,result)['status']=='failed'  # No trust in cached normalized success.


def keywords(node, inside_map=False):
    """JSON-schema keywords in keyword position; property/$defs names are data, not keywords."""
    found=set()
    if isinstance(node,dict):
        for key,value in node.items():
            if not inside_map:found.add(key)
            found|=keywords(value,not inside_map and key in ('properties','$defs'))
    elif isinstance(node,list):
        for value in node:found|=keywords(value)
    return found


def test_wire_omits_grammar_keywords_hosted_nim_rejects_and_python_enforces_domains():
    # Hosted NIM (llguidance) answered "Grammar error: Unimplemented keys: [\"propertyNames\"]"; not is unimplemented too.
    _,_,prepared,units,_,_=fixture()
    source=prepared.response_schema;ids=list(units);metadata,locator=ids[0],ids[-1]
    source['$defs']['NativeEvidenceId']={'allOf':[{'$ref':'#/$defs/EvidenceId'},{'not':{'enum':[metadata]}}]}
    source['$defs']['GapEvidenceId']={'type':'string','enum':ids[:-1]}
    source['$defs']['OrganizerGap']['properties']['evidence_ids']['items']={'$ref':'#/$defs/GapEvidenceId'}
    messages,wire=prepare_selection_request(prepared.messages,source)
    sent=json.loads(messages[0]['content'].rsplit('\nResponse schema:\n',1)[1])
    assert sent==wire
    assert not keywords(wire)&{'propertyNames','not','allOf'}
    assert wire['$defs']['NativeKey']['enum']==ids[1:] and wire['$defs']['GapKey']['enum']==ids[:-1]
    annotation=dict(evidence_ids={ids[1]:True},content_types={'other':True},subject_scope='unconfirmed',interpretation='A')
    good=dict(claims={'Q1':{ids[1]:True,metadata:True}},review_flags={'Q1':{'need':[dict(evidence_ids={metadata:True})]}},
              content_annotations=[annotation])
    out=decode_selected_references(json.dumps(good),wire)
    assert out['claims']==[{'question_id':'Q1','evidence_ids':[metadata,ids[1]]}]
    assert out['review_flags'][0]['evidence_ids']==[metadata]
    for bad,message in [
        ({**good,'claims':{'Q1':{'E-unknown':True}}},"ClaimReferenceSet keys outside ClaimKey: ['E-unknown']"),
        ({**good,'review_flags':{'Q1':{'need':[dict(evidence_ids={locator:True})]}}},'GapReferenceSet keys outside GapKey'),
        ({**good,'content_annotations':[dict(annotation,evidence_ids={metadata:True})]},'NativeReferenceSet keys outside NativeKey'),
        ({**good,'content_annotations':[dict(annotation,content_types={'invented':True})]},'ContentTypeSet keys outside ContentTypeSet.properties')]:
        with pytest.raises(ValueError,match='Invalid finite selection: '+re.escape(message)):
            decode_selected_references(json.dumps(bad),wire)


def test_unknown_key_reaching_production_path_is_invalid_response_not_success():
    from unittest.mock import Mock
    from test_nim_evidence import FakeStream, chunk
    from evidence_organizer import run_prepared_group
    p,g,_,_,_,_=fixture()
    client=Mock();client.chat.completions.create.return_value=FakeStream([chunk('{"claims":{"Q1":{"E-unknown":true}},"review_flags":{}}',finish='stop')])
    result=run_prepared_group(p,g.group_id,client)
    assert 'propertyNames' not in json.dumps(client.chat.completions.create.call_args.kwargs['response_format'])
    assert result['status']=='invalid_response'
    assert "keys outside ClaimKey: ['E-unknown']" in result['error']['message']


def test_small_fixed_vocabularies_are_grammar_enumerated_and_still_python_checked():
    _,_,prepared,_,_,wire=fixture()
    source=prepared.response_schema['$defs']
    expected={'ContentTypeSet':source['OrganizerAnnotation']['properties']['content_types']['items']['enum'],
              'CoverageReferenceSet':next(x for x in source['OrganizerGap']['properties']['coverage_refs']['anyOf']
                                          if x.get('type')=='array')['items']['enum']}
    assert set(expected)==set(ENUMERATED_SETS)
    for name,keys in expected.items():
        definition=wire['$defs'][name]
        assert keys and list(definition['properties'])==keys
        assert all(value=={'const':True} for value in definition['properties'].values())
        assert definition['additionalProperties'] is False and definition['type']=='object'
    assert wire['$defs']['ContentTypeSet']['minProperties']==1 and 'minProperties' not in wire['$defs']['CoverageReferenceSet']
    assert not keywords(wire)&{'propertyNames','not','allOf'}
    gap=dict(evidence_ids={},coverage_refs={'not-an-option':True})
    with pytest.raises(ValueError,match=re.escape("CoverageReferenceSet keys outside CoverageReferenceSet.properties: ['not-an-option']")):
        decode_selected_references(json.dumps({'claims':{},'review_flags':{'Q1':{'need':[gap]}}}),wire)
    gap['coverage_refs']={expected['CoverageReferenceSet'][0]:True}
    assert decode_selected_references(json.dumps({'claims':{},'review_flags':{'Q1':{'need':[gap]}}}),wire)['review_flags'][0]['coverage_refs']==expected['CoverageReferenceSet'][:1]

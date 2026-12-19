"""Wire choices preserve source relations and reject ambiguous raw JSON; no network."""
import json
import pytest
from evidence_preparation import prepare_evidence, selection_input
from evidence_organizer import assemble_organizer_selection
from organizer_wire import prepare_selection_request, decode_selected_references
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

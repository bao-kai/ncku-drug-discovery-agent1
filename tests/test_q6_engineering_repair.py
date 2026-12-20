"""Regress known interface failures without research/model network calls."""
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import httpx2
from openai import APIError
import compact_error_diagnosis as diagnosis
from strict_json import parse_json_object
from nim_inference import stream_nim_completion
from evidence_preparation import selection_input
from evidence_organizer import assemble_organizer_selection
from evidence_selection import study_subjects
from execution_organization import prepare_execution
from organizer_wire import prepare_selection_request, decode_selected_references
from test_execution_organization import execution
from test_nim_evidence import FakeStream, chunk


def test_diagnostic_accepts_only_one_complete_plain_or_fenced_object(tmp_path):
    value=dict(decision='neither',reasons=[],optional_draft=None,scope_and_counterexample={},uncertainties=[])
    plain=json.dumps(value)
    for text in [plain,'```json\n'+plain+'\n```','```\r\n'+plain+'\r\n```']:
        assert parse_json_object(text)==value
    for text in ['answer: '+plain,plain+' explanation',plain+plain,'```json\n'+plain,
                 '```json\n'+plain+'\n```\n```json\n{}\n```',plain+'\n```',
                 '{"x":1,"x":2}','{"x":{"a":1,"a":2}}','{"x":','[]','{"x":NaN}']:
        with pytest.raises(ValueError):parse_json_object(text)
    events=[dict(event=dict(choices=[dict(delta=dict(content='```json\n'+plain+'\n```'))]))]
    (tmp_path/'events.jsonl').write_text('\n'.join(map(json.dumps,events)),encoding='utf-8')
    (tmp_path/'status.json').write_text(json.dumps({'status':'response_complete'}),encoding='utf-8')
    result=diagnosis._extract(tmp_path)
    assert result['status']=='pending_human_review' and result['adopted'] is False
    assert json.loads((tmp_path/'proposal.json').read_text('utf-8'))==value
    value.pop('uncertainties')
    events[0]['event']['choices'][0]['delta']['content']=json.dumps(value)
    (tmp_path/'events.jsonl').write_text(json.dumps(events[0]),encoding='utf-8')
    assert diagnosis._extract(tmp_path)['status']=='invalid_proposal'


def test_stream_failures_keep_safe_details_partial_primary_and_phase():
    error=APIError('failure Bearer offline-secret',request=httpx2.Request('POST','https://offline.invalid'),
                   body={'api_key':'offline-secret','code':'synthetic'})
    error.__cause__=RuntimeError('underlying synthetic cause')
    for phase in ['create','iterate','close']:
        client=Mock();stream=FakeStream([chunk('partial'),chunk(finish='stop')])
        stream.response=SimpleNamespace(status_code=200,headers={'x-request-id':'offline-id','authorization':'offline-secret'})
        if phase=='create':client.chat.completions.create.side_effect=error
        else:
            client.chat.completions.create.return_value=stream
            if phase=='iterate':stream.chunks=[chunk('partial'),error];stream.close.side_effect=OSError('close failed')
            else:stream.close.side_effect=error
        result=stream_nim_completion(client,'planner',[{'role':'user','content':'offline'}])
        assert result['status']=='api_error' and result['error']['stage']==phase
        assert result['error']['safe_body']['code']=='synthetic'
        assert result['error']['causes'][1]['type']=='RuntimeError'
        assert 'offline-secret' not in json.dumps(result)
        client.chat.completions.create.assert_called_once()
        if phase!='create':
            assert result['response_text']=='partial' and result['transport']['request_id']=='offline-id'
            assert 'authorization' not in result['transport']['safe_headers']
        if phase=='iterate':assert result['close_error']['type']=='OSError'


def test_gap_locators_come_from_subject_without_losing_cross_study_claims_or_context():
    e=execution();e['calls']=[e['calls'][3]]
    first=e['calls'][0]['raw_response']['records'][0]
    first['protocolSection']['descriptionModule']={'briefSummary':'one'}
    second=deepcopy(first);second['protocolSection']['identificationModule']['nctId']='NCT00000002'
    second['protocolSection']['descriptionModule']['briefSummary']='two'
    e['calls'][0]['raw_response'].update(records=[first,second],total_count=2)
    p=prepare_execution(e);g=p.groups[0];prepared,units=selection_input(p,g,p.research_question)
    _,wire=prepare_selection_request(prepared.messages,prepared.response_schema)
    records={r.snapshot_id:r for r in p.source_records};subjects=study_subjects('',units,records)
    locators={eid for s in subjects.values() for eid in s['source_evidence_ids']}
    contexts=[eid for eid,u in units.items() if u['json_pointer']=='/protocolSection/descriptionModule']
    assert len(locators)==2 and len(contexts)==2
    assert set(wire['$defs']['EvidenceId']['enum'])-set(wire['$defs']['GapKey']['enum'])==locators
    raw=dict(claims={'Q1':{eid:True for eid in locators}},review_flags={'Q1':{'Specific trial material':[
        dict(subject_ref='NCT00000001',evidence_ids={eid:True for eid in contexts})]}})
    decoded=decode_selected_references(json.dumps(raw),wire)
    out=assemble_organizer_selection(decoded,p,g,units)
    assert set(out['review_flags'][0]['evidence_ids'])==set(contexts+subjects['NCT00000001']['source_evidence_ids'])
    assert {eid for c in out['claims'] for eid in c['evidence_ids']}==locators
    bad=deepcopy(raw);bad['review_flags']['Q1']['Specific trial material'][0]['evidence_ids']={eid:True for eid in subjects['NCT00000002']['source_evidence_ids']}
    with pytest.raises(ValueError,match='finite selection'):decode_selected_references(json.dumps(bad),wire)
    for flags in [None,[None],[dict(evidence_ids=None)],[dict(evidence_ids=[{}])]]:
        with pytest.raises(ValueError):decode_selected_references(json.dumps({**raw,'review_flags':flags}),wire)
    # Native checks stay authoritative for non-wire or historical input.
    bad=deepcopy(decoded);bad['review_flags'][0]['evidence_ids']=subjects['NCT00000002']['source_evidence_ids']
    with pytest.raises(ValueError,match='conflicts'):assemble_organizer_selection(bad,p,g,units)


def test_no_native_study_subject_keeps_original_gap_context_choices():
    e=execution();e['calls']=[e['calls'][4]];p=prepare_execution(e);g=p.groups[0]
    prepared,units=selection_input(p,g,p.research_question)
    _,wire=prepare_selection_request(prepared.messages,prepared.response_schema)
    assert wire['$defs']['GapKey']=={'$ref':'#/$defs/EvidenceId'}
    raw=dict(claims={},review_flags={'Q1':{'Specific source detail':[dict(evidence_ids={next(iter(units)):True})]}})
    out=assemble_organizer_selection(decode_selected_references(json.dumps(raw),wire),p,g,units)
    assert out['review_flags'][0]['subject_ref'] is None

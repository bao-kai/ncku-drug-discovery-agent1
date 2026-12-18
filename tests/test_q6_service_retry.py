"""Controlled service-unavailable retries and unverified gap delivery metadata."""
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import requests
import httpx2
from openai import APIError, APIStatusError
import nim_inference as nim
import source_http
import query_europepmc as epmc
import query_chembl as chembl
from evidence_preparation import selection_input
from execution_organization import prepare_execution
from local_material import gap_availability_report,plan_status
from test_execution_organization import execution
from test_nim_evidence import FakeStream,chunk


def service_error():
    return APIError('Service temporarily unavailable',request=httpx2.Request('POST','https://offline.invalid'),
        body={'type':'service_unavailable','code':503,'message':'Service temporarily unavailable'})


def create_error(retry_after='0'):
    return APIStatusError('busy',response=httpx2.Response(503,headers={'Retry-After':retry_after},
        request=httpx2.Request('POST','https://offline.invalid')),body={'message':'busy'})


def test_nim_retry_keeps_attempt_partials_separate_and_request_identical(monkeypatch):
    delays=[];monkeypatch.setattr(nim,'sleep',delays.append)
    first=FakeStream([chunk('{"partial":'),service_error()])
    first.response=SimpleNamespace(status_code=200,headers={'x-request-id':'first'})
    second=FakeStream([chunk('{"complete":true}'),chunk(finish='stop')])
    client=Mock();client.chat.completions.create.side_effect=[first,second]
    result=nim.stream_nim_completion(client,'organizer',[{'role':'user','content':'saved source'}],{'type':'object'})
    assert result['status']=='response_received' and result['response_text']=='{"complete":true}'
    assert result['attempt_count']==2 and result['attempts'][0]['response_text']=='{"partial":'
    assert result['attempts'][0]['error']['stage']=='iterate' and result['attempts'][0]['error']['safe_body']['code']==503
    assert client.chat.completions.create.call_args_list[0]==client.chat.completions.create.call_args_list[1]
    assert delays==[1.0]
    first.close.assert_called_once();second.close.assert_called_once()


def test_nim_budget_sdk_retry_after_and_nonservice_failures(monkeypatch):
    delays=[];monkeypatch.setattr(nim,'sleep',delays.append)
    schema={'type':'object'};messages=[{'role':'user','content':'saved'}]
    child=SimpleNamespace(max_retries=0,chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(side_effect=[create_error(),create_error()]))))
    client=SimpleNamespace(max_retries=2,with_options=Mock(return_value=child))
    result=nim.stream_nim_completion(client,'organizer',messages,schema)
    client.with_options.assert_called_once_with(max_retries=0)
    assert result['attempt_count']==child.chat.completions.create.call_count==2
    assert result['status']=='api_error' and all(a['error']['http_status']==503 for a in result['attempts'])
    client=Mock();client.chat.completions.create.side_effect=create_error('40')
    result=nim.stream_nim_completion(client,'organizer',messages,schema)
    assert result['attempt_count']==client.chat.completions.create.call_count==1
    assert result['attempts'][0]['retry_deferred']
    for error in [APIError('generic',request=httpx2.Request('POST','https://offline.invalid'),body=None),
                  APIError('not service_unavailable',request=httpx2.Request('POST','https://offline.invalid'),body={'code':503})]:
        client=Mock();client.chat.completions.create.return_value=FakeStream([chunk('partial'),error])
        result=nim.stream_nim_completion(client,'organizer',messages,schema)
        assert result['attempt_count']==client.chat.completions.create.call_count==1
    client=Mock();client.chat.completions.create.side_effect=create_error()
    # Planner's own bounded workflow logic is unchanged, not multiplied here.
    assert nim.stream_nim_completion(client,'planner',messages)['status']=='api_error'
    client.chat.completions.create.assert_called_once()


def test_length_and_wire_validation_never_trigger_service_retry(monkeypatch):
    monkeypatch.setattr(nim,'sleep',lambda _:pytest.fail('No retry delay expected'))
    p=prepare_execution(execution());prepared,_=selection_input(p,p.groups[0],p.research_question)
    for text,finish,status in [('partial','length','incomplete_response'),
        ('{"claims":{"Q1":{"UNKNOWN":true}},"review_flags":[]}','stop','invalid_response')]:
        client=Mock();client.chat.completions.create.return_value=FakeStream([chunk(text),chunk(finish=finish)])
        result=nim.stream_nim_completion(client,'organizer',prepared.messages,prepared.response_schema)
        assert result['status']==status and result['attempt_count']==1
        client.chat.completions.create.assert_called_once()


def reply(payload=None,status=200):
    response=requests.Response();response.status_code=status;response.url=epmc.ENDPOINT
    response.headers['Retry-After']='0'
    response._content=json.dumps(payload or {'hitCount':1,'resultList':{'result':[{'id':'1','source':'MED'}]}}).encode()
    return response


def test_europepmc_503_and_readtimeout_share_exactly_two_attempts(monkeypatch):
    monkeypatch.setattr(source_http,'sleep',lambda _:None)
    for effects,expected in [([reply(status=503),reply()],'success'),
        ([reply(status=503),requests.ReadTimeout('second')],'error'),
        ([requests.ReadTimeout('first'),reply(status=503)],'error'),
        ([reply(status=503),reply(status=503)],'error')]:
        get=Mock(side_effect=effects);monkeypatch.setattr(requests,'get',get)
        result=epmc.get_publication_by_pmid('1')
        assert result.status==expected and result.http_get_attempt_count==get.call_count==2
        assert get.call_args_list[0]==get.call_args_list[1]
        assert len(result.http_attempts)==2
        unavailable=[a for a in result.http_attempts if a['http_status']==503]
        assert all(a['error']['http_status']==503 and a['error']['safe_body'] for a in unavailable)
    get=Mock(return_value=reply(status=503));monkeypatch.setattr(requests,'get',get)
    with pytest.raises(requests.HTTPError):chembl._get('target.json',{})
    get.assert_called_once()  # No new status retry for another database.


def test_gap_delivery_scopes_are_exact_and_availability_is_not_sufficiency():
    e=execution();trial=e['calls'][3];trial['step_id']='safety_s'
    def expression(cid,ref,value):
        return dict(call_id=cid,step_id=cid,source='open_targets',tool='graphql',arguments={},
            status='success',source_url='https://offline.invalid',finished_at=trial['finished_at'],
            raw_response={'target':{'id':ref,'baselineExpression':{'count':1,'rows':[
                {'targetId':ref,'datasourceId':'native','datatypeId':'RNA','unit':'TPM','median':value,'tissueBiosample':{'id':'native'}}]}}})
    e['calls']=[trial,expression('expr_s','S',0),expression('expr_f','F',99)]
    e['steps']=[]
    e['manifest'].update(entities=[dict(entity_ref='s',entity_type='target',mention='SHP2'),dict(entity_ref='f',entity_type='target',mention='FAK')],
        plan_steps=[dict(step_id='safety_s',operation='retrieve_safety_evidence',entity_refs=['s'],sources=['clinicaltrials_gov']),
            dict(step_id='expr_s',operation='retrieve_normal_tissue_expression',entity_refs=['s'],sources=['open_targets'],filters={'method':'RNA'}),
            dict(step_id='expr_f',operation='retrieve_normal_tissue_expression',entity_refs=['f'],sources=['open_targets'])])
    e['steps']=[dict(step_id=s['step_id'],operation=s['operation'],status='success',result={}) for s in e['manifest']['plan_steps']]
    p=prepare_execution(e);g=next(g for g in p.groups if g.source=='clinicaltrials_gov')
    prose='FAK expression is missing from the full run'  # deliberately wrong-scope model statement
    report={'plan_material_status':plan_status(e,p),'groups':[dict(group_id=g.group_id,
        result={'structured_output':{'review_flags':[{'missing_material':prose,'subject_ref':'NCT00000001'}]}})]}
    before=deepcopy(report);rows=gap_availability_report(p,report)
    assert report==before and rows[0]['model_statement_validated'] is False
    scope=rows[0]['scope_comparison'][0]
    assert scope['plan_target_refs']==['s']
    assert {x['step_id'] for x in scope['plan_availability']}=={'safety_s','expr_s'}
    assert any(x['state']=='retrieved' for x in scope['plan_availability'])
    assert rows[0]['scientific_sufficiency'].startswith('not_assessed')
    assert 'ledger only' in rows[0]['followup_authority']
    # Joint plans remain joint; an unknown binding is not guessed from prose.
    p.query_context['manifest']['plan_steps'][0]['entity_refs']=['s','f']
    assert gap_availability_report(p,report)[0]['scope_comparison'][0]['scope_kind']=='joint'
    p.query_context['manifest']['plan_steps'][0]['entity_refs']=[]
    assert gap_availability_report(p,report)[0]['scope_status']=='unknown_no_exact_Plan_target_binding'

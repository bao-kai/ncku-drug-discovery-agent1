"""Adapter-path retry matrix, local audit isolation and pagination; no sockets."""
from copy import deepcopy
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import ReadTimeoutError, ProtocolError
from urllib3.response import HTTPResponse
import query_opentargets as ot
import query_chembl as chembl
import query_clinicaltrials as ct
import query_europepmc as epmc
import query_uniprot as uniprot
from query_uniprot import lookup_target as real_uniprot_lookup
from source_http import capture_http_attempts
from plan_execution import PlanExecutor
from test_uniprot_inventory import native


def reply(payload, status=200, next_url=None):
    response=requests.Response();response.status_code=status;response.url='https://offline.invalid'
    response._content=payload.encode() if isinstance(payload,str) else json.dumps(payload).encode()
    if next_url:response.headers['Link']=f'<{next_url}>; rel="next"'
    return response


# Open Targets responses name their data release; ot._graphql refuses any other (the pin is tested elsewhere).
_OT_DATA={'meta':{'dataVersion':{'year':'26','month':'12','revision':''},'dataNamespace':'platform2612'},'value':1}


def routes():
    publication={'id':'1','source':'MED','abstractText':'Original'}
    trial={'protocolSection':{'identificationModule':{'nctId':'NCT00000001'}}}
    return [
        ('open_targets',lambda:ot._graphql('query { value }',{'v':1}),{'data':_OT_DATA}),
        ('chembl',lambda:chembl._get('target.json',{'limit':20}),{'targets':[{'target_chembl_id':'CHEMBL1'}]}),
        ('clinical_search',lambda:ct.search_clinical_trials(term='PTK2'),{'totalCount':1,'studies':[trial]}),
        ('clinical_lookup',lambda:ct.get_clinical_trial('NCT00000001'),trial),
        ('publication_search',lambda:epmc.search_publications('PTK2'),{'hitCount':1,'resultList':{'result':[publication]}}),
        ('publication_lookup',lambda:epmc.get_publication_by_pmid('1'),{'hitCount':1,'resultList':{'result':[publication]}}),
        ('publication_fulltext',lambda:epmc.get_open_access_full_text('PMC1'),
            '<article><front><article-meta><article-id pub-id-type="pmc">1</article-id></article-meta></front></article>'),
        ('uniprot',lambda:real_uniprot_lookup('GENE1'),{'results':[native()]}),
    ]


def invoke(invoke_fn):
    try:
        result=invoke_fn()
        return ('success' if not isinstance(result,dict) else result.get('status','success'), result) if not hasattr(result,'status') else (result.status,result)
    except (requests.RequestException,ot.OpenTargetsError) as exc:
        return 'error',exc


def install(monkeypatch, effects):
    sent=[]
    def send(url,**kw):
        sent.append((url,deepcopy(kw)));value=effects.pop(0)
        if isinstance(value,Exception):raise value
        return value
    monkeypatch.setattr(requests,'get',send)
    monkeypatch.setattr(ot,'_session',lambda:SimpleNamespace(post=send))
    return sent


def test_each_source_route_success_stays_one_request(monkeypatch):
    for name,fn,payload in routes():
        sent=install(monkeypatch,[reply(payload)])
        with capture_http_attempts() as attempts:status,result=invoke(fn)
        assert status=='success' and len(sent)==len(attempts)==1,name
        assert attempts[0]['timeout_seconds']==30


def test_each_source_route_retries_only_same_readtimeout_once(monkeypatch):
    for name,fn,payload in routes():
        sent=install(monkeypatch,[requests.ReadTimeout('failure Bearer offline-secret'),reply(payload)])
        with capture_http_attempts() as attempts:status,result=invoke(fn)
        assert status=='success' and len(sent)==len(attempts)==2,name
        assert sent[0]==sent[1] and sent[0][1]['timeout']==30
        assert attempts[0]['error']['type']=='ReadTimeout' and attempts[1]['error'] is None
        assert 'offline-secret' not in json.dumps(attempts)


def test_each_source_route_two_timeouts_stop_and_keep_both(monkeypatch):
    for name,fn,_ in routes():
        sent=install(monkeypatch,[requests.ReadTimeout('first'),requests.ReadTimeout('second')])
        with capture_http_attempts() as attempts:status,result=invoke(fn)
        assert status=='error' and len(sent)==len(attempts)==2,name
        assert [a['error']['causes'][0]['message'] for a in attempts]==['first','second']
        if name=='publication_search':
            assert result['records']==[] and result['error']=='ReadTimeout: second'


def test_each_source_route_does_not_add_retries_for_other_failures(monkeypatch):
    for name,fn,payload in routes():
        faults=[requests.ConnectTimeout('connect'),requests.Timeout('generic'),
                requests.ConnectionError('connection'),reply(payload,status=500),reply('not JSON or XML')]
        # valid JSON, wrong shape (no resultList): still one attempt
        if name=='publication_search':faults.append(reply({}))
        for fault in faults:
            sent=install(monkeypatch,[fault])
            with capture_http_attempts() as attempts:status,result=invoke(fn)
            assert status=='error' and len(sent)==len(attempts)==1,(name,type(fault).__name__)
            if name=='publication_search':assert result['http_attempts'][0]['error'] is not None


def test_uniprot_failed_continuation_does_not_replay_successful_page(monkeypatch):
    next_url=uniprot.ENDPOINT+'?cursor=next'
    for last in [reply({'results':[native('GENE2','P12346')]}),requests.ReadTimeout('second timeout')]:
        sent=install(monkeypatch,[reply({'results':[native()]},next_url=next_url),requests.ReadTimeout('page two'),last])
        result=real_uniprot_lookup('GENE1')
        assert [url for url,_ in sent]==[uniprot.ENDPOINT,next_url,next_url]
        assert sent[1]==sent[2] and result['http_get_attempt_count']==3
        assert len(result['raw_pages'])==(1 if isinstance(last,Exception) else 2)
        assert result['raw_pages'][0]['results'][0]['primaryAccession']=='P12345'


def test_native_payloads_unchanged_and_logical_audits_do_not_leak(monkeypatch):
    for name,fn,payload in routes()[:2]:
        sent=install(monkeypatch,[requests.ReadTimeout('first'),reply(payload)])
        executor=PlanExecutor();executor.report={'calls':[]}
        args={'path':'target.json','params':{'limit':20}} if name=='chembl' else {}
        result,_=executor._call(SimpleNamespace(step_id='query'),name,'offline_adapter',args,lambda **kw:fn())
        assert result==(payload['data'] if name=='open_targets' else payload)
        call=executor.report['calls'][0]
        assert call['http_request_attempt_count']==2 and len(executor.report['calls'])==1
        assert 'http_attempts' not in call['raw_response']
        install(monkeypatch,[reply(payload)])
        executor._call(SimpleNamespace(step_id='next'),name,'offline_adapter',args,lambda **kw:fn())
        assert executor.report['calls'][1]['http_request_attempt_count']==1


def test_open_targets_disables_only_lower_read_retry_and_has_two_wire_attempts(monkeypatch):
    session=ot._session();policy=session.get_adapter(ot.ENDPOINT).max_retries
    assert policy.total==2 and policy.read is None and policy.is_retry('POST',500)
    assert policy.status_forcelist==(429,500,502,503,504)
    with pytest.raises(ReadTimeoutError):policy.increment(method='POST',url='/',error=ReadTimeoutError(None,'/','read'))
    assert policy.increment(method='POST',url='/',error=ProtocolError('existing retry')).total==1
    wire=[]
    class Pool:
        def urlopen(self,**kwargs):
            assert isinstance(kwargs['retries'],ot._SourceRetry) and kwargs['retries'].total==2
            wire.append(kwargs)
            if len(wire)==1:raise ReadTimeoutError(self,kwargs['url'],'synthetic read')
            return HTTPResponse(body=BytesIO(json.dumps({'data':_OT_DATA}).encode()),status=200,
                headers={'Content-Type':'application/json'},preload_content=False)
    monkeypatch.setattr(HTTPAdapter,'get_connection_with_tls_context',lambda *a,**k:Pool())
    # Real Requests POST/HTTPAdapter, only the urllib3 wire pool is mocked.
    with capture_http_attempts() as attempts:result=ot._graphql('query { value }',{})
    assert result==_OT_DATA and len(wire)==len(attempts)==2

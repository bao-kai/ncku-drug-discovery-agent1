"""One page retry only; all HTTP transport is mocked and sockets are denied."""
from copy import deepcopy
from io import BytesIO
import json
from unittest.mock import Mock
from types import SimpleNamespace
import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import ReadTimeoutError
from urllib3.response import HTTPResponse
import query_europepmc as epmc


def page(identifier='1',cursor='next'):
    return {'hitCount':2,'nextCursorMark':cursor,'resultList':{'result':[
        {'id':identifier,'source':'MED','abstractText':'Native source text'}]}}


def response(payload=None,status=200):
    result=requests.Response();result.status_code=status
    result._content=json.dumps(page() if payload is None else payload).encode()
    result.url=epmc.ENDPOINT
    return result


def test_successful_page_is_one_attempt(monkeypatch):
    get=Mock(return_value=response());monkeypatch.setattr(epmc.requests,'get',get)
    r=epmc.search_publications('PTPN11 AND safety')
    assert get.call_count==r['http_get_attempt_count']==1
    assert r['http_attempts'][0]['status']=='success' and r['error'] is None
    assert r['records']==page()['resultList']['result']


def test_readtimeout_then_success_keeps_first_failure_and_same_request(monkeypatch):
    error=requests.ReadTimeout('source read failed Bearer offline-test-secret')
    error.__cause__=TimeoutError('synthetic original cause')
    sent=[]
    def get(url,**kwargs):
        sent.append((url,deepcopy(kwargs)))
        if len(sent)==1:raise error
        return response()
    monkeypatch.setattr(epmc.requests,'get',get)
    from plan_execution import PlanExecutor
    executor=PlanExecutor();executor.report={'calls':[]}
    r,_=executor._call(SimpleNamespace(step_id='literature'),'europe_pmc','search_publications',
        {'query':'"PTPN11" AND safety','cursor_mark':'saved-cursor'},epmc.search_publications)
    assert len(sent)==r['http_get_attempt_count']==2 and sent[0]==sent[1]
    assert len(executor.report['calls'])==1
    assert executor.report['calls'][0]['raw_response']['http_get_attempt_count']==2
    assert sent[0][1]=={'params':{'query':'"PTPN11" AND safety','resultType':'core','format':'json',
        'pageSize':20,'cursorMark':'saved-cursor'},'timeout':30}
    assert r['status']=='success' and len(r['records'])==1 and r['error'] is None
    first,last=r['http_attempts'];assert first['status']=='error' and last['status']=='success'
    assert first['error']['type']=='ReadTimeout' and first['error']['causes'][1]['type']=='TimeoutError'
    assert first['query_parameters']==last['query_parameters'] and first['url']==last['url']
    assert all(a['elapsed_seconds']>=0 for a in r['http_attempts'])
    assert 'offline-test-secret' not in json.dumps(r)


def test_two_readtimeouts_stop_exactly_at_two(monkeypatch):
    get=Mock(side_effect=[requests.ReadTimeout('first'),requests.ReadTimeout('second')])
    monkeypatch.setattr(epmc.requests,'get',get)
    r=epmc.search_publications('PTK2 AND safety')
    assert get.call_count==r['http_get_attempt_count']==2
    assert r['status']=='error' and r['records']==[] and r['error']=='ReadTimeout: second'
    assert [a['error']['causes'][0]['message'] for a in r['http_attempts']]==['first','second']


def test_other_errors_do_not_retry(monkeypatch):
    for failure in [requests.ConnectTimeout('connect'),requests.ConnectionError('connection'),
                    requests.Timeout('generic timeout'),response(status=500),response(payload={})]:
        get=Mock(side_effect=failure) if isinstance(failure,Exception) else Mock(return_value=failure)
        monkeypatch.setattr(epmc.requests,'get',get)
        r=epmc.search_publications('PTK2 AND safety')
        assert r['status']=='error' and get.call_count==r['http_get_attempt_count']==1
        assert r['http_attempts'][0]['error'] is not None


def test_successful_prior_cursor_is_not_retrieved_again(monkeypatch):
    get=Mock(side_effect=[response(page('1')),requests.ReadTimeout('next page'),response(page('2','last'))])
    monkeypatch.setattr(epmc.requests,'get',get)
    first=epmc.search_publications('same query')
    second=epmc.search_publications('same query',first['next_cursor_mark'])
    assert [c.kwargs['params']['cursorMark'] for c in get.call_args_list]==['*','next','next']
    assert first['http_get_attempt_count']==1 and second['http_get_attempt_count']==2
    assert first['records'][0]['id']=='1' and second['records'][0]['id']=='2'


def test_requests_adapter_has_no_hidden_retry_below_two_attempts(monkeypatch):
    sends=[]
    class Pool:
        def urlopen(self,**kwargs):
            assert kwargs['retries'].total==0 and kwargs['retries'].read is False
            assert kwargs['timeout'].connect_timeout==kwargs['timeout'].read_timeout==30
            sends.append(kwargs)
            if len(sends)==1:raise ReadTimeoutError(self,kwargs['url'],'synthetic read timeout')
            return HTTPResponse(body=BytesIO(json.dumps(page()).encode()),status=200,
                headers={'Content-Type':'application/json'},preload_content=False)
    pool=Pool()
    monkeypatch.setattr(HTTPAdapter,'get_connection_with_tls_context',lambda *a,**k:pool)
    # Use the real requests.get -> fresh Session -> HTTPAdapter -> mocked pool.
    r=epmc.search_publications('PTK2 AND safety')
    assert r['status']=='success' and r['http_get_attempt_count']==len(sends)==2

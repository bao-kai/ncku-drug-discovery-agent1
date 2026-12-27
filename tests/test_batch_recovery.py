"""Extraction failure boundaries, exact-batch recovery and synthesis pressure."""
import json
from pathlib import Path

import httpx2
import pytest
from openai import APIError

from agent2_workflow import Agent2EvidenceWorkflow
from evidence_models import resolve_json_pointer
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON
from test_agent2_complete_evidence import NIM, papers, runner
from test_nim_evidence import FakeStream, chunk


def payload(request):
    return json.loads(request['messages'][1]['content'])


@pytest.mark.parametrize('mode',[HOSTED_JSON_SCHEMA,ORDINARY_JSON])
@pytest.mark.parametrize('fault',['json','quote','length','schema','service'])
def test_split_record_resumes_only_failed_and_unattempted_batches(tmp_path,mode,fault):
    reader = papers(tmp_path,['a'*24000])
    out = tmp_path/'out'

    class FailSecond(NIM):
        def create(self,**request):
            if len(self.requests) != 1:
                return super().create(**request)
            self.requests.append(request)
            units = payload(request)['text_units']
            if fault == 'service':
                return FakeStream([APIError('service unavailable',request=httpx2.Request('POST',self.base_url),body={})])
            if fault == 'length':
                return FakeStream([chunk('{}'),chunk(finish='length')])
            text = dict(json='{',schema='{"findings":false}').get(fault)
            if fault == 'quote':
                k = units[0]['unit_id']
                reply = dict(accounts={u['unit_id']:'read' for u in units},
                             findings=[dict(quotes={k:'wrong quotation'})])
                if mode == HOSTED_JSON_SCHEMA:
                    from test_agent2_complete_evidence import hosted_wire
                    reply = hosted_wire(reply)
                text = json.dumps(reply)
            return FakeStream([chunk(text),chunk(finish='stop')])

    client = FailSecond(mode=mode)
    flow = Agent2EvidenceWorkflow(runner(client,30000).adapter,research_classification=True)
    report = flow.run(reader,out,source='europe_pmc')
    assert report['status']=='incomplete' and report['root'] is None
    assert all('text_units' in payload(r) for r in client.requests)
    attempted = [payload(r)['text_units'] for r in client.requests]
    if fault == 'service':
        assert len(attempted)==2
    else:
        assert len(attempted)>2
    states = report['ledger']['R000001']['units']
    assert all(states[u['unit_id']]['status']=='failed' for u in attempted[1])
    assert all(states[u['unit_id']]['status']=='extracted' for g in attempted[2:] for u in g)
    retry = NIM(mode=mode)
    flow = Agent2EvidenceWorkflow(runner(retry,30000).adapter,research_classification=True)
    again = flow.run(reader,out,source='europe_pmc')
    sent = [payload(r)['text_units'] for r in retry.requests if 'text_units' in payload(r)]
    assert sent[0]==attempted[1]
    if fault != 'service':
        assert sent==[attempted[1]]
    assert again['ledger']['R000001']['extraction']=='completed'
    assert all(u['status']=='extracted' for u in again['ledger']['R000001']['units'].values())
    assert all(f['classification']['rejected'] for f in flow.cards['R000001']['findings'])


def test_repeated_classified_checks_fit_third_level_without_losing_scope(tmp_path):
    reader=papers(tmp_path,['Observation '+str(i)+'a'*3600 for i in range(22)])
    def respond(data,client):
        if 'text_units' in data:
            return dict(accounts={u['unit_id']:'read' for u in data['text_units']},findings=[
                dict(quotes={u['unit_id']:u['text']},evidence_types=[
                    dict(label='rna',unit_id=u['unit_id'],quote='Observation')],settings=[])
                for u in data['text_units'] if u['text'].startswith('Observation')])
    client=NIM(respond,HOSTED_JSON_SCHEMA)
    flow=Agent2EvidenceWorkflow(runner(client,46000).adapter,research_classification=True)
    report=flow.run(reader,tmp_path/'out',source='europe_pmc')
    assert report['status']=='completed_selected_scope',report['error']
    assert len(report['level_capacity_progress'])>=2
    assert len(report['root']['cited_record_ids'])==22
    assert 'same_scope_check_in_this_node' not in json.dumps(report['graph'])
    seen=0
    for node in payload(client.requests[-1])['nodes'].values():
        for loc in node['retained']:
            if 'scope_checks' not in loc:
                continue
            original=report['graph'][loc['node_id']]['validated_claims'][loc['claim_id']]
            expected=[c for e in original['evidence'] for c in e['scope_checks']]
            resolved=[]
            for check in loc['scope_checks']:
                if 'same_scope_check_in_this_node' in check:
                    check=resolve_json_pointer(node,check['same_scope_check_in_this_node'])
                    seen+=1
                resolved.append(check)
            assert resolved==expected
    assert seen==22


def test_mixed_records_keep_successful_batch_members_on_resume(tmp_path):
    reader=papers(tmp_path,['a'*9000,'b'*300,'c'*9000,'d'*300])
    out=tmp_path/'mixed'
    client=NIM(lambda data,cli:'{' if len(cli.requests)==2 else None)
    report=runner(client,30000).run(reader,out,source='europe_pmc')
    assert report['status']=='incomplete' and len(client.requests)>3
    retry=NIM()
    result=runner(retry,30000).run(reader,out,source='europe_pmc')
    assert [req for req in retry.requests if 'text_units' in payload(req)]==[client.requests[1]]
    assert any(row['status']=='reused' for row in result['calls'])
    assert result['model_invocations']==len(retry.requests)
    assert all(r['extraction'] in ('completed','reused') for r in result['ledger'].values())


def test_reject_modified_batch_checkpoint(tmp_path):
    reader=papers(tmp_path,['a'*24000])
    out=tmp_path/'partial'
    client=NIM(lambda data,cli:'{' if len(cli.requests)==2 else None)
    runner(client,30000).run(reader,out,source='europe_pmc')
    path=sorted((out/'completed_batches').glob('*.json'))[0]
    saved=json.loads(path.read_bytes())
    saved['response']['accounts']={}
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError,match='checkpoint mismatch'):
        runner(NIM(),30000).run(reader,out,source='europe_pmc')

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import httpx2
import pytest
from openai import APIError
from pydantic import ValidationError

from agent2 import Agent2EvidenceWorkflow
from agent2_material import Agent2MaterialReader
from agent2_nim import NimAgent2Adapter,CapacityError
from agent2_evidence import Extraction,ExtractionWire,Synthesis,native_card,validate_extraction
from agent2_scope import citation_links
from model_roles import HOSTED_JSON_SCHEMA,ORDINARY_JSON
from test_agent2_material import material_run,persist_material_run
from test_execution_organization import execution
from test_nim_evidence import FakeStream,chunk


def claim_response(data,statement='Integrated source observations with limitations'):
    selected=[]
    for node_id in data['nodes']:
        choices=[(key,value) for key,value in data['citation_links'].items() if value['node_id']==node_id]
        selected.append(next((key for key,value in choices if value['kind']=='finding'),choices[0][0]))
    return dict(claims={'C1':dict(support_decision='supported',support_reason='The cited observation matches the stated scope.',statement=statement,
        subjects=[dict(id='fixture_subject',kind='unknown')],
        evidence=[dict(link_id=key,applies_to=[0],role='comparison') for key in selected],limitations=['Limited source observation'])},summary_claims={'C1':True})


MAPS={'read':'accounts','irrelevant':'irrelevant','unprocessed':'unprocessed'}


def hosted_wire(response):
    """Test-side encoder: Extraction-shaped reply -> hosted dispositions wire. A unit in two maps is a fixture bug."""
    keys=[k for name in MAPS.values() for k in response.get(name,{})]
    assert len(keys)==len(set(keys)),'not expressible on the hosted wire'
    rest={k:v for k,v in response.items() if k not in MAPS.values()}
    return dict(dispositions={k:dict(status=status,account=text) for status,name in MAPS.items()
                              for k,text in response.get(name,{}).items()},**rest)


class NIM:
    base_url='https://integrate.api.nvidia.com/v1/'
    max_retries=0
    def __init__(self,respond=None,mode=HOSTED_JSON_SCHEMA):
        self.requests=[];self.respond=respond;self.mode=mode
        self.chat=SimpleNamespace(completions=SimpleNamespace(create=self.create))
    def create(self,**request):
        self.requests.append(deepcopy(request))
        assert request['model']=='nvidia/nemotron-3-ultra-550b-a55b'
        assert request['stream'] is True and request['max_tokens']==16384
        assert ('response_format' in request)==(self.mode==HOSTED_JSON_SCHEMA)
        assert 'schema' in request['messages'][0]['content']
        data=json.loads(request['messages'][1]['content'])
        if 'text_units' in data:assert 'summary_claims' not in request['messages'][0]['content']
        if 'nodes' in data:assert 'accounts' not in request['messages'][0]['content']
        hosted_extract='text_units' in data and self.mode==HOSTED_JSON_SCHEMA
        if hosted_extract:assert 'dispositions' in request['messages'][0]['content'] and 'accounts' not in request['messages'][0]['content']
        def wire(response):return hosted_wire(response) if hosted_extract and isinstance(response,dict) else response
        if self.respond:
            result=self.respond(data,self)
            if isinstance(result,Exception):return FakeStream([chunk('partial'),result])
            if isinstance(result,str):return FakeStream([chunk(result),chunk(finish='stop')])
            if result is not None:return FakeStream([chunk(json.dumps(wire(result))),chunk(finish='stop')])
        if 'text_units' in data:
            response=dict(accounts={u['unit_id']:'Read source text; mechanical account, not scientific approval' for u in data['text_units']},
                findings=[dict(subject=None,conditions=None,result='NEGATIVE' if 'NEGATIVE' in u['text'] else 'POSITIVE',
                    limitations='limited observation',quotes={u['unit_id']:u['text']}) for u in data['text_units']])
        else:
            response=claim_response(data,'NEGATIVE and POSITIVE observations retained' if 'NEGATIVE' in json.dumps(data['nodes']) else 'Integrated source observations')
        return FakeStream([chunk(json.dumps(wire(response))),chunk(finish='stop')])


def runner(client,bound=60000):return Agent2EvidenceWorkflow(NimAgent2Adapter(client,counter=len,bound=bound,output_mode=client.mode))


@pytest.mark.parametrize('stage,schema',[('extract',Extraction),('synthesize',Synthesis)])
def test_response_budget_alone_splits_batches_and_blocks_direct_calls(stage,schema,tmp_path):
    client=NIM()
    flow=runner(client,262144)
    adapter=flow.adapter
    ids=[f'T{i}_0' for i in range(128)]
    def payload(keys):
        if stage=='extract':
            return {'text_units':[dict(unit_id=k,text='Observation') for k in keys]}
        nodes=[dict(id=k,record_ids=[k],items=[dict(native_fact=dict(id='F0',fields=[],context_fact=None))]) for k in keys]
        return dict(nodes={n['id']:n for n in nodes},citation_links=citation_links(nodes))
    cap=adapter.capacity(adapter.request(stage,payload(ids),schema))
    assert cap['input_estimate']+cap['output_reserve']<cap['project_working_bound']
    assert cap['output_estimate']>cap['output_reserve']
    assert cap['status']=='estimate_exceeds_output_budget'
    with pytest.raises(CapacityError,match='estimate_exceeds_output_budget'):
        adapter.complete(stage,payload(ids),schema,tmp_path/'blocked')
    assert not client.requests
    groups=flow._pack(ids,payload,schema,stage)
    assert len(groups)>1 and [k for group in groups for k in group]==ids
    assert all(adapter.fits(stage,payload(group),schema) for group in groups)


def test_output_limited_long_fields_have_distinct_reversible_short_ids(tmp_path):
    text='observations '+('0123456789'*2150)
    reader=papers(tmp_path,[text,text])
    client=NIM()
    report=runner(client,262144).run(reader,tmp_path/'flow',source='europe_pmc')
    assert report['status']=='completed_selected_scope',report['error']
    units=json.loads((Path(report['artifacts'])/'text_plan.json').read_text())
    ids=[u['unit_id'] for u in units]
    assert len(ids)==len(set(ids)) and all(len(k)<21 for k in ids)
    assert {k for row in report['ledger'].values() for k in row['units']}==set(ids)
    for rid in report['ledger']:
        spans=[u for u in units if u['record_id']==rid and u['field_path']=='/abstractText']
        assert len(spans)>1 and spans[0]['start']==0 and spans[-1]['end']==len(text)
        assert all(u['text']==text[u['start']:u['end']] for u in spans)
        assert all(a['start']<b['start']<a['end'] for a,b in zip(spans,spans[1:]))
    assert all(c['capacity']['output_estimate']<=16384 for c in report['calls'])


def test_complete_ledger_native_values_and_actual_nim_request(material_run,tmp_path):
    client=NIM();reader=Agent2MaterialReader(material_run)
    report=runner(client).run(reader,tmp_path/'flow')
    assert report['status']=='completed_selected_scope'
    assert len(report['ledger'])==len(reader.index)==5
    assert all(r['synthesis']=='completed_selected_scope' for r in report['ledger'].values())
    assert report['scientific_acceptance']=='not_validated' and report['hosted_capacity_verified'] is False
    cards=[json.loads(p.read_text()) for p in (Path(report['artifacts'])/'cards').glob('R*.json')]
    values=[v for card in cards for e in card['native_entries'] for v in [e.get('value')]]
    assert 0 in values
    assert any(isinstance(v,dict) and v.get('value') is False for v in values)
    assert any(c['kind']=='native_tractability' and c['text_status']=='not_required' for c in cards)
    assert len(client.requests)==report['model_invocations']
    assert all(c['capacity']['input_estimate']+16384<=60000 for c in report['calls'])
    assert all(c['capacity']['chat_framing']=='unknown' for c in report['calls'])
    assert all(c['capacity']['input_estimate']==len(json.dumps(request,ensure_ascii=False,separators=(',',':')))
               for c,request in zip(report['calls'],client.requests))


def test_native_addresses_and_bibliography_are_not_model_extraction_work():
    raw=dict(protocolSection=dict(descriptionModule=dict(briefSummary='Research summary'),
        contactsLocationsModule=dict(locations=[dict(city='City',zip='123',facility='Site')]),
        identificationModule=dict(nctId='NCT00000001')))
    material=dict(source='clinicaltrials_gov',raw_record=raw)
    card,texts=native_card('R1',material,{})
    assert [t['text'] for t in texts]==['Research summary']
    address=next(e for e in card['native_entries'] if e['pointer']=='/protocolSection/contactsLocationsModule/locations/0')
    assert address['value']==raw['protocolSection']['contactsLocationsModule']['locations'][0]
    _,paper_texts=native_card('R2',dict(source='europe_pmc',raw_record=dict(title='Study',abstractText='Result',authorString='Authors')), {})
    assert {t['text'] for t in paper_texts}=={'Study','Result'}


def test_results_arm_intervention_and_unknown_text_roles_are_explicit(material_run,tmp_path):
    raw=dict(protocolSection=dict(armsInterventionsModule=dict(armGroups=[dict(description='Arm context')],
        interventions=[dict(description='Intervention context')])),resultsSection=dict(
        outcomeMeasuresModule=dict(outcomeMeasures=[dict(description='Outcome observation',
            analyses=[dict(groupDescription='Comparison groups',pValueComment='Statistical caveat')])]),
        adverseEventsModule=dict(description='Adverse event observation'),
        moreInfoModule=dict(limitationsAndCaveats='Results limitation',futureNarrative='Unknown research field')))
    card,texts=native_card('R1',dict(source='clinicaltrials_gov',raw_record=raw),{})
    assert {t['text'] for t in texts}=={'Arm context','Intervention context','Outcome observation',
        'Comparison groups','Statistical caveat','Adverse event observation','Results limitation'}
    assert card['unclassified_text_fields']==[dict(field_path='/resultsSection/moreInfoModule/futureNarrative',
        characters=len('Unknown research field'),status='unclassified_not_text_analyzed')]
    e=execution();e['calls'][-2]['raw_response']['records']=[raw]
    client=NIM();report=runner(client).run_saved(persist_material_run(e,tmp_path),tmp_path/'flow')
    assert report['status']=='incomplete'
    assert any(r['extraction']=='unclassified_fields_pending' for r in report['ledger'].values())


def papers(tmp_path,texts,ids=None):
    e=execution();call=e['calls'][-1]
    call['raw_response']['records']=[dict(id=(ids or [str(i) for i in range(len(texts))])[i],source='MED',
        doi='same-doi' if i<2 else str(i),title='Study report '+str(i),abstractText=t) for i,t in enumerate(texts)]
    call['raw_response']['total_count']=len(texts);call['raw_response']['truncated']=False
    return Agent2MaterialReader(persist_material_run(e,tmp_path))


# Hosted requests also carry the batch wire schema (node IDs, link enum) -> a larger bound for the same 2-extract,
# multi-level shape as ordinary at 32000.
@pytest.mark.parametrize('mode,bound',[(ORDINARY_JSON,32000),(HOSTED_JSON_SCHEMA,36000)])
def test_multiple_batches_contrary_evidence_and_limits_survive_hierarchy(mode,bound,tmp_path):
    reader=papers(tmp_path,['POSITIVE '+('a'*3400),'NEGATIVE '+('b'*3400),'POSITIVE '+('c'*3400),'NEGATIVE '+('d'*3400)],ids=['7','7','8','9'])
    client=NIM(mode=mode);report=runner(client,bound).run(reader,tmp_path/'flow',source='europe_pmc')
    assert report['status']=='completed_selected_scope',report.get('error')
    extract=[json.loads(r['messages'][1]['content']) for r in client.requests if 'text_units' in json.loads(r['messages'][1]['content'])]
    synth=[json.loads(r['messages'][1]['content']) for r in client.requests if 'nodes' in json.loads(r['messages'][1]['content'])]
    assert len(extract)>1 and len(synth)>1
    totals = {k:v for k,v in report['material_status']['inventory'].items() if k != 'by_database'}
    assert all(p['python_availability']['inventory'] == totals for p in synth)
    assert report['material_status']['inventory']['record_count'] == 4
    assert any('NEGATIVE' in json.dumps(p) for p in synth[-1:])
    assert report['root']['retained'] and all(x['claim']['limitations'] for x in report['root']['retained'])
    assert all(x['node_id'] in report['graph'] and x['claim_id'] in report['graph'][x['node_id']]['validated_claims'] for x in report['root']['retained'])
    for payload in synth:
        for node in payload['nodes'].values():
            for claim in node.get('validated_claims',{}).values():
                assert all('citation' not in use for use in claim['evidence'])
            for locator in node.get('retained',[]):
                owned=report['graph'][locator['node_id']]['validated_claims'][locator['claim_id']]
                if locator['node_id']==node['id']:assert 'statement' not in locator
                else:
                    assert locator['statement']==owned['statement'] and locator['limitations']==owned['limitations']
                    assert locator['roles']==sorted({e['role'] for e in owned['evidence']})
    assert len(report['ledger'])==4 and report['independent_study_count'] is None
    assert any(l['id_type']=='PMID' and len(l['record_ids'])==2 for l in report['source_identifier_links'])
    assert all(x['next_full_request_estimate']<x['current_full_request_estimate'] for x in report['level_capacity_progress'])


def test_long_single_document_positions_overlap_do_not_become_multiple_studies(tmp_path):
    text='original '+''.join(str(i%10) for i in range(14000))+' end'
    reader=papers(tmp_path,[text]);client=NIM()
    report=runner(client,30000).run(reader,tmp_path/'flow',source='europe_pmc')
    units=json.loads((Path(report['artifacts'])/'text_plan.json').read_text())
    spans=sorted([u for u in units if u['field_path']=='/abstractText'],key=lambda x:x['start'])
    assert len(spans)>1 and spans[0]['start']==0 and spans[-1]['end']==len(text)
    assert all(u['text']==text[u['start']:u['end']] for u in spans)
    assert all(b['start']<a['end'] for a,b in zip(spans,spans[1:]))
    assert len(report['ledger'])==1 and len({u['record_id'] for u in spans})==1
    card=json.loads(next((Path(report['artifacts'])/'cards').glob('R*.json')).read_text())
    assert all(s['quote']==text[s['start']:s['end']] for f in card['findings'] for s in f['spans'] if s['field_path']=='/abstractText')


def test_model_interrupt_preserves_all_material_and_partial_without_more_calls(material_run,tmp_path):
    failure=APIError('Service temporarily unavailable',request=httpx2.Request('POST',NIM.base_url),
        body={'type':'service_unavailable','code':503})
    client=NIM(lambda p,c:failure);report=runner(client).run_saved(material_run,tmp_path/'flow')
    assert report['status']=='incomplete' and len(report['ledger'])==5
    assert len(client.requests)==1
    assert all(r['synthesis']=='incomplete' for r in report['ledger'].values())
    raw=next((Path(report['artifacts'])/'model_calls').glob('*/raw_result.json'))
    assert json.loads(raw.read_text())['response_text']=='partial'


@pytest.mark.parametrize('kind',['duplicate','unknown','empty_account','wrong_quote'])
def test_invalid_stage_data_cannot_be_promoted_to_complete(material_run,tmp_path,kind):
    def invalid(data,client):
        if 'text_units' not in data:return None
        units=data['text_units'];accounts={u['unit_id']:'read' for u in units}
        if kind=='duplicate':  # valid hosted wire except one unit key sent twice
            first=units[0]['unit_id'];entry='{"status":"read","account":"read"}'
            body=','.join(f'"{u["unit_id"]}":{entry}' for u in units)
            return '{"dispositions":{'+body+f',"{first}":{entry}'+'},"findings":[]}'
        if kind=='unknown':accounts['UNKNOWN']='read'
        if kind=='empty_account':accounts[next(iter(accounts))]=' '
        return dict(accounts=accounts,findings=[dict(result='claim',quotes={units[0]['unit_id']:'not in original'})] if kind=='wrong_quote' else [])
    client=NIM(invalid);report=runner(client).run_saved(material_run,tmp_path/'flow')
    assert report['status']=='incomplete' and len(client.requests)==1


def test_missing_capacity_is_unknown_and_does_not_call_the_model(material_run,tmp_path):
    client=NIM();adapter=NimAgent2Adapter(client,counter=lambda _:None)
    report=Agent2EvidenceWorkflow(adapter).run_saved(material_run,tmp_path/'flow')
    assert report['status']=='incomplete' and not client.requests
    assert any(r['extraction']=='capacity_blocked' for r in report['ledger'].values())


def test_completed_cards_reused_only_for_same_input_and_contract(material_run,tmp_path):
    reader=Agent2MaterialReader(material_run);client=NIM();flow=runner(client);out=tmp_path/'flow'
    first=flow.run(reader,out);before=len(client.requests);second=flow.run(reader,out)
    assert len(second['reused_cards'])==5
    assert all('text_units' not in json.loads(r['messages'][1]['content']) for r in client.requests[before:])
    assert Path(first['artifacts'])!=Path(second['artifacts'])
    reader.question='different question'
    with pytest.raises(ValueError,match='incompatible'):flow.run(reader,out)


def test_output_dir_identity_is_the_material_read_not_source_or_code_bytes(material_run,tmp_path,monkeypatch):
    import agent2_workflow
    reader=Agent2MaterialReader(material_run);flow=runner(NIM());out=tmp_path/'flow'
    flow.run(reader,out)
    # Code edit (the files the earlier identity hashed) and source file bytes that leave the material equal.
    code=tmp_path/'code';code.mkdir()
    for name in ('agent2_workflow.py','agent2_evidence.py','agent2_nim.py','agent2_scope.py','agent2_material.py','schemas.py',
                 'strict_json.py','stage_artifacts.py'):
        (code/name).write_text('# unrelated edit\n',encoding='utf-8')
    monkeypatch.setattr(agent2_workflow,'__file__',str(code/'agent2_workflow.py'))
    for path in (reader.summary_path,Path(reader.organization_path)):
        path.write_text(json.dumps(json.loads(path.read_text(encoding='utf-8')),ensure_ascii=False,indent=4),encoding='utf-8')
    assert len(runner(NIM()).run(Agent2MaterialReader(material_run),out)['reused_cards'])==5
    # A change to the material Agent 2 reads.
    changed=Agent2MaterialReader(material_run);record=next(iter(changed.records.values()))
    record['raw_record']['identity_probe']='changed'
    with pytest.raises(ValueError,match='incompatible'):runner(NIM()).run(changed,out)


def test_cached_card_tampering_and_changed_model_contract_are_not_reused(material_run,tmp_path):
    reader=Agent2MaterialReader(material_run);client=NIM();flow=runner(client);out=tmp_path/'flow'
    flow.run(reader,out)
    changed=runner(client,bound=61000)
    with pytest.raises(ValueError,match='incompatible'):changed.run(reader,out)
    path=next((out/'completed_cards').glob('*.json'))
    data=json.loads(path.read_text());data['card']['anchors']['native_target_id']='WRONG'
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='stored version'):flow.run(reader,out)


def test_saved_collection_and_zero_record_plan_failure_reach_synthesis(monkeypatch,tmp_path):
    from test_evaluated_empty_result import source_execution
    summary=persist_material_run(source_execution(monkeypatch,fail=True),tmp_path)
    org=summary.with_name('organization.json');original=json.loads(org.read_text())
    # An Organizer-only status must not reach synthesis; the failed Plan call must, from the execution.
    original['plan_material_status']=[dict(step_id='forged_step',state='retrieved',call_ids=['forged_call'])]
    org.write_text(json.dumps(original))
    reader=Agent2MaterialReader(summary);client=NIM();report=runner(client).run(reader,tmp_path/'flow')
    assert report['status']=='completed_selected_scope'
    nodes=[node for request in client.requests for node in json.loads(request['messages'][1]['content']).get('nodes',{}).values()]
    availability=[json.loads(r['messages'][1]['content'])['python_availability'] for r in client.requests if 'nodes' in json.loads(r['messages'][1]['content'])]
    assert not any(n.get('kind')=='saved_plan_source_status' for n in nodes)
    statuses=[s for a in availability for s in a['plan_status']+a['collections']]
    assert original['plan_material_status'][0] not in statuses
    # Fixture tractability source raised: zero records, the Plan step still reports its failed call.
    assert any(s.get('step_id')=='tract' and s.get('state')=='source_failed' and s['call_ids'] for s in statuses)
    # Independent native fixture count=100, rows=1: the source collection must remain truncated.
    assert any(s.get('source')=='open_targets' and s.get('truncated') is True for s in statuses)
    manifest=json.loads((tmp_path/'flow/manifest.json').read_text())
    assert set(manifest['sources'])=={'summary_file','organization_file','execution_file','preparation_file'}
    # The organization's own copy never reaches Agent 2 -> not part of the dir identity: the dir stays resumable.
    original['plan_material_status'][0]['state']='not_provided';org.write_text(json.dumps(original))
    assert runner(NIM()).run(Agent2MaterialReader(summary),tmp_path/'flow')['reused_cards']


def test_local_readback_has_only_requested_original_and_one_round(material_run,tmp_path):
    def respond(data,client):
        if 'nodes' not in data:return None
        ids=list(data['nodes']);is_readback=any(k.startswith('readback_') for k in ids)
        return dict(**claim_response(data),readbacks={'one':dict(record_id='R000005',field_path='/abstractText',start=0,end=6)} if not is_readback else {})
    client=NIM(respond);report=runner(client).run_saved(material_run,tmp_path/'flow')
    assert report['status']=='completed_selected_scope',report['error']
    assert len(report['readback_outcomes'])==1
    readbacks=[json.loads(r['messages'][1]['content']) for r in client.requests if 'readback_0' in r['messages'][1]['content']]
    assert readbacks and readbacks[0]['nodes']['readback_0']['text']=='Source'
    assert all('materials' not in x and 'records' not in x for x in readbacks)


def test_structured_card_parts_keep_drug_phase_target_and_complete_indication_rows(tmp_path):
    e=execution();call=e['calls'][1]
    call['raw_response']={'target':{'id':'T','drugAndClinicalCandidates':{'count':1,'rows':[
        {'drug':{'id':'CHEMBL9','name':'Drug','maximumClinicalStage':'PHASE_2'},'maxClinicalStage':'PHASE_2',
         'diseases':[{'disease':{'id':str(i),'name':'Indication '+str(i)+'x'*150}} for i in range(80)]}]}}}
    def compact(data,client):
        response=claim_response(data);response['claims']['C1']['limitations']=[]
        return response
    reader=Agent2MaterialReader(persist_material_run(e,tmp_path));client=NIM(compact)
    # Claims plus typed scope use more schema space than the former assessments.
    # This mock character budget still forces native-row partitioning.
    report=runner(client,32000).run(reader,tmp_path/'flow',drug_id='CHEMBL9')
    assert report['status']=='completed_selected_scope',report['error']
    parts=[n for n in report['graph'].values() if n.get('card_id')=='R000001']
    assert len(parts)>1
    assert all(p['anchors']['drug']['maximumClinicalStage']=='PHASE_2' and p['anchors']['native_target_id']=='T' for p in parts)
    for part in parts:
        available=part['fact_context']+[x['native_fact'] for x in part['items'] if 'native_fact' in x]
        assert any(f['pointer']=='/maxClinicalStage' and f['value']=='PHASE_2' for fact in available for f in fact['fields'])
    indications=[f for p in parts for x in p['items'] if 'native_fact' in x for f in x['native_fact']['fields'] if f['pointer'].startswith('/diseases/')]
    assert len(indications)==80 and all('disease' in item['value'] for item in indications)


def test_oversized_atomic_entry_stays_unprocessed_instead_of_being_trimmed(material_run,tmp_path):
    reader=Agent2MaterialReader(material_run)
    # This fixture mutation intentionally models an oversized saved native item;
    # production reader validation occurred before the in-memory test seam.
    sid=next(k for k,v in reader.records.items() if v['source']=='chembl')
    reader.records[sid]['raw_record']['mechanism_of_action']='x'*60000
    client=NIM();report=runner(client,24000).run(reader,tmp_path/'flow',source='chembl')
    assert report['status']=='incomplete' and report['card_states']['R000001']['status']=='capacity_blocked'
    card=json.loads((Path(report['artifacts'])/'cards/R000001.json').read_text())
    assert any(x.get('value')=='x'*60000 for x in card['native_entries'])
    assert not client.requests


def test_no_capacity_progress_is_not_an_infinite_summary_loop(material_run,tmp_path):
    def grows(data,client):
        if 'nodes' not in data:return None
        return claim_response(data,'x'*50000)
    client=NIM(grows);report=runner(client,22000).run_saved(material_run,tmp_path/'flow')
    assert report['status']=='incomplete' and report['error']
    assert len(client.requests)<10  # Derived fixture graph, not a product call-limit setting.


@pytest.mark.parametrize('error',['unknown','duplicate','empty'])
def test_synthesis_references_and_accounts_are_strict(material_run,tmp_path,error):
    def invalid(data,client):
        if 'nodes' not in data:return None
        refs=list(data['nodes'])
        if error=='duplicate':return '{"claims":{},"claims":{}}'
        result=claim_response(data)
        if error=='unknown':result['claims']['C1']['evidence'][0]['link_id']='UNKNOWN'
        if error=='empty':result['claims']['C1']['statement']=' '
        return result
    client=NIM(invalid);report=runner(client).run_saved(material_run,tmp_path/'flow')
    assert report['status']=='incomplete'


def test_extraction_cannot_attach_a_finding_to_two_different_records(tmp_path):
    reader=papers(tmp_path,['First report','Second report'])
    def mixed(data,client):
        if 'text_units' not in data:return None
        units=data['text_units'];first=units[0];other=next(u for u in units if u['record_id']!=first['record_id'])
        return dict(accounts={u['unit_id']:'read' for u in units},
                    findings=[dict(result='mixed',quotes={first['unit_id']:first['text'],other['unit_id']:other['text']})])
    client=NIM(mixed);report=runner(client).run(reader,tmp_path/'flow',source='europe_pmc')
    assert report['status']=='incomplete' and len(client.requests)==1


@pytest.mark.parametrize('extra', [None, ('/abstractText', 5), ('/title', 6), ('/missing', 6)])
def test_only_exact_loaded_readbacks_are_resolved(material_run,tmp_path,extra):
    def asks(data,client):
        if 'nodes' not in data:return None
        requests = {'again':dict(record_id='R000005',field_path='/abstractText',start=0,end=6)}
        if extra and ('readback_0' in data['nodes'] or extra[0] == '/missing'):
            requests['other'] = dict(record_id='R000005',field_path=extra[0],start=0,end=extra[1])
        return dict(**claim_response(data), readbacks=requests)
    client=NIM(asks);report=runner(client).run_saved(material_run,tmp_path/'flow')
    assert report['status'] == ('incomplete' if extra else 'completed_selected_scope')
    requests = report['root']['result']['readbacks']
    assert 'again' in requests and report['pending_readbacks'] == ([requests['other']] if extra else [])
    assert len(client.requests)==3
    statuses = [row['status'] for row in report['readback_outcomes']]
    assert statuses == (['local_range_loaded','unresolved'] if extra and extra[0]=='/missing' else ['local_range_loaded'])


_AGENT2_MESSAGES = '''
import json, sys
from agent2_evidence import Extraction, Synthesis
from agent2_nim import NimAgent2Adapter
from agent2_scope import scope_catalog
identity = dict(mention='CLDN18.2', binding=dict(status='verified', parent_gene_id='ENSG1', parent_gene='CLDN18',
    original_mention='CLDN18.2', source_matches=[dict(scope='source_verified_isoform_parent',
                                                      isoform=dict(ids=['P56856-1', 'P56856-2', 'Q00000-3']))]))
catalog, _ = scope_catalog({}, [identity])
adapter = NimAgent2Adapter(None, counter=len)
requests = [adapter.request(stage, dict(subject_catalog=catalog), schema)
            for stage, schema in (('extract', Extraction), ('synthesize', Synthesis))]
sys.stdout.buffer.write(json.dumps([r['messages'] for r in requests], ensure_ascii=False).encode('utf-8'))
'''


def test_agent2_messages_do_not_depend_on_the_hash_seed():
    import os
    import subprocess
    import sys
    root = Path(__file__).parents[1]
    outputs = {subprocess.run([sys.executable, '-c', _AGENT2_MESSAGES], cwd=root, capture_output=True, check=True,
                              env={**os.environ, 'PYTHONHASHSEED': str(seed)}).stdout for seed in range(4)}
    assert len(outputs) == 1 and b'P56856-2' in outputs.pop()


@pytest.mark.parametrize('change',['subject_catalog','synthesis_instructions'])
def test_output_dir_identity_binds_derived_inputs_and_prompt_text(material_run,tmp_path,monkeypatch,change):
    import agent2_workflow
    reader=Agent2MaterialReader(material_run);out=tmp_path/'flow'
    runner(NIM()).run(reader,out)
    if change=='subject_catalog':  # derived input only: view, context and instruction text unchanged
        real=agent2_workflow.scope_catalog
        def catalog(materials,identities):
            subjects,record_subjects=real(materials,identities)
            return {**subjects,'EXTRA':dict(id='EXTRA',kind='gene')},record_subjects
        monkeypatch.setattr(agent2_workflow,'scope_catalog',catalog)
    else:  # synthesis instruction text only: schema and inputs unchanged
        real=NimAgent2Adapter.request
        def request(self,stage,payload,schema):
            result=real(self,stage,payload,schema)
            if stage=='synthesize':result['messages'][0]['content']+=' Changed instruction.'
            return result
        monkeypatch.setattr(NimAgent2Adapter,'request',request)
    with pytest.raises(ValueError,match='incompatible'):runner(NIM()).run(Agent2MaterialReader(material_run),out)


def test_a_dir_of_the_code_file_hash_scheme_is_refused_before_any_call_or_write(material_run,tmp_path):
    """Old dir identity (input_hash over code-file sha256s, no today's identity fields): never resumed or migrated."""
    out=tmp_path/'old';(out/'completed_cards').mkdir(parents=True);(out/'run_001').mkdir()
    (out/'manifest.json').write_text(json.dumps(dict(input_hash='a'*64,question='q',implementation_hashes={'agent2_workflow.py':'b'*64})),encoding='utf-8')
    (out/'completed_cards'/f'{"c"*16}.json').write_text('{"cache_key": "%s"}'%('c'*64),encoding='utf-8')
    before={p.relative_to(out):p.read_bytes() for p in out.rglob('*') if p.is_file()}
    client=NIM()
    with pytest.raises(ValueError,match='incompatible.*earlier identity scheme'):runner(client).run(Agent2MaterialReader(material_run),out)
    assert not client.requests and {p.relative_to(out):p.read_bytes() for p in out.rglob('*') if p.is_file()}==before
    assert sorted(p.name for p in out.iterdir())==['completed_cards','manifest.json','run_001']


@pytest.mark.parametrize('manifest',['{}','null','[]','{"input_hash": 1}','{"input_hash": "0"}'])
def test_a_present_malformed_manifest_is_refused_before_any_call_or_write(material_run,tmp_path,manifest):
    """A manifest.json that exists is never treated as absent or overwritten, whatever it holds (main refused the
    first five too, by KeyError/TypeError/mismatch)."""
    out=tmp_path/'flow'
    out.mkdir();(out/'manifest.json').write_text(manifest,encoding='utf-8')
    before=sorted(p.relative_to(out) for p in out.rglob('*'))
    client=NIM()
    with pytest.raises(ValueError,match='manifest|incompatible'):runner(client).run(Agent2MaterialReader(material_run),out)
    assert not client.requests and sorted(p.relative_to(out) for p in out.rglob('*'))==before
    assert (out/'manifest.json').read_text(encoding='utf-8')==manifest


ABSENT='These units hold no dose-response data'


def test_absence_notes_are_kept_on_their_extract_call_and_never_become_evidence(material_run,tmp_path):
    """The batch's absence goes in `absent`; quoted findings still extract; the notes reach no card, claim or synthesis request."""
    def respond(data,client):
        if 'text_units' not in data:return None
        return dict(accounts={u['unit_id']:'Read source text' for u in data['text_units']},absent=[ABSENT],
                    findings=[dict(result='Observation',quotes={u['unit_id']:u['text']}) for u in data['text_units']])
    client=NIM(respond);out=tmp_path/'flow';report=runner(client).run(Agent2MaterialReader(material_run),out)
    extract=[c for c in report['calls'] if c['stage']=='extract']
    assert report['status']=='completed_selected_scope' and extract and all(c['absent']==[ABSENT] for c in extract)
    synthesis=[r for r in client.requests if 'text_units' not in json.loads(r['messages'][1]['content'])]
    assert synthesis and not any(ABSENT in json.dumps(r,ensure_ascii=False) for r in synthesis)
    assert ABSENT not in json.dumps([report['root'],report['graph'],report['ledger']],ensure_ascii=False)
    assert not any(ABSENT in p.read_text(encoding='utf-8') for p in [*out.rglob('cards/*.json'),*out.glob('completed_cards/*.json')])


def test_a_finding_without_quotes_is_still_rejected_beside_absence_notes():
    from pydantic import ValidationError
    with pytest.raises(ValidationError) as caught:
        Extraction.model_validate(dict(accounts={'T1':'Read'},absent=['No dosing data in these units'],
            findings=[dict(result='Observation',quotes={'T1':'x'}),dict(result='No dosing data',quotes={})]))
    assert [(e['loc'],e['type']) for e in caught.value.errors()]==[(('findings',1,'quotes'),'too_short')]
    with pytest.raises(ValidationError,match='absent'):Extraction.model_validate(dict(accounts={'T1':'Read'},absent=['  ']))


def _pre_absence_extraction():
    from agent2_evidence import StageModel,TextFinding
    from pydantic import Field
    class Extraction(StageModel):  # the contract before `absent`: same title, fields and order
        accounts: dict[str,str]
        findings: list[TextFinding] = Field(default_factory=list)
        irrelevant: dict[str,str] = Field(default_factory=dict)
        unprocessed: dict[str,str] = Field(default_factory=dict)
    return Extraction


def test_a_dir_written_under_the_pre_absence_extraction_schema_is_refused_and_its_report_still_loads(material_run,tmp_path,monkeypatch):
    """Its completed cards lack batch absence notes -> not today's extraction: refused before any call or write."""
    from stage_artifacts import load_agent2_report
    old=_pre_absence_extraction();real=NimAgent2Adapter.request;out=tmp_path/'flow'
    with monkeypatch.context() as patch:
        patch.setattr(NimAgent2Adapter,'request',lambda self,stage,payload,schema:real(self,stage,payload,old if stage=='extract' else schema))
        # Pre-absence dirs predate hosted mode -> ordinary only.
        runner(NIM(mode=ORDINARY_JSON)).run(Agent2MaterialReader(material_run),out)
    saved=out/'run_001'/'report.json';data=json.loads(saved.read_text(encoding='utf-8'))
    for call in data['calls']:call.pop('absent',None)  # a real pre-absence report has no such key
    saved.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    before={p.relative_to(out):p.read_bytes() for p in out.rglob('*') if p.is_file()}
    client=NIM(mode=ORDINARY_JSON)
    with pytest.raises(ValueError,match='incompatible'):runner(client).run(Agent2MaterialReader(material_run),out)
    assert not client.requests and {p.relative_to(out):p.read_bytes() for p in out.rglob('*') if p.is_file()}==before
    assert load_agent2_report(out/'run_001'/'report.json').status=='completed_selected_scope'


def test_absence_notes_survive_a_run_interrupted_after_extraction(material_run,tmp_path,monkeypatch):
    """Hard stop after the extract calls, before any later call re-saves the rows -> model_calls.json already holds the notes."""
    import agent2_workflow
    def respond(data,client):
        return dict(accounts={u['unit_id']:'Read source text' for u in data['text_units']},absent=[ABSENT],
                    findings=[dict(result='Observation',quotes={u['unit_id']:u['text']}) for u in data['text_units']])
    def stop(findings):raise KeyboardInterrupt
    monkeypatch.setattr(agent2_workflow,'exact_findings',stop)
    out=tmp_path/'flow'
    with pytest.raises(KeyboardInterrupt):runner(NIM(respond)).run(Agent2MaterialReader(material_run),out)
    calls=[c for p in out.rglob('model_calls.json') for c in json.loads(p.read_text(encoding='utf-8'))]
    extract=[c for c in calls if c['stage']=='extract']
    assert extract and all(c.get('absent')==[ABSENT] for c in extract)


def _stage_payloads():
    nodes=[dict(id=k,record_ids=['R000001'],items=[dict(native_fact=dict(id='F0',fields=[],context_fact=None))]) for k in ('N1','N2')]
    return (('extract',{'text_units':[dict(unit_id=k,record_id='R000001',text='Observation') for k in ('T1_0','T2_0')]},Extraction),
            ('synthesize',dict(nodes={n['id']:n for n in nodes},citation_links=citation_links(nodes)),Synthesis))


def test_hosted_wire_schema_lists_only_this_batch_ids_without_grammar_unsupported_keys():
    from agent2_nim import wire_schema
    (_,units,_),(_,nodes,_)=_stage_payloads()
    extract=wire_schema('extract',units,Extraction)
    quotes=extract['$defs']['TextFinding']['properties']['quotes']
    # A foreign key (e.g. an invented quote label) is outside the grammar: listed IDs only, nothing else.
    assert list(quotes['properties'])==['T1_0','T2_0'] and quotes['additionalProperties'] is False and quotes['minProperties']==1
    synth=wire_schema('synthesize',nodes,Synthesis)
    for name in ('UnusedBatch','ResearchNeed'):
        field=synth['$defs'][name]['properties']['references']
        assert list(field['properties'])==['N1','N2'] and field['additionalProperties'] is False
    assert synth['$defs']['CitationUse']['properties']['link_id']['enum']==['L0','L1']
    empty=wire_schema('synthesize',dict(nodes=nodes['nodes'],citation_links={}),Synthesis)
    assert all(empty['properties'][k]['additionalProperties'] is False and not empty['properties'][k]['properties']
               for k in ('claims','summary_claims'))
    text=json.dumps([extract,synth,empty])
    assert '"propertyNames"' not in text and '"not"' not in text
    # Plain schema unchanged: local validation still owns every rule.
    assert Extraction.model_json_schema()['properties']['accounts']['additionalProperties']=={'type':'string'}


def test_hosted_extraction_wire_requires_every_unit_once_under_one_status():
    from agent2_nim import wire_schema
    (_,units,_),_=_stage_payloads()
    extract=wire_schema('extract',units,Extraction)
    # Three maps are off the wire: a unit listed in accounts and again in irrelevant is not a valid instance.
    assert not {'accounts','irrelevant','unprocessed'}&set(extract['properties']) and extract['additionalProperties'] is False
    assert extract['required']==['dispositions']
    dispositions=extract['properties']['dispositions']
    # Every batch unit a required property, nothing else allowed -> each unit exactly once, no foreign or missing key.
    assert list(dispositions['properties'])==dispositions['required']==['T1_0','T2_0']
    assert dispositions['additionalProperties'] is False and 'UNKNOWN' not in dispositions['properties']
    assert all(v=={'$ref':'#/$defs/UnitDisposition'} for v in dispositions['properties'].values())
    # One status per unit: a unit cannot be read and irrelevant at once.
    value=extract['$defs']['UnitDisposition']
    assert value['properties']['status']['enum']==['read','irrelevant','unprocessed'] and value['properties']['status']['type']=='string'
    assert value['required']==['status','account'] and value['properties']['account']['minLength']==1 and value['additionalProperties'] is False
    assert '"propertyNames"' not in json.dumps(extract) and '"not"' not in json.dumps(extract)


def test_hosted_wire_decodes_statuses_into_the_three_extraction_maps():
    wire=ExtractionWire.model_validate(dict(dispositions={'T1':dict(status='read',account='Read'),
        'T2':dict(status='irrelevant',account='Unrelated'),'T3':dict(status='unprocessed',account='Not handled')},
        findings=[dict(result='Observed',quotes={'T1':'Observation'})],absent=[ABSENT]))
    decoded=wire.decode()
    assert isinstance(decoded,Extraction) and decoded.accounts=={'T1':'Read'}
    assert decoded.irrelevant=={'T2':'Unrelated'} and decoded.unprocessed=={'T3':'Not handled'}
    assert decoded.absent==[ABSENT] and decoded.findings[0].quotes=={'T1':'Observation'}
    with pytest.raises(ValidationError):ExtractionWire.model_validate(dict(dispositions={'T1':dict(status='read',account=' ')}))
    with pytest.raises(ValidationError):ExtractionWire.model_validate(dict(dispositions={'T1':dict(status='skipped',account='Read')}))


def test_hosted_extract_call_saves_decoded_extraction_and_raw_wire_text(tmp_path):
    payload={'text_units':[dict(unit_id=k,record_id='R000001',field_path='/abstractText',start=0,text='Observation') for k in ('T1_0','T2_0')]}
    wire=dict(dispositions={'T1_0':dict(status='read',account='Read'),'T2_0':dict(status='irrelevant',account='Unrelated')},
              findings=[dict(result='Observed',quotes={'T1_0':'Observation'})])
    client=NIM(lambda data,_:json.dumps(wire));adapter=NimAgent2Adapter(client,counter=len)
    parsed=adapter.complete('extract',payload,Extraction,tmp_path/'call')
    assert parsed.accounts=={'T1_0':'Read'} and parsed.irrelevant=={'T2_0':'Unrelated'} and parsed.unprocessed=={}
    assert json.loads((tmp_path/'call'/'parsed.json').read_text(encoding='utf8'))==parsed.model_dump(mode='json')
    assert json.loads(json.loads((tmp_path/'call'/'raw_result.json').read_text(encoding='utf8'))['response_text'])==wire
    assert validate_extraction(parsed,payload['text_units'])[0]['spans'][0]['quote']=='Observation'
    assert adapter.contract['protocol']=='hosted_batch_schema_strict_json_links_v2'
    # The three-map shape (live failure) is not the hosted reply shape: rejected before decoding.
    old=dict(accounts={'T1_0':'Read','T2_0':'Read'},irrelevant={'T2_0':'Unrelated'})
    with pytest.raises(ValidationError):NimAgent2Adapter(NIM(lambda data,_:json.dumps(old)),counter=len).complete('extract',payload,Extraction,tmp_path/'old')


@pytest.mark.parametrize('stage,payload,schema',_stage_payloads())
def test_hosted_request_sends_and_records_the_batch_response_format(stage,payload,schema,tmp_path):
    counted=[]
    def counter(text):counted.append(text);return len(text)
    response=dict(accounts={'T1_0':'Read','T2_0':'Read'}) if stage=='extract' else dict(claims={},
        not_used=[dict(references={'N1':True,'N2':True},reason='No research content')])
    client=NIM(lambda data,_:response);adapter=NimAgent2Adapter(client,counter=counter)
    adapter.complete(stage,payload,schema,tmp_path/'call')
    sent=client.requests[0]['response_format']
    assert sent==dict(type='json_schema',json_schema=dict(name='agent2_'+stage,schema=json.loads(json.dumps(
        __import__('agent2_nim').wire_schema(stage,payload,schema)))))
    saved=json.loads((tmp_path/'call'/'request.json').read_text(encoding='utf8'))
    raw=json.loads((tmp_path/'call'/'raw_result.json').read_text(encoding='utf8'))
    assert saved['response_format']==raw['response_format']==sent
    assert raw['model_role']['output_mode']==HOSTED_JSON_SCHEMA==adapter.contract['model_role']['output_mode']
    assert json.dumps(sent['json_schema']['schema'],ensure_ascii=False,separators=(',',':')) in counted[0]  # capacity counts the schema


# Frozen ordinary messages: extraction and adapter contract from efa8091, synthesis
# updated for citation comparability and compact synthesis schema text.
_ORDINARY_BYTES={'extract':'f0c08272ab73f7a50a42abc32644380d165492bd69838986007c594396c09e47',
                 'synthesize':'9b8edce8d51f88241332a8a5d7903ba404b0fda95206a76e5fc6ca3290f2b344',
                 'contract':'149e50159b3b877b9f6fc215059c68e1da53cff38a42320523bab826abe26fa2'}


def test_ordinary_mode_sends_no_response_format_and_matches_pinned_request_bytes(tmp_path):
    import hashlib
    def sha(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    adapter=NimAgent2Adapter(NIM(mode=ORDINARY_JSON),counter=len,output_mode=ORDINARY_JSON)
    nodes=[dict(id='N1',record_ids=['R000001'],items=[dict(native_fact=dict(id='F0',fields=[],context_fact=None))])]
    payloads={'extract':({'text_units':[dict(unit_id='T1_0',record_id='R000001',text='Observation')]},Extraction),
              'synthesize':(dict(nodes={n['id']:n for n in nodes},citation_links=citation_links(nodes)),Synthesis)}
    for stage,(payload,schema) in payloads.items():
        request=adapter.request(stage,payload,schema)
        assert 'response_format' not in request and sha(request)==_ORDINARY_BYTES[stage]
    assert sha(adapter.contract)==_ORDINARY_BYTES['contract']
    adapter.complete('extract',{'text_units':[dict(unit_id='T1_0',record_id='R000001',text='Observation')]},Extraction,tmp_path/'call')
    raw=json.loads((tmp_path/'call'/'raw_result.json').read_text(encoding='utf8'))
    assert 'response_format' not in raw and raw['model_role']['output_mode']==ORDINARY_JSON


def test_output_mode_is_part_of_output_dir_identity(material_run,tmp_path):
    out=tmp_path/'flow'
    assert runner(NIM()).run(Agent2MaterialReader(material_run),out)['status']=='completed_selected_scope'
    client=NIM(mode=ORDINARY_JSON)
    with pytest.raises(ValueError,match='incompatible'):runner(client).run(Agent2MaterialReader(material_run),out)
    assert not client.requests
    assert runner(NIM(mode=ORDINARY_JSON)).run(Agent2MaterialReader(material_run),tmp_path/'ordinary')['status']=='completed_selected_scope'
    with pytest.raises(ValueError,match='Unknown Agent2 output mode'):NimAgent2Adapter(NIM(),counter=len,output_mode='json_object')


def test_a_padded_disposition_key_cannot_replace_a_unit_disposition():
    """The provider broke the grammar with ' T1_0': refused, not folded into T1_0 by whitespace stripping."""
    from pydantic import ValidationError
    from agent2_evidence import ExtractionWire
    with pytest.raises(ValidationError,match='exact unit ids'):
        ExtractionWire.model_validate(dict(dispositions={'T1_0':dict(status='irrelevant',account='off topic'),
            ' T1_0':dict(status='read',account='read')},findings=[dict(result='x',quotes={'T1_0':'x'})]))

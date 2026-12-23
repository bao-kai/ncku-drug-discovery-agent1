from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import httpx2
import pytest
from openai import APIError

from agent2 import Agent2EvidenceWorkflow
from agent2_material import Agent2MaterialReader
from agent2_nim import NimAgent2Adapter,CapacityError
from agent2_evidence import Extraction,Synthesis,native_card,validate_extraction
from agent2_scope import citation_links
from test_agent2_material import material_run,persist_material_run
from test_execution_organization import execution
from test_nim_evidence import FakeStream,chunk


def claim_response(data,statement='Integrated source observations with limitations'):
    selected=[]
    for node_id in data['nodes']:
        choices=[(key,value) for key,value in data['citation_links'].items() if value['node_id']==node_id]
        selected.append(next((key for key,value in choices if value['kind']=='finding'),choices[0][0]))
    return dict(claims={'C1':dict(statement=statement,
        subjects=[dict(id='fixture_subject',kind='unknown')],
        evidence=[dict(link_id=key,applies_to=[0],role='comparison') for key in selected],limitations=['Limited source observation'])},summary_claims={'C1':True})


class NIM:
    base_url='https://integrate.api.nvidia.com/v1/'
    max_retries=0
    def __init__(self,respond=None):
        self.requests=[];self.respond=respond
        self.chat=SimpleNamespace(completions=SimpleNamespace(create=self.create))
    def create(self,**request):
        self.requests.append(deepcopy(request))
        assert request['model']=='nvidia/nemotron-3-ultra-550b-a55b'
        assert request['stream'] is True and request['max_tokens']==16384
        assert 'response_format' not in request
        assert 'schema' in request['messages'][0]['content']
        data=json.loads(request['messages'][1]['content'])
        if 'text_units' in data:assert 'summary_claims' not in request['messages'][0]['content']
        if 'nodes' in data:assert 'accounts' not in request['messages'][0]['content']
        if self.respond:
            result=self.respond(data,self)
            if isinstance(result,Exception):return FakeStream([chunk('partial'),result])
            if isinstance(result,str):return FakeStream([chunk(result),chunk(finish='stop')])
            if result is not None:return FakeStream([chunk(json.dumps(result)),chunk(finish='stop')])
        if 'text_units' in data:
            response=dict(accounts={u['unit_id']:'Read source text; mechanical account, not scientific approval' for u in data['text_units']},
                findings=[dict(subject=None,conditions=None,result='NEGATIVE' if 'NEGATIVE' in u['text'] else 'POSITIVE',
                    limitations='limited observation',quotes={u['unit_id']:u['text']}) for u in data['text_units']])
        else:
            response=claim_response(data,'NEGATIVE and POSITIVE observations retained' if 'NEGATIVE' in json.dumps(data['nodes']) else 'Integrated source observations')
        return FakeStream([chunk(json.dumps(response)),chunk(finish='stop')])


def runner(client,bound=60000):return Agent2EvidenceWorkflow(NimAgent2Adapter(client,counter=len,bound=bound))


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


def test_multiple_batches_contrary_evidence_and_limits_survive_hierarchy(tmp_path):
    reader=papers(tmp_path,['POSITIVE '+('a'*3400),'NEGATIVE '+('b'*3400),'POSITIVE '+('c'*3400),'NEGATIVE '+('d'*3400)],ids=['7','7','8','9'])
    client=NIM();report=runner(client,32000).run(reader,tmp_path/'flow',source='europe_pmc')
    assert report['status']=='completed_selected_scope',report.get('error')
    extract=[json.loads(r['messages'][1]['content']) for r in client.requests if 'text_units' in json.loads(r['messages'][1]['content'])]
    synth=[json.loads(r['messages'][1]['content']) for r in client.requests if 'nodes' in json.loads(r['messages'][1]['content'])]
    assert len(extract)>1 and len(synth)>1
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
        if kind=='duplicate':return '{"accounts":{},"accounts":{}}'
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


def test_second_readback_round_remains_pending_not_automatically_executed(material_run,tmp_path):
    def asks(data,client):
        if 'nodes' not in data:return None
        return dict(**claim_response(data),readbacks={'again':dict(record_id='R000005',field_path='/abstractText',start=0,end=6)})
    client=NIM(asks);report=runner(client).run_saved(material_run,tmp_path/'flow')
    assert report['status']=='incomplete' and report['pending_readbacks']
    assert len(client.requests)==3 and len(report['readback_outcomes'])==1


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


def _main_scheme_dir(reader,adapter,done,directory,question=None,build=None,cards=True,request=lambda text:text):
    """Dir as an old-scheme build (code-file hashes; default: the 78bfc52 checkout) left it when stopped before synthesis:
    manifest, completed cards keyed by its input_hash (none if `cards` is false), an interrupted run_001 with the
    extraction requests it logged; `request` edits each logged request's text (None: not logged). Cards and requests
    transplanted from a completed run `done`."""
    import hashlib
    from agent2_nim import digest
    from agent2_workflow import MAIN_SCHEME_BUILDS
    view=reader.select()
    files={k:view['material_delivery'].get(k) for k in ('preparation_file','execution_file')}
    files.update(summary_file=str(reader.summary_path),organization_file=reader.organization_path)
    manifest=dict(source_run_id=reader.run_id,question=question or view['original_question'],scope=view['scope'],
        sources={k:dict(path=p,sha256=hashlib.sha256(Path(p).read_bytes()).hexdigest()) for k,p in files.items() if p and Path(p).is_file()},
        model_contract=adapter.contract,extraction_contract=digest(adapter.request('extract',{},Extraction)),
        synthesis_contract=Synthesis.model_json_schema(),implementation_hashes=build or {k:min(v) for k,v in MAIN_SCHEME_BUILDS.items()})
    old=digest(manifest)
    (directory/'completed_cards').mkdir(parents=True);(directory/'run_001'/'cards').mkdir(parents=True)
    for request_file in (done/'run_001'/'model_calls').glob('*_extract/request.json'):
        text=request(request_file.read_text(encoding='utf-8'))
        target=directory/'run_001'/'model_calls'/request_file.parent.name;target.mkdir(parents=True)
        if text is not None:(target/'request.json').write_text(text,encoding='utf-8')
    (directory/'manifest.json').write_text(json.dumps(dict(input_hash=old,**manifest)),encoding='utf-8')
    done_cards={c['card']['record_id']:c for c in (json.loads(p.read_text(encoding='utf-8')) for p in (done/'completed_cards').glob('*.json'))}
    for i,sid in enumerate(view['materials'] if cards else ()):
        rid=f'R{i+1:06d}';card,texts=native_card(rid,view['materials'][sid],view['references'][sid])
        key=digest([old,rid,card,texts])
        (directory/'completed_cards'/f'{key[:16]}.json').write_text(json.dumps(dict(done_cards[rid],cache_key=key)),encoding='utf-8')
    return old


def test_a_dir_interrupted_under_the_code_file_hash_scheme_resumes_with_its_cards(material_run,tmp_path):
    reader=Agent2MaterialReader(material_run);runner(NIM()).run(reader,tmp_path/'done')
    old=_main_scheme_dir(reader,runner(NIM()).adapter,tmp_path/'done',tmp_path/'main')
    client=NIM();report=runner(client).run(Agent2MaterialReader(material_run),tmp_path/'main')
    assert report['status']=='completed_selected_scope' and len(report['reused_cards'])==5
    assert all('text_units' not in json.loads(r['messages'][1]['content']) for r in client.requests)
    assert json.loads((tmp_path/'main/manifest.json').read_text(encoding='utf-8'))['migrated_from']==old
    assert len(runner(NIM()).run(Agent2MaterialReader(material_run),tmp_path/'main')['reused_cards'])==5  # after migration
    # What that scheme refused stays refused: here a different question.
    _main_scheme_dir(reader,runner(NIM()).adapter,tmp_path/'done',tmp_path/'other',question='different question')
    with pytest.raises(ValueError,match='incompatible'):runner(NIM()).run(Agent2MaterialReader(material_run),tmp_path/'other')


@pytest.mark.parametrize('stop',['first_request_cut','requests_not_logged','request_with_trace_metadata'])
def test_old_scheme_resume_needs_no_request_log(material_run,tmp_path,stop):
    """A known old-scheme build resumes as it did under its own build, whatever its optional request logs hold."""
    reader=Agent2MaterialReader(material_run);fresh=NIM();runner(fresh).run(reader,tmp_path/'done')
    first=[True]
    def cut(text):  # stopped 100 characters into its first request, before any model call or card
        if not first[0]:return None
        first[0]=False;return text[:100]
    edit=dict(first_request_cut=cut,requests_not_logged=lambda text:None,
              request_with_trace_metadata=lambda text:json.dumps(dict(json.loads(text),trace=dict(attempt=1))))[stop]
    _main_scheme_dir(reader,runner(NIM()).adapter,tmp_path/'done',tmp_path/'main',cards=stop!='first_request_cut',request=edit)
    client=NIM();report=runner(client).run(Agent2MaterialReader(material_run),tmp_path/'main')
    assert report['status']=='completed_selected_scope'
    if stop=='first_request_cut':  # retried from scratch: every call a fresh run makes
        assert not report['reused_cards'] and len(client.requests)==len(fresh.requests)
    else:assert len(report['reused_cards'])==5


@pytest.mark.parametrize('manifest',['{}','null','[]','{"input_hash": 1}','{"input_hash": "0"}','migrated_from_not_text'])
def test_a_present_malformed_manifest_is_refused_before_any_call_or_write(material_run,tmp_path,manifest):
    """A manifest.json that exists is never treated as absent or overwritten, whatever it holds (main refused the
    first five too, by KeyError/TypeError/mismatch)."""
    out=tmp_path/'flow'
    if manifest=='migrated_from_not_text':  # today's own hash, broken migration record
        runner(NIM()).run(Agent2MaterialReader(material_run),out)
        manifest=json.dumps(dict(json.loads((out/'manifest.json').read_text(encoding='utf-8')),migrated_from=5))
    out.mkdir(exist_ok=True);(out/'manifest.json').write_text(manifest,encoding='utf-8')
    before=sorted(p.relative_to(out) for p in out.rglob('*'))
    client=NIM()
    with pytest.raises(ValueError,match='manifest|incompatible'):runner(client).run(Agent2MaterialReader(material_run),out)
    assert not client.requests and sorted(p.relative_to(out) for p in out.rglob('*'))==before
    assert (out/'manifest.json').read_text(encoding='utf-8')==manifest


def test_another_old_scheme_build_is_refused_before_any_call_or_write(material_run,tmp_path):
    """Its requests may differ from today's (here: an extra shared instruction, logged), so its cards are not today's;
    refused as every old-scheme build refused another one's dir."""
    from agent2_workflow import MAIN_SCHEME_BUILDS
    reader=Agent2MaterialReader(material_run);runner(NIM()).run(reader,tmp_path/'done')
    def selection_policy(text):
        request=json.loads(text);payload=json.loads(request['messages'][1]['content'])
        payload['selection_policy']='Only consider the first result'
        request['messages'][1]['content']=json.dumps(payload,ensure_ascii=False,separators=(',',':'));return json.dumps(request)
    build={**{k:min(v) for k,v in MAIN_SCHEME_BUILDS.items()},'agent2_workflow.py':'0'*64}
    _main_scheme_dir(reader,runner(NIM()).adapter,tmp_path/'done',tmp_path/'build',build=build,request=selection_policy)
    before=sorted(p.relative_to(tmp_path/'build') for p in (tmp_path/'build').rglob('*'))
    client=NIM()
    with pytest.raises(ValueError,match='incompatible'):runner(client).run(Agent2MaterialReader(material_run),tmp_path/'build')
    assert not client.requests and sorted(p.relative_to(tmp_path/'build') for p in (tmp_path/'build').rglob('*'))==before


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


@pytest.mark.parametrize('scheme',['dir_identity','code_file_hash'])
def test_a_dir_written_under_the_pre_absence_extraction_schema_is_refused_and_its_report_still_loads(material_run,tmp_path,monkeypatch,scheme):
    """Its completed cards lack batch absence notes -> not today's extraction: refused before any call or write, under
    today's dir identity and under a MAIN_SCHEME_BUILDS build alike (all of those had the pre-absence schema)."""
    from stage_artifacts import load_agent2_report
    old=_pre_absence_extraction();real=NimAgent2Adapter.request;out=tmp_path/'flow'
    reader=Agent2MaterialReader(material_run);runner(NIM()).run(reader,tmp_path/'done')
    with monkeypatch.context() as patch:
        patch.setattr(NimAgent2Adapter,'request',lambda self,stage,payload,schema:real(self,stage,payload,old if stage=='extract' else schema))
        if scheme=='dir_identity':runner(NIM()).run(Agent2MaterialReader(material_run),out)
        else:_main_scheme_dir(reader,runner(NIM()).adapter,tmp_path/'done',out)
    if scheme=='dir_identity':
        saved=out/'run_001'/'report.json';data=json.loads(saved.read_text(encoding='utf-8'))
        for call in data['calls']:call.pop('absent',None)  # a real pre-absence report has no such key
        saved.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    before={p.relative_to(out):p.read_bytes() for p in out.rglob('*') if p.is_file()}
    client=NIM()
    with pytest.raises(ValueError,match='incompatible'):runner(client).run(Agent2MaterialReader(material_run),out)
    assert not client.requests and {p.relative_to(out):p.read_bytes() for p in out.rglob('*') if p.is_file()}==before
    if scheme=='dir_identity':assert load_agent2_report(out/'run_001'/'report.json').status=='completed_selected_scope'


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

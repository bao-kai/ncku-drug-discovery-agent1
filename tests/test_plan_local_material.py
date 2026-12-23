from copy import deepcopy
import json
import pytest
from execution_organization import prepare_execution,organize_execution
from evidence_preparation import selection_input
from evidence_models import resolve_json_pointer
from evidence_packet import unpack_input
from evidence_verification import verify_evidence_result
from evidence_organizer import run_prepared_group
from automatic_followup import planned_candidates
from local_material import required_fields, plan_status
from target_evidence_inventory import rank_expression_material
from test_execution_organization import execution
from test_automatic_followup import trial_execution,publication


def expression_execution():
    e=execution();call=e['calls'][1];call['step_id']='expression'
    rows=[dict(targetId='T',datasourceId='source',datatypeId='RNA',unit='TPM',median=v,
        tissueBiosample={'id':str(i)},celltypeBiosample=None) for i,v in enumerate([4,0,None])]
    call['raw_response']={'target':{'id':'T','baselineExpression':{'rows':rows,'count':3}}}
    e['calls']=[call]
    e['manifest']['plan_steps']=[dict(step_id='expression',operation='retrieve_normal_tissue_expression',sources=['open_targets'])]
    material=[dict(record=r,source_ref=call['call_id'],pointer=f'/target/baselineExpression/rows/{i}') for i,r in enumerate(rows)]
    e['steps']=[dict(step_id='expression',operation='retrieve_normal_tissue_expression',status='success',
        result={'expression_ranking':rank_expression_material(material,'descending')})]
    return e


def test_expression_inventory_without_model_full_rows_and_independent_checks(monkeypatch):
    import evidence_organizer
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',lambda *a:pytest.fail('No model for native numeric inventory'))
    e=expression_execution();p=prepare_execution(e);g=p.groups[0]
    assert p.model_inputs==[]
    result=run_prepared_group(p,g.group_id,object())
    assert result['producer']=='python' and result['model_invoked'] is False
    out=result['structured_output'];assert len(out['native_expression_inventory'])==3
    for row in out['native_expression_inventory']:
        raw=resolve_json_pointer(e['calls'][0]['raw_response'],row['pointer'])
        assert row['fields']['median']==raw['median']
    assert verify_evidence_result(p,result)['status']=='needs_review'
    bad=deepcopy(result);bad['structured_output']['native_expression_inventory'][0]['fields']['median']=99
    assert verify_evidence_result(p,bad)['status']=='failed'
    bad=deepcopy(result);bad['structured_output']['expression_rankings'][0]['result']['groups'][0]['rows'].reverse()
    assert verify_evidence_result(p,bad)['status']=='failed'
    stats=next(r for r in required_fields(p,g) if r['pointer']=='/median')['observed_states']
    assert stats=={'value':1,'zero':1,'null':1}


def test_context_projection_preserves_local_source_and_global_availability():
    e=execution();p=prepare_execution(e);original=p.model_dump(mode='json');g=p.groups[0]
    inp,units=selection_input(p,g,p.research_question)
    d=unpack_input(json.loads(inp.messages[1]['content']))
    assert 'execution_coverage' not in d['query_context']
    assert p.model_dump(mode='json')==original
    assert any(not c['in_this_packet'] and c['state']=='collected' for c in d['execution_coverage'])
    assert all(not c['field_options'] for c in d['execution_coverage'] if not c['in_this_packet'])
    calls={c['call_id']:c for c in e['calls']}
    for record in d['records']:
        origin=record['execution_origin']
        for key,value in record['raw_record'].items():
            native=resolve_json_pointer(calls[origin['call_id']]['raw_response'],origin['json_pointer'])
            assert native[key]==value


def test_missing_abstract_respects_complete_cache_and_attempted_lookup():
    e=execution();paper=e['calls'][4];paper['raw_response']['records'][0].pop('abstractText')
    e['manifest']['plan_steps']=[dict(step_id='papers',operation='retrieve_publications',sources=['europe_pmc'])]
    r=planned_candidates(e);assert len(r)==1 and r[0]['status']=='ready'
    full=deepcopy(paper);full.update(call_id='cached',step_id='cached',tool='get_publication_by_pmid',arguments={'pmid':'123'})
    full['raw_response']={'raw_record':dict(id='123',source='MED',abstractText='Already saved')}
    e['calls'].append(full)
    r=planned_candidates(e);assert r[0]['status']=='available' and r[0]['existing_call_id']=='cached'
    full['raw_response']['raw_record']['abstractText']=''
    assert planned_candidates(e)[0]['status']=='attempted'


def test_supplement_inherits_abstract_requirement_but_empty_response_is_not_resolution(monkeypatch,tmp_path):
    import automatic_followup,evidence_organizer
    e=execution();e['calls']=[e['calls'][4]];e['steps']=[e['steps'][4]]
    e['calls'][0]['raw_response']['records'][0].pop('abstractText')
    e['manifest']['plan_steps']=[dict(step_id='papers',operation='retrieve_publications',sources=['europe_pmc'])]
    looked_up=[]
    def lookup(pmid):
        looked_up.append(pmid)
        return dict(source='europe_pmc',source_url='https://example.org/'+pmid,record_id=pmid,
            status='success',retrieved_at='2026-11-08T00:00:00+00:00',raw_record={'id':pmid,'source':'MED','title':'Metadata only'})
    def organize(*args):
        return dict(status='response_received',finish_reason='stop',response_text=json.dumps({
            'claims':[{'question_id':'Q1','evidence_ids':['E1']}],'review_flags':[]}))
    monkeypatch.setitem(automatic_followup.TOOLS,'get_publication_by_pmid',lookup)
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',organize)
    report=organize_execution(e,object(),tmp_path/'out.json')
    assert looked_up==['123'] and report['followup']['requests'][0]['status']=='success'
    supplement=report['supplements'][0]
    assert supplement['material_requirements']==[dict(pointer='/abstractText',
        observed_states={'not_provided_by_source':1},scope='native_returned_records_only',
        requirement_basis='registered_binding_default')]
    assert supplement['gap_resolution']=='not_assessed'
    initial=deepcopy(report['groups'])
    from execution_organization import finish_followup
    finish_followup(e,report,object(),tmp_path/'out.json')
    assert looked_up==['123'] and report['groups']==initial


def test_model_invented_gap_does_not_create_request():
    e=execution()
    assert planned_candidates(e)==[]
    # A native cited PMID by itself is not a new requirement in this question.
    e['calls'][3]['raw_response']['records'][0]['protocolSection']['referencesModule']={'references':[{'pmid':'456'}]}
    assert planned_candidates(e)==[]


def test_python_gap_dispatch_survives_invalid_organizer(monkeypatch,tmp_path):
    import automatic_followup,evidence_organizer
    e=trial_execution();calls=[]
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',lambda *a:dict(status='response_received',finish_reason='stop',response_text='broken'))
    monkeypatch.setitem(automatic_followup.TOOLS,'get_publication_by_pmid',lambda **kw:calls.append(kw) or publication(**kw))
    report=organize_execution(e,object(),tmp_path/'result.json')
    assert calls==[{'pmid':'456'}]
    assert report['groups'][0]['result']['status']=='invalid_response'
    assert report['planned_material_gaps'] and report['followup']['failed_supplements']
    assert report['status']=='incomplete'


def test_empty_execution_explicit_gap_is_saved_and_dispatched(monkeypatch,tmp_path):
    import automatic_followup,evidence_organizer
    e=execution();e['calls']=[];e['steps']=[];e['manifest']['original_question']='Retrieve PMID 456'
    monkeypatch.setitem(automatic_followup.TOOLS,'get_publication_by_pmid',lambda **kw:publication(**kw))
    def model(client, role, messages, response_schema=None):
        d=unpack_input(json.loads(messages[1]['content']))
        return dict(status='response_received',finish_reason='stop',response_text=json.dumps({
            'claims':[dict(question_id='Q1',evidence_ids=[next(iter(d['catalog']))])],'review_flags':[]}))
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',model)
    report=organize_execution(e,object(),tmp_path/'result.json')
    assert report['groups']==[] and len(report['supplements'])==1
    assert report['followup']['network_calls']==1
    assert report['supplements'][0]['origin_flags'][0]['flag_source']=='planned_material_gaps'


def test_plan_state_distinguishes_failed_empty_and_unqueried():
    e=execution();e['manifest']['plan_steps']=[dict(step_id=key,operation='retrieve_publications',sources=['europe_pmc']) for key in ['papers','failed','missing']]
    e['calls']=e['calls'][4:];e['calls'][0]['raw_response'].update(records=[],total_count=0,truncated=False)
    failed=deepcopy(e['calls'][0]);failed.update(call_id='failure',step_id='failed',status='error',error='network')
    failed.pop('raw_response');e['calls'].append(failed);e['steps'].append({'step_id':'failed','status':'error'})
    p=prepare_execution(e)
    assert [x['state'] for x in plan_status(e,p)]==['empty_result','source_failed','not_queried']


def test_abstract_contract_is_limited_to_planned_publication_operations():
    e=execution();paper=e['calls'][4];paper['raw_response']['records'][0].pop('abstractText')
    e['manifest']['plan_steps']=[dict(step_id='papers',operation='retrieve_publications',sources=['europe_pmc'])]
    assert planned_candidates(e)[0]['status']=='ready'
    paper['raw_response']['records'][0]['hasAbstract']='N'
    assert planned_candidates(e)==[]
    p=prepare_execution(e);g=next(g for g in p.groups if g.source=='europe_pmc')
    assert required_fields(p,g)[0]['observed_states']=={'not_available':1}
    paper['raw_response']['records'][0].pop('hasAbstract')
    e['manifest']['plan_steps'][0]['operation']='retrieve_target_drugs'
    assert planned_candidates(e)==[]
    p=prepare_execution(e);g=next(g for g in p.groups if g.source=='europe_pmc')
    assert required_fields(p,g)==[]  # not an executable europe_pmc binding: no requirement stated


def test_abstract_contract_follows_registry_europe_pmc_bindings(monkeypatch):
    import operation_registry as registry
    op='retrieve_approved_indications'  # planning vocabulary only today
    assert 'europe_pmc' not in registry.OPERATION_TABLE[op].executable_sources
    e=execution();paper=e['calls'][4];paper['raw_response']['records'][0].pop('abstractText')
    e['manifest']['plan_steps']=[dict(step_id='papers',operation=op,sources=['europe_pmc'])]
    assert planned_candidates(e)==[]
    bound=registry.OPERATION_TABLE[op].model_copy(update=dict(executor_handler='text_search',executable_sources=['europe_pmc']))
    monkeypatch.setitem(registry.OPERATION_TABLE,op,bound)
    assert planned_candidates(e)[0]['status']=='ready'
    p=prepare_execution(e);g=next(g for g in p.groups if g.source=='europe_pmc')
    assert required_fields(p,g)[0]['requirement_basis']=='registered_binding_default'


def test_successful_empty_lookup_and_unavailable_are_not_unqueried():
    e=execution();e['manifest']['plan_steps']=[dict(step_id='papers',operation='retrieve_publications',sources=['europe_pmc'])]
    e['calls']=e['calls'][4:];e['calls'][0].update(status='not_found',raw_response=dict(records=[],total_count=0,truncated=False))
    assert plan_status(e,prepare_execution(e))[0]['state']=='empty_result'
    e['calls'][0]['status']='unavailable'
    assert plan_status(e,prepare_execution(e))[0]['state']=='unavailable'


def test_gap_availability_reads_a_bare_supplement_link_in_the_run_directory(tmp_path,monkeypatch):
    """Layout 1.1 links are names relative to the run directory, never to the process cwd."""
    from local_material import gap_availability_report
    e=expression_execution();p=prepare_execution(e);g=next(g for g in p.groups if required_fields(p,g))
    delta=p.model_copy(deep=True);delta.groups=[g.model_copy(update=dict(group_id='supplement'))]
    (tmp_path/'run').mkdir();(tmp_path/'run'/'organization.1.supplement.1.preparation.json').write_text(
        delta.model_dump_json(),encoding='utf-8')
    report={'plan_material_status':plan_status(e,p),'groups':[],'supplements':[dict(group_id='supplement',
        prepared_input_file='organization.1.supplement.1.preparation.json',
        result={'structured_output':{'review_flags':[{'missing_material':'x'}]}})]}
    monkeypatch.chdir(tmp_path)  # a cwd-relative read would miss the file
    assert gap_availability_report(p,report)[0]['packet_field_availability']==[]
    rows=gap_availability_report(p,report,tmp_path/'run')
    assert rows[0]['packet_field_availability']==required_fields(delta,delta.groups[0])!=[]

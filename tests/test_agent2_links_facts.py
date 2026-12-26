from copy import deepcopy
from pathlib import Path
import pytest
from pydantic import ValidationError
from agent2_evidence import Synthesis,native_card,fact_items
from agent2_scope import citation_links,validate_claims
from test_agent2_phases123 import CAT,NATIVE,source_nodes,research
from test_agent2_complete_evidence import NIM,runner
from test_agent2_complete_evidence import papers
from test_agent2_material import material_run
from agent2_material import Agent2MaterialReader


def test_measurement_fact_preserves_conditions_units_zero_false_and_null():
    raw=dict(median=0,unit='source units',datatypeId='RNA',condition=dict(tissue='liver',population='source population'),flag=False,uncertainty=None)
    card,_=native_card('R1',dict(source='open_targets',raw_record=raw),{})
    assert len(card['facts'])==1  # One native observation without independent array rows.
    fields={f['pointer']:f for item in fact_items(card) for f in item['native_fact']['fields']}
    expected={'/median':0,'/unit':'source units','/datatypeId':'RNA','/condition/tissue':'liver','/condition/population':'source population','/flag':False,'/uncertainty':None}
    assert {p:f['value'] for p,f in fields.items()}==expected
    assert type(fields['/median']['value']) is int and type(fields['/flag']['value']) is bool
    assert fields['/uncertainty']['value_state']=='null'
    assert all('value' not in fact for fact in card['facts'].values())
    partial,_=native_card('R2',dict(source='open_targets',raw_record={'median':0,'condition':'unresolved'}),{})
    assert '/unit' not in {f['pointer'] for item in fact_items(partial) for f in item['native_fact']['fields']}
    numeric_key,_=native_card('R3',dict(source='open_targets',raw_record=dict(median=0,unit='source',condition={'2020':{}})),{})
    assert len(numeric_key['facts'])==1  # A numeric object key is not an array row.


def test_row_fact_keeps_full_indication_and_record_stage_context():
    raw=dict(drug=dict(id='D',name='Drug',maximumClinicalStage='PHASE_2'),maxClinicalStage='PHASE_2',
        diseases=[dict(disease=dict(id='DISEASE',name='Source indication'),phase=None)])
    card,_=native_card('R1',dict(source='open_targets',raw_record=raw,native_target_id='G1'),{})
    items=fact_items(card);assert len(items)==2  # Shared record fields + one complete source row.
    row=items[1]['native_fact'];assert row['context_fact']=='F0'
    assert row['fields'][0]['pointer']=='/diseases/0' and row['fields'][0]['value']==raw['diseases'][0]
    assert not any('value' in fact for fact in card['facts'].values())


@pytest.mark.parametrize('slots',[[-1],[1],[0,0]])
def test_false_applicability_slots_are_rejected(slots):
    data=research();data['claims']['C1']['evidence'][0]['applies_to']=slots
    with pytest.raises(ValueError,match='claim-local subject slots'):validate_claims(Synthesis(**data),source_nodes(),CAT,NATIVE)


@pytest.mark.parametrize('slot',[True,'G1','0'])
def test_native_ids_and_coerced_values_are_not_subject_slots(slot):
    data=research();data['claims']['C1']['evidence'][0]['applies_to']=[slot]
    with pytest.raises(ValidationError):Synthesis(**data)


def test_retired_wire_is_not_accepted_or_repaired():
    data=research();data['claims']['C1']['evidence']=[dict(reference_id='R1',subject_ids=['G1'],role='support')]
    with pytest.raises(ValidationError):Synthesis(**data)


def test_source_entities_do_not_become_applicable_claim_subjects():
    natives=deepcopy(NATIVE);natives['R1']+=[dict(id='D',kind='drug'),dict(id='T',kind='target')]
    result=validate_claims(Synthesis(**research()),source_nodes(),CAT,natives)
    claim=result['claims']['C1'];use=claim['evidence'][0]
    assert [s['id'] for s in claim['subjects']]==['G1'] and use['subject_ids']==['G1']
    assert use['source_entities']['R1']==natives['R1']
    assert use['source_records']==['R1'] and use['citation']['fact_id']=='F0'


def test_link_catalog_is_fact_and_child_specific_not_whole_batch_lineage():
    nodes=source_nodes()
    assert citation_links(nodes)['L0']==dict(node_id='R1',kind='fact',item_index=0,fact_id='F0')
    first=validate_claims(Synthesis(**research()),nodes,CAT,NATIVE)
    parent=dict(id='N',record_ids=['R1','R2','R3'],validated_claims=first['claims'])
    assert citation_links([parent])=={'L0':dict(node_id='N',kind='claim',claim_id='C1')}
    response=research(not_used=[])
    result=validate_claims(Synthesis(**response),[parent],CAT,NATIVE)
    assert result['cited_record_ids']==['R1']


def test_model_view_materializes_facts_without_native_entry_or_raw_result_duplicates(material_run,tmp_path):
    client=NIM();report=runner(client).run(Agent2MaterialReader(material_run),tmp_path/'flow')
    assert report['status']=='completed_selected_scope'
    import json
    payloads=[json.loads(r['messages'][1]['content']) for r in client.requests]
    for payload in payloads:
        if 'nodes' not in payload:continue
        assert payload['citation_links']
        for node in payload['nodes'].values():
            assert 'result' not in node and 'reference' not in node
            assert all('native_entry' not in item for item in node.get('items',[]))


def test_text_locators_roundtrip_multiple_windows_after_cache_and_readback(tmp_path):
    import json
    text='source observation '+('0123456789'*2150)
    reader=papers(tmp_path,[text]);out=tmp_path/'flow'
    def respond(data,client):
        if 'text_units' in data:return None
        links=data['citation_links'];reread=any(v['kind']=='readback' for v in links.values())
        evidence=[dict(link_id=k,applies_to=[0],role='comparison') for k,v in links.items() if v['kind'] in ('finding','claim','readback')]
        return dict(claims={'C':dict(support_decision='supported',support_reason='The cited observation matches the stated scope.',statement='Source context',subjects=[dict(id='unknown',kind='unknown')],evidence=evidence,limitations=['Source only'])},
            summary_claims={'C':True},readbacks={} if reread else {'original':dict(record_id='R000001',field_path='/abstractText',start=0,end=len('source observation'))})
    client=NIM(respond);flow=runner(client,262144)
    for attempt in range(2):
        report=flow.run(reader,out,source='europe_pmc')
        assert report['status']=='completed_selected_scope'
        card=json.loads((Path(report['artifacts'])/'cards/R000001.json').read_text())
        abstract_spans=[s for f in card['findings'] for s in f['spans'] if s['field_path']=='/abstractText']
        assert len(abstract_spans)>1  # Output budget requires multiple original windows.
        checked=[]
        for node in report['graph'].values():
            for claim in node.get('validated_claims',{}).values():
                for use in claim['evidence']:
                    loc=use['citation']
                    if loc['kind']!='finding':continue
                    original=card['findings'][loc['finding_index']]
                    assert len(loc['spans'])==len(original['spans'])
                    for span,owned in zip(loc['spans'],original['spans']):
                        assert 'quote' not in span
                        assert span=={k:v for k,v in owned.items() if k!='quote'}
                        raw=reader.records[report['ledger']['R000001']['snapshot_id']]['raw_record']
                        assert raw[span['field_path'][1:]][span['start']:span['end']]==owned['quote']
                        checked.append(span)
        assert len(checked)==sum(len(f['spans']) for f in card['findings'])
        if attempt:assert report['reused_cards']==['R000001']

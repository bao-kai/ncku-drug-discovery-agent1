from copy import deepcopy
import json
from pathlib import Path
import pytest
from agent2_evidence import Synthesis,Extraction,native_card,validate_extraction,text_role
from agent2_scope import scope_catalog,validate_claims
from test_agent2_complete_evidence import NIM,runner,papers,claim_response
from test_agent2_material import material_run


def source_nodes():
    return [dict(id=f'R{i}',record_ids=[f'R{i}'],items=[dict(native_fact=dict(id='F0',fields=[dict(pointer='/value',value=i)],context_fact=None))]) for i in (1,2,3)]


CAT={'G1':dict(id='G1',kind='gene'),'G2':dict(id='G2',kind='gene'),
     'I1':dict(id='I1',kind='isoform',parent_gene_id='G1')}
NATIVE={'R1':[dict(id='G1',kind='gene')],'R2':[dict(id='G2',kind='gene')],'R3':[]}


def research(subjects=None,evidence=None,not_used=None):
    return dict(claims={'C1':dict(support_decision='supported',support_reason='The cited observation matches the stated scope.',statement='Observation in its declared scope',
        subjects=subjects or [dict(id='G1',kind='gene')],
        evidence=evidence or [dict(link_id='L0',applies_to=[0],role='support')],
        limitations=['Source scope only'])},summary_claims={'C1':True},
        not_used=not_used if not_used is not None else [dict(references={'R2':True,'R3':True},reason='Not used for this observation')])


def test_publication_paths_keep_journal_metadata_and_unknown_text():
    raw=dict(title='Paper title',abstractText='Study result',journalInfo=dict(journal=dict(title='Journal name')),
             futureModule=dict(title='Unknown nested text'))
    card,texts=native_card('R1',dict(source='europe_pmc',raw_record=raw),{})
    assert {t['field_path'] for t in texts}=={'/title','/abstractText'}
    assert text_role('publication_record','/journalInfo/journal/title')=='native_field'
    assert any(e['pointer']=='/journalInfo/journal/title' and e['value']=='Journal name' for e in card['native_entries'])
    assert card['unclassified_text_fields'][0]['field_path']=='/futureModule/title'


@pytest.mark.parametrize('disposition',['irrelevant','unprocessed'])
def test_read_irrelevant_is_terminal_but_unprocessed_is_not(tmp_path,disposition):
    reader=papers(tmp_path,['Unrelated saved abstract'])
    def respond(data,client):
        if 'text_units' in data:
            return dict(accounts={},**{disposition:{u['unit_id']:'Read and unrelated to question' if disposition=='irrelevant' else 'Not handled' for u in data['text_units']}})
        return dict(claims={},not_used=[dict(references={k:True for k in data['nodes']},reason='No research finding',status='read_irrelevant')])
    result=runner(NIM(respond)).run(reader,tmp_path/'flow',source='europe_pmc')
    assert result['status']==('completed_selected_scope' if disposition=='irrelevant' else 'incomplete')
    assert all(row['citation_status']=='not_cited' for row in result['ledger'].values())
    assert all(u['status']==('read_irrelevant' if disposition=='irrelevant' else 'unprocessed') for r in result['ledger'].values() for u in r['units'].values())
    assert result['scientific_acceptance']=='not_validated'


def test_irrelevant_cannot_be_used_for_an_extracted_finding():
    response=Extraction(accounts={},irrelevant={'T1':'Unrelated'},findings=[dict(result='Claim',quotes={'T1':'Text'})])
    with pytest.raises(ValueError,match='irrelevant'):validate_extraction(response,[dict(unit_id='T1',record_id='R1',field_path='/abstractText',start=0,text='Text')])


def _quote_spans(quote,text):
    response=Extraction(accounts={'T1':'Read'},findings=[dict(result='Claim',quotes={'T1':quote})])
    return validate_extraction(response,[dict(unit_id='T1',record_id='R1',field_path='/abstractText',start=100,text=text)])[0]['spans']


def test_a_quote_differing_only_in_whitespace_runs_stores_the_source_text():
    # Live Q6 batch 1 (unit T60_0): source had one line break where the quote had two.
    text='Exclusion:\n- prior RVO\n- glaucoma'
    spans=_quote_spans(' Exclusion:\n\n- prior  RVO ',text)
    assert spans==[dict(record_id='R1',field_path='/abstractText',start=100,end=122,quote='Exclusion:\n- prior RVO')]
    assert text[spans[0]['start']-100:spans[0]['end']-100]==spans[0]['quote']


@pytest.mark.parametrize('quote',['Exclusion:- prior RVO','Exclusion:\n- prior RV0','Exclusion:\n- RVO prior','  \n'])
def test_a_quote_differing_beyond_whitespace_runs_is_still_rejected(quote):
    with pytest.raises(ValueError,match='not a substring|empty quote'):_quote_spans(quote,'Exclusion:\n- prior RVO')


def test_overlapping_whitespace_tolerant_matches_are_all_kept():
    assert [(s['start'],s['end'],s['quote']) for s in _quote_spans('a a','a a\na')]==[(100,103,'a a'),(102,105,'a\na')]


def test_joint_claims_cover_inputs_without_turning_unused_into_citations():
    data=research(subjects=[dict(id='G1',kind='gene'),dict(id='G2',kind='gene')],
        evidence=[dict(link_id='L0',applies_to=[0],role='support'),dict(link_id='L1',applies_to=[1],role='contradict')],
        not_used=[dict(references={'R3':True},reason='Not used')])
    result=validate_claims(Synthesis(**data),source_nodes(),CAT,NATIVE)
    assert result['cited_record_ids']==['R1','R2']
    assert result['dispositions']['R3']['status']=='not_selected'
    assert result['claims']['C1']['evidence'][1]['role']=='contradict'
    assert 'opposing_evidence' not in result['claims']['C1']


@pytest.mark.parametrize('damage',['missing','unknown','overlap','duplicate'])
def test_batch_dispositions_cannot_hide_or_invent_input_nodes(damage):
    data=research()
    if damage=='missing':del data['not_used'][0]['references']['R3']
    if damage=='unknown':data['not_used'][0]['references']['KRAS']=True
    if damage=='overlap':data['not_used'][0]['references']['R1']=True
    if damage=='duplicate':data['not_used'].append(deepcopy(data['not_used'][0]))
    with pytest.raises(ValueError):validate_claims(Synthesis(**data),source_nodes(),CAT,NATIVE)


@pytest.mark.parametrize('kind',['isoform','unknown'])
def test_registered_isoform_cannot_bypass_parent_scope_by_declaring_unknown(kind):
    data=research(subjects=[dict(id='I1',kind=kind)],evidence=[dict(link_id='L0',applies_to=[0],role='support')])
    with pytest.raises(ValueError,match='native subject scope'):validate_claims(Synthesis(**data),source_nodes(),CAT,NATIVE)


@pytest.mark.parametrize('role',['background','indirect','comparison'])
def test_parent_gene_is_allowed_as_qualified_isoform_context(role):
    data=research(subjects=[dict(id='I1',kind='isoform')],evidence=[dict(link_id='L0',applies_to=[0],role=role)])
    result=validate_claims(Synthesis(**data),source_nodes(),CAT,NATIVE)
    assert result['claims']['C1']['evidence'][0]['scope_checks'][0]['status']=='parent_gene_background'


def test_unlinked_subject_and_unknown_source_are_not_confirmed():
    data=research(subjects=[dict(id='G1',kind='gene'),dict(id='I1',kind='isoform')])
    result=validate_claims(Synthesis(**data),source_nodes(),CAT,NATIVE)
    assert result['claims']['C1']['subject_dispositions']['I1']['status']=='unconfirmed_no_evidence_link'
    data=research(subjects=[dict(id='UNKNOWN',kind='unknown')],evidence=[dict(link_id='L2',applies_to=[0],role='support')],
        not_used=[dict(references={'R1':True,'R2':True},reason='Not used')])
    result=validate_claims(Synthesis(**data),source_nodes(),CAT,NATIVE)
    assert result['claims']['C1']['subject_dispositions']['UNKNOWN']['status']=='unconfirmed'


def test_hierarchical_child_selection_preserves_real_citations_and_limitations():
    base=research();base['claims']['C2']=dict(support_decision='supported',support_reason='The cited observation matches the stated scope.',statement='Second observation',subjects=[dict(id='G2',kind='gene')],
        evidence=[dict(link_id='L1',applies_to=[0],role='support')],limitations=['Second limitation'])
    base['not_used']=[dict(references={'R3':True},reason='Not used')]
    first=validate_claims(Synthesis(**base),source_nodes(),CAT,NATIVE)
    node=dict(id='N1',record_ids=['R1','R2','R3'],validated_claims=first['claims'])
    data=research(evidence=[dict(link_id='L0',applies_to=[0],role='support')],not_used=[])
    result=validate_claims(Synthesis(**data),[node],CAT,NATIVE)
    assert result['cited_record_ids']==['R1']
    assert result['claims']['C1']['inherited_qualifications'][0]['limitations']==['Source scope only']
    data['claims']['C1']['evidence'][0]['link_id']='N1'
    with pytest.raises(ValueError,match='citation link'):validate_claims(Synthesis(**data),[node],CAT,NATIVE)


def test_joint_subject_evidence_links_remain_valid_at_the_next_level():
    base=research(subjects=[dict(id='G1',kind='gene'),dict(id='G2',kind='gene')],
        evidence=[dict(link_id='L0',applies_to=[0],role='support'),dict(link_id='L1',applies_to=[1],role='support')],
        not_used=[dict(references={'R3':True},reason='Not used')])
    first=validate_claims(Synthesis(**base),source_nodes(),CAT,NATIVE)
    node=dict(id='N',record_ids=['R1','R2','R3'],validated_claims=first['claims'])
    next_data=research(subjects=base['claims']['C1']['subjects'],
        evidence=[dict(link_id='L0',applies_to=[0,1],role='support')],not_used=[])
    result=validate_claims(Synthesis(**next_data),[node],CAT,NATIVE)
    checks=result['claims']['C1']['evidence'][0]['scope_checks']
    assert {(c['record_id'],c['subject']) for c in checks}=={('R1','G1'),('R2','G2')}
    third_node=dict(id='L2',record_ids=['R1','R2','R3'],validated_claims=result['claims'])
    third=deepcopy(next_data)
    result3=validate_claims(Synthesis(**third),[third_node],CAT,NATIVE)
    assert {(c['record_id'],c['subject']) for c in result3['claims']['C1']['evidence'][0]['scope_checks']}=={('R1','G1'),('R2','G2')}
    third['claims']['C1']['subjects']=[dict(id='G1',kind='gene')]
    third['claims']['C1']['evidence'][0]['applies_to']=[0]
    only_first=validate_claims(Synthesis(**third),[third_node],CAT,NATIVE)
    assert only_first['cited_record_ids']==['R1']
    # Another subject's qualified background must not invalidate the separately
    # linked direct G1 source, or become a direct G1 citation by a Cartesian join.
    base['claims']['C1']['evidence'][1]['role']='background'
    mixed=validate_claims(Synthesis(**base),source_nodes(),CAT,NATIVE)
    mixed_node=dict(id='N',record_ids=['R1','R2','R3'],validated_claims=mixed['claims'])
    subset=research(evidence=[dict(link_id='L0',applies_to=[0],role='support')],not_used=[])
    assert validate_claims(Synthesis(**subset),[mixed_node],CAT,NATIVE)['cited_record_ids']==['R1']


def test_background_and_pending_work_cannot_be_washed_out_by_synthesis():
    base=research(subjects=[dict(id='I1',kind='isoform')],evidence=[dict(link_id='L0',applies_to=[0],role='background')],
        not_used=[dict(references={'R2':True,'R3':True},reason='Not processed',status='unprocessed')])
    first=validate_claims(Synthesis(**base),source_nodes(),CAT,NATIVE)
    node=dict(id='N',record_ids=['R1','R2','R3'],validated_claims=first['claims'],pending_record_ids=first['pending_record_ids'])
    new=research(subjects=base['claims']['C1']['subjects'],evidence=[dict(link_id='L0',applies_to=[0],role='support')],not_used=[])
    with pytest.raises(ValueError,match='cannot become direct'):validate_claims(Synthesis(**new),[node],CAT,NATIVE)
    new['claims']['C1']['evidence'][0]['role']='background'
    result=validate_claims(Synthesis(**new),[node],CAT,NATIVE)
    assert result['pending_record_ids']==['R2','R3']


def test_unconfirmed_child_cannot_become_confirmed_by_renaming_subject():
    base=research(subjects=[dict(id='unknown_entity',kind='unknown')],
        evidence=[dict(link_id='L0',applies_to=[0],role='support')])
    first=validate_claims(Synthesis(**base),source_nodes(),CAT,NATIVE)
    node=dict(id='N',record_ids=['R1','R2','R3'],validated_claims=first['claims'])
    new=research(evidence=[dict(link_id='L0',applies_to=[0],role='support')],not_used=[])
    with pytest.raises(ValueError,match='cannot upgrade'):validate_claims(Synthesis(**new),[node],CAT,NATIVE)
    new['claims']['C1']['evidence'][0]['role']='indirect'
    assert validate_claims(Synthesis(**new),[node],CAT,NATIVE)['claims']['C1']['inherited_qualifications']
    # An explicit original-source/readback node can be checked directly; it does
    # not convert the earlier unchecked interpretation into verified evidence.
    original=research(not_used=[])
    assert validate_claims(Synthesis(**original),[source_nodes()[0]],CAT,NATIVE)['cited_record_ids']==['R1']


def test_partial_cache_reuse_keeps_text_states_and_distinct_unit_ids(tmp_path):
    reader=papers(tmp_path,['First source','Second source']);flow=runner(NIM());out=tmp_path/'flow'
    first=flow.run(reader,out,source='europe_pmc')
    for path in (out/'completed_cards').glob('*.json'):
        if json.loads(path.read_text())['card']['record_id']=='R000002':path.unlink()
    second=flow.run(reader,out,source='europe_pmc')
    ids=[u for row in second['ledger'].values() for u in row['units']]
    assert len(ids)==len(set(ids))==4
    assert second['reused_cards']==['R000001'] and second['status']=='completed_selected_scope'


@pytest.mark.parametrize('scope', ['comparable', 'different', 'unclear', None])
def test_opposing_sources_keep_scope_and_original_links_across_levels(scope):
    nodes = source_nodes()
    nodes[0]['source'] = 'clinicaltrials_gov'
    nodes[1]['source'] = 'europe_pmc'
    catalog = dict(CAT, ALIAS=CAT['G1'])
    native = dict(NATIVE, R2=NATIVE['R1'])
    data = research(subjects=[dict(id='G1', kind='gene'), dict(id='ALIAS', kind='gene')],
                    evidence=[dict(link_id='L0', applies_to=[0], role='support'),
                              dict(link_id='L1', applies_to=[1], role='contradict', comparison_scope=scope)],
                    not_used=[dict(references={'R3': True}, reason='Different question')])
    data['claims']['C1'].update(support_decision='needs_review', support_reason='Check population and timing')
    data['summary_claims'] = {}
    first = validate_claims(Synthesis(**data), nodes, catalog, native)
    claim = first['claims']['C1']
    assert claim['opposing_evidence'] == {'G1': {'support': [0], 'contradict': [1]}}
    assert claim['evidence'][0]['source_records'] == ['R1']
    assert claim['evidence'][1]['source_records'] == ['R2']
    assert claim['evidence'][1]['comparison_scope'] == (scope or 'unclear')
    child = dict(id='N1', record_ids=['R1','R2','R3'], validated_claims=first['claims'])
    parent = validate_claims(Synthesis(**research(not_used=[])), [child], catalog, native)
    inherited, = parent['claims']['C1']['inherited_qualifications']
    assert inherited['reference_id'] == 'N1' and inherited['claim_id'] == 'C1'
    assert inherited['comparison_scopes'] == {'1': scope or 'unclear'}
    assert inherited['support_reason'] == 'Check population and timing'
    assert inherited['support_decision'] == 'needs_review'
    assert inherited['opposing_evidence'] == claim['opposing_evidence']


def test_opposing_findings_survive_saved_report_and_review(tmp_path):
    from agent2_review import review_packets
    reader = papers(tmp_path, ['An observed difference', 'No difference at a later time'])

    def respond(data, client):
        if 'nodes' not in data:
            return
        answer = claim_response(data)
        claim = answer['claims']['C1']
        claim['evidence'][0]['role'] = 'support'
        claim['evidence'][1].update(role='contradict', comparison_scope='different')
        claim.update(limitations=[], support_reason='The reports used different follow-up times.',
                     support_decision='needs_review')
        answer['summary_claims'] = {}
        return answer

    report = runner(NIM(respond), 262144).run(reader, tmp_path/'out', source='europe_pmc')
    assert report['status'] == 'completed_selected_scope'
    assert report['root']['result']['summary_claims'] == {}
    retained, = report['root']['retained']
    packet, = review_packets(reader.summary_path, Path(report['artifacts'])/'report.json')
    assert packet['opposing_evidence'] == retained['claim']['opposing_evidence']
    support, contrary = packet['evidence']
    assert support['record'] != contrary['record']
    assert contrary['comparison_scope'] == 'different'
    assert support['role'] == 'support' and contrary['role'] == 'contradict'

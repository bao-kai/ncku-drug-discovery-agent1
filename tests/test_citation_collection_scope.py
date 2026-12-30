from copy import deepcopy
import json
from pathlib import Path

import pytest

from agent2_evidence import Synthesis
from agent2_review import review_packets
from agent2_scope import validate_claims
from agent2_workflow import Agent2EvidenceWorkflow
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON
from test_agent2_material import material_run
from test_agent2_complete_evidence import runner, NIM, claim_response
from test_agent2_phases123 import research


def checked(nodes, links, subject='T'):
    response = Synthesis(**research(subjects=[dict(id=subject, kind='gene')],
        evidence=[dict(link_id=k, applies_to=[0], role='support') for k in links], not_used=[]))
    return validate_claims(response, nodes, {'T':dict(id='T',kind='gene'), 'ALIAS':dict(id='T',kind='gene')}, {},
                           field_checks=True)['claims']['C1']


def test_cross_level_field_gap_and_alias():
    node = dict(id='R1', card_id='R1', record_ids=['R1'], kind='native_tractability',
                items=[dict(native_fact=dict(id='F0', context_fact=None, fields=[dict(pointer='/id', value='T')]))])
    claim = checked([node], ['L0'])
    assert claim['support_decision'] == 'needs_review'
    parent = dict(id='N1', record_ids=['R1'], validated_claims={'C1':claim})
    assert checked([parent], ['L0'], 'ALIAS')['field_gaps'][0]['subject'] == 'ALIAS'
    node['items'].append(dict(native_fact=dict(id='F1', context_fact='F0',
                         fields=[dict(pointer='/tractability/0', value=dict(value=False))])))
    assert checked([node], ['L0','L1'])['support_decision'] == 'supported'
    other = dict(deepcopy(node), id='R2', card_id='R2', record_ids=['R2'])
    assert checked([node,other], ['L0','L3'])['field_gaps'][0]['record_id'] == 'R1'


@pytest.mark.parametrize('mode', [HOSTED_JSON_SCHEMA, ORDINARY_JSON])
@pytest.mark.parametrize('enabled', [True, False])
def test_scope_controls(material_run, tmp_path, mode, enabled):
    def respond(data, client):
        if 'nodes' not in data:
            return
        reply = claim_response(data)
        claim = reply['claims']['C1']
        claim['subjects'] = [dict(id='T',kind='gene')]
        claim['evidence'][1]['role'] = 'support'
        base = dict(requested_material='Additional rows',reason='Truncated',references={'R000001':True})
        reply['evidence_requests'] = [base]
        if enabled:
            assert data['collection_directions']['R000001'] == ['disease_to_targets']
            reply['evidence_requests'] += [dict(base,collection_direction=d) for d in
                                           ('target_to_diseases','disease_to_targets')]
        return reply

    flow = Agent2EvidenceWorkflow(runner(NIM(respond,mode)).adapter, field_checks=enabled, direction_checks=enabled)
    result = flow.run_saved(material_run, tmp_path/'out')
    assert result['status'] == 'completed_selected_scope'
    root = result['root']
    assert bool(root['result']['summary_claims']) != enabled
    assert len(result['evidence_requests']) == 1
    path = Path(result['artifacts'])/'report.json'
    assert list(review_packets(material_run,path))
    if enabled:
        assert result['evidence_requests'][0]['collection_direction'] == 'disease_to_targets'
        assert [x['reason'] for x in result['calls'][-1]['rejected_requests']] == [
            'collection_direction_unspecified', 'collection_direction_mismatch']
        assert root['validated_claims']['C1']['field_gaps'][0]['required_paths'] == ['/tractability']
        for node in [root, result['graph'][root['id']]]:
            node['result']['evidence_requests'][0]['collection_direction'] = 'target_to_diseases'
        path.write_text(json.dumps(result),encoding='utf8')
        with pytest.raises(ValueError,match='direction'):
            list(review_packets(material_run,path))


@pytest.mark.parametrize('kind,pointer,value,expected', [
    ('native_tractability','/tractability/0',{'label':'row without value'},False),
    ('native_tractability','/tractability/0',{'value':False},True),
    ('native_expression','/median',0,True),
    ('native_expression','/unit','unit',False),
    ('native_mechanism','/mechanism_of_action',' ',False),
    ('native_mechanism','/action_type','observed',True),
    ('disease_target_association','/datasourceScores/0',{'score':0},True),
    ('disease_target_association','/score',None,False)])
def test_direct_field_values(kind, pointer, value, expected):
    fields = [dict(pointer=pointer,value=value)]
    node = dict(id='R1',card_id='R1',record_ids=['R1'],kind=kind,
                items=[dict(native_fact=dict(id='F0',context_fact=None,fields=fields))])
    assert (checked([node], ['L0'])['support_decision'] == 'supported') == expected


def test_mixed_directions_are_not_interchangeable():
    from agent2_scope import collection_directions
    from agent2_evidence import ResearchNeed
    refs = {rid:dict(source='open_targets',native_pointer=path) for rid,path in [
        ('R1','/target/drugAndClinicalCandidates/rows/0'),
        ('R2','/target/baselineExpression/rows/0')]}
    directions = collection_directions([dict(id='a',record_ids=['R1']),
                                        dict(id='b',record_ids=['R1','R2'])],refs)
    need = ResearchNeed(requested_material='Rows',reason='Check',references={'a':True},
                        collection_direction='target_to_drugs')
    assert need.direction_error(directions) is None
    need.references = {'b': True}
    assert need.direction_error(directions) == 'collection_direction_mismatch'
    assert need.direction_error({}) == 'collection_direction_mismatch'

"""Classifications follow the cited finding and the scoped subject across synthesis levels."""
import os
import subprocess
import sys
import json
from pathlib import Path

import pytest

from agent2_evidence import Synthesis
from agent2_review import review_packets
from agent2_scope import validate_claims
from agent2_workflow import Agent2EvidenceWorkflow
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON
from test_agent2_complete_evidence import NIM, papers, runner


def claim(nodes, links, subjects):
    response = Synthesis(claims={'C':dict(statement='Observation', support_decision='needs_review',
        support_reason='Different conditions', limitations=['Uncertain scope'],
        subjects=[dict(id=s,kind='unknown') for s in subjects], evidence=[
            dict(link_id=k, applies_to=[i], role=role) for k,i,role in links])})
    result = validate_claims(response,nodes,{}, {})
    return dict(id='parent',record_ids=result['cited_record_ids'],validated_claims=result['claims'])


def test_one_record_different_subjects_roles_and_unused_finding():
    node = dict(id='R1:part2',record_ids=['R1'],study_types=['review'],items=[
        dict(finding_index=i+5,text_finding={'spans':[]},finding_labels=dict(evidence_types=[label],settings=[]))
        for i,label in enumerate(['rna','protein','clinical','functional'])])
    first = claim([node],[('L0',0,'support'),('L1',1,'support'),('L2',0,'contradict')],['A','B'])
    second = claim([first],[('L0',0,'comparison')],['A'])
    final = claim([second],[('L0',0,'background')],['A'])
    c = final['validated_claims']['C']
    check, = c['evidence'][0]['scope_checks']
    assert c['support_decision'] == 'needs_review'
    assert check['classification']['study_types'] == ['review']
    assert [(v['finding_index'],v['evidence_types'],v['original_role'])
            for v in check['classification']['findings']] == [(5,['rna'],'support'),(7,['clinical'],'contradict')]
    unrelated = claim([first],[('L0',0,'background')],['Z'])
    assert 'classification' not in unrelated['validated_claims']['C']['evidence'][0]['scope_checks'][0]


def test_fact_and_readback_carry_no_finding_labels():
    base = dict(id='R1', record_ids=['R1'], study_types=['review'])
    for node in (dict(base, items=[dict(native_fact=dict(id='F', fields=[],context_fact=None))]),
                 dict(base, text='text',field_path='/title',start=0,end=4)):
        result = claim([node],[('L0',0,'background')],['A'])
        assert result['validated_claims']['C']['evidence'][0]['scope_checks'][0]['classification'] == dict(
            study_types=['review'],findings=[])


@pytest.mark.parametrize('mode',[HOSTED_JSON_SCHEMA, ORDINARY_JSON])
def test_nested_labels_review_and_resume(tmp_path,mode):
    reader = papers(tmp_path,['Observation ' + letter*3500 for letter in 'abcd'])
    def respond(data,client):
        if 'text_units' in data:
            units = data['text_units']
            return dict(accounts={u['unit_id']:'read' for u in units},findings=[
                dict(quotes={u['unit_id']:u['text']}, evidence_types=[
                    dict(label='rna',unit_id=u['unit_id'],quote='Observation')],settings=[])
                for u in units if u['text'].startswith('Observation')])
    client = NIM(respond,mode)
    flow = Agent2EvidenceWorkflow(runner(client,38000).adapter,research_classification=True)
    out = tmp_path/'flow'
    report = flow.run(reader,out,source='europe_pmc')
    assert report['status']=='completed_selected_scope',report['error']
    assert report['level_capacity_progress']
    requests = [json.loads(r['messages'][1]['content']) for r in client.requests]
    synth = [p for p in requests if 'nodes' in p]
    assert 'finding_labels' in json.dumps(synth[0])
    assert 'classification' in json.dumps(synth[-1])
    assert 'rejected' not in json.dumps(synth)
    root = report['root']['validated_claims']['C1']
    checks = [c for e in root['evidence'] for c in e['scope_checks']]
    assert len(checks)==4 and all(c['classification']['findings'][0]['evidence_types']==['rna'] for c in checks)
    path = Path(report['artifacts'])/'report.json'
    assert 'classification_context' in json.dumps(list(review_packets(reader.summary_path,path)))
    if mode == ORDINARY_JSON:
        assert any(len(e['scope_checks']) > 1 for e in root['evidence'])
        code = ('import sys,json; from agent2_review import review_packets; '
                'print(json.dumps(list(review_packets(*sys.argv[1:])),sort_keys=True))')
        packets = {subprocess.run([sys.executable, '-c', code, str(reader.summary_path), str(path)],
                                  cwd=Path(__file__).parents[1], capture_output=True, check=True,
                                  env={**os.environ, 'PYTHONHASHSEED': str(seed)}).stdout
                   for seed in range(3)}
        assert len(packets) == 1
    again = flow.run(reader,out,source='europe_pmc')
    assert len(again['reused_cards'])==4 and again['root']['validated_claims']['C1']==root
    tampered = json.loads(path.read_bytes())
    leaf = next(n for n in tampered['graph'].values() if 'study_types' in n)
    leaf['study_types'] = ['forged']
    path.write_text(json.dumps(tampered))
    with pytest.raises(ValueError, match='Study type'):
        list(review_packets(reader.summary_path,path))
    path.write_text(json.dumps(report))
    file = path.parent/'cards/R000001.json'
    card = json.loads(file.read_bytes())
    card['findings'][0]['classification']['evidence_types']['rna'][0]['quote']='forged'
    file.write_text(json.dumps(card))
    with pytest.raises(ValueError,match='Label quote'):
        list(review_packets(reader.summary_path,path))

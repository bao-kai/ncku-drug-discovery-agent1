import json
from pathlib import Path

import pytest

from agent2_evidence import Synthesis
from agent2_review import review_packets
from agent2_scope import subject_basis, validate_claims
from agent2_workflow import Agent2EvidenceWorkflow
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON
from test_agent2_complete_evidence import NIM, claim_response, papers, runner
from test_agent2_phases123 import CAT, NATIVE, research, source_nodes


def test_subject_requires_a_local_source():
    catalog = dict(CAT, ALPHA=CAT['G1'])
    assert subject_basis('ALPHA', [], NATIVE['R1'], catalog) == 'native_identity_matches'
    assert subject_basis('G1', ['(ALPHA)'], [], catalog) == 'quoted_mention'
    assert subject_basis('ALPHA', ['ALPHA2 ALPHA-1 alpha'], NATIVE['R2'], catalog) == 'unconfirmed'
    assert subject_basis(' ', ['text'], [], catalog) == 'unspecified'


@pytest.mark.parametrize('mode', [ORDINARY_JSON, HOSTED_JSON_SCHEMA])
@pytest.mark.parametrize('grounded,mentioned', [(False, False), (True, False), (True, True)])
def test_grounded_summary(tmp_path, mode, grounded, mentioned):
    text = 'ALPHA observed' if mentioned else 'Observation only'
    reader = papers(tmp_path, [text])
    blocked = grounded and not mentioned
    def respond(data, client):
        if 'text_units' in data:
            units = data['text_units']
            return dict(accounts={u['unit_id']:'read' for u in units}, findings=[dict(
                subject='ALPHA', result='Observation', quotes={units[-1]['unit_id']: text})])
        item = next(i for n in data['nodes'].values() for i in n['items'] if 'text_finding' in i)
        assert item['text_finding']['subject'] == (None if blocked else 'ALPHA')
        assert ('subject_basis' in item) is grounded
        reply = claim_response(data)
        claim = reply['claims']['C1']
        claim['subjects'] = [dict(id='ALPHA', kind='gene')]
        claim['evidence'][0]['role'] = 'support'
        return reply

    flow = Agent2EvidenceWorkflow(runner(NIM(respond, mode)).adapter, subject_grounding=grounded)
    for retry in (False, True):
        report = flow.run(reader, tmp_path/'out', source='europe_pmc')
        assert report['status'] == 'completed_selected_scope'
        assert bool(report['reused_cards']) == retry
        root = report['root']
        assert root['result']['summary_claims'] == ({} if blocked else {'C1': True})
        claim = root['validated_claims']['C1']
        assert claim['support_decision'] == ('needs_review' if blocked else 'supported')
        if blocked:
            assert claim['ungrounded_subjects'] == ['ALPHA']
            assert report['calls'][-1]['rejected_summary_claims'][0]['claim_id'] == 'C1'
        path = Path(report['artifacts'])/'report.json'
        assert list(review_packets(reader.summary_path, path))
    if blocked:
        saved = json.loads(path.read_bytes())
        for node in (saved['root'], saved['graph'][root['id']]):
            node['result']['summary_claims'] = {'C1':True}
        path.write_text(json.dumps(saved), encoding='utf8')
        with pytest.raises(ValueError, match='Unconfirmed subject'):
            list(review_packets(reader.summary_path, path))


def test_grounding_is_per_subject_and_survives_merges():
    nodes = source_nodes()
    data = research(subjects=[dict(id='G1',kind='gene'), dict(id='X',kind='unknown')],
                    evidence=[dict(link_id='L0', applies_to=[0,1], role='support')])
    for _ in range(3):
        result = validate_claims(Synthesis(**data), nodes, CAT, NATIVE, subject_grounding=True)
        assert result['claims']['C1']['ungrounded_subjects'] == ['X']
        nodes = [dict(id='parent', record_ids=['R1'], validated_claims=result['claims'])]
        data['not_used'] = []


@pytest.mark.parametrize('role', ['support', 'indirect', 'background', 'comparison'])
def test_only_direct_support_demands_grounding(role):
    data = research(evidence=[dict(link_id='L2', applies_to=[0], role=role)],
                    not_used=[dict(references={'R1':True,'R2':True}, reason='Other rows')])
    result = validate_claims(Synthesis(**data), source_nodes(), CAT, NATIVE, subject_grounding=True)
    assert ('ungrounded_subjects' in result['claims']['C1']) == (role == 'support')


def test_mixed_inventory_does_not_confirm_unrelated_records():
    data = research(evidence=[dict(link_id=k, applies_to=[0], role='support') for k in ('L0','L2')],
                    not_used=[dict(references={'R2':True}, reason='Other row')])
    claim = validate_claims(Synthesis(**data), source_nodes(), CAT, NATIVE, subject_grounding=True)['claims']['C1']
    assert claim['support_decision'] == 'supported'
    assert claim['subject_dispositions']['G1']['status'] == 'unconfirmed'
    assert claim['evidence'][1]['scope_checks'][0]['status'] == 'unconfirmed'


@pytest.mark.parametrize('kind', ['readback', 'study'])
def test_direct_mention_carries_through_child_links(kind):
    node = source_nodes()[0]
    if kind == 'readback':
        node.update(text='ALPHA observed', field_path='/title', start=0, end=14)
        subject = dict(id='ALPHA',kind='gene')
        status = 'quoted_mention'
    else:
        node['items'][0]['native_fact']['fields'] = [
            dict(pointer='/protocolSection/identificationModule/nctId', value='NCT00000001')]
        subject = dict(id='NCT00000001',kind='study')
        status = 'native_study_id'
    model = Synthesis(**research(subjects=[subject], not_used=[]))
    for _ in range(2):
        claims = validate_claims(model, [node], {}, {}, subject_grounding=True)['claims']
        assert claims['C1']['support_decision'] == 'supported'
        assert claims['C1']['evidence'][0]['scope_checks'][0]['status'] == status
        node = dict(id='parent', record_ids=['R1'], validated_claims=claims)


@pytest.mark.parametrize('kind,path,value', [
    ('disease','/disease/id','EFO_1'), ('disease','/disease/name','Example'),
    ('study','/pmid','123'), ('study','/doi','10.example/abc'),
    ('study','/id','123'), ('study','/title','R1')])
def test_native_identity_fields_and_record_subject(kind, path, value):
    node = source_nodes()[0]
    node['kind'] = 'publication_record'
    node['items'][0]['native_fact']['fields'] = [dict(pointer=path, value=value)]
    model = Synthesis(**research(subjects=[dict(id=value,kind=kind)], not_used=[]))
    claim = validate_claims(model, [node], {}, {}, subject_grounding=True)['claims']['C1']
    assert claim['support_decision'] == 'supported'
    node['items'][0]['native_fact']['fields'] = [dict(pointer='/title', value=value)]
    if value == 'R1':
        node['record_ids'] = ['R2']
    claim = validate_claims(model, [node], {}, {}, subject_grounding=True)['claims']['C1']
    assert claim['support_decision'] == 'needs_review'


def test_one_withheld_answer_keeps_sibling_and_replays(tmp_path):
    from test_question_feedback import mapped, flow, answer

    def respond(data, client):
        if 'nodes' in data:
            reply = claim_response(data)
            for key, subject in [('C1','R000001'), ('C2','unrelated')]:
                claim = claim_response(data)['claims']['C1']
                claim['subjects'] = [dict(id=subject, kind='study')]
                claim['evidence'][0]['role'] = 'support'
                reply['claims'][key] = claim
                reply['summary_claims'][key] = True
            return dict(reply, question_assessments=[answer(question_id='A'),
                                                     answer(question_id='B', claim_ids=['C2'])])

    summary = mapped(tmp_path)
    report = flow(NIM(respond)).run_saved(summary, tmp_path/'out')
    root = report['root']
    assert root['question_review']['status'] == 'partially_assessed'
    assert list(root['question_review']['claim_sources']) == ['A']
    assert [row['question_id'] for row in root['result']['question_assessments']] == ['A']
    a,b = report['material_status']['question_report']['items']
    assert a['answer_status'] == 'addressed'
    assert b['answer_status'] is None and b['reason'] == 'ungrounded_subject'
    path = Path(report['artifacts'])/'report.json'
    assert list(review_packets(summary, path))
    for node in (root, report['graph'][root['id']]):
        node['question_review']['withheld']['B']['claim_ids'] = ['C1']
    path.write_text(json.dumps(report), encoding='utf8')
    with pytest.raises(ValueError, match='grounding mismatch'):
        list(review_packets(summary, path))

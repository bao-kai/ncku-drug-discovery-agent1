import json
from pathlib import Path

import pytest

from agent2_evidence import Synthesis
from agent2_review import review_packets
from agent2_scope import subject_basis, validate_claims
from agent2_workflow import Agent2EvidenceWorkflow
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON
from test_agent2_complete_evidence import NIM, claim_response, papers, runner
from test_agent2_material import material_run
from test_agent2_phases123 import CAT, NATIVE, research, source_nodes


@pytest.mark.parametrize('unconfirmed', [False, True])
def test_reason_masking_keeps_opposition_and_originals(unconfirmed):
    uses = [dict(link_id='L0', applies_to=[0], role='support'),
            dict(link_id='L0', applies_to=[0], role='contradict', comparison_scope='comparable')]
    if unconfirmed:
        uses.append(dict(link_id='L2', applies_to=[0], role='support'))
    data = research(evidence=uses)
    if unconfirmed:
        del data['not_used'][0]['references']['R3']
    data['claims']['C1']['support_reason'] = 'ORIGINAL_REASON'
    def merge(reply, nodes):
        return validate_claims(Synthesis(**reply), nodes, CAT, NATIVE, subject_grounding=True,
                               link_checks=True)['claims']
    child = dict(id='child', record_ids=['R1','R3'], validated_claims=merge(data, source_nodes()))
    parent = dict(id='parent', validated_claims=merge(research(not_used=[], evidence=[
        dict(link_id='L0', applies_to=[0], role='background')]), [child]),
        retained=[dict(node_id='child', claim_id='C1')])
    flow = runner(NIM())
    flow.graph = {'child':child}
    view = flow._model_node(parent)
    inherited = view['validated_claims']['C1']['inherited_qualifications'][0]
    assert inherited['opposing_evidence']['G1']['contradict'] == [1]
    for item in (inherited, view['retained'][0]):
        assert ('support_reason' in item) != unconfirmed
    assert 'ORIGINAL_REASON' in json.dumps(parent)
    assert 'ORIGINAL_REASON' in json.dumps(child)


def test_direct_links_group_quotes_and_metadata_by_record():
    node = source_nodes()[0]
    node['items'].append(dict(finding_index=0, text_finding=dict(
        spans=[dict(quote='G1 observation', start=0, end=14)])))
    reply = research(evidence=[dict(link_id=k, applies_to=[0], role='support') for k in ('L0','L1')],
                     not_used=[])
    for _ in range(2):
        claims = validate_claims(Synthesis(**reply), [node], CAT, {}, subject_grounding=True,
                                 link_checks=True)['claims']
        assert claims['C1']['support_decision'] == 'supported'
        node = dict(id='merge', record_ids=['R1'], validated_claims=claims)
        reply = research(not_used=[])


@pytest.mark.parametrize('mode', [ORDINARY_JSON, HOSTED_JSON_SCHEMA])
@pytest.mark.parametrize('enabled', [False, True])
def test_mixed_record_report_and_review(material_run, tmp_path, mode, enabled):
    def respond(data, client):
        if 'nodes' not in data:
            return
        reply = claim_response(data)
        claim = reply['claims']['C1']
        claim['subjects'] = [dict(id='T', kind='gene')]
        claim['support_reason'] = 'All records match'
        claim['evidence'] = [dict(link_id=k, applies_to=[0], role='support') for k in data['citation_links']]
        return reply

    client = NIM(respond, mode)
    out = tmp_path/'out'
    adapter = runner(client).adapter
    report = Agent2EvidenceWorkflow(adapter, link_checks=enabled).run_saved(material_run, out)
    assert report['status'] == 'completed_selected_scope', report['error']
    assert report['root']['result']['summary_claims'] == ({} if enabled else {'C1':True})
    assert ('One relation per claim' in client.requests[-1]['messages'][0]['content']) == enabled
    assert all('record_links' not in str(req['messages']) for req in client.requests)
    path = Path(report['artifacts'])/'report.json'
    packet, = review_packets(material_run, path)
    assert packet['support_decision'] == ('needs_review' if enabled else 'supported')
    assert packet['support_reason'] == 'All records match'
    assert packet['ungrounded_subjects'] == (['T'] if enabled else [])
    assert {c['record_id'] for e in packet['evidence'] for c in e['scope_checks']
            if c['status']=='unconfirmed'} == {'R000003','R000004','R000005'}
    client.requests.clear()
    with pytest.raises(ValueError, match='incompatible'):
        Agent2EvidenceWorkflow(adapter, link_checks=not enabled).run_saved(material_run, out)
    assert not client.requests
    if enabled:
        links = report['material_status']['record_links']
        assert links == dict(by_identity={'T':['R000001','R000002'], 'CHEMBL1':['R000003'],
                                          'CHEMBL2':['R000003']},
                             without_native_identity=['R000004','R000005'])
        links['by_identity']['T'].append('R000005')
        path.write_text(json.dumps(report), encoding='utf8')
        with pytest.raises(ValueError, match='record links mismatch'):
            list(review_packets(material_run, path))
    else:
        assert 'record_links' not in report['material_status']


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


@pytest.mark.parametrize('enabled', [False, True])
def test_mixed_inventory_does_not_confirm_unrelated_records(enabled):
    data = research(evidence=[dict(link_id=k, applies_to=[0], role='support') for k in ('L0','L2')],
                    not_used=[dict(references={'R2':True}, reason='Other row')])
    catalog = dict(CAT, ALPHA=CAT['G1'])
    nodes = source_nodes()
    for sid in ['G1', 'ALPHA', 'G1']:
        data['claims']['C1']['subjects'][0]['id'] = sid
        claims = validate_claims(Synthesis(**data), nodes, catalog, NATIVE, subject_grounding=True,
                                 link_checks=enabled)['claims']
        claim = claims['C1']
        assert claim['support_decision'] == ('needs_review' if enabled else 'supported')
        assert claim.get('ungrounded_subjects', []) == ([sid] if enabled else [])
        nodes = [dict(id='parent', record_ids=['R1','R3'], validated_claims=claims)]
        view = Agent2EvidenceWorkflow(runner(NIM()).adapter, link_checks=enabled)._model_node(nodes[0])
        assert ('support_reason' in view['validated_claims']['C1']) != enabled
        assert claim['support_reason']
        data = research(not_used=[])
    assert claim['subject_dispositions']['G1']['status'] == 'unconfirmed'
    assert claim['evidence'][0]['scope_checks'][1]['status'] == 'unconfirmed'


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

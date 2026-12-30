import json
from pathlib import Path

import pytest

from agent2_evidence import AssessedSynthesis
from agent2_review import review_packets
from agent2_workflow import Agent2EvidenceWorkflow
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON
from test_agent2_complete_evidence import NIM, claim_response, papers, runner
from test_agent2_material import material_run


def answer(**changes):
    return dict(question_id='Q1', answer_status='addressed', evidence_consistency='unclear',
                reason='The observation covers the question.', gap=None, claim_ids=['C1']) | changes


def flow(client, classified=False, bound=262144):
    return Agent2EvidenceWorkflow(runner(client, bound).adapter, research_classification=classified,
                                  question_coverage=True)


@pytest.mark.parametrize('mode', [HOSTED_JSON_SCHEMA, ORDINARY_JSON])
@pytest.mark.parametrize('classified', [True, False])
def test_answered_conflict_and_source_replay(tmp_path, mode, classified):
    def respond(data, client):
        if 'nodes' in data:
            reply = claim_response(data)
            # Both native rows identify T. An invented subject cannot establish an answer.
            reply['claims']['C1']['subjects'] = [dict(id='T', kind='gene')]
            uses = reply['claims']['C1']['evidence']
            uses[0].update(role='support')
            # Cite the native row, not the record ID, for the opposing observation.
            row = next(k for k,v in data['citation_links'].items()
                       if v['node_id'] == 'R000002' and v.get('fact_id') == 'F1')
            uses[1].update(link_id=row, role='contradict', comparison_scope='comparable')
            return dict(reply, question_assessments=[answer(evidence_consistency='conflicting')])

    client = NIM(respond, mode)
    reader = papers(tmp_path, ['Observation'])
    report = flow(client, classified).run(reader, tmp_path / 'out')
    assert report['status'] == 'completed_selected_scope'
    root = report['root']
    assert root['result']['question_assessments'][0]['evidence_consistency'] == 'conflicting'
    assert root['question_review']['claim_sources']['Q1']['C1'] == sorted(root['cited_record_ids'])
    path = Path(report['artifacts']) / 'report.json'
    assert list(review_packets(reader.summary_path, path))
    for node in [root, report['graph'][root['id']]]:
        node['question_review']['claim_sources']['Q1']['C1'] = ['R999999']
    path.write_text(json.dumps(report), encoding='utf8')
    with pytest.raises(ValueError, match='source mismatch'):
        list(review_packets(reader.summary_path, path))


@pytest.mark.parametrize('items', [
    [], [answer(reason=' ')], [answer(gap='')], [dict(question_id='Q1')],
    [answer(), answer()], [answer(question_id='other')], [answer(claim_ids=['C9'])],
    [answer(claim_ids=['C1','C1'])], [answer(claim_ids=[])], [answer(gap='still open')],
    [answer(answer_status='partly_addressed')], [answer(evidence_consistency='conflicting')],
    [answer(answer_status='not_addressed', gap='unknown')],
])
def test_invalid_links_are_not_delivered_as_answers(tmp_path, items):
    def respond(data, client):
        if 'nodes' in data:
            return dict(claim_response(data), question_assessments=items)
    report = flow(NIM(respond)).run(papers(tmp_path, ['Observation']), tmp_path / 'out')
    assert report['status'] == 'completed_selected_scope'
    root = report['root']
    assert root['question_review']['reason'] == 'invalid'
    assert 'question_assessments' not in root['result'] and 'C1' in root['validated_claims']


@pytest.mark.parametrize('pending', [True, False])
def test_last_readback_assessment(material_run, tmp_path, pending):
    calls = []
    def respond(data, client):
        if 'nodes' in data:
            assert 'question_review' not in json.dumps(data['nodes'])
            assert 'question_assessments' not in json.dumps(data['nodes'])
            calls.append(data)
            reply = claim_response(data)
            if pending or len(calls) == 1:
                reply['readbacks'] = {'again':dict(record_id='R000005',field_path='/abstractText',start=0,end=5+len(calls))}
            return dict(reply, question_assessments=[answer(reason=str(len(calls)))])
    report = flow(NIM(respond)).run_saved(material_run, tmp_path / 'out')
    assert report['root']['result']['question_assessments'][0]['reason'] == '2'
    assert report['root']['question_review']['provisional'] is pending


def test_plain_root_when_assessment_does_not_fit(tmp_path, monkeypatch):
    client = NIM()
    workflow = flow(client)
    capacity = workflow.adapter.capacity
    def limited(request, **kwargs):
        result = capacity(request, **kwargs)
        if kwargs.get('schema') is AssessedSynthesis:
            result['status'] = 'estimate_exceeds_output_budget'
        return result
    monkeypatch.setattr(workflow.adapter, 'capacity', limited)
    reader = papers(tmp_path, ['Observation'])
    report = workflow.run(reader, tmp_path / 'out')
    assert report['root']['question_review']['reason'] == 'capacity'
    assert len(client.requests) == 2 and 'question_coverage' not in json.dumps(client.requests)
    assert list(review_packets(reader.summary_path, Path(report['artifacts']) / 'report.json'))


def test_only_root_assessed_in_hierarchy(tmp_path):
    def respond(data, client):
        if 'question_coverage' in data:
            return dict(claim_response(data), question_assessments=[
                answer(answer_status='not_addressed', gap='Missing context', claim_ids=[])])
    reader = papers(tmp_path, ['Observation ' + 'x'*3500]*8)
    client = NIM(respond)
    report = flow(client, bound=52000).run(reader, tmp_path / 'out')
    requests = [json.loads(r['messages'][1]['content']) for r in client.requests]
    assert sum('nodes' in r for r in requests) > 1
    assert [r for r in requests if 'question_coverage' in r] == requests[-1:]
    assert report['root']['question_review']['claim_sources'] == {'Q1':{}}
    assert list(review_packets(reader.summary_path, Path(report['artifacts']) / 'report.json'))


@pytest.mark.parametrize('scope, consistency, valid', [
    ('comparable', 'consistent', False), ('different', 'conflicting', False),
    ('comparable', 'conflicting', True), ('unclear', 'unclear', True),
])
def test_inherited_opposition(scope, consistency, valid):
    from types import SimpleNamespace
    from agent2_evidence import QuestionAssessment
    from agent2_scope import validate_assessments

    child = dict(opposing_evidence={'subject':dict(support=[0], contradict=[1])},
                 evidence=[dict(claim_ids=[]), dict(comparison_scope=scope, claim_ids=[])])
    graph = {'N1':dict(validated_claims={'C2':child})}
    claim = dict(support_decision='needs_review', evidence=[dict(source_records=['R000005'],
                 subject_ids=['alias'], claim_ids=['C2'], reference_id='N1')],
                 subject_dispositions={'alias':dict(canonical_identity={'id':'subject'})})
    row = answer(answer_status='partly_addressed', gap='Missing endpoint', evidence_consistency=consistency)
    reply = SimpleNamespace(question_assessments=[QuestionAssessment(**row)])
    args = (reply, dict(items=[dict(question_id='Q1')]), {'C1':claim}, graph)
    if valid:
        assert validate_assessments(*args) == {'Q1':{'C1':['R000005']}}
    else:
        with pytest.raises(ValueError, match='[Cc]omparable'):
            validate_assessments(*args)


def test_scoped_requests_unchanged(tmp_path):
    reader = papers(tmp_path, ['Observation'])
    baseline, enabled = NIM(), NIM()
    old = runner(baseline, 262144).run(reader, tmp_path/'old', source='europe_pmc')
    new = flow(enabled).run(reader, tmp_path/'new', source='europe_pmc')
    assert old['input_hash'] == new['input_hash']
    assert baseline.requests == enabled.requests
    assert 'question_review' not in new['root']


def test_child_opposition_only_applies_to_the_cited_subject():
    from agent2_evidence import Synthesis
    from agent2_scope import validate_claims, validate_assessments
    from test_agent2_phases123 import CAT, research, source_nodes

    native = {'R1':[CAT['G1']], 'R2':[CAT['G1']], 'R3':[CAT['G2']]}
    both = research([CAT['G1'], CAT['G2']], [
        dict(link_id='L0', applies_to=[0], role='support'),
        dict(link_id='L1', applies_to=[0], role='contradict', comparison_scope='comparable'),
        dict(link_id='L2', applies_to=[1], role='support')], not_used=[])
    child = validate_claims(Synthesis(**both), source_nodes(), CAT, native)
    node = dict(id='N1', record_ids=list(native), validated_claims=child['claims'])
    root = AssessedSynthesis(**research([CAT['G2']], not_used=[]),
                             question_assessments=[answer(evidence_consistency='consistent')])
    claims = validate_claims(root, [node], CAT, native)['claims']
    coverage = dict(items=[dict(question_id='Q1')])
    assert validate_assessments(root, coverage, claims, {'N1':node}) == {'Q1':{'C1':['R3']}}
    # Mentioning G1 via a separate native observation still does not cite
    # the child's G1 conflict. Only G2 is linked to N1.
    other = research([CAT['G2'], CAT['G1']], [
        dict(link_id='L0', applies_to=[0], role='support'),
        dict(link_id='L1', applies_to=[1], role='support')], not_used=[])
    root = AssessedSynthesis(**other, question_assessments=[answer(evidence_consistency='consistent')])
    claims = validate_claims(root, [node, source_nodes()[0]], CAT, native)['claims']
    assert validate_assessments(root, coverage, claims, {'N1':node}) == {'Q1':{'C1':['R1','R3']}}
    root.question_assessments[0].evidence_consistency = 'conflicting'
    with pytest.raises(ValueError, match='comparable'):
        validate_assessments(root, coverage, claims, {'N1':node})


def test_missing_assessments_cannot_hide_bad_claims():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        AssessedSynthesis.model_validate({'claims':{'C1':{}}})
    assert AssessedSynthesis.model_validate({'claims':{}}).question_assessments == []


def test_ungrounded_direct_claim_cannot_answer_question(tmp_path):
    def respond(data, client):
        if 'nodes' in data:
            reply = claim_response(data)
            reply['claims']['C1']['evidence'][0]['role'] = 'support'
            return dict(reply, question_assessments=[answer()])

    reader = papers(tmp_path, ['Observation'])
    report = flow(NIM(respond)).run(reader, tmp_path / 'out')
    root = report['root']
    assert root['validated_claims']['C1']['support_decision'] == 'needs_review'
    assert root['question_review']['status'] == 'not_assessed'
    assert not root['result']['summary_claims']
    assert list(review_packets(reader.summary_path, Path(report['artifacts'])/'report.json'))

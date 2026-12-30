import json
from pathlib import Path

import pytest

from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON

from agent2_material import Agent2MaterialReader
from agent2_review import review_packets
from evidence_feedback import proposal_candidates
from stage_artifacts import load_agent2_report
from test_agent2_complete_evidence import NIM, runner, claim_response, papers
from test_agent2_material import persist_material_run
from test_automatic_followup import trial_execution


def proposed(tmp_path):
    def respond(data, client):
        if 'nodes' in data:
            return dict(**claim_response(data), evidence_requests=[dict(
                requested_material='Publication PMID 456', reason='Missing abstract',
                references={key: True for key in data['nodes']})])
    summary = persist_material_run(trial_execution(), tmp_path)
    result = runner(NIM(respond)).run_saved(summary, tmp_path / 'analysis')
    return summary, Path(result['artifacts']) / 'report.json'


def test_proposal_native_candidates_only(tmp_path):
    summary, path = proposed(tmp_path)
    _, _, candidates = proposal_candidates(summary, path, 1)
    assert [c['arguments'] for c in candidates if c['status'] == 'ready'] == [{'pmid': '456'}]
    with pytest.raises(ValueError, match='number'):
        proposal_candidates(summary, path, 0)
    report = json.loads(path.read_text(encoding='utf8'))
    report['evidence_requests'][0]['requested_material'] = 'PMID 999'
    path.write_text(json.dumps(report), encoding='utf8')
    with pytest.raises(ValueError, match='synthesis'):
        proposal_candidates(summary, path, 1)


def test_review_reaches_exact_span_and_fact(tmp_path):
    reader = papers(tmp_path, ['Original passage'])
    result = runner(NIM(), 262144).run(reader, tmp_path / 'analysis')
    path = Path(result['artifacts']) / 'report.json'
    report = load_agent2_report(path)
    packet, = review_packets(reader.summary_path, path)
    assert any('quote' in field for e in packet['evidence'] for field in e['original'])
    assert any('pointer' in field for e in packet['evidence'] for field in e['original'])
    report.root['validated_claims']['C1']['statement'] = 'Different answer'
    path.write_text(report.model_dump_json(), encoding='utf8')
    with pytest.raises(ValueError, match='inconsistent'):
        list(review_packets(reader.summary_path, path))



@pytest.mark.parametrize('failed', [True, False])
def test_agent1_feedback_snapshot(tmp_path, monkeypatch, failed):
    import automatic_followup
    from test_automatic_followup import publication
    from evidence_feedback import run_feedback

    summary, path = proposed(tmp_path)
    original = Agent2MaterialReader(summary).execution
    _, _, candidates = proposal_candidates(summary, path, 1)
    selected, = [c for c in candidates if c['status'] == 'ready']
    calls = []

    def lookup(pmid):
        calls.append(pmid)
        if failed:
            raise RuntimeError('source unavailable')
        return publication(pmid)

    monkeypatch.setitem(automatic_followup.TOOLS, 'get_publication_by_pmid', lookup)
    out = tmp_path / 'snapshot'
    with pytest.raises(ValueError, match='not linked'):
        run_feedback(summary, path, 1, 'invalid', out)
    result = run_feedback(summary, path, 1, selected['request_id'], out)
    assert result['status'] == ('error' if failed else 'success')
    reader = Agent2MaterialReader(out / 'summary.json')
    assert reader.execution['calls'][:-1] == original['calls']
    assert Agent2MaterialReader(summary).execution == original
    assert bool(reader.select(source='europe_pmc')['materials']) == (not failed)
    assert calls == ['456']


def test_nested_review_and_modified_quote(tmp_path):
    reader = papers(tmp_path, ['POSITIVE ' + 'a'*3400, 'NEGATIVE ' + 'b'*3400,
                               'POSITIVE ' + 'c'*3400, 'NEGATIVE ' + 'd'*3400])
    result = runner(NIM(), 36000).run(reader, tmp_path / 'flow', source='europe_pmc')
    path = Path(result['artifacts']) / 'report.json'
    packets = list(review_packets(reader.summary_path, path))
    assert len(packets) > 1
    assert len({(p['node_id'], p['claim_id']) for p in packets}) == len(packets)
    assert 'child' in packets[0]['evidence'][0]
    node = next(n for n in result['graph'].values() if 'items' in n)
    finding = next(i['text_finding'] for i in node['items'] if 'text_finding' in i)
    finding['spans'][0]['quote'] = 'edited'
    path.write_text(json.dumps(result), encoding='utf8')
    with pytest.raises(ValueError, match='original text'):
        list(review_packets(reader.summary_path, path))


def test_review_preserves_python_comparisons(tmp_path):
    from test_plan_local_material import expression_execution
    summary = persist_material_run(expression_execution(), tmp_path)
    result = runner(NIM(), 262144).run_saved(summary, tmp_path / 'flow')
    packet, = review_packets(summary, Path(result['artifacts']) / 'report.json')
    assert any(e.get('source') == 'python' for e in packet['evidence'])


def test_claim_support_is_separate_from_mechanical_completion(tmp_path):
    from agent2_review import assess_claims
    summary, path = proposed(tmp_path)
    original = path.read_bytes()
    decision = dict(decision='unsupported', reason='The cited record does not establish the stated outcome.')

    def reviewer(data, schema):
        return dict(claim=decision, citations=[decision for use in data['claim']['evidence']])

    result = assess_claims(summary, path, reviewer)
    assert result['reviews'][0]['claim'] == decision
    assert result['scientific_acceptance'] == 'not_validated'
    assert path.read_bytes() == original
    with pytest.raises(ValueError, match='each citation'):
        assess_claims(summary, path, lambda data, schema: dict(claim=decision, citations=[]))


def test_wrong_snapshot_and_available_material_never_dispatch(tmp_path, monkeypatch):
    import automatic_followup
    from evidence_feedback import run_feedback

    summary, path = proposed(tmp_path)
    _, _, candidates = proposal_candidates(summary, path, 1)
    known = next(c for c in candidates if c['status'] == 'available')
    monkeypatch.setitem(automatic_followup.TOOLS, known['tool'], lambda **kw: pytest.fail('Duplicate lookup'))
    with pytest.raises(ValueError, match='already available'):
        run_feedback(summary, path, 1, known['request_id'], tmp_path / 'out')
    assert not (tmp_path / 'out').exists()
    other = tmp_path / 'other'
    other.mkdir()
    execution = trial_execution()
    execution['calls'][0]['raw_response']['records'][0]['protocolSection']['statusModule']['overallStatus'] = 'UNKNOWN'
    with pytest.raises(ValueError, match='does not match'):
        proposal_candidates(persist_material_run(execution, other), path, 1)


@pytest.mark.parametrize('mode', ['ok', 'failed', 'invalid', 'classified', 'questions'])
def test_automatic_round_after_plan_followup(tmp_path, monkeypatch, mode):
    classified = mode == 'classified'
    questions = mode == 'questions'
    if classified or questions:
        mode = 'ok'
    import automatic_followup
    from test_automatic_followup import publication

    execution = trial_execution()
    execution['calls'][0]['followup_round'] = 1
    execution['calls'][0]['raw_response']['records'][0]['protocolSection']['descriptionModule'] = {
        'briefSummary': 'Original observation'}
    summary = persist_material_run(execution, tmp_path)
    calls = []
    rounds = []
    extracts = []

    def lookup(pmid):
        calls.append(pmid)
        if mode == 'failed':
            raise RuntimeError('Unavailable')
        return publication(pmid)

    monkeypatch.setitem(automatic_followup.TOOLS, 'get_publication_by_pmid', lookup)

    def respond(data, client):
        if 'nodes' not in data:
            extracts.append([u['text'] for u in data['text_units']])
            if classified:
                units = data['text_units']
                return dict(accounts={u['unit_id']:'read' for u in units}, findings=[
                    dict(quotes={u['unit_id']:u['text']}, settings=[], evidence_types=[
                        dict(label='rna' if u['text']=='Original observation' else 'protein',
                             unit_id=u['unit_id'], quote=u['text'])]) for u in units])
            return
        options = data['followup_options']
        rounds.append(len(options))
        assert data['python_availability']['inventory']['record_count'] == len(rounds)
        need = dict(requested_material='Publication abstract', reason='Missing outcome',
                    references={key: True for key in data['nodes']})
        if options:
            assert 'pending until Agent 1 returns data' in client.requests[-1]['messages'][0]['content']
            key, = options
            assert options[key]['identifiers'] == {'pmid': '456'}
            need['request_id'] = 'invented' if mode == 'invalid' else key
        reply = dict(**claim_response(data), evidence_requests=[need, need])
        if questions:
            reply['question_assessments'] = [dict(question_id='Q1', answer_status='addressed',
                evidence_consistency='unclear', reason='Observation available', gap=None,
                claim_ids=['unknown' if options else 'C1'])]
        return reply

    out = tmp_path / 'analysis'
    flow = runner(NIM(respond), 262144)
    if classified or questions:
        flow = type(flow)(flow.adapter, research_classification=classified, question_coverage=questions)
    final = flow.run_saved(summary, out)
    if questions:
        assert final['root']['question_review']['claim_sources']['Q1']['C1'] == ['R000001', 'R000002']
    directory = out / 'run_001' / 'feedback'
    if mode == 'invalid':
        assert final['status'] == 'completed_selected_scope' and not calls and not directory.exists()
        assert final['root']['validated_claims'] and not final['evidence_requests']
        assert final['calls'][-1]['rejected_requests'] == [
            dict(index=i, reason='unknown_request_id') for i in (0,1)]
        return
    assert calls == ['456']
    assert rounds == ([1] if mode == 'failed' else [1, 0])
    if mode == 'ok':
        assert len(extracts) == 2 and 'Original observation' in extracts[0]
        assert 'Original observation' not in extracts[1] and 'Native abstract' in extracts[1]
        assert final['reused_cards'] == ['R000001']
        assert final['ledger']['R000001']['extraction'] == 'reused'
        assert set(final['root']['cited_record_ids']) == {'R000001', 'R000002'}
        assert Path(final['source_references']['R000001']['execution_file']).parent == directory
        if classified:
            uses = final['root']['validated_claims']['C1']['evidence']
            assert {c['record_id']: c['classification']['findings'][0]['evidence_types']
                    for use in uses for c in use['scope_checks']} == {'R000001':['rna'], 'R000002':['protein']}
            assert list(review_packets(directory/'summary.json', Path(final['artifacts'])/'report.json'))
    augmented = Agent2MaterialReader(directory / 'summary.json')
    assert [c['followup_round'] for c in augmented.execution['calls']] == [1, 2]
    assert len(augmented.execution['calls'][-1]['origin_flags']) == 2
    assert len(Agent2MaterialReader(summary).execution['calls']) == 1
    assert (directory / 'analysis').exists() == (mode == 'ok')
    assert final['root']['validated_claims']['C1']['support_decision'] == 'supported'
    saved = load_agent2_report(Path(final['artifacts']) / 'report.json')
    feedback = saved.material_status['agent2_feedback']
    assert feedback['reanalyzed'] == (mode == 'ok')
    assert list(feedback['outcomes'].values()) == ['success' if mode == 'ok' else 'error']
    assert final['evidence_requests'][0]['status'] == 'proposed_not_executed'


def test_inline_judgment_without_reviewer(tmp_path):
    def respond(data, client):
        if 'nodes' in data:
            answer = claim_response(data)
            answer['claims']['C1'].update(support_decision='needs_review', support_reason='Missing population')
            answer['summary_claims'] = {}
            return answer
    client = NIM(respond)
    summary = persist_material_run(trial_execution(), tmp_path)
    report = runner(client).run_saved(summary, tmp_path / 'analysis')
    assert report['root']['validated_claims']['C1']['support_reason'] == 'Missing population'
    assert report['root']['result']['summary_claims'] == {}
    assert [c['stage'] for c in report['calls']].count('synthesize') == 1
    assert all(c['stage'] in ('extract', 'synthesize') for c in report['calls'])


def test_two_distinct_requests_in_one_pass_with_partial_failure(tmp_path, monkeypatch):
    import automatic_followup
    from test_automatic_followup import publication
    execution = trial_execution()
    execution['manifest']['original_question'] += ' Compare with PMID 789.'
    summary = persist_material_run(execution, tmp_path)
    calls = []

    def lookup(pmid):
        calls.append(pmid)
        if pmid == '789':
            raise RuntimeError('Second source request failed')
        return publication(pmid)

    def respond(data, client):
        if 'nodes' in data:
            return dict(**claim_response(data), evidence_requests=[
                dict(request_id=key, requested_material='Abstract', reason='Compare reports',
                     references={node: True for node in data['nodes']}) for key in data['followup_options']])

    monkeypatch.setitem(automatic_followup.TOOLS, 'get_publication_by_pmid', lookup)
    final = runner(NIM(respond), 262144).run_saved(summary, tmp_path / 'flow')
    assert sorted(calls) == ['456', '789']
    feedback = final['material_status']['agent2_feedback']
    assert sorted(feedback['outcomes'].values()) == ['error', 'success']
    assert feedback['reanalyzed'] and not final['evidence_requests']
    assert list(review_packets(feedback['snapshot'], Path(final['artifacts']) / 'report.json'))


@pytest.mark.parametrize('decision', ['unsupported', 'needs_review'])
@pytest.mark.parametrize('mode', [HOSTED_JSON_SCHEMA, ORDINARY_JSON])
@pytest.mark.parametrize('other', [None, 'supported', 'unknown', 'bad_link'])
def test_summary_isolates_unsupported_selection(tmp_path, decision, mode, other):
    def respond(data, client):
        if 'nodes' in data:
            answer = claim_response(data)
            answer['claims']['C1'].update(support_decision=decision, support_reason='No outcome reported')
            if other == 'supported':
                answer['claims']['C2'] = claim_response(data)['claims']['C1']
                answer['summary_claims']['C2'] = True
            elif other == 'unknown':
                answer['summary_claims']['missing'] = True
            elif other == 'bad_link':
                answer['claims']['C1']['evidence'][0]['link_id'] = 'missing'
            return answer
    summary = persist_material_run(trial_execution(), tmp_path)
    report = runner(NIM(respond, mode)).run_saved(summary, tmp_path / 'flow')
    directory = Path(report['artifacts'])
    call = json.loads((directory/'model_calls.json').read_text())[-1]
    assert call['rejected_summary_claims'] == [dict(claim_id='C1', support_decision=decision)]
    if other in ('unknown', 'bad_link'):
        assert report['status'] == 'incomplete'
        reason = 'Unknown summary claim reference' if other == 'unknown' else 'Unknown citation link'
        assert reason in report['error']['causes'][0]['message']
        return
    assert report['status'] == 'completed_selected_scope'
    root = report['root']
    assert root['result']['summary_claims'] == ({'C2': True} if other else {})
    assert root['validated_claims']['C1']['support_decision'] == decision
    assert any(item['claim_id']=='C1' for item in root['retained'])
    assert list(review_packets(summary, directory/'report.json'))


def test_changed_text_invalidates_only_affected_card(tmp_path):
    first, second = tmp_path/'first', tmp_path/'second'
    first.mkdir()
    second.mkdir()
    initial = papers(first, ['Unchanged', 'Old result'])
    updated = papers(second, ['Unchanged', 'New result'])
    flow = runner(NIM(), 262144)
    before = flow.run(initial, tmp_path/'analysis')
    after = flow.analyze_feedback(updated, tmp_path/'feedback')
    assert before['status'] == after['status'] == 'completed_selected_scope'
    ids = {rid for rid in before['ledger'] if before['ledger'][rid]['units']}
    assert len(ids) == 2
    plan = json.loads((Path(after['artifacts'])/'text_plan.json').read_text(encoding='utf8'))
    assert {u['text'] for u in plan} == {'Study report 1', 'New result'}
    assert len(ids.intersection(after['reused_cards'])) == 1
    assert all(Path(ref['execution_file']).parent == second for rid,ref in after['source_references'].items()
               if rid in ids)
    assert list(review_packets(updated.summary_path, Path(after['artifacts'])/'report.json'))


@pytest.mark.parametrize('mode',['hosted_json_schema','ordinary_json'])
def test_rejected_needs_are_isolated_before_feedback(tmp_path,monkeypatch,mode):
    import automatic_followup
    from test_automatic_followup import publication
    from test_question_feedback import flow
    from test_question_assessments import answer
    calls = []
    def lookup(pmid):
        calls.append(pmid)
        return publication(pmid)
    monkeypatch.setitem(automatic_followup.TOOLS,'get_publication_by_pmid',lookup)
    execution = trial_execution()
    execution['manifest']['original_question']='Review the saved observation'
    summary = persist_material_run(execution,tmp_path)
    selected = []
    def respond(data,client):
        if 'nodes' not in data:
            return
        assert 'rejected_requests' not in json.dumps(data)
        reply = claim_response(data)
        if data['followup_options']:
            key, = data['followup_options']
            need = dict(request_id=key, requested_material='Abstract',reason='Missing context',
                        references={k:True for k in data['nodes']})
            selected.append(need)
            reply['evidence_requests'] = [None,dict(need,reason=' '),dict(need,references={'fake':True}),
                need,dict(need,request_id='invented'),dict(need,references={})]
            reply['question_assessments'] = [answer(answer_status='partly_addressed',gap='missing',
                                                    request_ids=['invented',key])]
        else:
            reply['evidence_requests'] = selected
            reply['question_assessments'] = [answer()]
        return reply
    final = flow(NIM(respond,mode)).run_saved(summary,tmp_path/'out')
    assert calls==['456'] and final['status']=='completed_selected_scope',final['error']
    assert final['calls'][-1]['rejected_requests']==[dict(index=0,reason='unknown_request_id')]
    assert final['evidence_requests']==[]
    feedback = final['material_status']['agent2_feedback']
    initial = json.loads(Path(feedback['initial_report']).read_bytes())
    assert len(initial['evidence_requests'])==1
    assert initial['root']['result']['evidence_requests']==selected
    assert initial['root']['question_review']['request_links']['Q1']['rejected'][0]['reason']=='not_selected'
    assert [(r['index'],r['reason']) for r in initial['calls'][-1]['rejected_requests']]==[
        (0,'invalid_request'),(1,'invalid_request'),(2,'unknown_reference'),
        (4,'unknown_request_id'),(5,'unrelated_reference')]
    assert list(review_packets(summary,feedback['initial_report']))
    assert list(review_packets(feedback['snapshot'],Path(final['artifacts'])/'report.json'))


@pytest.mark.parametrize('bad',['claim','citation','readback','none'])
def test_rejection_does_not_relax_other_contracts(tmp_path,bad):
    def respond(data,client):
        if 'nodes' not in data:
            return
        reply=claim_response(data)
        reply['evidence_requests']=None
        if bad=='claim':
            reply['claims']['C1']['statement']=''
        if bad=='citation':
            reply['claims']['C1']['evidence'][0]['link_id']='unknown'
        if bad=='readback':
            reply['readbacks']={'bad':dict(record_id='missing',field_path='/x',start=0,end=1)}
        return reply
    report=runner(NIM(respond)).run_saved(persist_material_run(trial_execution(),tmp_path),tmp_path/'out')
    assert (report['status']=='completed_selected_scope') == (bad=='none')
    if bad=='none':
        assert report['calls'][-1]['rejected_requests']==[dict(index=None,reason='invalid_list')]
    assert not report['evidence_requests']

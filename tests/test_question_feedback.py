"""Gap selection uses the one existing feedback round, with no implicit requests."""
import json
from pathlib import Path

import pytest

import automatic_followup
from agent2_review import review_packets
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON
from test_agent2_complete_evidence import NIM, claim_response
from test_agent2_material import persist_material_run
from test_automatic_followup import publication, trial_execution
from test_question_assessments import answer
from test_agent2_complete_evidence import runner
from agent2_workflow import Agent2EvidenceWorkflow


def flow(client):
    return Agent2EvidenceWorkflow(runner(client,262144).adapter, question_feedback=True)


def mapped(tmp_path, extra=False):
    execution = trial_execution()
    if extra:
        trial = execution['calls'][0]['raw_response']['records'][0]['protocolSection']
        trial['referencesModule']['references'].append(dict(pmid='789'))
    manifest = execution['manifest']
    manifest['plan_steps'] = [dict(step_id='trials', operation='search', sources=['clinicaltrials_gov'])]
    manifest['subquestions'] = [
        dict(question_id=qid, quote=text, step_ids=['trials'], entity_refs=[])
        for qid, text in [('A','What source material'), ('B','Retrieve PMID 456.')]]
    return persist_material_run(execution, tmp_path)


def partial(qid, ids):
    return answer(question_id=qid, answer_status='partly_addressed', gap='missing '+qid, request_ids=ids)


@pytest.mark.parametrize('mode', [HOSTED_JSON_SCHEMA, ORDINARY_JSON])
@pytest.mark.parametrize('outcome', ['success', 'not_found', 'unavailable', 'error', 'broken_reanalysis'])
def test_shared_lookup_and_final_judgment(tmp_path, monkeypatch, mode, outcome):
    calls, rounds = [], []
    def lookup(pmid):
        calls.append(pmid)
        if outcome == 'error':
            raise TimeoutError()
        result = publication(pmid)
        if outcome in ('not_found','unavailable'):
            result.update(status=outcome, raw_record=None)
        return result
    monkeypatch.setitem(automatic_followup.TOOLS, 'get_publication_by_pmid', lookup)

    def respond(data, client):
        if 'nodes' not in data:
            return
        rounds.append(data['followup_options'])
        if len(rounds) == 1:
            key, = rounds[0]
            need = dict(request_id=key, requested_material='Abstract', reason='Missing context',
                        references={k:True for k in data['nodes']})
            return dict(claim_response(data), evidence_requests=[need,need],
                        question_assessments=[partial('A',[key]),partial('B',[key])])
        assert not rounds[-1]
        if outcome == 'broken_reanalysis':
            return 'bad'
        return dict(claim_response(data), question_assessments=[answer(question_id='A', request_ids=[]),
            answer(question_id='B', answer_status='not_addressed', gap='Still missing', claim_ids=[],
                   request_ids=['invented'])])

    summary = mapped(tmp_path)
    report = flow(NIM(respond,mode)).run_saved(summary, tmp_path/'out')
    assert calls == ['456'], report['error']
    feedback = report['material_status']['agent2_feedback']
    fresh = outcome in ('success','broken_reanalysis')
    assert feedback['reanalyzed'] == fresh and len(rounds) == 1 + fresh
    block = report['material_status']['question_report']
    a,b = block['items']
    key, = rounds[0]
    for row in (a,b):
        assert row['retrieval'][0]['step_id'] == 'trials'
        lookup = row['lookups'][key]
        assert lookup['gap'] == 'missing '+row['question_id']
        assert lookup['status'] == ('success' if fresh else outcome)
        assert lookup['call_id'] == feedback['call_ids'][key]
        assert lookup['records'] == (['R000002'] if fresh else [])
    if outcome == 'broken_reanalysis':
        assert block['reason'] == 'no_root' and a['answer_status'] is None
        return
    if fresh:
        assert a['answer_status'] == 'addressed' and a['gap'] is None
        assert a['lookups'][key]['cited_records'] == ['R000002']
        assert b['lookups'][key]['cited_records'] == [] and b['gap'] == 'Still missing'
        assert b['request_links']['rejected'][0]['reason'] == 'not_selected'
    else:
        assert a['gap'] == 'missing A' and b['gap'] == 'missing B'
    path = Path(report['artifacts'])/'report.json'
    source = feedback['snapshot'] if fresh else summary
    assert list(review_packets(source,path))
    saved = json.loads(path.read_bytes())
    saved['material_status']['question_report']['items'][0]['gap'] = 'altered'
    path.write_text(json.dumps(saved), encoding='utf8')
    with pytest.raises(ValueError, match='Question report'):
        list(review_packets(source,path))


def test_gap_alone_never_dispatches(tmp_path,monkeypatch):
    monkeypatch.setitem(automatic_followup.TOOLS, 'get_publication_by_pmid', lambda **kw:pytest.fail('lookup'))
    def respond(data, client):
        if 'nodes' in data:
            key, = data['followup_options']
            return dict(claim_response(data), question_assessments=[
                partial('A',[key]),answer(question_id='B', request_ids=[key])])
    summary = mapped(tmp_path)
    report = flow(NIM(respond)).run_saved(summary,tmp_path/'out')
    a,b = report['material_status']['question_report']['items']
    assert not report['evidence_requests'] and not a['lookups'] and not b['lookups']
    assert a['request_links']['rejected'][0]['reason']=='not_selected'
    assert b['request_links']['rejected'][0]['reason']=='no_gap'
    assert b['answer_status']=='addressed'
    path = Path(report['artifacts'])/'report.json'
    for node in [report['root'],report['graph'][report['root']['id']]]:
        node['question_review']['request_links']['A']['linked']=['forged']
    path.write_text(json.dumps(report),encoding='utf8')
    with pytest.raises(ValueError, match='request link'):
        list(review_packets(summary,path))


@pytest.mark.parametrize('relink', [True, False])
def test_readback_replaces_gap_and_can_link_inherited_request(tmp_path,monkeypatch,relink):
    calls = []
    def lookup(pmid):
        calls.append(pmid)
        raise TimeoutError()
    monkeypatch.setitem(automatic_followup.TOOLS,'get_publication_by_pmid',lookup)
    execution = trial_execution()
    execution['calls'][0]['raw_response']['records'][0]['protocolSection']['descriptionModule'] = {
        'briefSummary':'Original observation'}
    summary = persist_material_run(execution,tmp_path)
    roots = []
    def respond(data,client):
        if 'nodes' not in data:
            return
        roots.append(data)
        key, = data['followup_options']
        reply = claim_response(data)
        if len(roots)==1:
            reply['readbacks'] = {'again':dict(record_id='R000001',
                field_path='/protocolSection/descriptionModule/briefSummary',start=0,end=6)}
            reply['evidence_requests'] = [dict(request_id=key,requested_material='Abstract',
                reason='Missing context',references={k:True for k in data['nodes']})]
        ids = [key] if len(roots)==1 or relink else []
        reply['question_assessments'] = [dict(partial('Q1',ids),gap=str(len(roots)))]
        return reply
    report = flow(NIM(respond)).run_saved(summary,tmp_path/'out')
    assert len(roots)==2 and calls==['456'], report['error']
    row, = report['material_status']['question_report']['items']
    assert row['gap']=='2'
    assert bool(row['lookups']) == relink
    if relink:
        assert next(iter(row['lookups'].values()))['gap']=='2'
    assert list(review_packets(summary,Path(report['artifacts'])/'report.json'))


def test_malformed_links_do_not_erase_answer_or_authorize_requests():
    from agent2_evidence import FeedbackAssessment
    from agent2_scope import request_links
    rows = [FeedbackAssessment(**partial('A',['x','x',5,'unknown'])),
            FeedbackAssessment(**partial('B','x')), FeedbackAssessment(**answer())]
    result = request_links(rows,[dict(request_id='x')])
    assert result['A']['linked']==['x']
    assert [r['reason'] for r in result['A']['rejected']]==['duplicate','invalid_id','not_selected']
    assert result['B']['rejected']==[dict(reason='invalid_list')]
    assert not result['Q1']['stated']


def test_mixed_outcomes_stay_with_their_own_question(tmp_path,monkeypatch):
    calls = []
    def lookup(pmid):
        calls.append(pmid)
        if pmid=='789':
            raise TimeoutError()
        return publication(pmid)
    monkeypatch.setitem(automatic_followup.TOOLS,'get_publication_by_pmid',lookup)
    def respond(data,client):
        if 'nodes' not in data:
            return
        ids = {v['identifiers']['pmid']:k for k,v in data['followup_options'].items()}
        if not ids:
            return dict(claim_response(data),question_assessments=[answer(question_id='A'),partial('B',[])])
        return dict(claim_response(data),question_assessments=[
            partial('A',[ids['456']]),partial('B',[ids['789']])],evidence_requests=[
            dict(request_id=k,requested_material='Abstract',reason='Missing context',
                 references={node:True for node in data['nodes']}) for k in ids.values()])
    report = flow(NIM(respond)).run_saved(mapped(tmp_path,extra=True),tmp_path/'out')
    assert sorted(calls)==['456','789']
    a,b = report['material_status']['question_report']['items']
    first, = a['lookups'].values()
    second, = b['lookups'].values()
    assert first['status']=='success' and first['cited_records']==['R000002']
    assert second['status']=='error' and not second['records'] and b['gap']=='missing B'
    snapshot = report['material_status']['agent2_feedback']['snapshot']
    assert list(review_packets(snapshot,Path(report['artifacts'])/'report.json'))

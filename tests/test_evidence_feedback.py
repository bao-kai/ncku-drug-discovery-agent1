import json
from pathlib import Path

import pytest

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

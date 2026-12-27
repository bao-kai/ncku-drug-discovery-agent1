"""Optional extraction labels are validated separately from source findings."""
import json
from pathlib import Path

import pytest

from agent2_evidence import ClassifiedExtraction, ClassifiedWire, Extraction, exact_findings, validate_extraction
from agent2_nim import digest, wire_schema
from agent2_workflow import Agent2EvidenceWorkflow
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON
from test_agent2_complete_evidence import NIM, papers, runner


def unit(key, text, record='R1', start=0):
    return dict(unit_id=key, record_id=record, field_path='/abstractText',
                text=text, start=start, end=start+len(text))


def label(name, key='a', quote='Result'):
    return dict(label=name, unit_id=key, quote=quote)


def test_labels_with_distinct_sentence_and_invalid_siblings():
    units = [unit('a', 'Result.'), unit('b', 'Human   study', start=10),
             unit('c', 'Result', 'R2'), unit('d', 'Result'), unit('e', 'Result')]
    response = ClassifiedExtraction(accounts={'a':'ok','b':'ok','c':'ok'},
        irrelevant={'d':'unrelated'}, unprocessed={'e':'pending'}, findings=[
            dict(quotes={'a':'Result'}, settings=[label('human','b','Human study')],
                 evidence_types=[label('rna'), label('human'), label('rna','c'), label('rna','d'),
                    label('rna','e'), label('rna','other'), label('rna',quote='.'), {}, 3]),
            dict(quotes={'a':'Result'}, evidence_types=[], settings=None)])
    first, second = validate_extraction(response, units)
    info = first['classification']
    assert list(info['evidence_types']) == ['rna']
    assert info['settings']['human'] == [dict(record_id='R1', field_path='/abstractText',
                                              start=10, end=23, quote='Human   study')]
    assert [x['reason'] for x in info['rejected']] == [
        'unknown_label','different_record','unit_not_read','unit_not_read','outside_batch',
        'quote_not_found','invalid_label_shape','invalid_label_shape']
    assert second['classification']['rejected'][0]['reason'] == 'expected_list'
    response.findings[0].quotes['a'] = 'invented'
    with pytest.raises(ValueError, match='substring'):
        validate_extraction(response, units)


@pytest.mark.parametrize('hosted', [False, True])
def test_omitted_label_axis_is_not_a_reviewed_empty_list(hosted):
    findings = [dict(quotes={'a':'Result'}, settings=[])]
    if hosted:
        parsed = ClassifiedWire(dispositions={'a':dict(status='read', account='ok')}, findings=findings).decode()
    else:
        parsed = ClassifiedExtraction(accounts={'a':'ok'}, findings=findings)
    row, = validate_extraction(parsed, [unit('a', 'Result')])
    assert row['classification']['rejected'] == [dict(field='evidence_types', reason='missing_field')]


def test_overlapping_positions_merge_without_mutation():
    def extract(key, text, start, category):
        response = ClassifiedExtraction(accounts={key:'read'}, findings=[dict(
            quotes={key:'Result'}, evidence_types=[label(category,key)], settings=[label('human',key)])])
        return validate_extraction(response, [unit(key,text,start=start)])[0]
    a = extract('a','The Result',0,'clinical')
    b = extract('b','Result here',4,'rna')
    c = extract('c','Result here',28,'rna')
    first, other = exact_findings([a,b,b,c])
    assert list(first['classification']['evidence_types']) == ['rna','clinical']
    assert len(first['classification']['settings']['human']) == 1
    assert first['spans'][0]['start'] == 4 and other['spans'][0]['start'] == 28
    assert list(a['classification']['evidence_types']) == ['clinical']
    assert exact_findings([b,a]) == [first]


@pytest.mark.parametrize('mode', [HOSTED_JSON_SCHEMA, ORDINARY_JSON])
def test_bad_labels_do_not_halt_later_batches_or_enter_synthesis(mode, tmp_path):
    reader = papers(tmp_path, ['Result '+str(i)+'x'*3200 for i in range(5)])
    def respond(data, client):
        if 'text_units' not in data:
            return
        units = data['text_units']
        return dict(accounts={u['unit_id']:'read' for u in units}, findings=[
            dict(quotes={u['unit_id']:'Result'}, evidence_types=[label('protein',u['unit_id']),
                label('clinical',u['unit_id'],'wrong')], settings=[label('unknown',u['unit_id']),None])
            for u in units if u['text'].startswith('Result')])
    client = NIM(respond, mode)
    flow = Agent2EvidenceWorkflow(runner(client).adapter, research_classification=True)
    out = tmp_path/'flow'
    report = flow.run(reader,out,source='europe_pmc')
    assert report['status'] == 'completed_selected_scope'
    parsed = list(Path(report['artifacts']).glob('model_calls/*_extract/parsed.json'))
    assert len(parsed) >= 2
    assert any('evidence_types' in f.read_text() for f in parsed)
    assert 'finding_labels' in json.dumps(report['graph'])
    for request in client.requests:
        data = json.loads(request['messages'][1]['content'])
        if 'nodes' in data:
            assert 'rejected' not in json.dumps(data)
            assert 'Compare study design' in request['messages'][0]['content']
    for card in flow.cards.values():
        if card['record_id'].startswith('R'):
            finding, = card['findings']
            info = finding['classification']
            assert list(info['evidence_types']) == ['protein'] and not info['settings']
            assert len(info['rejected']) == 3
    assert len(flow.run(reader,out,source='europe_pmc')['reused_cards']) == 5
    path = next((out/'completed_cards').glob('*.json'))
    saved = json.loads(path.read_bytes())
    saved['card']['findings'][0]['classification']['evidence_types']['protein'][0]['quote'] = 'fake'
    saved['card_hash'] = digest(saved['card'])
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match='Cached quote'):
        flow.run(reader,out,source='europe_pmc')


def test_wire_and_output_reserve():
    adapter = runner(NIM()).adapter
    data = dict(text_units=[unit(str(i),'x'*250) for i in range(20)])
    schema = wire_schema('extract',data,ClassifiedExtraction)
    assert set(schema['$defs']['ClassifiedFinding']['required']) == {'quotes','evidence_types','settings'}
    props = schema['$defs']['ClassifiedFinding']['properties']
    assert props['settings']['items']['properties']['unit_id']['enum'] == [str(i) for i in range(20)]
    assert adapter.fits('extract',data,Extraction)
    assert not adapter.fits('extract',data,ClassifiedExtraction)


@pytest.mark.parametrize('mode', [HOSTED_JSON_SCHEMA, ORDINARY_JSON])
def test_classified_capacity_preserves_mixed_units_and_reasoning_space(mode):
    flow = runner(NIM(mode=mode), 262144)
    adapter = flow.adapter
    units = [unit(str(i), 'X' * (1600 if i % 10 == 0 else 25)) for i in range(60)]
    def payload(group):
        return dict(text_units=group)
    def capacity(group, schema):
        return adapter.capacity(adapter.request('extract',payload(group),schema),schema=schema)
    plain = flow._pack(units,payload,Extraction,'extract')
    batches = flow._pack(units,payload,ClassifiedExtraction,'extract')
    assert len(batches) > len(plain)
    assert [u for group in batches for u in group] == units
    assert 'reasoning_reserve' not in capacity(plain[0],Extraction)
    for group in batches:
        cap = capacity(group,ClassifiedExtraction)
        assert cap['output_estimate'] + cap['reasoning_reserve'] <= cap['output_reserve']
        assert cap['status'] == 'estimated_within_project_bound'
    request = adapter.request('extract',payload(units[:1]),ClassifiedExtraction)
    estimate = capacity(units[:1],ClassifiedExtraction)['output_estimate']
    request['max_tokens'] = estimate + 2048
    assert adapter.capacity(request,schema=ClassifiedExtraction)['status'] == 'estimated_within_project_bound'
    request['max_tokens'] -= 1
    assert adapter.capacity(request,schema=ClassifiedExtraction)['status'] == 'estimate_exceeds_output_budget'


def test_classified_output_example_covers_multiple_labels_and_finding_links():
    from agent2_nim import _output_example
    example = _output_example(dict(text_units=[unit('A','Observation')]),classified=True)
    finding, = example['findings']
    for axis in ('evidence_types','settings'):
        assert len({item['label'] for item in finding[axis]}) == 2
    data = dict(nodes={'R':{}},citation_links={
        'L0':dict(node_id='R',kind='fact'), 'L1':dict(node_id='R',kind='finding'),
        'L2':dict(node_id='R',kind='finding')})
    for enabled, expected in [(False,['L0']), (True,['L0','L1','L2'])]:
        claim = _output_example(data,classified=enabled)['claims']['claim_0']
        assert [use['link_id'] for use in claim['evidence']] == expected


def test_v1_review_still_checks_classification(tmp_path, monkeypatch):
    from agent2_review import review_packets
    reader = papers(tmp_path,['Observation'])
    flow = Agent2EvidenceWorkflow(runner(NIM()).adapter,research_classification=True)
    with monkeypatch.context() as legacy:
        legacy.setattr('agent2_workflow.CLASSIFICATION_CONTRACT','claim_labels_v1')
        report = flow.run(reader,tmp_path/'legacy',source='europe_pmc')
    path = Path(report['artifacts'])/'report.json'
    assert list(review_packets(reader.summary_path,path))
    saved = json.loads(path.read_bytes())
    leaf = next(n for n in saved['graph'].values() if 'study_types' in n)
    leaf['study_types'] = ['forged']
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError,match='Study type'):
        list(review_packets(reader.summary_path,path))

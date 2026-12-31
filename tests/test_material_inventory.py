import json
from pathlib import Path

import pytest

from agent2_material import Agent2MaterialReader, material_inventory
from agent2_review import review_packets
from agent2_workflow import Agent2EvidenceWorkflow
from test_agent2_complete_evidence import NIM, runner
from test_agent2_material import material_run


def test_counts_merge_pages_and_keep_duplicates_and_empty_collections():
    rows = [('a','p1'),('a','p2'),('a','p2'),('b','other')]
    view = dict(materials={i:dict(source=s) for i,(s,c) in enumerate(rows)},
                references={i:dict(call_id=c) for i,(s,c) in enumerate(rows)})
    saved = [dict(source=s,datasource_id=c) for s,c in rows+[('c','empty')]]
    pages = {p:(dict(source_refs=['p1','p2']),None) for p in ['p1','p2']}
    counts = material_inventory(view, saved, pages)
    assert counts == dict(database_count=2, collection_count=2, source_call_count=3, record_count=4,
                          collections_without_selected_records=1,
                          by_database=dict(a=dict(collection_count=1, source_call_count=2, record_count=3),
                                           b=dict(collection_count=1, source_call_count=1, record_count=1)))


@pytest.mark.parametrize('inventory', [False, True])
@pytest.mark.parametrize('batch', [False, True])
def test_inventory_and_batch_boundaries(material_run, tmp_path, inventory, batch):
    note = 'Different records not shown in this batch'
    def respond(data, client):
        if 'text_units' in data:
            units = data['text_units']
            return dict(accounts={u['unit_id']:note for u in units}, absent=['Absence sentinel'],
                        findings=[dict(result='Observation', quotes={u['unit_id']:u['text']},
                                       limitations=note if i == 0 else u['text']) for i,u in enumerate(units)])

    client = NIM(respond)
    flow = Agent2EvidenceWorkflow(runner(client).adapter, material_inventory=inventory, batch_scope=batch)
    for retry in (False, True):
        client.requests.clear()
        report = flow.run_saved(material_run, tmp_path/'out')
        assert report['status'] == 'completed_selected_scope'
        payloads = [json.loads(req['messages'][1]['content']) for req in client.requests]
        if not retry:
            extract = payloads[0]
            assert 'inventory' not in json.dumps(extract)
            assert ('workflow_status' in extract) != batch
            if batch:
                assert extract['text_batch'] == dict(record_count=1, unit_count=2)
        else:
            assert all('text_units' not in data for data in payloads)
        synth = payloads[-1]
        assert 'Absence sentinel' not in json.dumps(synth)
        assert (note in json.dumps(synth)) != batch
        assert note in json.dumps(report['graph'])
        findings = [item['text_finding'] for node in synth['nodes'].values()
                    for item in node['items'] if 'text_finding' in item]
        assert findings[1]['limitations'] == findings[1]['spans'][0]['quote']
        assert ('inventory' in synth['python_availability']) == inventory
        if inventory:
            counts = report['material_status']['inventory']
            assert synth['python_availability']['inventory'] == {k:v for k,v in counts.items() if k != 'by_database'}
            assert (counts['database_count'], counts['collection_count'], counts['record_count']) == (4,5,5)
        path = Path(report['artifacts'])/'report.json'
        assert list(review_packets(material_run, path))
    if inventory:
        saved = json.loads(path.read_bytes())
        saved['material_status']['inventory']['database_count'] = 5
        path.write_text(json.dumps(saved), encoding='utf8')
        with pytest.raises(ValueError, match='inventory mismatch'):
            list(review_packets(material_run, path))
    flow.batch_scope = not batch
    with pytest.raises(ValueError, match='incompatible'):
        flow.run_saved(material_run, tmp_path/'out')


@pytest.mark.parametrize('source,expected', [('open_targets',(1,2,2)), ('europe_pmc',(1,1,1)), ('absent',(0,0,0))])
def test_inventory_slice(material_run, tmp_path, source, expected):
    report = runner(NIM()).run(Agent2MaterialReader(material_run), tmp_path/'out', source=source)
    links = report['material_status']['record_links']
    assert links['by_identity'] == ({'T':['R000001','R000002']} if source == 'open_targets' else {})
    assert links['without_native_identity'] == (['R000001'] if source == 'europe_pmc' else [])
    counts = report['material_status']['inventory']
    assert (counts['database_count'], counts['collection_count'], counts['record_count']) == expected


@pytest.mark.parametrize('flag', ['text_batch', 'inventory', 'text_notes_scope', 'direct_links', 'synthesis_context'])
def test_conditional_instruction_change_invalidates_resume(material_run, tmp_path, monkeypatch, flag):
    client = NIM()
    flow = runner(client)
    out = tmp_path/'analysis'
    flow.run_saved(material_run, out)
    client.requests.clear()
    original = flow.adapter.request

    def changed(stage, payload, schema):
        request = original(stage, payload, schema)
        if flag in payload or flag in payload.get('python_availability', {}) or flag in payload.get('coverage', {}):
            request['messages'][0]['content'] += ' New rule.'
        return request

    monkeypatch.setattr(flow.adapter, 'request', changed)
    with pytest.raises(ValueError, match='incompatible'):
        flow.run_saved(material_run, out)
    assert not client.requests


def test_quoted_limitation_boundaries():
    from agent2_workflow import quoted_limitation
    assert not quoted_limitation('Another study', 'not')
    assert not quoted_limitation('ineffective', 'effect')
    assert quoted_limitation('A small   cohort.', 'small cohort')

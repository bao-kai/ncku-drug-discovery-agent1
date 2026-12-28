import json

import pytest

from agent2_capacity_audit import (CASES, AuditAdapter, example, fixed_costs, history,
                                   length_costs, replay, setup)
from agent2_nim import NimAgent2Adapter, _output_example
from test_agent2_complete_evidence import papers


@pytest.mark.parametrize('name',['off','current'])
def test_budget_matches_production_and_repacking(tmp_path,name):
    case=CASES[name]
    reader=papers(tmp_path,['a'*4000]*5)
    flow,records=setup(reader,case.classified)
    report,units=replay(flow,records,len,case)
    assert report['batches']>1
    adapter=flow.adapter=NimAgent2Adapter(counter=len)
    flow.next_field=1
    groups=[g for rid,texts in records for g in flow._text_groups(rid,texts)]
    def payload(batch):
        return flow._text_payload([u for group in batch for u in group])
    batches=flow._pack(groups,payload,flow.extraction_schema,'extract')
    assert units==[u for b in batches for g in b for u in g]
    assert len(batches)==report['batches']
    for batch,row in zip(batches,report['details']):
        data=payload(batch)
        cap=adapter.capacity(adapter.request('extract',data,flow.extraction_schema),schema=flow.extraction_schema)
        assert row['units']==len(data['text_units'])
        assert row['input']==cap['input_estimate']
        assert row['output']==cap['output_estimate']
        assert row['reasoning']==cap.get('reasoning_reserve',0)
        assert example(data['text_units'],case)==_output_example(data,True,case.classified)
    fixed=fixed_costs(units,report['details'],len,case)
    assert fixed['over_budget']==0 and fixed['output']==report['totals']['output']


def test_factors_and_length_buckets():
    units=[dict(unit_id=str(i),text='x'*n) for i,n in enumerate([159,160,999,1000])]
    assert {k:v['units'] for k,v in length_costs(units,len).items()}=={'<160':1,'160-999':2,'1000+':1}
    assert len(example(units,CASES['two_findings'])['findings'])==8
    for name,key in [('one_setting','settings'),('one_evidence','evidence_types')]:
        assert len(example(units,CASES[name])['findings'][0][key])==1
    assert len(example(units,CASES['short_quote'])['findings'][0]['settings'][0]['quote'])==80
    with pytest.raises(RuntimeError):
        AuditAdapter(len,CASES['current']).complete()


def test_history_separates_usage_transport_and_mocks(tmp_path):
    for origin in ['mock','live','unknown']:
        folder=tmp_path/origin/'run_001/model_calls/00001_extract'
        folder.mkdir(parents=True)
        raw=dict(model='same',status='response_received',response_text='{}',reasoning_text='abc')
        if origin!='unknown':
            raw['transport']=dict(request_id='a',http_status=200)
        (folder/'raw_result.json').write_text(json.dumps(raw))
        (folder/'capacity.json').write_text('{}')
    rows=list(history(tmp_path,{'mock':'mock'},len))
    assert {r['origin'] for r in rows}=={'mock','transport_recorded','unknown'}
    assert all(r['reply_tokens']==2 and r['reasoning_tokens']==3 and r['provider_usage'] is None for r in rows)


def test_audit_matrix_and_fixed_output_pressure(tmp_path):
    from agent2_capacity_audit import audit
    from test_agent2_material import persist_material_run
    from test_execution_organization import execution
    result=audit(persist_material_run(execution(),tmp_path),len)
    assert all(result[k]['units'] for k in CASES)
    assert result['empty_labels']['totals']['output'] < result['current']['totals']['output']
    assert result['off_reserve']['totals']['reasoning']==2048*result['off_reserve']['batches']
    assert fixed_costs([dict(unit_id='a',text='a')],[dict(units=1,limit=2048)],len,CASES['current'])['over_budget']==1

"""Planner to Agent 2 question provenance, independent of answer interpretation."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent1_workflow import run_query
from agent2_material import Agent2MaterialReader, analysis_context, question_coverage
from agent2_review import review_packets
from agent2_workflow import Agent2EvidenceWorkflow
from natural_language_planner import DirectJsonPlanAgent, QuestionPlan
from schemas import QueryManifestV2
from test_agent1_workflow import runtime_run
from test_agent2_complete_evidence import NIM,runner,claim_response
from test_executable_inventory import runtime_payload


def planned():
    data=runtime_payload()
    text=data['original_question']
    data['subquestions']=[
        dict(question_id='A',quote=text[:3],step_ids=['step_1','step_2'],entity_refs=['disease_1']),
        dict(question_id='B',quote=text[3:],step_ids=['step_2'],entity_refs=['disease_1'])]
    return data


def test_schema_switch_and_exact_unicode_mapping():
    data=planned()
    sent=[]
    def respond(messages,config):
        sent.append(messages[0]['content'])
        return SimpleNamespace(content=json.dumps(data))
    model=SimpleNamespace(invoke=respond)
    old=DirectJsonPlanAgent(model).invoke({})['structured_response']
    assert 'subquestions' not in old.model_dump() and 'question_id' not in sent[0]
    assert hashlib.sha256(json.dumps(QueryManifestV2.model_json_schema(),ensure_ascii=False).encode()).hexdigest() == (
        '2619c219c35e4da105b26fdfdd4d90099ff7a91e0a7281b03ba5869c9203b50e')
    plan=DirectJsonPlanAgent(model,question_coverage=True).invoke({})['structured_response']
    assert 'question_id' in sent[1] and plan.subquestions[1].start==3
    data['original_question']='aba aba'
    data['subquestions']=[dict(data['subquestions'][0],quote='aba')]
    with pytest.raises(ValueError,match='Repeated'):
        QuestionPlan.model_validate(data)
    data['subquestions'][0]['start']=4
    assert QuestionPlan.model_validate(data).subquestions[0].start==4


@pytest.mark.parametrize('change',[dict(start=1),dict(quote='invented'),dict(question_id='B'),
    dict(step_ids=['missing']),dict(step_ids=[]),dict(entity_refs=['missing']),dict(step_ids=['step_1']*2)])
def test_invalid_mapping_refused(change):
    data=planned()
    data['subquestions'][0].update(change)
    with pytest.raises(ValueError):
        QuestionPlan.model_validate(data)


def test_coverage_preserves_shared_steps_and_question_only_failures():
    statuses=[dict(step_id='step_1',state='empty_result'),dict(step_id='step_2',state='source_failed'),
              dict(step_id='step_2',state='retrieved',completion='not_met')]
    gaps=[dict(origin_step_ids=['step_2'],from_original_question=False),
          dict(origin_step_ids=[],from_original_question=True)]
    result=question_coverage(dict(manifest=planned()),statuses,gaps)
    a,b=result['items']
    assert a['plan_status_indices']==[0,1,2] and b['plan_status_indices']==[1,2]
    assert a['lookup_origin_indices']==b['lookup_origin_indices']==[0]
    assert result['question_lookup_indices']==[1]
    assert all(x['answer_status'] is None and x['evidence_consistency'] is None for x in [a,b])


@pytest.mark.parametrize('enabled',[True,False])
def test_saved_plan_handoff_review_and_old_fallback(tmp_path,monkeypatch,enabled):
    data=runtime_run(monkeypatch,planned() if enabled else runtime_payload())
    path=tmp_path/'delivery'
    run_query(data['original_question'],object(),path,question_coverage=enabled)
    reader=Agent2MaterialReader(path/'summary.json')
    assert 'question_coverage' not in analysis_context(reader,reader.select())
    assert 'question_coverage' not in analysis_context(reader,reader.select(source='open_targets'),include_questions=True)
    def respond(data,client):
        if 'question_coverage' in data:
            return dict(**claim_response(data),question_assessments=[
                dict(question_id=item['question_id'],answer_status='addressed',evidence_consistency='unclear',
                     reason='Claim covers this item',gap=None,claim_ids=['C1'])
                for item in data['question_coverage']['items']])
    client=NIM(respond)
    flow=Agent2EvidenceWorkflow(runner(client).adapter,question_coverage=True)
    report=flow.run(reader,tmp_path/'analysis')
    assert report['status']=='completed_selected_scope',report['error']
    root=Path(report['artifacts'])
    context=json.loads((root/'material_context.json').read_bytes())
    coverage=context['question_coverage']
    assert coverage['basis']==('planner' if enabled else 'whole_question')
    assert len(coverage['items'])==(2 if enabled else 1)
    for row in coverage['items']:
        assert row['quote']==reader.question[row['start']:row['end']]
        assert row['plan_status_indices']
    assert list(review_packets(reader.summary_path,root/'report.json'))
    assert set(report['root']['question_review']['claim_sources'])=={q['question_id'] for q in coverage['items']}
    assert 'question_coverage' in json.loads(client.requests[-1]['messages'][1]['content'])
    with pytest.raises(ValueError,match='incompatible'):
        runner(client).run(reader,tmp_path/'analysis')


def test_mapped_patch_replaces_shared_step_without_rewriting_quotes():
    from natural_language_planner import (DirectJsonPatchAgent, RepairScope, apply_manifest_patch,
                                          validate_patch_scope)
    plan = QuestionPlan.model_validate(planned())
    edits = [dict(plan.plan_steps[1].model_dump(),step_id='step_2b')]
    edits.extend(dict(step_id=s,depends_on=['step_2b']) for s in ['step_3','step_4'])
    links = {q.question_id:dict(step_ids=['step_2b' if s=='step_2' else s for s in q.step_ids],
                               entity_refs=q.entity_refs) for q in plan.subquestions}
    reply = dict(remove_step_ids=['step_2'],upsert_steps=edits,question_links=links)
    prompts = []
    def respond(messages,config):
        prompts.append(messages[0]['content'])
        return SimpleNamespace(content=json.dumps(reply))
    agent = DirectJsonPatchAgent(SimpleNamespace(invoke=respond))
    patch = agent.invoke({'base_plan':plan})['structured_response']
    scope = RepairScope(step_ids=['step_2','step_3','step_4'],new_operations=['discover_targets'])
    validate_patch_scope(plan,patch,scope)
    repaired = apply_manifest_patch(plan,patch)
    assert [q.step_ids for q in repaired.subquestions]==[['step_1','step_2b'],['step_2b']]
    assert [q.quote for q in repaired.subquestions]==[q.quote for q in plan.subquestions]
    context = question_coverage(dict(manifest=repaired.model_dump()),[],[])
    assert context['unmapped_step_ids']==['step_3','step_4','step_5','step_6']
    assert 'question_links' in prompts[0]
    agent.invoke({'base_plan':QueryManifestV2.model_validate(runtime_payload())})
    assert 'question_links' not in prompts[1]
    patch.question_links['A'].step_ids.remove('step_1')
    with pytest.raises(ValueError,match='outside'):
        validate_patch_scope(plan,patch,scope)

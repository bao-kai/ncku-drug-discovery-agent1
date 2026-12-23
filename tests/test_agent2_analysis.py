import json
import pytest
from agent2 import TargetDrugEvidenceAnalysisAgent
from agent2_material import Agent2MaterialReader
from test_agent2_material import material_run, persist_material_run


class Model:
    def __init__(self,response):self.response=response;self.calls=[]
    def with_structured_output(self,schema):self.schema=schema;return self
    def invoke(self,messages):
        self.calls.append(messages)
        if isinstance(self.response,Exception):raise self.response
        return self.response(json.loads(messages[1]['content']))


def test_analysis_really_invokes_model_on_local_slice_and_python_binds_provenance(material_run):
    def response(payload):
        refs=list(payload['materials'])
        return dict(summary='Association material only; efficacy is unestablished.',summary_refs=[refs[0]],
            findings=[dict(interpretation='The native association score is 0.',evidence_refs=[refs[0]])],
            evidence_requests=[dict(requested_material='Research evidence relevant to the question',reason='Requires review',
                source='europe_pmc',evidence_refs=[refs[0]])])
    model=Model(response)
    card=TargetDrugEvidenceAnalysisAgent(model).run_saved(material_run,source='open_targets')
    assert card.status=='analyzed' and len(model.calls)==1
    assert card.analysis_runtime=='injected_model' and card.capacity_status=='unverified'
    payload=json.loads(model.calls[0][1]['content'])
    assert len(payload['materials'])==2 and all(r['source']=='open_targets' for r in payload['materials'].values())
    assert 'material_delivery' not in payload and 'references' not in payload
    ref=next(iter(card.references.values()))
    assert ref['call_id']=='association' and ref['native_pointer']=='/disease/associatedTargets/rows/0'
    assert card.material_status['workflow_status']=='incomplete'  # Not promoted by Agent2 success.
    request=card.evidence_requests[0]
    assert request.status=='proposed_not_executed'
    assert request.local_material['status']=='local_candidates_available'
    assert request.local_material['candidate_count']==1  # Paper exists outside the selected source slice.
    assert request.local_material['requested_material_satisfied'].startswith('unassessed')
    assert card.confidence_score is None


@pytest.mark.parametrize('failure',['unknown_ref','no_response','model_error'])
def test_model_failures_and_unknown_refs_do_not_repair_recurse_or_fake_success(material_run,failure):
    response=(RuntimeError('offline model failed') if failure=='model_error' else
        lambda p:None if failure=='no_response' else dict(summary='wrong reference',summary_refs=list(p['materials'])[:1],
            findings=[dict(interpretation='unsupported claim',evidence_refs=['other-run-record'])]))
    model=Model(response)
    card=TargetDrugEvidenceAnalysisAgent(model).run_saved(material_run,source='open_targets')
    assert len(model.calls)==1 and card.status=='not_analyzed' and card.error
    assert card.material_delivery['source_record_count']==5
    assert not card.evidence_requests


def test_no_material_does_not_invoke_a_model_or_claim_analysis_complete(material_run):
    model=Model(lambda p:pytest.fail('No model for an unsupported/empty slice'))
    card=TargetDrugEvidenceAnalysisAgent(model).run_saved(material_run,study_id='NCT99999999')
    assert card.status=='not_analyzed' and card.analysis_runtime=='not_called' and not model.calls


def test_research_request_free_text_is_not_semantically_overruled(material_run):
    def response(p):return dict(summary='Preliminary interpretation',summary_refs=list(p['materials'])[:1],evidence_requests=[dict(
        requested_material='Different study design or additional potency evidence',
        reason='A biomedical judgment still requiring review',source='chembl')])
    model=Model(response)
    card=TargetDrugEvidenceAnalysisAgent(model).run_saved(material_run,source='europe_pmc')
    req=card.evidence_requests[0]
    assert req.requested_material=='Different study design or additional potency evidence'
    assert req.status=='proposed_not_executed' and req.local_material['candidate_count']==1
    assert req.local_material['requested_material_satisfied'].startswith('unassessed')


def test_unbound_paper_is_not_promoted_to_requested_single_target(material_run):
    model=Model(lambda p:dict(summary='Scope limited',summary_refs=list(p['materials'])[:1],evidence_requests=[dict(
        requested_material='Additional literature',reason='Research proposal',source='europe_pmc')]))
    card=TargetDrugEvidenceAnalysisAgent(model).run_saved(material_run,source='open_targets',target_id='T')
    local=card.evidence_requests[0].local_material
    assert local['status']=='unknown_subject_scope' and local['candidate_count']==0


def test_legitimate_multi_target_material_can_be_analyzed_without_guessing_identity(tmp_path):
    from test_execution_organization import execution
    e=execution()
    e['calls'][0]['raw_response']['disease']['associatedTargets']['rows'].append(
        dict(target={'id':'F','approvedSymbol':'FAK'},score=.2))
    summary=persist_material_run(e,tmp_path)
    model=Model(lambda p:dict(summary='Two source targets; biological relationship not judged.',
        summary_refs=list(p['materials'])))
    card=TargetDrugEvidenceAnalysisAgent(model).run_saved(summary,source='open_targets')
    assert card.status=='analyzed'
    assert {r['native_target_id'] for r in card.references.values()}=={'T','F'}


def test_configured_legacy_analysis_keeps_ordinary_json(material_run,monkeypatch):
    """The legacy interpreter's own adapter never inherits the staged Agent 2 hosted default."""
    import agent2_nim
    from model_roles import ORDINARY_JSON
    seen={}
    class Adapter:
        def __init__(self,*args,**kwargs):seen.update(kwargs)
        def with_structured_output(self,schema):raise RuntimeError('stop after construction')
    monkeypatch.setattr(agent2_nim,'NimAgent2Adapter',Adapter)
    TargetDrugEvidenceAnalysisAgent().run_saved(material_run,source='open_targets')
    assert seen.get('output_mode')==ORDINARY_JSON

"""Agent 2: constrained interpretation of Agent 1 evidence."""

from __future__ import annotations

from langchain.agents import create_agent

from model_factory import get_chat_model
from schemas import DiseaseTargetEvidence, EvidenceInterpretation


INTERPRETER_PROMPT = """
You are the Target Evidence Interpretation Agent in an early-stage biomedical
research system. You receive structured Open Targets evidence produced by a
separate deterministic collection agent.

Rules:
1. Interpret only the supplied evidence. Never invent publications, experiments,
   mechanisms, scores, or clinical claims.
2. Explain what the overall association score and each datasource score support.
2a. When datasource_evidence records are supplied, cite their exact drug,
    clinical-stage, trial/report, mechanism, direction, and reference fields.
    Treat null or absent fields as unavailable and never fill them from memory.
3. Clearly distinguish supporting evidence from weak/missing evidence.
4. Treat Open Targets scores as association evidence, not clinical confidence.
5. Do not calculate a confidence score. The research team has not defined the
   scoring framework, so confidence_score must remain null and
   confidence_score_status must be "pending_research_team_definition".
6. Keep the research-use disclaimer.
"""


class TargetEvidenceInterpreterAgent:
    """Interpret Agent 1 evidence without tools or invented scoring."""

    def __init__(self) -> None:
        self._agent = create_agent(
            model=get_chat_model(),
            tools=[],
            system_prompt=INTERPRETER_PROMPT,
            response_format=EvidenceInterpretation,
            name="target-evidence-interpreter",
        )

    def run(self, evidence: DiseaseTargetEvidence) -> EvidenceInterpretation:
        result = self._agent.invoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Interpret this evidence JSON:\n"
                            + evidence.model_dump_json(indent=2)
                        ),
                    }
                ]
            }
        )
        structured = result.get("structured_response")
        if structured is None:
            raise RuntimeError("The interpretation agent returned no structured response.")
        return structured


MATERIAL_ANALYSIS_PROMPT = """Analyze only the supplied saved Agent 1 materials for the original question.
You have no retrieval tools. Produce qualitative interpretation, not a new score or ranking.
Every finding selects exact reference IDs from materials or context.python_results. Python supplies their provenance.
Keep source facts, existing Python results and your interpretation distinct. A reference existing
does not establish biomedical validity. Preserve units, method, population and indication scope.
Never turn a drug's maximum phase into the phase/approval of every listed disease.
Unbound source subjects stay unconfirmed; gene background never becomes isoform-specific.
Excluded/background records are not qualified candidates. Reuse existing Python rankings;
do not recompute them. Source scores are not probabilities or evidence-strength percentages.
Missing in this slice is not missing from the full run; null/false/zero/empty/error/truncation differ.
Propose only research evidence needed for this question, with reasons. Requests are proposals,
never source calls; do not invent source IDs, tools, outcomes, scientific thresholds or confidence.
Mechanism, potency, selectivity or ADMET are possible material, not a mandatory checklist.
State what cannot be concluded. Research criteria and true-model quality remain unvalidated.
"""


class TargetDrugEvidenceAnalysisAgent:
    """One structured model invocation over an explicit local material slice.

    Injection is for offline contract tests or an explicitly provided model. It is
    not evidence that a live LLM or biomedical quality has been evaluated.
    """

    def __init__(self, model=None):
        self._model = model
        self._runtime = 'injected_model' if model is not None else 'configured_model'

    def run_saved(self, summary_path, **scope):
        from agent2_material import Agent2MaterialReader
        return self.run(Agent2MaterialReader(summary_path), **scope)

    def run(self, reader, **scope):
        import json
        from run_records import error_record
        from schemas import Agent2AnalysisDraft, EvidenceRequest, TargetDrugLinkCard

        view = reader.select(**scope)
        card = dict(source_run_id=view['source_run_id'], original_question=view['original_question'],
                    scope=view['scope'], material_status=view['material_status'],
                    material_delivery=view['material_delivery'], status='not_analyzed',
                    analysis_runtime='not_called')
        if not view['materials']:
            card['limitations'] = ['No analysis-ready records in this slice; this is not absence of evidence in the full run.']
            return TargetDrugLinkCard(**card)
        # No whole ledger, source-file paths, duplicated reference catalog or hidden truncation.
        payload = {k: view[k] for k in ('original_question','scope','material_status','context','materials')}
        card['analysis_runtime'] = self._runtime
        try:
            if self._model is None:
                from agent2_nim import NimAgent2Adapter
                from model_roles import ORDINARY_JSON
                model=NimAgent2Adapter(output_mode=ORDINARY_JSON)  # legacy interpreter: unprobed hosted schema stays off -> same requests as before
            else:model=self._model
            structured_model = model.with_structured_output(Agent2AnalysisDraft)
            raw = structured_model.invoke([
                {'role':'system','content':MATERIAL_ANALYSIS_PROMPT},
                {'role':'user','content':json.dumps(payload,ensure_ascii=False)},
            ])
            if raw is None:
                raise ValueError('Agent 2 model returned no structured analysis')
            draft = Agent2AnalysisDraft.model_validate(raw)
            referenced = set(draft.summary_refs)
            referenced.update(r for finding in draft.findings for r in finding.evidence_refs)
            referenced.update(r for request in draft.evidence_requests for r in request.evidence_refs)
            if not referenced <= view['references'].keys():
                raise ValueError('Agent 2 analysis references unknown or out-of-slice source records')
            requests = [EvidenceRequest(**r.model_dump(),local_material=reader.local_request_status(r,view['scope']))
                        for r in draft.evidence_requests]
            card.update(status='analyzed',summary=draft.summary,summary_refs=draft.summary_refs,findings=draft.findings,
                        limitations=draft.limitations,evidence_requests=requests,
                        references={r:view['references'][r] for r in sorted(referenced)})
        except Exception as exc:
            # Original material is still available. No repair loop or automatic EvidenceRequest dispatch.
            card.update(error=error_record(exc),limitations=['Analysis did not complete; saved material and original workflow status are preserved.'])
        return TargetDrugLinkCard(**card)


# The current complete-evidence method; the older CLI/interpreter above is unchanged.
from agent2_workflow import Agent2EvidenceWorkflow

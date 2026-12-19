"""Planner prompt bytes are pinned: any change needs a maintainer-authorized live model check.

Every model-bound message (system + user) is captured through the real Direct agents with a
recording model on fixed inputs: full / grouped catalog, execution mode, local-patch and
full-rewrite repair, dependency-only repair, plus the standalone catalog builders.
On an intended prompt change, recompute with `capture_prompts()` and update the fixture.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from unittest import mock

import natural_language_planner as planner_module
from execution_capabilities import runtime_contract_prompt
from natural_language_planner import (
    DirectJsonPatchAgent,
    DirectJsonPlanAgent,
    NaturalLanguageResearchPlanner,
    RepairScope,
    build_dependency_repair_prompt,
    build_dependency_repair_task,
    build_operation_catalog_prompt,
    build_repair_operation_catalog,
)
from operation_rules import build_metric_catalog_prompt
from planner_acceptance import RepairFeedback, load_acceptance_cases
from schemas import QueryManifestV2

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures" / "planner_prompt_golden.json"
QUESTION = "胰臟癌目前有哪些已知的治療標的？"
FIXED_NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
ENV_KEYS = ("PLANNER_OPERATION_CATALOG_MODE", "PLANNER_REPAIR_MODE", "PLANNER_FEW_SHOT_MODE")


def _payload():
    return {
        "schema_version": "2.0",
        "manifest_id": "00000000-0000-4000-8000-000000000001",
        "original_question": QUESTION,
        "research_objective": "規劃辨識並排序胰臟癌相關治療標的。",
        "entities": [{"entity_ref": "disease_1", "entity_type": "disease", "mention": "胰臟癌",
                      "resolution_status": "unresolved"}],
        "plan_steps": [
            {"step_id": "step_1", "operation": "resolve_disease", "description": "解析疾病實體。",
             "entity_refs": ["disease_1"], "sources": ["open_targets"], "outputs": ["resolved_disease"]},
            {"step_id": "step_2", "operation": "discover_targets", "description": "取得疾病相關標的。",
             "depends_on": ["step_1"], "entity_refs": ["disease_1"], "sources": ["open_targets"],
             "outputs": ["candidate_targets"], "safeguards": ["association_score_not_probability"]},
            {"step_id": "step_3", "operation": "retrieve_target_drugs", "description": "取得已知藥物證據。",
             "depends_on": ["step_2"], "entity_refs": ["disease_1"], "sources": ["open_targets", "chembl"],
             "outputs": ["target_drug_evidence"]},
            {"step_id": "step_4", "operation": "retrieve_tractability", "description": "取得可成藥性證據。",
             "depends_on": ["step_2"], "entity_refs": ["disease_1"], "sources": ["open_targets"],
             "outputs": ["target_tractability_evidence"]},
            {"step_id": "step_5", "operation": "stratify_target_evidence_layers", "description": "整理證據維度。",
             "depends_on": ["step_3", "step_4"], "entity_refs": ["disease_1"], "sources": [],
             "outputs": ["target_evidence_layers"], "aggregation": {"target_translation_layer": "group"}},
            {"step_id": "step_6", "operation": "rank_targets", "description": "依關聯分數排序候選標的。",
             "depends_on": ["step_5"], "entity_refs": ["disease_1"], "sources": [], "outputs": ["ranked_targets"],
             "ranking": {"primary_metric": "overall_association_score", "direction": "descending",
                         "secondary_metrics": []}},
        ],
        "evidence_requirements": ["疾病與標的關聯證據及來源"],
        "completion_criteria": ["每個步驟均定義輸出"],
        "global_safeguards": ["provenance_pagination_truncation", "missing_not_negative",
                              "association_does_not_imply_efficacy", "tractability_not_efficacy"],
        "characteristics": {"primary": "single_hop", "secondary": []},
        "created_before_retrieval": True,
        "generated_at": FIXED_NOW.isoformat(),
    }


def _broken():
    payload = _payload()
    payload["plan_steps"][4]["sources"] = ["open_targets"]
    payload["plan_steps"][4]["aggregation"] = None
    payload["plan_steps"][5]["ranking"]["primary_metric"] = "tractability_score"
    return payload


class _Recorder:
    """Chat model stand-in: records the exact messages and replays fixed JSON replies."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def invoke(self, messages, config=None):
        self.calls.append([dict(m) if isinstance(m, dict) else {"content": m.content} for m in messages])
        reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
        return json.dumps(reply, ensure_ascii=False)


class _FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED_NOW


@contextmanager
def _env(**values):
    saved = {key: os.environ.get(key) for key in ENV_KEYS}
    try:
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update(values)
        yield
    finally:
        for key, value in saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value


def _run(name, prompts, *, execution_mode=False, case=None, env=None):
    patch = {"schema_version": "1.0", "original_question": QUESTION,
             "upsert_steps": [_payload()["plan_steps"][4], _payload()["plan_steps"][5]]}
    plan_model = _Recorder([_broken(), _payload()])
    patch_model = _Recorder([patch])
    with _env(**(env or {})), mock.patch.object(planner_module, "datetime", _FixedDatetime):
        NaturalLanguageResearchPlanner(
            agent=DirectJsonPlanAgent(plan_model), patch_agent=DirectJsonPatchAgent(patch_model),
            capture_model_calls=False, execution_mode=execution_mode,
        ).run_with_report(QUESTION, acceptance_case=case, max_attempts=3)
    for kind, model in (("plan", plan_model), ("patch", patch_model)):
        for call_index, messages in enumerate(model.calls):
            for message_index, message in enumerate(messages):
                prompts[f"{name}/{kind}{call_index}/{message.get('role', 'message')}{message_index}"] = message["content"]


def capture_prompts() -> dict[str, str]:
    case = load_acceptance_cases(ROOT / "tests" / "fixtures" / "planner_acceptance_cases.json")[0]
    prompts = {
        "catalog/full": build_operation_catalog_prompt("full"),
        "catalog/grouped_compact": build_operation_catalog_prompt("grouped_compact"),
        "runtime_contract": runtime_contract_prompt(),
        "metric_catalog": build_metric_catalog_prompt(),
    }
    plan = QueryManifestV2.model_validate(_broken())
    feedback = RepairFeedback(incorrect=[{"area": "operation", "problem": "use retrieve_exact_pair and filter_targets",
                                          "required_correction": "rank_targets requires ranking"}])
    prompts["repair_catalog"] = build_repair_operation_catalog(plan, feedback, RepairScope(step_ids=["step_5"]))
    dependency = _payload()
    dependency["plan_steps"][5]["depends_on"] = ["step_2", "step_3", "step_4"]
    dependency_plan = QueryManifestV2.model_validate(dependency)
    dependency_feedback = RepairFeedback(missing=[{
        "area": "dependency", "problem": "缺少必要項目：stratify_target_evidence_layers->rank_targets",
        "required_correction": "加入正確方向的依賴。"}])
    task = build_dependency_repair_task(dependency_plan, dependency_feedback, RepairScope(step_ids=["step_6"]))
    prompts["dependency_repair"] = build_dependency_repair_prompt(QUESTION, dependency_plan, task)
    _run("full", prompts, case=case, env={"PLANNER_OPERATION_CATALOG_MODE": "full"})
    _run("grouped", prompts, case=case, env={"PLANNER_OPERATION_CATALOG_MODE": "grouped_compact"})
    _run("execution", prompts, execution_mode=True)
    _run("full_rewrite", prompts, case=case, env={"PLANNER_REPAIR_MODE": "full_rewrite"})
    return prompts


def _digests(prompts):
    return {key: hashlib.sha256(value.encode("utf-8")).hexdigest() for key, value in prompts.items()}


def test_planner_prompts_are_byte_identical_to_the_pinned_capture():
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert _digests(capture_prompts()) == expected

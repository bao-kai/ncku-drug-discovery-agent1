"""Hidden, deterministic rubrics for evaluating plan quality."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from operation_registry import OPERATION_EQUIVALENCES, STANDARD_OPERATION_CATALOG, SourceName
from schemas import QueryManifestV2


class ExpectedEntity(BaseModel):
    entity_type: Literal["disease", "target", "drug", "tissue", "mechanism"]
    mention: str = Field(min_length=1)


class PlannerAcceptanceCase(BaseModel):
    """Human-authored source specification retained for traceability."""

    case_id: str = Field(min_length=1)
    evaluation_set: Literal["development", "internal_holdout"]
    question: str = Field(min_length=1)
    research_intent: str = Field(min_length=1)
    required_entities: list[ExpectedEntity] = Field(min_length=1)
    required_operations: list[str] = Field(min_length=1)
    required_dependencies: list[tuple[str, str]] = Field(default_factory=list)
    required_sources: list[SourceName] = Field(min_length=1)
    required_safeguards: list[str] = Field(min_length=1)
    required_filters: list[str] = Field(default_factory=list)
    required_ranking: list[str] = Field(default_factory=list)
    required_aggregation: list[str] = Field(default_factory=list)
    allowed_characteristics: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def requirements_must_be_consistent(self) -> "PlannerAcceptanceCase":
        operations = set(self.required_operations)
        for before, after in self.required_dependencies:
            if before not in operations or after not in operations:
                raise ValueError(
                    f"dependency {before}->{after} must reference required_operations"
                )
        return self


class RequiredCapability(BaseModel):
    capability_id: str
    description: str
    equivalent_operations: list[str] = Field(min_length=1)


class ForbiddenCondition(BaseModel):
    condition_id: str
    description: str
    severity: Literal["blocking", "autocorrect"] = "blocking"


class OptionalCapability(BaseModel):
    capability_id: str
    description: str
    equivalent_operations: list[str] = Field(min_length=1)


class PlanAcceptanceRubric(BaseModel):
    """Hidden rubric: multiple equivalent plans may satisfy one question."""

    case_id: str
    question: str
    research_intent: str
    required_entities: list[ExpectedEntity]
    required_capabilities: list[RequiredCapability]
    required_dependencies: list[tuple[str, str]] = Field(default_factory=list)
    required_sources: list[SourceName]
    required_safeguards: list[str]
    required_filters: list[str] = Field(default_factory=list)
    required_ranking: list[str] = Field(default_factory=list)
    required_aggregation: list[str] = Field(default_factory=list)
    forbidden_conditions: list[ForbiddenCondition]
    optional_capabilities: list[OptionalCapability] = Field(default_factory=list)
    allowed_characteristics: list[str]


RANKING_KEY_EQUIVALENCES: dict[str, list[str]] = {
    "overall_association_score": [
        "overall_association_score",
        "association_score",
        "target_association_score",
    ],
}

COMMON_FORBIDDEN_CONDITIONS = [
    ForbiddenCondition(
        condition_id="unverified_identity_claim",
        description="不得在未執行實體解析前宣稱 ID 或 canonical name 已驗證。",
        severity="autocorrect",
    ),
    ForbiddenCondition(
        condition_id="retrieval_claim_in_plan",
        description="Plan 階段不得宣稱證據已擷取或研究結論已成立。",
    ),
    ForbiddenCondition(
        condition_id="classification_substitutes_for_plan",
        description="六類描述標籤不得取代可執行的研究步驟。",
    ),
]

OPTIONAL_CAPABILITIES_BY_CASE: dict[str, list[OptionalCapability]] = {
    "pdac_drug_repurposing": [
        OptionalCapability(
            capability_id="check_trial_maturity",
            description="可用臨床試驗成熟度補充再利用候選排序。",
            equivalent_operations=["retrieve_clinical_trials", "retrieve_clinical_stage"],
        )
    ],
    "shp2_fak_safety_expression": [
        OptionalCapability(
            capability_id="retrieve_negative_publications",
            description="可補充文獻中的失敗或反向安全訊號。",
            equivalent_operations=["retrieve_negative_publications"],
        )
    ],
}


def build_acceptance_rubric(case: PlannerAcceptanceCase) -> PlanAcceptanceRubric:
    capabilities = [
        RequiredCapability(
            capability_id=operation,
            description=f"Plan 必須具備 {operation.replace('_', ' ')} 的研究能力。",
            equivalent_operations=OPERATION_EQUIVALENCES.get(operation, [operation]),
        )
        for operation in case.required_operations
    ]
    return PlanAcceptanceRubric(
        case_id=case.case_id,
        question=case.question,
        research_intent=case.research_intent,
        required_entities=case.required_entities,
        required_capabilities=capabilities,
        required_dependencies=case.required_dependencies,
        required_sources=case.required_sources,
        required_safeguards=case.required_safeguards,
        required_filters=case.required_filters,
        required_ranking=case.required_ranking,
        required_aggregation=case.required_aggregation,
        forbidden_conditions=COMMON_FORBIDDEN_CONDITIONS,
        optional_capabilities=OPTIONAL_CAPABILITIES_BY_CASE.get(case.case_id, []),
        allowed_characteristics=case.allowed_characteristics,
    )


class PlanAcceptanceResult(BaseModel):
    case_id: str
    passed: bool
    missing_entities: list[str] = Field(default_factory=list)
    missing_capabilities: list[str] = Field(default_factory=list)
    missing_operations: list[str] = Field(default_factory=list)
    missing_dependencies: list[str] = Field(default_factory=list)
    missing_sources: list[str] = Field(default_factory=list)
    missing_safeguards: list[str] = Field(default_factory=list)
    missing_filters: list[str] = Field(default_factory=list)
    missing_ranking: list[str] = Field(default_factory=list)
    missing_aggregation: list[str] = Field(default_factory=list)
    forbidden_findings: list[str] = Field(default_factory=list)
    optional_capabilities_present: list[str] = Field(default_factory=list)
    accepted_capabilities: list[str] = Field(default_factory=list)
    actual_operations: list[str] = Field(default_factory=list)
    unrecognized_operations: list[str] = Field(default_factory=list)
    proposed_operations: list[str] = Field(default_factory=list)


class RepairFeedback(BaseModel):
    """Actionable diagnostics only; never contains the complete hidden rubric."""

    missing: list[dict[str, str]] = Field(default_factory=list)
    incorrect: list[dict[str, str]] = Field(default_factory=list)
    preserve: list[dict[str, str]] = Field(default_factory=list)


def load_acceptance_cases(path: str | Path) -> list[PlannerAcceptanceCase]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = [PlannerAcceptanceCase.model_validate(item) for item in payload]
    case_ids = [case.case_id for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("acceptance case_id values must be unique")
    return cases


def load_acceptance_rubrics(path: str | Path) -> list[PlanAcceptanceRubric]:
    return [build_acceptance_rubric(case) for case in load_acceptance_cases(path)]


def _step_by_capability(
    rubric: PlanAcceptanceRubric, plan: QueryManifestV2
) -> dict[str, object]:
    result = {}
    for capability in rubric.required_capabilities:
        equivalent = set(capability.equivalent_operations)
        step = next(
            (step for step in plan.plan_steps if step.operation in equivalent), None
        )
        if step is not None:
            result[capability.capability_id] = step
    return result


def evaluate_plan(
    case_or_rubric: PlannerAcceptanceCase | PlanAcceptanceRubric,
    plan: QueryManifestV2,
) -> PlanAcceptanceResult:
    """Evaluate a hidden rubric without executing retrieval tools."""

    rubric = (
        build_acceptance_rubric(case_or_rubric)
        if isinstance(case_or_rubric, PlannerAcceptanceCase)
        else case_or_rubric
    )
    actual_entities = [
        (entity.entity_type, entity.mention.casefold()) for entity in plan.entities
    ]
    missing_entities = [
        f"{entity.entity_type}:{entity.mention}"
        for entity in rubric.required_entities
        if not any(
            actual_type == entity.entity_type
            and (
                entity.mention.casefold() in actual_mention
                or actual_mention in entity.mention.casefold()
            )
            for actual_type, actual_mention in actual_entities
        )
    ]
    capability_steps = _step_by_capability(rubric, plan)
    missing_capabilities = [
        item.capability_id
        for item in rubric.required_capabilities
        if item.capability_id not in capability_steps
    ]
    missing_dependencies = []
    for before, after in rubric.required_dependencies:
        before_step = capability_steps.get(before)
        after_step = capability_steps.get(after)
        if (
            before_step is None
            or after_step is None
            or before_step.step_id not in after_step.depends_on
        ):
            missing_dependencies.append(f"{before}->{after}")

    actual_sources = {source for step in plan.plan_steps for source in step.sources}
    actual_safeguards = set(plan.global_safeguards) | {
        safeguard for step in plan.plan_steps for safeguard in step.safeguards
    }
    filter_keys = {key for step in plan.plan_steps for key in step.filters}
    normalized_ranking_keys = {
        metric
        for step in plan.plan_steps
        if step.ranking is not None
        for metric in [step.ranking.primary_metric, *step.ranking.secondary_metrics]
    }
    for canonical, aliases in RANKING_KEY_EQUIVALENCES.items():
        if normalized_ranking_keys.intersection(aliases):
            normalized_ranking_keys.add(canonical)
    aggregation_keys = {
        key for step in plan.plan_steps for key in (step.aggregation or {})
    }
    text = " ".join(
        [plan.research_objective]
        + [step.description for step in plan.plan_steps]
        + plan.completion_criteria
    ).casefold()
    forbidden_findings = []
    if any(
        phrase in text
        for phrase in (
            "已擷取",
            "已證實關聯",
            "evidence was retrieved",
            "association is proven",
        )
    ):
        forbidden_findings.append("retrieval_claim_in_plan")
    if len(plan.plan_steps) < 2:
        forbidden_findings.append("classification_substitutes_for_plan")

    actual_operations = {step.operation for step in plan.plan_steps}
    proposed_operations = sorted(
        step.proposed_operation_name
        for step in plan.plan_steps
        if step.operation_status == "proposed" and step.proposed_operation_name
    )
    known_operations = set(STANDARD_OPERATION_CATALOG) | {
        alias for aliases in OPERATION_EQUIVALENCES.values() for alias in aliases
    } | {"proposed_new_operation"}
    optional_present = [
        item.capability_id
        for item in rubric.optional_capabilities
        if actual_operations.intersection(item.equivalent_operations)
    ]
    result = PlanAcceptanceResult(
        case_id=rubric.case_id,
        passed=False,
        missing_entities=missing_entities,
        missing_capabilities=missing_capabilities,
        missing_operations=missing_capabilities,
        missing_dependencies=missing_dependencies,
        missing_sources=sorted(set(rubric.required_sources) - actual_sources),
        missing_safeguards=sorted(
            set(rubric.required_safeguards) - actual_safeguards
        ),
        missing_filters=sorted(set(rubric.required_filters) - filter_keys),
        missing_ranking=sorted(
            set(rubric.required_ranking) - normalized_ranking_keys
        ),
        missing_aggregation=sorted(
            set(rubric.required_aggregation) - aggregation_keys
        ),
        forbidden_findings=forbidden_findings,
        optional_capabilities_present=optional_present,
        accepted_capabilities=sorted(capability_steps),
        actual_operations=sorted(actual_operations),
        unrecognized_operations=sorted(actual_operations - known_operations),
        proposed_operations=proposed_operations,
    )
    blocking_fields = (
        "missing_entities",
        "missing_capabilities",
        "missing_dependencies",
        "missing_sources",
        "missing_safeguards",
        "missing_filters",
        "missing_ranking",
        "missing_aggregation",
        "forbidden_findings",
        "proposed_operations",
    )
    result.passed = not any(getattr(result, field) for field in blocking_fields)
    return result


def build_repair_feedback(result: PlanAcceptanceResult) -> RepairFeedback:
    """Return specific gaps/errors without exposing the complete hidden rubric."""

    missing = []
    labels = {
        "missing_entities": "entity",
        "missing_capabilities": "research_capability",
        "missing_dependencies": "dependency",
        "missing_sources": "source_coverage",
        "missing_safeguards": "safeguard",
        "missing_filters": "filter",
        "missing_ranking": "ranking",
        "missing_aggregation": "aggregation",
    }
    for field, area in labels.items():
        for item in getattr(result, field):
            if field == "missing_filters":
                correction = (
                    f"在適當步驟的 filters 物件中加入頂層 key {item!r}，"
                    "並保留使用者要求的值。"
                )
            elif field == "missing_ranking":
                correction = (
                    f"在適當步驟的 ranking.primary_metric 或 "
                    f"ranking.secondary_metrics 中使用正式指標 {item!r}。"
                )
            elif field == "missing_aggregation":
                correction = (
                    f"在適當分析步驟的 aggregation 物件中加入頂層 key "
                    f"{item!r}；只放在 outputs、description 或巢狀文字不算完成。"
                )
            elif field == "missing_dependencies" and "->" in item:
                upstream_operation, downstream_operation = item.split("->", 1)
                correction = (
                    f"找到 operation={downstream_operation!r} 的下游步驟，"
                    f"把 operation={upstream_operation!r} 的上游 step_id 加入該"
                    "下游步驟的 depends_on。不可讓上游反過來依賴下游。"
                )
            else:
                correction = f"補上 {item} 的研究語意並保持整體 Plan 一致。"
            missing.append(
                {
                    "area": area,
                    "problem": f"缺少必要項目：{item}",
                    "required_correction": correction,
                }
            )
    incorrect = [
        {
            "area": "forbidden_condition",
            "problem": f"出現禁止錯誤：{item}",
            "required_correction": "移除錯誤主張，改成資料擷取前的中性規劃語句。",
        }
        for item in result.forbidden_findings
    ]
    incorrect.extend(
        {
            "area": "unrecognized_operation",
            "problem": f"operation 尚未被目錄或等價表辨識：{item}",
            "required_correction": (
                "先查 OPERATION_TABLE；若有等價能力，改用 canonical operation。"
                "若確實沒有，標記 proposed_new_operation 並等待人工審核。"
            ),
        }
        for item in result.unrecognized_operations
    )
    incorrect.extend(
        {
            "area": "proposed_operation",
            "problem": f"新 operation 等待人工審核：{item}",
            "required_correction": (
                "停止自動執行。由人工確認 OPERATION_TABLE 是否已有等價能力；"
                "若無，審核後加入 table，再重新產生 Plan。"
            ),
        }
        for item in result.proposed_operations
    )
    preserve = [
        {
            "area": "accepted_capability",
            "item": item,
            "instruction": "此能力已通過；修復其他缺項時不得刪除或改壞。",
        }
        for item in result.accepted_capabilities
    ]
    return RepairFeedback(missing=missing, incorrect=incorrect, preserve=preserve)

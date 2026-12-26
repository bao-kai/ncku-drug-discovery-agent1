"""Plan-operation vocabulary: the one home of operation names, aliases, contracts, source bindings,
executor handler ids, planner groups and metric/filter fields.

Pure metadata: imports none of its consumers. Handler ids are names only; `plan_execution.PlanExecutor`
resolves them to functions. Planner prompts, rule checks, runtime checks, the acceptance rubric and
failure diagnosis (`compact_error_diagnosis` quotes the annotated literal dicts below by name) all derive
from this module.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from schemas import QueryManifestV2


SourceName = Literal["open_targets", "europe_pmc", "clinicaltrials_gov", "chembl"]
# Which existing steps a repair finding about sources / filters / ranking / aggregation may edit.
RepairArea = Literal["source", "filtering", "ranking", "aggregation"]


# Equivalences are conservative and expanded only after human review.
_REVIEWED_OPERATION_ALIASES: dict[str, list[str]] = {
    "resolve_disease": ["entity_resolution", "normalize_disease"],
    "resolve_target": ["normalize_target"],
    "resolve_drug": ["normalize_drug"],
    "discover_targets": [
        "discover_targets_per_disease",
        "retrieve_disease_targets",
        "search_associated_targets",
        "target_retrieval",
    ],
    "rank_targets": ["prioritize_targets", "order_targets"],
    "retrieve_target_drugs": [
        "retrieve_drugs_for_targets",
        "search_target_drugs",
    ],
    "retrieve_exact_pair": [
        "retrieve_disease_target_pair",
        "query_exact_association",
    ],
    "retrieve_exact_pairs": [
        "retrieve_disease_target_pairs",
        "query_exact_associations",
    ],
}

# This is capability documentation, not a per-question answer. The blind
# Planner may choose any subset and may propose a custom operation.
_CANONICAL_OPERATION_IDS = sorted(
    {
        "resolve_disease",
        "resolve_target",
        "resolve_drug",
        "resolve_diseases",
        "resolve_targets",
        "resolve_disease_target",
        "resolve_disease_targets",
        "resolve_disease_and_drugs",
        "resolve_target_variants",
        "discover_targets",
        "discover_targets_per_disease",
        "retrieve_exact_pair",
        "retrieve_exact_pairs",
        "retrieve_associated_diseases",
        "retrieve_target_drugs",
        "retrieve_drug_targets",
        "retrieve_disease_drugs",
        "retrieve_target_cancers",
        "retrieve_approved_indications",
        "retrieve_mechanisms",
        "retrieve_mechanisms_and_modalities",
        "retrieve_datasource_scores",
        "retrieve_datasource_evidence",
        "retrieve_evidence_by_type",
        "retrieve_genetic_evidence",
        "retrieve_genetic_and_somatic_evidence",
        "retrieve_tractability",
        "retrieve_clinical_trials",
        "retrieve_clinical_stage",
        "retrieve_interventions",
        "retrieve_trial_status_and_stop_reasons",
        "retrieve_trial_terminations",
        "retrieve_safety_evidence",
        "retrieve_normal_tissue_expression",
        "retrieve_negative_publications",
        "retrieve_publications",
        "filter_targets",
        "filter_first_in_class_candidates",
        "filter_phase2_not_pdac_approved",
        "filter_supported_without_clinical_drug",
        "rank_targets",
        "rank_diseases",
        "rank_candidates",
        "rank_opportunities",
        "rank_datasource_contributions",
        "rank_mechanism_categories",
        "compare_targets",
        "compare_association_evidence",
        "compare_evidence_types",
        "compare_pdac_rank",
        "compare_disease_rates",
        "normalize_comparison_dimensions",
        "intersect_targets",
        "join_disease_target_drug",
        "join_cross_indication_paths",
        "integrate_safety_and_expression",
        "classify_kinase_targets",
        "classify_mechanism_categories",
        "classify_termination_reasons",
        "aggregate_category_distribution",
        "aggregate_failed_programs",
        "stratify_target_evidence_layers",
        "define_coverage_denominators",
        "calculate_coverage_rates",
    }
)

# Planner-facing semantics describe research intent, not executable tool APIs.
# Keep each definition short so the full catalog remains practical for a local LLM.
OPERATION_SEMANTICS: dict[str, str] = {
    "aggregate_category_distribution": "輸入已分類紀錄，計算各類別數量或比例；不用來建立證據層級。",
    "aggregate_failed_programs": "依藥物計畫與終止原因彙整失敗紀錄；缺少結果不等於失敗。",
    "calculate_coverage_rates": "使用已定義的分子與分母計算覆蓋率，不自行改變分母。",
    "classify_kinase_targets": "將已解析標的依家族註記判定為 kinase 或非 kinase。",
    "classify_mechanism_categories": "依預先定義規則將藥物機制或 modality 分類，組合療法須遵守多標籤政策。",
    "classify_termination_reasons": "將明確的試驗或計畫終止原因分類為安全性、療效或其他。",
    "compare_association_evidence": "以相同維度並列比較多個 disease-target 關聯證據，不建立未定義的綜合分數。",
    "compare_disease_rates": "比較各疾病已計算的比率，必須使用一致分母定義。",
    "compare_evidence_types": "僅在原題明確要求比較兩個以上標的之研究證據時使用；各標的須有各自且條件相同的上游擷取。本步只記錄比較要求與輸入範圍，分類與計數由整理階段完成；不額外查詢、不評分，紀錄數不是 datasource score。",
    "compare_pdac_rank": "檢查 PDAC 在已排序疾病中的相對位置，不重新查詢疾病清單。",
    "compare_targets": "依一致比較維度並列多個標的的證據，不把缺失值視為零。",
    "define_coverage_denominators": "在計算覆蓋率前明確定義符合資格的總體、分子與分母。",
    "discover_targets": "對每個已解析疾病取得首批最多 10 筆 disease-associated targets，保留疾病來源與截斷狀態；僅表示疾病關聯。",
    "discover_targets_per_disease": "對多個已解析疾病分別取得 associated targets，保留各疾病獨立結果。",
    "filter_first_in_class_candidates": "依強證據與來源限定的無已知藥物條件篩選候選，不宣稱絕對不存在藥物。",
    "filter_phase2_not_pdac_approved": "保留 Phase 2+ 且未在已查來源確認 PDAC 核准的藥物或標的。",
    "filter_supported_without_clinical_drug": "保留有指定證據且在已查來源與日期未發現臨床藥物的標的。",
    "filter_targets": "依 Plan 明列的可執行條件篩選標的；不得以含糊的『足夠證據』代替門檻。",
    "integrate_safety_and_expression": "並列整合安全性、終止與正常組織表現，保持事實與風險推論分離。",
    "intersect_targets": "計算各疾病 target 集合交集，保留每個 target 在各疾病的原始證據。",
    "join_cross_indication_paths": "連接 disease-drug-target-other disease 路徑，不把關聯誤稱核准適應症。",
    "join_disease_target_drug": "連接 disease-target 與 target-drug 邊並保留來源；不推論藥物對疾病有效。",
    "normalize_comparison_dimensions": "在比較前統一證據類別、缺失值與分母定義。",
    "rank_candidates": "以明列的主要與次要指標排序候選，ranking 必須使用固定 schema。",
    "rank_datasource_contributions": "依 datasource score 或明定貢獻指標排序來源，不依紀錄數替代。",
    "rank_diseases": "依明列的 disease-target 關聯指標排序疾病。",
    "rank_mechanism_categories": "在完成分類與計數後依 category_count 排序機制類別。",
    "rank_opportunities": "依證據強度與明列警訊排序開發機會，不把排名解釋為成功機率。",
    "rank_targets": "對已取得的標的使用固定 ranking schema 排序；不負責擷取或分層證據。",
    "resolve_disease": "將一個疾病 mention 解析為候選標準實體；Plan 階段不得自行宣稱 ID 已驗證。",
    "resolve_disease_and_drugs": "分別解析一個疾病與多個藥物 mention，保留歧義。",
    "resolve_disease_target": "分別解析一個疾病與一個標的，供 exact-pair 查詢使用。",
    "resolve_disease_targets": "分別解析一個疾病與多個標的，供多個 exact-pair 查詢使用。",
    "resolve_diseases": "分別解析多個疾病 mention，不合併不同疾病範圍。",
    "resolve_drug": "將藥物 mention 解析為候選標準實體，保留鹽型、品牌或成分歧義。",
    "resolve_target": "將基因或標的 mention 解析為候選標準實體，保留同義詞歧義。",
    "resolve_target_variants": "解析 target 與特定變異型，變異證據不得回退為未分型 target 證據。",
    "resolve_targets": "分別解析多個 target mention，不合併不同蛋白或基因。",
    "retrieve_approved_indications": "取得資料庫記錄的核准適應症；正式核准結論仍需官方來源確認。",
    "retrieve_associated_diseases": "輸入已解析 target，取得 target-associated diseases 與關聯證據。",
    "retrieve_clinical_stage": "依同一步 entity_refs 的共同條件搜尋臨床試驗，保留原生 phase；不彙整藥物計畫最高階段，也不推論核准。",
    "retrieve_clinical_trials": "依同一步 entity_refs 的共同條件搜尋臨床試驗與狀態、日期及來源；獨立問題使用不同步驟。",
    "retrieve_datasource_evidence": "對一個已驗證 disease-target 配對取得 Open Targets 單筆來源證據紀錄（原生分數、識別碼、datasource/datatype）；預設只取直接證據；不重算分數、不做科學判定。",
    "retrieve_datasource_scores": "對一個已解析疾病與明示的已解析標的逐一查詢 exact pairs，回傳總關聯分數與 datasource-level scores；分數不等於紀錄數或機率。",
    "retrieve_disease_drugs": "取得與疾病用途相關的藥物紀錄，並區分核准、試驗與關聯。",
    "retrieve_drug_targets": "輸入已解析藥物，取得其已知作用標的與 mechanism evidence。",
    "retrieve_evidence_by_type": "依指定 evidence type 取得可比較的證據並保留 datasource。",
    "retrieve_exact_pair": "以已解析 disease ID 與 target ID 直接查詢單一關聯，不用排名窗口代替。",
    "retrieve_exact_pairs": "對多個已解析 disease-target 配對分別執行 exact-pair 查詢。",
    "retrieve_genetic_and_somatic_evidence": "取得遺傳與體細胞突變證據並保持兩類可區分。",
    "retrieve_genetic_evidence": "取得 disease-target genetic evidence；不包含未指定的其他證據類型。",
    "retrieve_interventions": "從已取得臨床試驗抽取介入措施、組合與角色。",
    "retrieve_mechanisms": "取得藥物-target 作用機制；不推論疾病療效或核准。",
    "retrieve_mechanisms_and_modalities": "取得介入措施的 mechanism 與 modality，供一致分類使用。",
    "retrieve_negative_publications": "以同一步 entity_refs 的共同條件加上負面或失敗關鍵字搜尋文獻候選；命中仍需核對是否實際報告負面結果。",
    "retrieve_publications": "按同一步 entity_refs 的共同條件搜尋一般文獻；描述文字不增加搜尋條件。不需先有 gene ID；命中不證實異構型身分或實驗主張。",
    "retrieve_normal_tissue_expression": "逐標的取得正常組織表現的完整可得原生頁面；保留各標的資料，高表現不直接等於毒性。",
    "retrieve_safety_evidence": "按同一步 entity_refs 的共同條件搜尋候選。Europe PMC 加安全性關鍵字，ClinicalTrials.gov 依實體條件搜尋試驗而未加安全關鍵字。仍需核對藥物、族群及安全性主張。",
    "retrieve_target_cancers": "輸入 target，取得其關聯癌別；關聯不代表治療適應症。",
    "retrieve_target_drugs": "輸入已解析 target，取得已知 target-drug 關係與證據；不負責 tractability、疾病療效或核准。",
    "retrieve_tractability": "輸入已解析 target，取得可成藥性與小分子 tractability 證據；不表示已有藥物或療效。",
    "retrieve_trial_status_and_stop_reasons": "按同一步 entity_refs 的共同條件取得試驗狀態及原生停止原因；缺少結果不得推定失敗。",
    "retrieve_trial_terminations": "按同一步 entity_refs 的共同條件及 TERMINATED 狀態取得試驗與原始終止理由，不自行推測原因。",
    "stratify_target_evidence_layers": (
        "依來源整理疾病關聯、target-drug 與 tractability 等可重疊的證據維度；不評定科學支持強弱，也不做類別計數。 "
        "Define the method in aggregation.target_translation_layer: how upstream records are linked by target identity, "
        "which source-reported attributes assign each descriptive group, whether groups overlap, and how missing evidence is retained as unknown. "
        "The existing target_translation_layer key names this evidence inventory, not a scientific strength scale. "
        "An output label or group_by alone does not define how a derived layer is assigned. "
        "Keep association, drug evidence and tractability distinguishable; preserve disease/indication scope of drug evidence. "
        "Preserve positive, negative or inconclusive labels only when explicitly reported by the source; "
        "otherwise retain the native observation without assigning a scientific verdict. "
        "Keep missing data distinct and do not label all nonempty tractability records tractable. "
        "Do not create combined support tiers or a highest-support group from the coexistence of evidence dimensions. "
        "Scientific sufficiency and strength assessment belong to Agent 2. "
        "Do not infer efficacy or approval for the queried disease from a drug-target relationship. "
        "Do not silently exclude candidates with missing evidence."
    ),
}


class OperationTableEntry(BaseModel):
    """One human-approved canonical operation: reviewed equivalents, contract, planner group and,
    for the executable subset, its executor handler id and allowed sources."""

    canonical_operation: str
    equivalent_operations: list[str] = Field(default_factory=list)
    description: str
    operation_kind: Literal["resolution", "retrieval", "analysis"]
    allowed_entity_types: list[
        Literal["disease", "target", "drug", "tissue", "mechanism"]
    ] = Field(default_factory=list)
    requires_all: list[str] = Field(default_factory=list)
    requires_any: list[str] = Field(default_factory=list)
    provides: list[str] = Field(default_factory=list)
    required_safeguards: list[str] = Field(default_factory=list)
    supported_filters: list[str] = Field(default_factory=list)
    requires_aggregation: bool = False
    reserved_outputs: list[str] = Field(default_factory=list)
    status: Literal["approved"] = "approved"
    planner_group: str
    repair_area: RepairArea | None = None
    compact_boundary: bool = False
    executor_handler: str | None = None
    executable_sources: list[SourceName] = Field(default_factory=list)


_OPERATION_CONTRACTS: dict[str, dict] = {
    "resolve_disease": {"allowed_entity_types": ["disease"], "provides": ["resolved_disease"]},
    "resolve_diseases": {"allowed_entity_types": ["disease"], "provides": ["resolved_disease"]},
    "resolve_target": {"allowed_entity_types": ["target"], "provides": ["resolved_target"]},
    "resolve_targets": {"allowed_entity_types": ["target"], "provides": ["resolved_target"]},
    "resolve_target_variants": {"allowed_entity_types": ["target"], "provides": ["resolved_target", "resolved_target_variants"], "required_safeguards": ["variant_specificity_required"]},
    "resolve_drug": {"allowed_entity_types": ["drug"], "provides": ["resolved_drug"]},
    "resolve_disease_target": {"allowed_entity_types": ["disease", "target"], "provides": ["resolved_disease", "resolved_target"]},
    "resolve_disease_targets": {"allowed_entity_types": ["disease", "target"], "provides": ["resolved_disease", "resolved_target"]},
    "resolve_disease_and_drugs": {"allowed_entity_types": ["disease", "drug"], "provides": ["resolved_disease", "resolved_drug"]},
    "discover_targets": {"requires_all": ["resolved_disease"], "provides": ["disease_target_association", "target_candidates"], "required_safeguards": ["association_score_not_probability", "association_does_not_imply_efficacy"]},
    "discover_targets_per_disease": {"requires_all": ["resolved_disease"], "provides": ["disease_target_association", "target_candidates"], "required_safeguards": ["association_score_not_probability", "association_does_not_imply_efficacy"]},
    "retrieve_exact_pair": {"requires_all": ["resolved_disease", "resolved_target"], "provides": ["disease_target_association"], "required_safeguards": ["association_score_not_probability", "association_does_not_imply_efficacy"]},
    "retrieve_exact_pairs": {"requires_all": ["resolved_disease", "resolved_target"], "provides": ["disease_target_association"], "required_safeguards": ["association_score_not_probability", "association_does_not_imply_efficacy"]},
    "retrieve_datasource_scores": {"requires_all": ["resolved_disease", "resolved_target"], "provides": ["disease_target_association"], "required_safeguards": ["association_score_not_probability", "association_does_not_imply_efficacy"]},
    "retrieve_datasource_evidence": {"requires_all": ["resolved_disease", "resolved_target"], "provides": ["disease_target_evidence"], "required_safeguards": ["association_score_not_probability", "association_does_not_imply_efficacy"]},
    "retrieve_target_drugs": {"requires_any": ["resolved_target", "target_candidates"], "provides": ["target_drug_evidence"]},
    "retrieve_drug_targets": {"requires_all": ["resolved_drug"], "provides": ["target_drug_evidence"]},
    "retrieve_tractability": {"requires_any": ["resolved_target", "target_candidates"], "provides": ["tractability_evidence"], "required_safeguards": ["tractability_not_efficacy"]},
    "retrieve_approved_indications": {"provides": ["approval_evidence"]},
    "retrieve_clinical_trials": {"provides": ["clinical_trial_evidence"]},
    "retrieve_clinical_stage": {"provides": ["clinical_stage_evidence"]},
    "retrieve_safety_evidence": {"provides": ["safety_evidence"]},
    "retrieve_normal_tissue_expression": {"requires_any": ["resolved_target", "target_candidates"], "provides": ["normal_tissue_expression"]},
    "retrieve_publications": {"provides": ["publication_material"]},
    "filter_targets": {"requires_all": ["disease_target_association"], "provides": ["target_candidates"], "supported_filters": ["all"]},
    "stratify_target_evidence_layers": {"requires_all": ["disease_target_association", "target_drug_evidence", "tractability_evidence"], "provides": ["stratified_target_evidence"], "requires_aggregation": True, "reserved_outputs": ["target_translation_layer"]},
    "aggregate_category_distribution": {"requires_aggregation": True, "reserved_outputs": ["category_distribution"]},
    "rank_targets": {"requires_any": ["disease_target_association", "target_candidates", "stratified_target_evidence"]},
    "compare_evidence_types": {"allowed_entity_types": ["disease", "target"]},
}


def _operation_kind(operation: str) -> Literal["resolution", "retrieval", "analysis"]:
    if operation.startswith("resolve_"):
        return "resolution"
    if operation.startswith(("retrieve_", "discover_")):
        return "retrieval"
    return "analysis"


def _operation_contract(operation: str) -> dict:
    contract = dict(_OPERATION_CONTRACTS.get(operation, {}))
    safeguards = set(contract.pop("required_safeguards", []))
    if _operation_kind(operation) == "retrieval":
        safeguards.update({"provenance_pagination_truncation", "missing_not_negative"})
    return {**contract, "required_safeguards": sorted(safeguards)}


# Executable subset: handler id (dispatched by PlanExecutor) + sources a step may name.
# Analysis handlers read only upstream rows -> sources []. An operation absent here is planning
# vocabulary only: runtime validation reports it unimplemented, the executor rejects it pre-retrieval.
_EXECUTABLE_BINDINGS: dict[str, dict] = {
    "resolve_disease": {"handler": "resolve", "sources": ["open_targets"]},
    "resolve_diseases": {"handler": "resolve", "sources": ["open_targets"]},
    "resolve_target": {"handler": "resolve", "sources": ["open_targets"]},
    "resolve_targets": {"handler": "resolve", "sources": ["open_targets"]},
    "resolve_disease_target": {"handler": "resolve", "sources": ["open_targets"]},
    "resolve_disease_targets": {"handler": "resolve", "sources": ["open_targets"]},
    "retrieve_exact_pair": {"handler": "exact_pair", "sources": ["open_targets"]},
    "retrieve_exact_pairs": {"handler": "exact_pair", "sources": ["open_targets"]},
    "retrieve_datasource_scores": {"handler": "exact_pair", "sources": ["open_targets"]},
    "retrieve_datasource_evidence": {"handler": "pair_evidence", "sources": ["open_targets"]},
    "discover_targets": {"handler": "discover_targets", "sources": ["open_targets"]},
    "discover_targets_per_disease": {"handler": "discover_targets", "sources": ["open_targets"]},
    "retrieve_target_drugs": {"handler": "target_material", "sources": ["open_targets", "chembl"]},
    "retrieve_tractability": {"handler": "target_material", "sources": ["open_targets"]},
    "retrieve_normal_tissue_expression": {"handler": "normal_tissue_expression", "sources": ["open_targets"]},
    "retrieve_clinical_trials": {"handler": "text_search", "sources": ["clinicaltrials_gov"]},
    "retrieve_clinical_stage": {"handler": "text_search", "sources": ["clinicaltrials_gov"]},
    "retrieve_trial_status_and_stop_reasons": {"handler": "text_search", "sources": ["clinicaltrials_gov"]},
    "retrieve_trial_terminations": {"handler": "text_search", "sources": ["clinicaltrials_gov"]},
    "retrieve_negative_publications": {"handler": "text_search", "sources": ["europe_pmc"]},
    "retrieve_publications": {"handler": "text_search", "sources": ["europe_pmc"]},
    "retrieve_safety_evidence": {"handler": "text_search", "sources": ["europe_pmc", "clinicaltrials_gov"]},
    "filter_targets": {"handler": "target_inventory", "sources": []},
    "rank_targets": {"handler": "target_inventory", "sources": []},
    "stratify_target_evidence_layers": {"handler": "target_inventory", "sources": []},
    "compare_evidence_types": {"handler": "comparison_request", "sources": []},
}

# Planner grouped-compact catalog: dict order = prompt section order; first matching prefix wins.
_PLANNER_GROUP_PREFIXES: dict[str, tuple[str, ...]] = {
    "entity_resolution": ("resolve_",),
    "evidence_retrieval": ("retrieve_", "discover_"),
    "filtering": ("filter_",),
    "ranking": ("rank_",),
    "comparison": ("compare_",),
    "joining_and_analysis": (
        "aggregate_",
        "calculate_",
        "classify_",
        "define_",
        "integrate_",
        "intersect_",
        "join_",
        "normalize_",
        "stratify_",
    ),
}

# Easily confused operations: the grouped-compact catalog repeats their full meaning.
_COMPACT_BOUNDARY_OPERATIONS = {
    "aggregate_category_distribution",
    "compare_evidence_types",
    "discover_targets",
    "filter_phase2_not_pdac_approved",
    "rank_targets",
    "retrieve_approved_indications",
    "retrieve_target_drugs",
    "retrieve_tractability",
    "stratify_target_evidence_layers",
}


def _planner_group(operation: str) -> str:
    for group, prefixes in _PLANNER_GROUP_PREFIXES.items():
        if operation.startswith(prefixes):
            return group
    raise ValueError(f"operation {operation!r} has no planner group")


_AGGREGATION_REPAIR_PREFIXES = ("aggregate_", "calculate_", "compare_", "stratify_")


def _repair_area(operation: str) -> RepairArea | None:
    """Name rule: builds each entry's repair_area; repair_area() applies it to unregistered names only."""
    if _operation_kind(operation) != "analysis":
        return "source"
    for area in ("filtering", "ranking"):
        if operation.startswith(_PLANNER_GROUP_PREFIXES[area]):
            return area
    return "aggregation" if operation.startswith(_AGGREGATION_REPAIR_PREFIXES) else None


def _executable_binding(operation: str) -> dict:
    binding = _EXECUTABLE_BINDINGS.get(operation)
    if binding is None:
        return {}
    return {"executor_handler": binding["handler"], "executable_sources": list(binding["sources"])}



OPERATION_TABLE: dict[str, OperationTableEntry] = {
    operation: OperationTableEntry(
        canonical_operation=operation,
        equivalent_operations=_REVIEWED_OPERATION_ALIASES.get(operation, []),
        description=OPERATION_SEMANTICS[operation],
        operation_kind=_operation_kind(operation),
        **_operation_contract(operation),
        planner_group=_planner_group(operation),
        repair_area=_repair_area(operation),
        compact_boundary=operation in _COMPACT_BOUNDARY_OPERATIONS,
        **_executable_binding(operation),
    )
    for operation in _CANONICAL_OPERATION_IDS
}

# Compatibility views are derived from the authoritative table, never edited
# independently.
STANDARD_OPERATION_CATALOG = sorted(OPERATION_TABLE)
OPERATION_EQUIVALENCES: dict[str, list[str]] = {
    canonical: [canonical, *entry.equivalent_operations]
    for canonical, entry in OPERATION_TABLE.items()
    if entry.equivalent_operations
}

OPERATION_ALIAS_TO_CANONICAL = {
    alias: canonical
    for canonical, entry in OPERATION_TABLE.items()
    for alias in entry.equivalent_operations
    if alias not in OPERATION_TABLE
}
OPERATION_ALIAS_TO_CANONICAL.update({canonical: canonical for canonical in OPERATION_TABLE})


def normalize_plan_operations(plan: QueryManifestV2) -> list[str]:
    """Canonicalize reviewed aliases and reject undeclared approved operations."""

    corrections: list[str] = []
    for step in plan.plan_steps:
        if step.operation_status == "proposed":
            continue
        canonical = OPERATION_ALIAS_TO_CANONICAL.get(step.operation)
        if canonical is None:
            raise ValueError(
                f"operation {step.operation!r} is not in OPERATION_TABLE; use "
                "operation='proposed_new_operation', operation_status='proposed', "
                "proposed_operation_name, and proposal_reason for human review"
            )
        if canonical != step.operation:
            corrections.append(
                f"{step.step_id}: normalized operation {step.operation} -> {canonical}"
            )
            step.operation = canonical
    return corrections


# Executable views (runtime validation, executor dispatch, planner execution catalog).
EXECUTABLE_SOURCES: dict[str, set[str]] = {
    operation: set(entry.executable_sources)
    for operation, entry in OPERATION_TABLE.items()
    if entry.executor_handler is not None
}


def operations_with_handler(handler: str) -> set[str]:
    return {op for op, entry in OPERATION_TABLE.items() if entry.executor_handler == handler}


def operations_with_source(source: str) -> set[str]:
    """Executable operations a step may run against `source`; read at call time, never cached."""
    return {op for op, entry in OPERATION_TABLE.items() if source in entry.executable_sources}


RESOLVE_OPERATIONS = operations_with_handler("resolve")
EXACT_PAIR_OPERATIONS = operations_with_handler("exact_pair")
PAIR_EVIDENCE_OPERATIONS = operations_with_handler("pair_evidence")
SEARCH_OPERATIONS = operations_with_handler("text_search")
# Upstream retrievals a research-evidence comparison may attribute per target: their rows can carry a study citation
# (Europe PMC / ClinicalTrials.gov records, Open Targets evidence rows with literature).
RESEARCH_MATERIAL_OPERATIONS = SEARCH_OPERATIONS | PAIR_EVIDENCE_OPERATIONS
COMPARISON_REQUEST_OPERATIONS = operations_with_handler("comparison_request")
# Operations whose ChEMBL binding accepts chembl_query (extra on-demand record kinds, plan_execution._chembl_on_demand).
CHEMBL_QUERY_OPERATIONS = {"retrieve_target_drugs"} & operations_with_source("chembl")

# Planner catalog views.
OPERATION_GROUPS: dict[str, list[str]] = {
    group: [op for op in STANDARD_OPERATION_CATALOG if OPERATION_TABLE[op].planner_group == group]
    for group in _PLANNER_GROUP_PREFIXES
}
COMPACT_BOUNDARY_OPERATIONS = {op for op, entry in OPERATION_TABLE.items() if entry.compact_boundary}


def repair_area(operation: str) -> RepairArea | None:
    """Registered operation -> its entry; an unregistered name (proposed_new_operation, or an unnormalized
    alias/custom name in a seeded initial_plan, which normalize_plan_operations never saw) -> name rule."""
    entry = OPERATION_TABLE.get(operation)
    return entry.repair_area if entry is not None else _repair_area(operation)

# Metric and filter vocabularies: three distinct rules, never merged even where names overlap.
# RANKING_METRICS: what rank_targets executes. NUMERIC_FILTER_FIELDS / BOOLEAN_FILTER_FIELDS: what
# filter_targets executes. METRIC_REQUIREMENTS: plan-time review metric -> required upstream capability,
# wider than the executable sets (clinical_phase, safety_risk, ... are reviewable, not executable).
# Tuples: order = the order runtime_contract_prompt renders them in (golden prompt bytes depend on it).
CANDIDATE_PHASE = "max_candidate_phase"
RANKING_METRICS = ("association_score", "overall_association_score", "known_drug_count", CANDIDATE_PHASE)
NUMERIC_FILTER_FIELDS = ("overall_association_score", "association_score", "known_drug_count", CANDIDATE_PHASE)
# Numeric filter operator -> comparison it executes. gt strict, gte inclusive: never substituted for each other.
NUMERIC_FILTER_OPERATORS = {"gt": ">", "gte": ">="}
# Executable metric alias -> native field it reads (ranking and filtering alike).
METRIC_ALIASES = {"association_score": "overall_association_score"}
PREDICTED_POCKET_FIELD = "predicted_small_molecule_pocket"
POCKET_EVIDENCE_FIELD = "small_molecule_pocket_evidence"
BOOLEAN_FILTER_FIELDS = {PREDICTED_POCKET_FIELD, POCKET_EVIDENCE_FIELD}

# Only reviewed, unambiguous metrics belong here. Unknown/custom metrics are not
# guessed; they remain eligible for human review instead of being falsely blocked.
METRIC_REQUIREMENTS: dict[str, str] = {
    "association_confidence": "disease_target_association",
    "association_score": "disease_target_association",
    "overall_association_score": "disease_target_association",
    "min_evidence_score": "disease_target_association",
    "datasource_score": "disease_target_association",
    "drug_count": "target_drug_evidence",
    "known_drug_count": "target_drug_evidence",
    CANDIDATE_PHASE: "target_drug_evidence",
    "clinical_phase": "clinical_stage_evidence",
    "highest_clinical_stage": "clinical_stage_evidence",
    "safety_risk": "safety_evidence",
    "normal_tissue_expression": "normal_tissue_expression",
    "tissue_expression": "normal_tissue_expression",
    "expression_median": "normal_tissue_expression",
    "predicted_small_molecule_pocket": "tractability_evidence",
    "small_molecule_pocket_evidence": "tractability_evidence",
    "drug_approval_status": "approval_evidence",
    "approval_status": "approval_evidence",
    "approved_indication_count": "approval_evidence",
}


# --- Collection capabilities: what each executable (operation, source) binding can collect ---
# Plan steps state collection needs (schemas.CollectionSpecV2); this table says what the binding supports.
# Values mirror the executor's actual behaviour (plan_execution); a change here without the executor is a lie.
# source None = analysis step over upstream rows (no source call).

CollectionScope = Literal["bounded", "complete", "exact"]
# Page size of the shared Open Targets page-number pager (plan_execution.PlanExecutor._page_native): associatedTargets,
# baselineExpression, drugAndClinicalCandidates, disease.evidences. 500 passed the 26.12 query-complexity limit for
# each (migration probes 11 = evidences with the full row selection, 12 = the other three, 2026-12-25; the limit
# itself is server config, not in the API source).
OPEN_TARGETS_PAGE_SIZE = 500
# ClinicalTrials.gov / Europe PMC search tools request one native page of 20 (query_clinicaltrials, query_europepmc).
TEXT_SEARCH_PAGE_SIZE = 20
# Existing first-round discovery policy (top 10 candidates per disease).
DISCOVERY_DEFAULT_LIMIT = 10
# Open Targets disease.evidences bounded default: the project's own window of 25 rows per datasource collection (it
# was the 26.09 server default page; the 26.12 default page is 10 and is never relied on: pages are explicit).
EVIDENCE_DEFAULT_LIMIT = 25
# Handlers whose executor pages to any bounded limit; the others serve a fixed window or upstream rows unchanged.
_PAGED_LIMIT_HANDLERS = {"discover_targets", "pair_evidence"}

_ASSOCIATION_FIELDS = ("/score", "/datasourceScores", "/target/id", "/target/approvedSymbol")
_EXPRESSION_FIELDS = ("/median", "/datasourceId", "/datatypeId", "/unit", "/tissueBiosample",
                      "/celltypeBiosample", "/qualityControls", "/targetFromSourceId")
_TRIAL_FIELDS = ("/protocolSection/identificationModule", "/protocolSection/statusModule",
                 "/protocolSection/conditionsModule", "/protocolSection/armsInterventionsModule",
                 "/protocolSection/descriptionModule", "/protocolSection/designModule",
                 "/protocolSection/eligibilityModule", "/resultsSection/adverseEventsModule", "/hasResults",
                 "/protocolSection/statusModule/whyStopped", "/protocolSection/outcomesModule",
                 "/resultsSection/outcomeMeasuresModule", "/resultsSection/participantFlowModule",
                 "/resultsSection/baselineCharacteristicsModule", "/resultsSection/moreInfoModule")
_EVIDENCE_FIELDS = ("/id", "/score", "/datasourceId", "/datatypeId", "/disease/id", "/target/id", "/resourceScore",
                    "/literature", "/urls", "/studyId", "/diseaseFromSource",
                    "/diseaseFromSourceId", "/targetFromSourceId", "/confidence", "/releaseVersion")
# Pointers an earlier registry offered and the pinned release no longer serves: saved Plans may require them, new Plans
# may not (absent from CollectionCapability.fields). Kept so a re-organized saved run still reports the requirement.
RETIRED_FIELDS: dict[tuple[str, str], tuple[str, ...]] = {
    ("retrieve_datasource_evidence", "open_targets"): ("/pubMedCentralIds",),
}
_PUBLICATION_FIELDS = ("/abstractText", "/title", "/pubYear", "/authorString", "/journalTitle", "/pmid", "/doi",
                       "/pubTypeList", "/fullTextUrlList", "/isOpenAccess", "/pmcid", "/inEPMC", "/hasPDF")


class CollectionCapability(BaseModel):
    """Executable collection contract of one (operation, source) binding."""

    scopes: list[CollectionScope]
    default_scope: CollectionScope
    default_limit: int | None = None
    max_limit: int | None = None  # bounded limit the binding can honour; None = any (executor pages)
    page_size: int | None = None
    fields: list[str] = Field(default_factory=list)  # native record pointers a step may require
    default_fields: list[str] = Field(default_factory=list)
    limitation: str


def _collection_capability(operation: str, source: str | None) -> CollectionCapability:
    handler = OPERATION_TABLE[operation].executor_handler
    if handler == "resolve":
        return CollectionCapability(scopes=["exact"], default_scope="exact",
                                    limitation="Native identity of the named entity; one verified ID.")
    if handler == "exact_pair":
        return CollectionCapability(scopes=["exact"], default_scope="exact", fields=list(_ASSOCIATION_FIELDS),
                                    limitation="Native exact disease/target row; no ranking window.")
    if handler == "pair_evidence":
        return CollectionCapability(
            scopes=["bounded", "complete"], default_scope="bounded", default_limit=EVIDENCE_DEFAULT_LIMIT,
            page_size=OPEN_TARGETS_PAGE_SIZE, fields=list(_EVIDENCE_FIELDS),
            default_fields=["/id", "/score", "/datasourceId", "/datatypeId"],
            limitation="Native disease.evidences rows of one verified pair, one collection per requested datasource "
                       "(omitted = every datasource of the release), page-indexed, score descending then evidence id; "
                       "source scope = the disease and its ontology descendants, relation=direct filtered here by row "
                       "disease, limit counted in requested-relation rows; complete = every page, checked against the "
                       "native count. A collection over about 24k evidence ids (descendants included) fails on the "
                       "source (source_query_size_limit), without fallback.")
    if handler == "discover_targets":
        return CollectionCapability(
            scopes=["bounded", "complete"], default_scope="bounded", default_limit=DISCOVERY_DEFAULT_LIMIT,
            page_size=OPEN_TARGETS_PAGE_SIZE, fields=list(_ASSOCIATION_FIELDS),
            limitation="Native associatedTargets order; complete = every page, checked against the native count.")
    if handler == "normal_tissue_expression":
        return CollectionCapability(
            scopes=["complete"], default_scope="complete", page_size=OPEN_TARGETS_PAGE_SIZE,
            fields=list(_EXPRESSION_FIELDS),
            default_fields=["/median", "/datasourceId", "/datatypeId", "/unit", "/tissueBiosample"],
            limitation="Every native baselineExpression page per target; complete = every page, checked against the "
                       "native count.")
    if handler == "target_material":
        if operation == "retrieve_tractability":
            return CollectionCapability(scopes=["complete"], default_scope="complete",
                                        limitation="Native tractability list per target (not paginated).")
        if source == "chembl":
            return CollectionCapability(scopes=["bounded"], default_scope="bounded", default_limit=20, max_limit=20,
                                        limitation="One ChEMBL mapping page and one mechanism page of up to 20.")
        return CollectionCapability(
            # Executor fetches every page (no bounded limit applies: default_limit None). Scope stays "bounded" because
            # the runtime contract is rendered into the pinned planner prompt; the flip to "complete" waits for an
            # authorized live planner check.
            scopes=["bounded"], default_scope="bounded", page_size=OPEN_TARGETS_PAGE_SIZE,
            limitation="Every native drugAndClinicalCandidates page per target (no row limit), sorted max clinical stage "
                       "desc, clinical report count desc, drug name asc; checked against the native count. No sort key "
                       "is unique: row order at a tie is the server's (recorded as sort_ties), the row set is checked.")
    if handler == "text_search":
        fields = _PUBLICATION_FIELDS if source == "europe_pmc" else _TRIAL_FIELDS
        default = (["/abstractText"] if source == "europe_pmc" else
                   ["/resultsSection/adverseEventsModule"] if operation == "retrieve_safety_evidence" else [])
        return CollectionCapability(
            scopes=["bounded"], default_scope="bounded", default_limit=TEXT_SEARCH_PAGE_SIZE,
            max_limit=TEXT_SEARCH_PAGE_SIZE, page_size=TEXT_SEARCH_PAGE_SIZE, fields=list(fields),
            default_fields=default,
            limitation="First native page of up to 20 records with total and continuation; no executor pagination.")
    if handler == "comparison_request":
        return CollectionCapability(
            scopes=["exact"], default_scope="exact",
            limitation="Comparison request over the named targets' own upstream steps; no source call, no records "
                       "of its own; classification and counts belong to the organizer.")
    if handler == "target_inventory":
        return CollectionCapability(
            scopes=["bounded", "complete"], default_scope="bounded",
            limitation="Rows of upstream steps; complete requires every upstream association collection complete.")
    raise KeyError(f"no collection capability for handler {handler!r}")


def collection_capability(operation: str, source: str | None) -> CollectionCapability | None:
    """Registered capability of an executable (operation, source); None when the pair is not executable."""
    entry = OPERATION_TABLE.get(operation)  # read at call time, like operations_with_source
    if entry is None or entry.executor_handler is None:
        return None
    if source is None and entry.executable_sources:
        return None
    if source is not None and source not in entry.executable_sources:
        return None
    return _collection_capability(operation, source)


# (source, required native pointer) -> follow-up tool that re-fetches that one record by its native ID.
# A required field missing from a returned record is re-queried only through this table (one round,
# automatic_followup.planned_candidates); a pointer without an entry stays an unresolved Plan gap.
FIELD_EXACT_LOOKUPS: dict[tuple[str, str], str] = {
    ("europe_pmc", "/abstractText"): "get_publication_by_pmid",
}


def plan_required_fields(spec: dict, source: str) -> tuple[list[str], str]:
    """(required native pointers, basis) of one saved Plan step dict for `source`.

    basis: Plan_collection_required_fields | registered_binding_default | not_executable_binding (no requirement).
    """
    capability = collection_capability(spec.get("operation"), source)
    if capability is None:
        return [], "not_executable_binding"
    declared = (spec.get("collection") or {}).get("required_fields")
    if spec.get("collection"):
        known = (*capability.fields, *RETIRED_FIELDS.get((spec.get("operation"), source), ()))
        return [f for f in declared or [] if f in known], "Plan_collection_required_fields"
    return list(capability.default_fields), "registered_binding_default"


def effective_collection(step) -> list[dict]:
    """One entry per (step, source): requested spec (Plan or registered default) vs what the binding applies.

    `requirement_state`: supported | scope_unsupported | limit_exceeds_binding | limit_unsupported. Unsupported requests are executed
    at the binding's capability and remain unmet in plan_status; required_fields keep only fields registered for
    this source (runtime_findings rejects fields registered for none of the step's sources).
    """
    result = []
    for source in (step.sources or [None]):
        capability = collection_capability(step.operation, source)
        if capability is None:
            continue
        spec = getattr(step, "collection", None)
        scope = spec.scope if spec else capability.default_scope
        limit = (spec.limit if spec and spec.scope == "bounded" else None) if spec else capability.default_limit
        if scope == "bounded" and limit is None:
            limit = capability.default_limit
        fields = list(spec.required_fields) if spec else list(capability.default_fields)
        state = ("scope_unsupported" if scope not in capability.scopes else
                 "limit_exceeds_binding" if limit is not None and capability.max_limit is not None
                 and limit > capability.max_limit else "supported")
        applied_scope = scope if scope in capability.scopes else capability.default_scope
        applied_limit = (min(limit, capability.max_limit) if limit is not None and capability.max_limit else limit)
        if applied_scope != "bounded":
            applied_limit = None
        elif scope != "bounded":
            applied_limit = capability.default_limit
        elif OPERATION_TABLE[step.operation].executor_handler not in _PAGED_LIMIT_HANDLERS and limit != capability.default_limit:
            # These handlers use a fixed source window or consume their upstream rows unchanged.
            applied_limit = capability.default_limit
            if state == "supported":
                state = "limit_unsupported"
        result.append(dict(
            source=source, declared_in_plan=spec is not None, required=spec.required if spec else True,
            requested_scope=scope, requested_limit=limit,
            applied_scope=applied_scope, applied_limit=applied_limit, page_size=capability.page_size,
            required_fields=[f for f in fields if f in capability.fields],
            requirement_state=state, binding_limitation=capability.limitation))
    return result


def source_collection(step, source: str) -> dict:
    """effective_collection entry of one source: a multi-source step (retrieve_target_drugs with chembl first) has one
    contract per source, so a handler never takes the first entry as its own."""
    return next(c for c in effective_collection(step) if c["source"] == source)

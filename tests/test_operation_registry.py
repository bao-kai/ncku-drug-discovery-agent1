"""operation_registry is the one home of the plan-operation vocabulary; consumers derive from it."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import compact_error_diagnosis as diagnosis
import diagnosis_stream as stream
import run_records
import operation_registry as registry
import query_opentargets as ot
from execution_capabilities import runtime_findings
from operation_rules import evaluate_operation_rules
from plan_execution import PartialStepError, PlanExecutor
from schemas import QueryManifestV2
from target_evidence_inventory import validate_numeric_filters
from test_natural_language_planner import _valid_payload

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_MODULES = ["execution_capabilities.py", "operation_rules.py", "plan_requirements.py",
                   "compact_error_diagnosis.py", "plan_execution.py", "target_evidence_inventory.py",
                   "natural_language_planner.py", "staged_planner.py"]
EXECUTABLE = sorted(registry.EXECUTABLE_SOURCES)


def _imported_modules(path, *, skip_type_checking=False):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    skipped = set()
    if skip_type_checking:
        for node in ast.walk(tree):
            if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
                skipped.update(id(child) for child in ast.walk(node))
    names = set()
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module)
    return names


def test_registry_is_pure_metadata():
    assert _imported_modules("operation_registry.py", skip_type_checking=True) == {"__future__", "typing", "pydantic"}


@pytest.mark.parametrize("module", RUNTIME_MODULES)
def test_runtime_modules_take_vocabulary_from_the_registry_not_the_rubric(module):
    imported = _imported_modules(module)
    assert "operation_registry" in imported
    if module != "natural_language_planner.py" and module != "staged_planner.py":
        assert "planner_acceptance" not in imported  # planners still run the hidden rubric itself


def test_aliases_are_unique_and_never_shadow_a_canonical_operation():
    aliases = [alias for entry in registry.OPERATION_TABLE.values() for alias in entry.equivalent_operations
               if alias not in registry.OPERATION_TABLE]
    assert len(aliases) == len(set(aliases))
    assert all(registry.OPERATION_ALIAS_TO_CANONICAL[op] == op for op in registry.OPERATION_TABLE)
    assert set(registry.OPERATION_ALIAS_TO_CANONICAL) == set(aliases) | set(registry.OPERATION_TABLE)


def test_executable_bindings_are_a_subset_of_the_table():
    assert set(registry._EXECUTABLE_BINDINGS) <= set(registry.OPERATION_TABLE)
    assert set(registry._EXECUTABLE_BINDINGS) == set(registry.EXECUTABLE_SOURCES)
    for op, binding in registry._EXECUTABLE_BINDINGS.items():
        entry = registry.OPERATION_TABLE[op]
        assert (entry.executor_handler, entry.executable_sources) == (binding["handler"], binding["sources"])
    assert all(registry.OPERATION_TABLE[op].executor_handler is None
               for op in set(registry.OPERATION_TABLE) - set(registry.EXECUTABLE_SOURCES))


def test_handler_ids_match_the_executor_and_one_function_serves_two_ids():
    # Not a bijection: 9 handler ids -> 8 functions; exact_pair and discover_targets share
    # _disease_target_association, which branches on the operation (EXACT_PAIR_OPERATIONS).
    used = {registry.OPERATION_TABLE[op].executor_handler for op in EXECUTABLE}
    assert used == set(PlanExecutor.HANDLERS)
    functions = {}
    for handler_id, function in PlanExecutor.HANDLERS.items():
        functions.setdefault(function, set()).add(handler_id)
    assert sorted(map(sorted, functions.values())) == [
        ["comparison_request"], ["discover_targets", "exact_pair"], ["normal_tissue_expression"], ["pair_evidence"],
        ["resolve"],
        ["target_inventory"], ["target_material"], ["text_search"]]


def test_every_operation_has_one_planner_group():
    grouped = [op for ops in registry.OPERATION_GROUPS.values() for op in ops]
    assert sorted(grouped) == registry.STANDARD_OPERATION_CATALOG
    assert registry.COMPACT_BOUNDARY_OPERATIONS <= set(registry.OPERATION_TABLE)


def test_repair_areas_follow_registered_kind_and_group():
    areas = {op: entry.repair_area for op, entry in registry.OPERATION_TABLE.items()}
    for op, entry in registry.OPERATION_TABLE.items():
        assert (areas[op] == "source") == (entry.operation_kind != "analysis")
        assert (areas[op] in {"filtering", "ranking"}) == (entry.planner_group in {"filtering", "ranking"})
        if areas[op] in {"filtering", "ranking"}:
            assert areas[op] == entry.planner_group
    assert sorted(op for op, area in areas.items() if area == "aggregation") == [
        "aggregate_category_distribution", "aggregate_failed_programs", "calculate_coverage_rates",
        "compare_association_evidence", "compare_disease_rates", "compare_evidence_types", "compare_pdac_rank",
        "compare_targets", "stratify_target_evidence_layers"]
    # Unregistered names reach build_repair_scope (proposed steps; unnormalized seeded plans): name rule.
    assert registry.repair_area("proposed_new_operation") is None
    assert registry.repair_area("retrieve_drugs_for_targets") == "source"


class _Stop(Exception):
    pass


# One fixed scenario for every operation, never chosen from the handler under test: disease d and
# target t, both verified upstream, plus two retrieved association rows in deliberately unranked order.
_DISEASE = SimpleNamespace(entity_ref="d", entity_type="disease", mention="pancreatic cancer",
                           entity_id=None, canonical_name=None, search_candidates=[])
_TARGET = SimpleNamespace(entity_ref="t", entity_type="target", mention="KRAS",
                          entity_id=None, canonical_name=None, search_candidates=[])
_UPSTREAM = [
    {"entities": [{"entity_ref": "d", "entity_type": "disease", "id": "EFO_1", "name": "pancreatic cancer"},
                  {"entity_ref": "t", "entity_type": "target", "id": "ENSG1", "name": "KRAS"}]},
    {"targets": [{"disease_id": "EFO_1", "target_id": "ENSG2", "overall_association_score": 0.3},
                 {"disease_id": "EFO_1", "target_id": "ENSG1", "overall_association_score": 0.9}]},
]
_FILTER = {"all": [{"field": "overall_association_score", "operator": "gt", "value": 0.5}]}

_OT_QUERY = {"resolve": ot.SEARCH_QUERY, "pair": ot.DISEASE_TARGET_PAIR_QUERY, "pair_evidence": ot.PAIR_EVIDENCE_QUERY,
             "associations": ot.DISEASE_TARGET_ASSOCIATION_QUERY, "expression": ot.BASELINE_EXPRESSION_QUERY}
_PAIR = ("open_targets", "graphql", "pair", {"efoId": "EFO_1", "ensemblId": "ENSG1"})
_EPMC = '"pancreatic cancer" AND "KRAS"'
_CTGOV = {"condition": '"pancreatic cancer"', "intervention": "", "term": '"KRAS"'}

# (operation, source) -> first source call: (source, tool, query key or marker, arguments/variables).
# A source-free operation maps to the target ids its result keeps, in order.
EXPECTED = {
    ("resolve_disease", "open_targets"): ("open_targets", "graphql", "resolve",
                                          {"queryString": "pancreatic cancer", "entityNames": ["disease"]}),
    **{(op, "open_targets"): ("open_targets", "graphql", "resolve",
                              {"queryString": "pancreatic cancer", "entityNames": ["disease"]})
       for op in ["resolve_diseases", "resolve_target", "resolve_targets", "resolve_disease_target",
                  "resolve_disease_targets"]},
    **{(op, "open_targets"): _PAIR for op in ["retrieve_exact_pair", "retrieve_exact_pairs",
                                              "retrieve_datasource_scores"]},
    **{(op, "open_targets"): ("open_targets", "graphql", "associations", {"efoId": "EFO_1", "pageSize": 10, "pageIndex": 0})
       for op in ["discover_targets", "discover_targets_per_disease"]},
    # Default: one collection per release datasource, first one first; first page of the bounded default 25.
    ("retrieve_datasource_evidence", "open_targets"): ("open_targets", "graphql", "pair_evidence", {
        "efoId": "EFO_1", "ensemblId": "ENSG1", "datasourceIds": ["clinical_precedence"], "pageIndex": 0,
        "pageSize": 25}),
    ("retrieve_target_drugs", "open_targets"): ("open_targets", "graphql", "drugAndClinicalCandidates",
                                                {"ensemblId": "ENSG1", "pageIndex": 0, "pageSize": 500}),
    ("retrieve_target_drugs", "chembl"): ("chembl", "get_targets_by_accession", None, {
        "path": "target.json", "params": {"target_components__accession__in": "P00001", "limit": 20,
                                          "format": "json"}}),
    ("retrieve_tractability", "open_targets"): ("open_targets", "graphql", "tractability{label modality value}",
                                                {"ensemblId": "ENSG1"}),
    ("retrieve_normal_tissue_expression", "open_targets"): ("open_targets", "graphql", "expression",
                                                            {"ensemblId": "ENSG1", "pageIndex": 0, "pageSize": 500}),
    **{(op, "clinicaltrials_gov"): ("clinicaltrials_gov", "search_clinical_trials", None, _CTGOV)
       for op in ["retrieve_clinical_trials", "retrieve_clinical_stage", "retrieve_trial_status_and_stop_reasons",
                  "retrieve_safety_evidence"]},
    ("retrieve_trial_terminations", "clinicaltrials_gov"): ("clinicaltrials_gov", "search_clinical_trials", None,
                                                            {**_CTGOV, "overall_statuses": ["TERMINATED"]}),
    ("retrieve_publications", "europe_pmc"): ("europe_pmc", "search_publications", None, {"query": _EPMC}),
    ("retrieve_negative_publications", "europe_pmc"): ("europe_pmc", "search_publications", None, {
        "query": _EPMC + " AND (negative OR failure OR ineffective OR terminated)"}),
    ("retrieve_safety_evidence", "europe_pmc"): ("europe_pmc", "search_publications", None, {
        "query": _EPMC + ' AND (safety OR toxicity OR "adverse event" OR "adverse events")'}),
    ("filter_targets", None): ["ENSG1"],
    ("rank_targets", None): ["ENSG1", "ENSG2"],
    ("stratify_target_evidence_layers", None): ["ENSG2", "ENSG1"],
    # One target in the fixed scenario: the comparison request is refused, still without any source call.
    ("compare_evidence_types", None): ValueError,
}


def _dispatch(monkeypatch, operation, sources):
    """Run one step of the fixed scenario, stopping at its first source call -> (call, result)."""
    calls = []

    def fake_call(self, step, source, tool, args, fn):
        self.report["calls"].append({"call_id": f"{step.step_id}:call_{len(self.report['calls']) + 1}"})
        if tool == "graphql" and "proteinIds" in args["query"]:  # ChEMBL path maps proteins first
            return {"target": {"id": args["variables"]["id"],
                               "proteinIds": [{"id": "P00001", "source": "uniprot_swissprot"}]}}, "ot:1"
        calls.append((source, tool, args))
        raise _Stop

    monkeypatch.setattr(PlanExecutor, "_call", fake_call)
    executor = PlanExecutor()
    executor.report = {"calls": [], "uniprot_targets": []}
    step = SimpleNamespace(step_id="s1", operation=operation, sources=sources, filters=_FILTER, aggregation=None,
                           ranking=SimpleNamespace(primary_metric="overall_association_score", secondary_metrics=[],
                                                   direction="descending"))
    try:
        result = executor._execute_step(step, [_DISEASE, _TARGET], _UPSTREAM)
    except _Stop:
        result = None
    except PartialStepError as exc:  # pair evidence keeps collection states after any source call
        if not isinstance(exc.cause, _Stop):
            raise
        result = None
    return (calls[0] if calls else None), result


def test_expectations_cover_every_bound_operation_and_source():
    bound = {(op, source) for op in EXECUTABLE for source in registry.EXECUTABLE_SOURCES[op]}
    bound |= {(op, None) for op in EXECUTABLE if not registry.EXECUTABLE_SOURCES[op]}
    assert set(EXPECTED) == bound


@pytest.mark.parametrize("operation,source", sorted(EXPECTED, key=str))
def test_each_binding_runs_its_own_source_query(monkeypatch, operation, source):
    expected = EXPECTED[operation, source]
    if expected is ValueError:
        monkeypatch.setattr(PlanExecutor, "_call", lambda *a, **k: pytest.fail("no source call"))
        executor = PlanExecutor()
        executor.plan = SimpleNamespace(plan_steps=[], entities=[_DISEASE, _TARGET])
        step = SimpleNamespace(step_id="s1", operation=operation, sources=[], entity_refs=["d", "t"], depends_on=[])
        with pytest.raises(ValueError, match="at least two distinct target"):
            executor._execute_step(step, [_DISEASE, _TARGET], _UPSTREAM)
        return
    call, result = _dispatch(monkeypatch, operation, [source] if source else [])
    if source is None:
        assert call is None and [row["target_id"] for row in result["targets"]] == expected
        return
    exp_source, exp_tool, query, arguments = expected
    assert call is not None and call[:2] == (exp_source, exp_tool)
    if exp_tool == "graphql":
        actual_query = call[2]["query"]
        assert actual_query == _OT_QUERY[query] if query in _OT_QUERY else query in actual_query
        assert call[2]["variables"] == arguments
    else:
        assert call[2] == arguments


@pytest.mark.parametrize("operation", ["retrieve_approved_indications", "proposed_new_operation"])
def test_unsupported_operation_is_rejected_before_retrieval(monkeypatch, operation):
    monkeypatch.setattr("plan_execution.target_inventory", lambda upstream: pytest.fail("no candidate lookup"))
    with pytest.raises(ValueError, match="no executable binding"):
        _dispatch(monkeypatch, operation, ["europe_pmc"])


def test_runtime_prompt_renders_each_field_list_from_its_own_registry_metadata(monkeypatch):
    import execution_capabilities as capabilities
    monkeypatch.setattr(capabilities, "NUMERIC_FILTER_FIELDS", ("overall_association_score", "association_score"))
    monkeypatch.setattr(capabilities, "RANKING_METRICS", ("overall_association_score", "known_drug_count"))
    prompt = capabilities.runtime_contract_prompt()
    assert "Numeric fields are overall_association_score and association_score. " in prompt
    assert "ranking with metrics overall_association_score and known_drug_count. " in prompt


def test_ranking_filter_and_review_metric_rules_stay_distinct():
    assert {*registry.RANKING_METRICS, *registry.NUMERIC_FILTER_FIELDS, *registry.BOOLEAN_FILTER_FIELDS} <= set(
        registry.METRIC_REQUIREMENTS)
    validate_numeric_filters({"all": [{"field": registry.POCKET_EVIDENCE_FIELD, "operator": "is_true", "value": True}]})
    for metric in [registry.POCKET_EVIDENCE_FIELD, "clinical_phase"]:
        assert metric not in registry.RANKING_METRICS
        payload = _valid_payload()
        payload["plan_steps"][5]["ranking"]["primary_metric"] = metric
        plan = QueryManifestV2.model_validate(payload)
        assert any("executable ranking metrics" in f["problem"] for f in runtime_findings(plan))
    # Plan-time review knows clinical_phase (-> clinical_stage_evidence): it reports a missing upstream
    # metric, not an unknown one, although the executor cannot rank by it.
    assert registry.METRIC_REQUIREMENTS["clinical_phase"] == "clinical_stage_evidence"
    assert [f.rule_id for f in evaluate_operation_rules(plan).blocking_findings] == [
        "analysis_metric_requires_available_evidence"]


def test_diagnosis_quotes_a_missing_operation_contract_from_the_registry(tmp_path):
    report = {"attempts": [{"candidate_plan": {"plan_steps": [], "entities": []},
                            "semantic_acceptance": {"passed": False, "missing_operations": ["discover_targets"]}}]}
    (tmp_path / "planner.report.json").write_text(json.dumps(report), encoding="utf-8")
    materials, _ = diagnosis.build_materials(
        {"question": "Q", "run_id": "r", "status": "blocked_at_planner"}, tmp_path)
    quotes = {quote["id"]: quote for quote in materials["excerpts"]}
    for quote_id, marker in [("O:discover_targets", '"discover_targets": "'),
                             ("C:discover_targets", '"discover_targets": {"requires_all"')]:
        quote = quotes[quote_id]
        path = diagnosis.ROOT / quote["path"]
        assert quote["path"] == "operation_registry.py" and "limitation" not in quote
        assert quote["sha256"] == run_records.digest(path)
        low, high = quote["lines"]
        assert quote["text"] == "\n".join(path.read_text(encoding="utf-8").splitlines()[low - 1:high])
        assert quote["text"].lstrip().startswith(marker)

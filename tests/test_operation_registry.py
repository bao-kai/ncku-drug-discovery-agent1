"""operation_registry is the one home of the plan-operation vocabulary; consumers derive from it."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import compact_error_diagnosis as diagnosis
import diagnosis_stream as stream
import operation_registry as registry
from execution_capabilities import runtime_findings
from operation_rules import evaluate_operation_rules
from plan_execution import PlanExecutor
from schemas import QueryManifestV2
from target_evidence_inventory import validate_numeric_filters
from test_natural_language_planner import _valid_payload

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_MODULES = ["execution_capabilities.py", "operation_rules.py", "plan_requirements.py",
                   "compact_error_diagnosis.py", "plan_execution.py", "target_evidence_inventory.py",
                   "natural_language_planner.py", "staged_planner.py"]
EXECUTABLE = sorted(registry.EXECUTABLE_SOURCES)
SOURCE_TOOL = {"open_targets": "graphql", "chembl": "get_targets_by_accession",
               "clinicaltrials_gov": "search_clinical_trials", "europe_pmc": "search_publications"}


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


def test_every_executable_entry_has_a_handler_and_every_handler_an_entry():
    used = {registry.OPERATION_TABLE[op].executor_handler for op in EXECUTABLE}
    assert used == set(PlanExecutor.HANDLERS)


def test_every_operation_has_one_planner_group():
    grouped = [op for ops in registry.OPERATION_GROUPS.values() for op in ops]
    assert sorted(grouped) == registry.STANDARD_OPERATION_CATALOG
    assert registry.COMPACT_BOUNDARY_OPERATIONS <= set(registry.OPERATION_TABLE)


class _Stop(Exception):
    pass


def _dispatch(monkeypatch, operation, sources):
    """Run one step with every source call intercepted; returns (source, tool) calls in order."""
    calls = []

    def fake_call(self, step, source, tool, args, fn):
        calls.append((source, tool))
        self.report["calls"].append({})
        if tool == "graphql" and "proteinIds" in args["query"]:  # ChEMBL path maps proteins first
            return {"target": {"id": args["variables"]["id"],
                               "proteinIds": [{"id": "P00001", "source": "uniprot_swissprot"}]}}, "ot:1"
        raise _Stop

    monkeypatch.setattr(PlanExecutor, "_call", fake_call)
    executor = PlanExecutor()
    executor.report = {"calls": [], "uniprot_targets": []}
    disease = SimpleNamespace(entity_ref="d", entity_type="disease", mention="pancreatic cancer",
                              entity_id=None, canonical_name=None, search_candidates=[])
    target = SimpleNamespace(entity_ref="t", entity_type="target", mention="KRAS",
                             entity_id=None, canonical_name=None, search_candidates=[])
    entry = registry.OPERATION_TABLE.get(operation)
    handler = entry.executor_handler if entry is not None else None
    entities = [disease] if handler in {"resolve", "discover_targets"} else [disease, target]
    upstream = [] if handler == "resolve" else [{"entities": [
        {"entity_ref": "d", "entity_type": "disease", "id": "EFO_1", "name": "pancreatic cancer"},
        {"entity_ref": "t", "entity_type": "target", "id": "ENSG1", "name": "KRAS"}]}]
    step = SimpleNamespace(step_id="s1", operation=operation, sources=sources, filters={}, aggregation=None,
                           ranking=SimpleNamespace(primary_metric="overall_association_score", secondary_metrics=[],
                                                   direction="descending"))
    if operation == "filter_targets":
        step.filters = {"all": [{"field": "overall_association_score", "operator": "gt", "value": 0.5}]}
    if operation == "retrieve_normal_tissue_expression":
        step.ranking = None
    try:
        result = executor._execute_step(step, entities, upstream)
    except _Stop:
        result = None
    return calls, result


@pytest.mark.parametrize("operation,source", [(op, source) for op in EXECUTABLE
                                              for source in sorted(registry.EXECUTABLE_SOURCES[op])])
def test_each_bound_source_is_actually_called(monkeypatch, operation, source):
    calls, _ = _dispatch(monkeypatch, operation, [source])
    assert (source, SOURCE_TOOL[source]) in calls


@pytest.mark.parametrize("operation", [op for op in EXECUTABLE if not registry.EXECUTABLE_SOURCES[op]])
def test_analysis_handlers_call_no_source(monkeypatch, operation):
    calls, result = _dispatch(monkeypatch, operation, [])
    assert calls == [] and result is not None


@pytest.mark.parametrize("operation", ["retrieve_approved_indications", "proposed_new_operation"])
def test_unsupported_operation_is_rejected_before_retrieval(monkeypatch, operation):
    monkeypatch.setattr("plan_execution.target_inventory", lambda upstream: pytest.fail("no candidate lookup"))
    with pytest.raises(ValueError, match="no executable binding"):
        _dispatch(monkeypatch, operation, ["europe_pmc"])


def test_ranking_filter_and_review_metric_rules_stay_distinct():
    assert registry.RANKING_METRICS | registry.NUMERIC_FILTER_FIELDS | registry.BOOLEAN_FILTER_FIELDS <= set(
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
        assert quote["sha256"] == stream.digest(path)
        low, high = quote["lines"]
        assert quote["text"] == "\n".join(path.read_text(encoding="utf-8").splitlines()[low - 1:high])
        assert quote["text"].lstrip().startswith(marker)

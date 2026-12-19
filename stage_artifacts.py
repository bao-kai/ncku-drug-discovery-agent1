"""Typed stage artifacts and their one load / save / version gate.

Artifacts: ExecutionReport (`execution.json`, `*.followup.execution.json`), OrganizationReport (`organization.json`),
RunSummary (`summary.json`, the Agent 1 -> Agent 2 handoff entry), Agent2Report (Agent 2 `run_*/report.json`).
Writers build JSON documents (dicts): execution/organization are cited by file + JSON Pointer and compared raw by
Agent2MaterialReader. save_* validates the document against the current model, then writes it unchanged.
load_* applies the version gate and returns the typed model; `.document()` = the saved JSON values.
Strict types (no coercion; int/float kept apart), absent keys stay absent -> same_json(load(p).document(), raw).
Versions: CURRENT per artifact; a prior version loads only through its explicit `PRIOR` adapter;
anything else -> ArtifactVersionError naming file, found and supported versions. Imports only leaf utilities.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, ClassVar, Literal, Union

from pydantic import BaseModel, ConfigDict, PrivateAttr, ValidationInfo, model_validator

from run_records import same_json

Number = Union[int, float]  # strict union keeps the saved type; strict `float` would turn 2 into 2.0
UNVERSIONED = '0'  # label of a document written before its artifact carried schema_version


class ArtifactVersionError(ValueError):
    """Saved artifact outside the supported versions (current + explicit prior adapters)."""


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')


class _Envelope(_Model):
    model_config = ConfigDict(extra='allow')  # source/fixture annotations on an envelope are kept, not checked


class _Artifact(_Model):
    KIND: ClassVar[str]
    CURRENT: ClassVar[str] = '1.0'
    # Prior version -> adapter(raw, source) returning the document to validate; may raise ArtifactVersionError.
    PRIOR: ClassVar[dict[Any, Callable[[dict, str], dict]]] = {}
    REQUIRED: ClassVar[frozenset[str]] = frozenset()  # current-version keys a prior version may lack
    PRIOR_ONLY: ClassVar[frozenset[str]] = frozenset()  # prior-generation keys, never written by the current writer
    _source_version: str = PrivateAttr(default='1.0')

    @model_validator(mode='after')
    def _version_shape(self, info: ValidationInfo):
        if (info.context or {}).get('version', self.CURRENT) != self.CURRENT:
            return self
        present = self.model_fields_set | set(self.model_extra or {})
        missing, prior = sorted(self.REQUIRED - present), sorted(self.PRIOR_ONLY & present)
        if missing or prior:
            raise ValueError(f'{self.KIND} {self.CURRENT}: missing {missing}; prior-generation keys {prior}')
        return self

    @property
    def source_version(self) -> str:
        return self._source_version

    def document(self) -> dict:
        return self.model_dump(mode='python', exclude_unset=True)


def _validate(cls, raw, source):
    if not isinstance(raw, dict):
        raise ArtifactVersionError(f'{source}: {cls.KIND} must be a JSON object')
    found = raw.get('schema_version')
    if isinstance(found, str) and found == cls.CURRENT:
        label, document = found, raw
    elif isinstance(found, (str, type(None))) and found in cls.PRIOR:
        label, document = found or UNVERSIONED, cls.PRIOR[found](raw, source)
    else:
        prior = sorted(UNVERSIONED if v is None else v for v in cls.PRIOR)
        raise ArtifactVersionError(f'{source}: {cls.KIND} schema_version {found!r} is not supported '
                                   f'(current {cls.CURRENT!r}; prior via adapter: {prior or "none"})')
    model = cls.model_validate(document, context={'version': label})
    model._source_version = label
    return model


def _load(cls, path):
    path = Path(path)
    return _validate(cls, json.loads(path.read_text(encoding='utf-8')), str(path))


def _save(cls, document, path, encoding='utf-8'):
    document = document.document() if isinstance(document, BaseModel) else document
    if not isinstance(document, dict) or not same_json(document.get('schema_version'), cls.CURRENT):
        raise ArtifactVersionError(f'{path}: a new {cls.KIND} must be written as schema_version {cls.CURRENT!r}')
    cls.model_validate(document, context={'version': cls.CURRENT})
    Path(path).write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding=encoding)
    return document


def _unchanged(raw, source):
    return raw


# --- Execution report: PlanExecutor.run, automatic_followup.execute_followups (augmented copy) ---

class ExecutionCall(_Envelope):
    call_id: str
    source: str
    tool: str
    arguments: dict[str, Any]
    status: str
    step_id: str | None = None  # absent on UniProt identity calls
    started_at: str | None = None
    finished_at: str | None = None
    raw_response: Any = None
    source_url: str | None = None
    error: str | None = None
    http_attempts: list[Any] | None = None
    http_request_attempt_count: int | None = None
    followup_round: int | None = None
    origin_flags: list[Any] | None = None
    origin_locators: list[Any] | None = None

    @model_validator(mode='after')
    def _cited_url(self):
        # Native records cite their call's source_url; the earliest (2026-11-08) writer could omit it.
        if self.status == 'success' and self.source_url is None:
            raise ValueError(f'Execution call {self.call_id} succeeded without source_url (pre-provenance writer)')
        return self


class ExecutionStep(_Envelope):
    step_id: str
    status: str
    operation: str | None = None
    depends_on: list[str] | None = None
    output_names: list[str] | None = None
    started_at: str | None = None
    finished_at: str | None = None
    result: Any = None
    error: str | None = None


class ExecutionReport(_Artifact):
    """'1.0' since PlanExecutor's first version. Earlier 1.0 writers omitted started_at/preflight_issues/scope ->
    optional. Top-level extras allowed: fixtures and replays annotate saved executions (fixture_origin, ...)."""
    model_config = ConfigDict(extra='allow')
    KIND: ClassVar[str] = 'execution report'
    schema_version: Literal['1.0']
    run_id: str
    manifest: dict[str, Any]
    status: Literal['running', 'not_executable', 'completed', 'incomplete']
    calls: list[ExecutionCall]
    steps: list[ExecutionStep]
    started_at: str | None = None
    finished_at: str | None = None
    preflight_issues: list[str] | None = None
    requirement_findings: list[dict[str, Any]] | None = None
    scope: str | None = None
    research_clarification: dict[str, Any] | None = None
    human_confirmed_context: dict[str, Any] | None = None
    uniprot_targets: list[dict[str, Any]] | None = None
    uniprot_calls: list[ExecutionCall] | None = None
    entity_resolution_attempts: list[dict[str, Any]] | None = None

    @model_validator(mode='after')
    def _question(self):
        if not isinstance(self.manifest.get('original_question'), str) or not self.run_id:
            raise ValueError('Expected a saved PlanExecutor report: manifest.original_question and run_id')
        return self


def check_execution(document) -> ExecutionReport:
    """Version gate + shape of an in-memory execution document (saved or just built)."""
    return _validate(ExecutionReport, document, 'execution')


def load_execution(path) -> ExecutionReport:
    return _load(ExecutionReport, path)


def save_execution(document, path):
    return _save(ExecutionReport, document, path)


# --- Organization report: execution_organization.organize_execution / finish_followup ---

class MaterialDelivery(_Model):
    """execution_organization.native_material_delivery; summary and organization carry the same entry."""
    producer: Literal['python']
    source_run_id: str
    basic_records: list[dict[str, Any]] | None = None  # absent in deliveries before 2026-11-29 (reader recomputes)
    basic_record_group_scopes: dict[str, Any]
    preparation_file: str
    source_records_pointer: str
    source_context_pointer: str
    source_collections_pointer: str
    source_record_count: int
    execution_file: str | None
    scope: str


class OrganizationReport(_Artifact):
    """'1.0' from 2026-12-20; unversioned = prior generations (fields added over time, `initial_*` re-organization
    keys) -> read through the identity adapter, never written."""
    KIND: ClassVar[str] = 'organization report'
    PRIOR = {None: _unchanged}
    REQUIRED = frozenset({
        'schema_version', 'research_question', 'prepared_input_file', 'source_execution_file', 'source_integrity',
        'execution_status', 'groups', 'source_collections', 'execution_calls', 'execution_coverage', 'limitations',
        'material_delivery', 'target_selection_results', 'target_identity_inventory', 'assessed_filters',
        'plan_material_status', 'material_requirements'})
    PRIOR_ONLY = frozenset({'initial_groups', 'initial_prepared_input_file', 'initial_source_execution_file'})
    schema_version: Literal['1.0'] | None = None
    source_run_id: str
    status: Literal['running', 'references_validated', 'incomplete', 'no_material']
    research_question: str | None = None
    prepared_input_file: str | None = None
    source_execution_file: str | None = None
    source_integrity: dict[str, Any] | None = None
    execution_status: str | None = None
    groups: list[dict[str, Any]] | None = None
    source_collections: list[dict[str, Any]] | None = None
    execution_calls: list[dict[str, Any]] | None = None
    execution_coverage: list[dict[str, Any]] | None = None
    limitations: list[str] | None = None
    material_delivery: MaterialDelivery | None = None
    target_selection_results: list[dict[str, Any]] | None = None
    target_identity_inventory: list[dict[str, Any]] | None = None
    assessed_filters: list[dict[str, Any]] | None = None
    plan_material_status: list[dict[str, Any]] | None = None
    material_requirements: dict[str, Any] | None = None
    initial_coverage_decisions: list[dict[str, Any]] | None = None
    followup: dict[str, Any] | None = None
    supplements: list[dict[str, Any]] | None = None
    planned_material_gaps: dict[str, Any] | None = None
    gap_availability: Any = None
    initial_groups: list[dict[str, Any]] | None = None
    initial_prepared_input_file: str | None = None
    initial_source_execution_file: str | None = None


def load_organization(path) -> OrganizationReport:
    return _load(OrganizationReport, path)


def save_organization(document, path):
    return _save(OrganizationReport, document, path)


# --- Run summary: agent1_workflow._run_query, patched by run_query on error ---

class PlannerStage(_Model):
    status: str
    execution_checked: bool
    calls: int
    elapsed_seconds: Number | None


class ExecutionStage(_Model):
    status: str
    calls: int
    uniprot_calls: int | None = None  # absent before UniProt identity lookups (2026-11-25)
    elapsed_seconds: Number


class OrganizationStage(_Model):
    status: str
    groups: int
    elapsed_seconds: Number
    followup: dict[str, Any]


class SummaryStages(_Model):
    planner: PlannerStage | None = None
    execution: ExecutionStage | None = None
    organization: OrganizationStage | None = None


class SummaryDelivery(_Model):
    execution_file: str
    analysis_step_ids: list[str]
    scope: str
    organization_file: str | None = None
    material_delivery: MaterialDelivery | None = None
    answer_file: str | None = None


def _prior_summary(raw, source):
    if not isinstance(raw.get('run_id'), str):
        raise ArtifactVersionError(f'{source}: unversioned run summary without run_id predates the linked-run '
                                   'handoff; it cannot be loaded as a linked run')
    return raw


class RunSummary(_Artifact):
    """'1.0' from 2026-12-20; unversioned with run_id = same shape (identity adapter); without run_id = rejected."""
    KIND: ClassVar[str] = 'run summary'
    PRIOR = {None: _prior_summary}
    REQUIRED = frozenset({'schema_version', 'output_dir', 'elapsed_seconds', 'stages'})
    schema_version: Literal['1.0'] | None = None
    run_id: str
    question: str
    status: Literal['running', 'blocked_at_planner', 'blocked_at_execution', 'references_validated', 'incomplete',
                    'no_material', 'workflow_error']
    output_dir: str | None = None
    elapsed_seconds: Number | None = None
    stages: SummaryStages | None = None
    research_clarification: dict[str, Any] | None = None
    scope_basis: Literal['explicit_user_scope_confirmation'] | None = None
    requirement_findings: list[dict[str, Any]] | None = None
    delivery: SummaryDelivery | None = None
    original_error: dict[str, Any] | None = None
    diagnosis: dict[str, Any] | None = None


def load_summary(path) -> RunSummary:
    return _load(RunSummary, path)


def save_summary(document, path):
    return _save(RunSummary, document, path)


# --- Agent 2 report: agent2_workflow.Agent2EvidenceWorkflow.run ---

class Agent2Report(_Artifact):
    """'1.0' from 2026-12-20; unversioned = same shape, older runs lack material_context_file / subject_catalog."""
    KIND: ClassVar[str] = 'Agent 2 report'
    PRIOR = {None: _unchanged}
    REQUIRED = frozenset({'schema_version', 'material_context_file', 'subject_catalog'})
    schema_version: Literal['1.0'] | None = None
    status: Literal['completed_selected_scope', 'incomplete']
    source_run_id: str
    original_question: str
    input_hash: str
    scope: dict[str, Any]
    material_status: dict[str, Any]
    material_delivery: dict[str, Any]
    material_context_file: str | None = None
    ledger: dict[str, Any]
    card_states: dict[str, Any]
    root: dict[str, Any] | None
    graph: dict[str, Any]
    source_references: dict[str, Any]
    subject_catalog: dict[str, Any] | None = None
    source_identifier_links: Any
    independent_study_count: None
    readback_outcomes: list[Any]
    pending_readbacks: list[Any]
    evidence_requests: list[Any]
    calls: list[dict[str, Any]]
    model_invocations: int
    reused_cards: list[str]
    level_capacity_progress: list[dict[str, Any]]
    error: dict[str, Any] | None
    coverage_note: str
    scientific_acceptance: str
    hosted_capacity_verified: bool
    artifacts: str


def load_agent2_report(path) -> Agent2Report:
    return _load(Agent2Report, path)


def save_agent2_report(document, path):
    return _save(Agent2Report, document, path, encoding='utf8')


# --- Linked run: summary.json is the entry point of the Agent 1 -> Agent 2 handoff ---

@dataclass(frozen=True)
class LinkedRun:
    """summary.json resolved to its effective (execution, preparation) pair; identity and pairing checked.

    Native values of the preparation are checked by the consumer against a recompute (Agent2MaterialReader);
    here: versions, run ids, question, question context, file pairing, follow-up execution = append-only extension.
    """
    summary_path: Path
    summary: RunSummary
    organization_path: str | None
    organization: OrganizationReport | None
    material_delivery: dict  # as saved: the summary's entry, else the organization's; {} when none
    execution_path: str | None  # effective: the follow-up execution when one was delivered
    execution: dict  # validated document of execution_path; {} when it is not saved
    preparation_path: str | None


def _same_file(a, b):
    return a is not None and b is not None and Path(a).resolve() == Path(b).resolve()


def _extends(base, augmented):
    """Follow-up execution = original + appended calls/steps; every original value unchanged."""
    n, m = len(base['calls']), len(base['steps'])
    rest = lambda e: {k: v for k, v in e.items() if k not in ('calls', 'steps', 'status')}
    return (same_json(augmented['calls'][:n], base['calls']) and same_json(augmented['steps'][:m], base['steps'])
            and same_json(rest(augmented), rest(base)))


def load_linked_run(summary_path) -> LinkedRun:
    path = Path(summary_path).resolve()
    summary = load_summary(path)
    run_id, delivery = summary.run_id, summary.delivery
    saved = summary.document().get('delivery', {})
    organization_path = delivery.organization_file if delivery else None
    if not organization_path and path.with_name('organization.json').is_file():
        organization_path = path.with_name('organization.json')
    organization = None
    if organization_path and Path(organization_path).is_file():
        organization_path = str(Path(organization_path).resolve())
        organization = load_organization(organization_path)
        if organization.source_run_id != run_id:
            raise ValueError('Linked run organization belongs to a different run')
        if organization.research_question is not None and organization.research_question != summary.question:
            raise ValueError('Linked run organization question differs from the summary question')
    else:
        organization_path = None
    material_delivery = saved.get('material_delivery') or (
        organization.document().get('material_delivery') if organization else None) or {}
    if material_delivery and material_delivery.get('source_run_id') != run_id:
        raise ValueError('Linked run material delivery belongs to a different run')
    original = delivery.execution_file if delivery else None
    followup = (organization.followup or {}) if organization else {}
    followup_execution = followup.get('execution_file')
    if organization is not None:
        # Prior organizers named the follow-up execution as their source; current ones name the original.
        sources = [original] + ([followup_execution] if organization.source_version != organization.CURRENT else [])
        if organization.source_execution_file and original and not any(
                _same_file(organization.source_execution_file, s) for s in sources):
            raise ValueError('Linked run organization names a different source execution')
        expected = ((followup_execution, followup.get('prepared_input_file')) if followup_execution
                    else (original, organization.prepared_input_file))
        for got, want, label in zip((material_delivery.get('execution_file'), material_delivery.get('preparation_file')),
                                    expected, ('execution', 'preparation')):
            if got is not None and not _same_file(got, want):
                raise ValueError(f'Linked run material delivery {label} file is not the effective '
                                 f'{"follow-up" if followup_execution else "original"} {label}')
    execution_path = material_delivery.get('execution_file') or original
    execution = {}
    if execution_path and Path(execution_path).is_file():
        execution_path = str(Path(execution_path).resolve())
        execution = load_execution(execution_path).document()
        if execution['run_id'] != run_id:
            raise ValueError('Linked run execution belongs to a different run')
        if execution['manifest']['original_question'] != summary.question:
            raise ValueError('Linked run execution question differs from the summary question')
        if not same_json(summary.research_clarification, execution.get('research_clarification')):
            raise ValueError('Linked run research clarification differs between summary and execution')
        hcc = execution.get('human_confirmed_context')
        if summary.scope_basis != (hcc or {}).get('approval_basis') or (summary.scope_basis is None) != (hcc is None):
            raise ValueError('Linked run human-confirmed scope differs between summary and execution')
        if followup_execution and _same_file(execution_path, followup_execution) and original and Path(original).is_file():
            if not _extends(load_execution(original).document(), execution):
                raise ValueError('Linked run follow-up execution does not preserve the original execution values')
    preparation_path = material_delivery.get('preparation_file') or (
        organization.prepared_input_file if organization else None)
    return LinkedRun(summary_path=path, summary=summary, organization_path=organization_path,
                     organization=organization, material_delivery=material_delivery,
                     execution_path=execution_path, execution=execution, preparation_path=preparation_path)

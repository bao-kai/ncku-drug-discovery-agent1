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
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, ClassVar, Literal, Union

from pydantic import BaseModel, ConfigDict, PrivateAttr, ValidationError, ValidationInfo, model_validator

from run_records import same_json

Number = Union[int, float]  # strict union keeps the saved type; strict `float` would turn 2 into 2.0
UNVERSIONED = '0'  # label of a document written before its artifact carried schema_version


class ArtifactVersionError(ValueError):
    """Saved artifact outside the supported versions (current + explicit prior adapters)."""


class _Model(BaseModel):
    """Fields optional only for prior versions are pinned for the current one (validation context `current`,
    default True; nested models see the artifact's context)."""
    model_config = ConfigDict(strict=True, extra='forbid')
    REQUIRED: ClassVar[frozenset[str]] = frozenset()  # current version: present and not null; a prior may lack them
    PRIOR_ONLY: ClassVar[frozenset[str]] = frozenset()  # prior-generation keys, never written by the current writer
    # Current version: present keys that may hold null; every other present key must not. None = nulls unchecked.
    NULLABLE: ClassVar[frozenset[str] | None] = None

    @model_validator(mode='after')
    def _current_shape(self, info: ValidationInfo):
        if not (info.context or {}).get('current', True):
            return self
        present = self.model_fields_set | set(self.model_extra or {})
        checked = present if self.NULLABLE is not None else present & self.REQUIRED
        nulls = sorted(k for k in checked - (self.NULLABLE or frozenset()) if getattr(self, k) is None)
        missing, prior = sorted(self.REQUIRED - present), sorted(self.PRIOR_ONLY & present)
        if missing or nulls or prior:
            raise ValueError(f'{getattr(self, "KIND", type(self).__name__)} current version: missing {missing}; '
                             f'null {nulls}; prior-generation keys {prior}')
        return self


class _Envelope(_Model):
    model_config = ConfigDict(extra='allow')  # source/fixture annotations on an envelope are kept, not checked


class _Artifact(_Model):
    KIND: ClassVar[str]
    CURRENT: ClassVar[str] = '1.0'
    # Prior version -> adapter(raw, source) returning the document to validate; may raise ArtifactVersionError.
    # Key None = schema_version key absent (UNVERSIONED); an explicit null or other value is no prior version.
    PRIOR: ClassVar[dict[str | None, Callable[[dict, str], dict]]] = {}
    _source_version: str = PrivateAttr(default='1.0')

    @property
    def source_version(self) -> str:
        return self._source_version

    def document(self) -> dict:
        return self.model_dump(mode='python', exclude_unset=True)


def _validate(cls, raw, source):
    if not isinstance(raw, dict):
        raise ArtifactVersionError(f'{source}: {cls.KIND} must be a JSON object')
    if 'schema_version' not in raw:  # only key absence means unversioned; an explicit null is no version
        label, adapter = UNVERSIONED, cls.PRIOR.get(None)
    else:
        found = raw['schema_version']
        label = found if isinstance(found, str) else None
        adapter = _unchanged if label == cls.CURRENT else cls.PRIOR.get(label) if label else None
    if adapter is None:
        prior = sorted(f'{UNVERSIONED} (key absent)' if v is None else v for v in cls.PRIOR)
        raise ArtifactVersionError(f'{source}: {cls.KIND} schema_version {raw.get("schema_version", "<absent>")!r} '
                                   f'is not supported (current {cls.CURRENT!r}; prior via adapter: {prior or "none"})')
    current = label == cls.CURRENT
    try:
        model = cls.model_validate(adapter(raw, source), context={'current': current})
    except ValidationError as exc:
        if current:
            raise
        raise ArtifactVersionError(f'{source}: prior {cls.KIND} version {label!r} has a shape its adapter does not '
                                   f'support (current {cls.CURRENT!r}): {exc}') from exc
    model._source_version = label
    return model


def _load(cls, path):
    return _validate(cls, json.loads(Path(path).read_bytes().decode('utf-8')), str(path))


def _encoded(cls, document, path):
    """(document, JSON text) of a document checked as the current version."""
    document = document.document() if isinstance(document, BaseModel) else document
    if not isinstance(document, dict) or not same_json(document.get('schema_version'), cls.CURRENT):
        raise ArtifactVersionError(f'{path}: a new {cls.KIND} must be written as schema_version {cls.CURRENT!r}')
    cls.model_validate(document, context={'current': True})
    return document, json.dumps(document, ensure_ascii=False, indent=2)


def _save(cls, document, path, encoding='utf-8'):
    document, text = _encoded(cls, document, path)
    Path(path).write_text(text, encoding=encoding)
    return document


def _unchanged(raw, source):
    return raw


def _anchored(path, directory):
    """Absolute path of a link an artifact saved in `directory` names; never resolved against this process's cwd.
    An absolute link stays as recorded (no symlink/junction resolution). The only relative links any writer recorded
    (pre-1.0 organization `prepared_input_file` under a relative output path, relative to the writer's cwd) name a
    file beside their artifact -> the file of that name in `directory`, whatever cwd or junction the writer used."""
    if path is None:
        return None
    path = Path(path)
    return str(path) if path.is_absolute() else str(Path(directory) / path.name)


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
    """execution_organization.native_material_delivery; summary and organization each carry one (a retry can leave
    them different; load_linked_run picks as 6206aad did)."""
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
    NULLABLE = frozenset({'execution_file'})  # organization run without a saved execution path


class OrganizationReport(_Artifact):
    """'1.0' from 2026-12-20; unversioned = prior generations (fields added over time, `initial_*` re-organization
    keys) -> read through the identity adapter; written only by a retry that continues a legacy run (save_organization)."""
    KIND: ClassVar[str] = 'organization report'
    PRIOR = {None: _unchanged}
    REQUIRED = frozenset({
        'schema_version', 'research_question', 'prepared_input_file', 'source_execution_file', 'source_integrity',
        'execution_status', 'groups', 'source_collections', 'execution_calls', 'execution_coverage', 'limitations',
        'material_delivery', 'target_selection_results', 'target_identity_inventory', 'assessed_filters',
        'plan_material_status', 'material_requirements'})
    PRIOR_ONLY = frozenset({'initial_groups', 'initial_prepared_input_file', 'initial_source_execution_file'})
    NULLABLE = frozenset({'source_execution_file'})  # organize_execution without execution_path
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


def upgrade_organization(report):
    """Once, before a finish_followup retry writes anything: an unversioned report (checkpoint saved before 1.0) that
    validates as 1.0 becomes current in place; any other stays legacy for the whole retry (as main wrote it)."""
    if 'schema_version' not in report:
        candidate = dict(report, schema_version=OrganizationReport.CURRENT)
        try:
            OrganizationReport.model_validate(candidate, context={'current': True})
        except ValidationError:
            return report
        report['schema_version'] = OrganizationReport.CURRENT
    return report


def load_organization(path) -> OrganizationReport:
    return _load(OrganizationReport, path)


def save_organization(document, path):
    """Current report as 1.0. Unversioned (legacy run continued by a retry, see upgrade_organization): must be a
    loadable prior shape; written unversioned, as main did."""
    document = document.document() if isinstance(document, BaseModel) else document
    if isinstance(document, dict) and 'schema_version' not in document:  # only an absent key is the prior version
        _validate(OrganizationReport, document, str(path))
        Path(path).write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding='utf-8')
        return document
    return _save(OrganizationReport, document, path)


# --- Run summary: agent1_workflow._run_query, patched by run_query on error ---

class PlannerStage(_Model):
    NULLABLE = frozenset()  # null only in prior summaries; current = planner report total_duration_seconds (float)
    status: str
    execution_checked: bool
    calls: int
    elapsed_seconds: Number | None


class ExecutionStage(_Model):
    REQUIRED = frozenset({'uniprot_calls'})  # absent before UniProt identity lookups (2026-11-25)
    NULLABLE = frozenset()
    status: str
    calls: int
    uniprot_calls: int | None = None
    elapsed_seconds: Number


class OrganizationStage(_Model):
    NULLABLE = frozenset()
    status: str
    groups: int
    elapsed_seconds: Number
    followup: dict[str, Any]


class SummaryStages(_Model):
    NULLABLE = frozenset()
    planner: PlannerStage | None = None
    execution: ExecutionStage | None = None
    organization: OrganizationStage | None = None


class SummaryDelivery(_Model):
    REQUIRED = frozenset({'execution_file', 'analysis_step_ids', 'scope'})  # main's sparse test summary lacks them
    NULLABLE = frozenset()
    execution_file: str | None = None
    analysis_step_ids: list[str] | None = None
    scope: str | None = None
    organization_file: str | None = None
    material_delivery: MaterialDelivery | None = None
    answer_file: str | None = None


def _prior_summary(raw, source):
    if not isinstance(raw.get('run_id'), str):
        raise ArtifactVersionError(f'{source}: unversioned run summary without run_id predates the linked-run '
                                   'handoff; it cannot be loaded as a linked run')
    return raw


class RunSummary(_Artifact):
    """'1.0' from 2026-12-20; unversioned with run_id = same shape, question and delivery details optional (identity
    adapter, as main's Agent2MaterialReader read it); without run_id = rejected."""
    KIND: ClassVar[str] = 'run summary'
    PRIOR = {None: _prior_summary}
    REQUIRED = frozenset({'schema_version', 'question', 'output_dir', 'elapsed_seconds', 'stages'})
    NULLABLE = frozenset()
    schema_version: Literal['1.0'] | None = None
    run_id: str
    question: str | None = None  # unversioned: may be absent -> the execution's question is the run's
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
    """summary.json resolved to the (execution, preparation) pair Agent 2 reads; run identity checked.

    Pair = 6206aad's Agent2MaterialReader rule. Integrity within a run = run/question binding (here: versions, run ids,
    question, question context) + the consumer's recompute of the preparation from the execution (Agent2MaterialReader).
    """
    summary_path: Path
    summary: RunSummary
    organization_path: str | None
    organization: OrganizationReport | None
    material_delivery: dict  # as saved: the summary's entry, else the organization's; {} when none
    execution_path: str | None  # material_delivery.execution_file, else the summary's delivery.execution_file
    execution: dict  # validated document of execution_path; {} when it is not saved
    preparation_path: str | None
    preparation: dict | None  # raw JSON of preparation_path; None when not saved


def _bound(copy, run_id, question, label):
    """Run-scoped human context (HumanResearchClarification / HumanConfirmedEntityContext.for_run) names its run;
    matching summary and execution copies alone do not bind them to this run."""
    if copy is None:
        return
    if not isinstance(copy, dict) or copy.get('run_id') != run_id:
        raise ValueError(f'Linked run {label} is bound to a different run')
    if question is not None and copy.get('original_question') != question:
        raise ValueError(f'Linked run {label} is bound to a different question')


def _saved(path):
    return os.path.abspath(path) if path and Path(path).is_file() else None


def load_linked_run(summary_path) -> LinkedRun:
    """The pair 6206aad's Agent2MaterialReader read, in every state a writer leaves (retries and hard stops included):
    delivery = summary material_delivery, else the organization's; execution = its execution_file, else the summary's
    delivery.execution_file; preparation = its preparation_file, else organization prepared_input_file. A preparation
    that does not match its execution fails the consumer's recompute, as on main."""
    path = Path(summary_path).resolve()  # as 6206aad: a summary opened through a link finds its real siblings
    summary = _load(RunSummary, path)
    run_id, question = summary.run_id, summary.question  # question: None only in unversioned summaries
    # Planner (run_with_report) plans question.strip(): execution and organization carry the trimmed question.
    run_question = None if question is None else question.strip()
    _bound(summary.research_clarification, run_id, question, 'summary research clarification')
    saved = summary.document().get('delivery') or {}
    # Every path is anchored on the directory of the artifact that names it, never on this process's cwd.
    at_summary = lambda p: _anchored(p, path.parent)
    organization_path = _saved(at_summary(saved.get('organization_file')) or path.with_name('organization.json'))
    organization = _load(OrganizationReport, organization_path) if organization_path else None
    at_organization = lambda p: _anchored(p, Path(organization_path).parent if organization_path else path.parent)
    if organization is not None and organization.source_run_id != run_id:
        raise ValueError('Linked run organization belongs to a different run')
    organization_delivery = (organization.document().get('material_delivery') if organization else None) or {}
    if saved.get('material_delivery'):
        material_delivery, at_material = saved['material_delivery'], at_summary
    else:
        material_delivery, at_material = organization_delivery, at_organization
    if any(d and d.get('source_run_id') != run_id for d in (material_delivery, organization_delivery)):
        raise ValueError('Linked run material delivery belongs to a different run')
    execution_path = _saved(at_material(material_delivery.get('execution_file')) or at_summary(saved.get('execution_file')))
    execution, asked = {}, run_question
    if execution_path:
        execution = _load(ExecutionReport, execution_path).document()
        if execution['run_id'] != run_id:
            raise ValueError('Linked run execution belongs to a different run')
        asked = execution['manifest']['original_question']
        if run_question is not None and asked != run_question:
            raise ValueError('Linked run execution question differs from the summary question')
        if not same_json(summary.research_clarification, execution.get('research_clarification')):
            raise ValueError('Linked run research clarification differs between summary and execution')
        _bound(execution.get('research_clarification'), run_id, asked, 'execution research clarification')
        hcc = execution.get('human_confirmed_context')
        _bound(hcc, run_id, asked, 'human-confirmed scope')
        if summary.scope_basis != (hcc or {}).get('approval_basis') or (summary.scope_basis is None) != (hcc is None):
            raise ValueError('Linked run human-confirmed scope differs between summary and execution')
    # Summary question, else (unversioned summary) the execution's.
    if organization is not None and None not in (organization.research_question, asked) \
            and organization.research_question != asked:
        raise ValueError('Linked run organization question differs from the run question')
    preparation_path = _saved(at_material(material_delivery.get('preparation_file'))
                              or (at_organization(organization.prepared_input_file) if organization else None))
    preparation = json.loads(Path(preparation_path).read_text(encoding='utf-8')) if preparation_path else None
    return LinkedRun(summary_path=path, summary=summary, organization_path=organization_path,
                     organization=organization, material_delivery=material_delivery,
                     execution_path=execution_path, execution=execution, preparation_path=preparation_path,
                     preparation=preparation)

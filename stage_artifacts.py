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

import hashlib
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


def _parse(cls, data: bytes, source):
    return _validate(cls, json.loads(data.decode('utf-8')), str(source))


def _load(cls, path):
    return _parse(cls, Path(path).read_bytes(), path)


def _sha256(data: bytes):
    return hashlib.sha256(data).hexdigest()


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


class LinkedContent(_Model):
    """SHA256 of the raw bytes of each file an artifact links, computed in the save that publishes the link.
    Summary roles: execution, followup_execution, preparation; organization roles: all four."""
    NULLABLE = frozenset()
    execution: str | None = None  # summary delivery.execution_file / organization source_execution_file
    followup_execution: str | None = None  # summary material_delivery.execution_file when not the base / followup.*
    preparation: str | None = None  # summary material_delivery.preparation_file / organization prepared_input_file
    followup_preparation: str | None = None  # organization followup.prepared_input_file


def _anchored(path, directory):
    """Absolute path of a link an artifact saved in `directory` names; never resolved against this process's cwd.
    Writers link files of their own run directory; a relative link (organize_execution with a relative output path,
    before 2026-12-20) was relative to the writer's cwd: it names the file of that name in `directory` when its
    parent parts are the directory's tail, else `directory / path`."""
    if path is None:
        return None
    path = Path(path)
    if path.is_absolute():
        return str(path)
    parts = [p for p in Path(os.path.normpath(path)).parent.parts if p != os.pardir]  # normpath: '..' only leading
    tail = Path(directory).parts[len(Path(directory).parts) - len(parts):] if parts else ()
    if [os.path.normcase(p) for p in parts] == [os.path.normcase(p) for p in tail]:
        return str(Path(directory) / path.name)
    return str(Path(directory) / path)


def _bound_files(cls, document, path):
    """File identity -> hash the current artifact saved at `path` recorded for the same run; {} when none, or when
    the saved artifact belongs to another run (a new run in that output path starts a new binding)."""
    if not Path(path).is_file():
        return {}
    prior = _load(cls, path)
    if prior.source_version != cls.CURRENT or cls.run_of(prior.document()) != cls.run_of(document):
        return {}
    saved = prior.document()
    recorded = (cls.content_holder(saved) or {}).get('content_sha256') or {}
    return {_identity(p): recorded[role] for role, p in cls.links(saved, Path(path).resolve().parent).items()
            if role in recorded}


def _save_bound(cls, document, path):
    """Binds the document's linked files by content in the save that publishes the links; writers never compute
    hashes. A file the artifact saved at `path` already bound must still hold those bytes, or the bytes its writer
    rewrote through write_bound (recorded in the document): an edit outside the writers fails the save instead of
    being re-bound. Every hash is computed before the write."""
    document = document.document() if isinstance(document, BaseModel) else document
    holder = cls.content_holder(document) if isinstance(document, dict) else None
    if holder is not None:
        bound, attested, hashes = _bound_files(cls, document, path), holder.get('content_sha256') or {}, {}
        for role, p in cls.links(document, Path(path).resolve().parent).items():
            hashes[role] = _sha256(Path(p).read_bytes())
            if _identity(p) in bound and hashes[role] not in (bound[_identity(p)], attested.get(role)):
                raise ValueError(f'{path}: {cls.KIND} {role} file {p} changed since this artifact bound it')
        holder['content_sha256'] = hashes
    return _save(cls, document, path)


def write_bound(owner, role, path, data: str):
    """The organization writer's only way to (re)write a file it links: writes `data` (UTF-8) and records its hash
    for `role` in `owner`, so the next save_organization accepts this rewrite (finish_followup retry) while an edit
    made outside the writer still fails. `owner` is checked first (organization_is_current): nothing is written for a
    report that cannot be saved; a legacy report records no hash."""
    current = organization_is_current(owner)
    encoded = data.encode('utf-8')
    Path(path).write_bytes(encoded)
    if current:
        owner.setdefault('content_sha256', {})[role] = _sha256(encoded)
    return path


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


def save_execution(document, path, *, owner=None, role=None):
    """`owner`, `role`: the organization report that links this execution (follow-up) records its hash (write_bound)."""
    if owner is None:
        return _save(ExecutionReport, document, path)
    document, text = _encoded(ExecutionReport, document, path)
    write_bound(owner, role, path, text)
    return document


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
    NULLABLE = frozenset({'execution_file'})  # organization run without a saved execution path


class OrganizationReport(_Artifact):
    """'1.0' from 2026-12-20; unversioned = prior generations (fields added over time, `initial_*` re-organization
    keys) -> read through the identity adapter, never written."""
    KIND: ClassVar[str] = 'organization report'
    PRIOR = {None: _unchanged}
    REQUIRED = frozenset({
        'schema_version', 'research_question', 'prepared_input_file', 'source_execution_file', 'source_integrity',
        'execution_status', 'groups', 'source_collections', 'execution_calls', 'execution_coverage', 'limitations',
        'material_delivery', 'target_selection_results', 'target_identity_inventory', 'assessed_filters',
        'plan_material_status', 'material_requirements', 'content_sha256'})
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
    content_sha256: LinkedContent | None = None  # each checkpoint binds the files it links (save_organization)

    @staticmethod
    def links(document, directory) -> dict:
        """LinkedContent role -> absolute path (anchored on the report's `directory`) of every execution or
        preparation the report links."""
        followup = document.get('followup') or {}
        links = {'execution': document.get('source_execution_file'), 'preparation': document.get('prepared_input_file'),
                 'followup_execution': followup.get('execution_file'),
                 'followup_preparation': followup.get('prepared_input_file')}
        return {role: _anchored(p, directory) for role, p in links.items() if p}

    @staticmethod
    def content_holder(document):
        return document

    @staticmethod
    def run_of(document):
        return document.get('source_run_id')


def _current_candidate(report):
    return dict(report, schema_version=OrganizationReport.CURRENT, content_sha256=report.get('content_sha256', {}))


def upgrade_organization(report):
    """Before a finish_followup retry writes anything: an unversioned report (checkpoint saved before 1.0) that
    validates as 1.0 becomes current in place; any other stays legacy for the whole retry (as main wrote it)."""
    if 'schema_version' not in report:
        try:
            OrganizationReport.model_validate(_current_candidate(report), context={'current': True})
        except ValidationError:
            return report
        report['schema_version'] = OrganizationReport.CURRENT
    return report


def organization_is_current(report) -> bool:
    """In-memory check before an organization writer writes anything. True: current report (content-bound; must
    validate). False: unversioned (legacy run continued by a retry: written unversioned, no hashes, as main did; must
    be a loadable prior shape). Any other version raises."""
    if 'schema_version' not in report:  # only an absent key is the prior version
        _validate(OrganizationReport, report, 'organization report')
        return False
    if not same_json(report['schema_version'], OrganizationReport.CURRENT):
        raise ArtifactVersionError(f'organization report schema_version {report["schema_version"]!r} cannot be '
                                   f'written (current {OrganizationReport.CURRENT!r})')
    OrganizationReport.model_validate(_current_candidate(report), context={'current': True})  # hashes: next save
    return True


def load_organization(path) -> OrganizationReport:
    return _load(OrganizationReport, path)


def save_organization(document, path):
    """Binds the linked files by content at every checkpoint: a checkpoint read while the summary still binds the
    execution alone stands on its own. A legacy report (organization_is_current False) is written unchanged."""
    document = document.document() if isinstance(document, BaseModel) else document
    if organization_is_current(document):
        return _save_bound(OrganizationReport, document, path)
    Path(path).write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding='utf-8')
    return document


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
    # Main's sparse test summary lacks the first three; content binding is new in 1.0.
    REQUIRED = frozenset({'execution_file', 'analysis_step_ids', 'scope', 'content_sha256'})
    NULLABLE = frozenset()
    execution_file: str | None = None
    analysis_step_ids: list[str] | None = None
    scope: str | None = None
    organization_file: str | None = None
    material_delivery: MaterialDelivery | None = None
    answer_file: str | None = None
    content_sha256: LinkedContent | None = None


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

    @staticmethod
    def links(document, directory) -> dict:
        """LinkedContent role -> absolute path (anchored on the summary's `directory`) of the delivery's base
        execution, follow-up execution and preparation."""
        delivery = document.get('delivery') or {}
        material = delivery.get('material_delivery') or {}
        links = {'execution': _anchored(delivery.get('execution_file'), directory)}
        followup = _anchored(material.get('execution_file'), directory)
        if followup and not _same_file(followup, links['execution']):
            links['followup_execution'] = followup
        links['preparation'] = _anchored(material.get('preparation_file'), directory)
        return {role: p for role, p in links.items() if p}

    @staticmethod
    def content_holder(document):
        return document['delivery'] if isinstance(document.get('delivery'), dict) else None

    @staticmethod
    def run_of(document):
        return document.get('run_id')


def load_summary(path) -> RunSummary:
    return _load(RunSummary, path)


def save_summary(document, path):
    """Binds the delivery's linked files by content: a delivery rewritten after a follow-up gets its new hashes."""
    return _save_bound(RunSummary, document, path)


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
    preparation: dict | None  # raw JSON of preparation_path, parsed from the bytes checked here; None when not saved


class _Snapshot:
    """Each file read once: parsed and hashed from the same bytes, so no edit lands between the two."""

    def __init__(self):
        self._bytes = {}

    def read(self, path):
        key = _identity(path)
        if key not in self._bytes:
            self._bytes[key] = Path(path).read_bytes()
        return self._bytes[key]

    def load(self, cls, path):
        return _parse(cls, self.read(path), path)

    def json(self, path):
        return json.loads(self.read(path).decode('utf-8'))

    def sha256(self, path):
        return _sha256(self.read(path))


def _identity(path):
    return os.path.normcase(os.path.realpath(path))  # Windows: case- and separator-insensitive


def _same_file(a, b):
    return a is not None and b is not None and _identity(a) == _identity(b)


def _extends(base, augmented):
    """Follow-up execution = original + appended calls/steps (automatic_followup.execute_followups); every original
    value unchanged; status changes only by that writer's downgrade: an appended error call -> 'incomplete'."""
    n, m = len(base['calls']), len(base['steps'])
    rest = lambda e: {k: v for k, v in e.items() if k not in ('calls', 'steps', 'status')}
    status = 'incomplete' if any(c.get('status') == 'error' for c in augmented['calls'][n:]) else base['status']
    return (same_json(augmented['calls'][:n], base['calls']) and same_json(augmented['steps'][:m], base['steps'])
            and same_json(rest(augmented), rest(base)) and augmented['status'] == status)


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
    return str(Path(path).resolve()) if path and Path(path).is_file() else None


def _is_followup(path, declared, files):
    """Legacy runs only: follow-up = the organization's followup.execution_file, the writer's file name
    (finish_followup: `*.followup.execution.json`), both by normalized identity, or an appended call's followup_round
    (automatic_followup.execute_followups; no original execution carries one)."""
    if _same_file(path, declared) or _identity(path).endswith(os.path.normcase('.followup.execution.json')):
        return True
    if not _saved(path):
        return False
    try:
        data = files.json(path)
    except ValueError:
        return False  # not an execution: its own load names the error
    calls = data.get('calls') if isinstance(data, dict) else None
    return isinstance(calls, list) and any(isinstance(c, dict) and c.get('followup_round') is not None for c in calls)


def load_linked_run(summary_path) -> LinkedRun:
    """Current summaries: base = delivery.execution_file; every current artifact (summary, organization) must hold
    the content hashes of exactly the files it links, and every effective file must be bound by one of them -> no
    file edited or swapped after its writer bound it passes. Unversioned summaries: best-effort chain (base = the
    original every non-follow-up declaration names) against accidental mismatch, not forgery.
    Either way any other effective execution must extend the saved base. Each file is read once."""
    files = _Snapshot()
    path = Path(summary_path).resolve()
    summary = files.load(RunSummary, path)
    run_id, question = summary.run_id, summary.question  # question: None only in unversioned summaries
    _bound(summary.research_clarification, run_id, question, 'summary research clarification')
    saved = summary.document().get('delivery') or {}
    # Every path is anchored on the directory of the artifact that names it, never on this process's cwd.
    at_summary = lambda p: _anchored(p, path.parent)
    organization_path = _saved(at_summary(saved.get('organization_file')) or path.with_name('organization.json'))
    organization = files.load(OrganizationReport, organization_path) if organization_path else None
    organization_dir = Path(organization_path).parent if organization_path else None
    at_organization = lambda p: _anchored(p, organization_dir)
    if organization is not None and organization.source_run_id != run_id:
        raise ValueError('Linked run organization belongs to a different run')
    # Every saved delivery is checked, not only the one forwarded.
    deliveries = [(d, at) for d, at in ((saved.get('material_delivery'), at_summary),
                  (organization.document().get('material_delivery') if organization else None, at_organization)) if d]
    if any(d.get('source_run_id') != run_id for d, _ in deliveries):
        raise ValueError('Linked run material delivery belongs to a different run')
    material_delivery, at_material = deliveries[0] if deliveries else ({}, at_summary)
    followup = (organization.followup or {}) if organization else {}
    followup_execution = at_organization(followup.get('execution_file'))
    named = at_organization(organization.source_execution_file) if organization else None
    current = summary.source_version == summary.CURRENT
    if current:  # content-bound below: the summary's own execution is the base, nothing inferred
        base = at_summary(saved.get('execution_file'))
        if named and not _same_file(named, base):
            raise ValueError('Linked run organization names a different source execution')
    else:
        # Prior organizers named the follow-up as their source and kept the original as initial_source_execution_file.
        declared = [p for p in (at_summary(saved.get('execution_file')), named,
                                at_organization(organization.initial_source_execution_file) if organization else None)
                    if p and not _is_followup(p, followup_execution, files)]
        if any(not _same_file(p, declared[0]) for p in declared):
            raise ValueError('Linked run declarations name different original executions')
        base = declared[0] if declared else None
    if organization is not None:
        execution_path = followup_execution or base  # the organization's latest execution, not a delivery's
    else:
        execution_path = at_material(material_delivery.get('execution_file')) or base
    # A null delivery link only for an organization run without a saved execution (organize_execution without path).
    unlinked = organization is not None and named is None and not followup_execution
    for d, at in deliveries:
        link = at(d.get('execution_file'))
        if (link is None and not unlinked) or (link is not None and not _same_file(link, execution_path)):
            raise ValueError('Linked run material delivery execution file is not the effective execution')
    execution, unchanged = {}, False
    asked = question
    if _saved(execution_path):
        execution_path = _saved(execution_path)
        execution = files.load(ExecutionReport, execution_path).document()
        if execution['run_id'] != run_id:
            raise ValueError('Linked run execution belongs to a different run')
        asked = execution['manifest']['original_question']
        if question is not None and asked != question:
            raise ValueError('Linked run execution question differs from the summary question')
        if not same_json(summary.research_clarification, execution.get('research_clarification')):
            raise ValueError('Linked run research clarification differs between summary and execution')
        _bound(execution.get('research_clarification'), run_id, asked, 'execution research clarification')
        hcc = execution.get('human_confirmed_context')
        _bound(hcc, run_id, asked, 'human-confirmed scope')
        if summary.scope_basis != (hcc or {}).get('approval_basis') or (summary.scope_basis is None) != (hcc is None):
            raise ValueError('Linked run human-confirmed scope differs between summary and execution')
        if not _same_file(execution_path, base):
            if not _saved(base):
                raise ValueError('Linked run execution is not the base execution and no distinct base execution is '
                                 'saved: a follow-up execution needs its verifiable original')
            prior = files.load(ExecutionReport, base).document()
            if not _extends(prior, execution):
                raise ValueError('Linked run follow-up execution does not preserve the original execution values')
            unchanged = same_json(execution, prior)
    # Summary question, else (unversioned summary) the execution's.
    if organization is not None and None not in (organization.research_question, asked) \
            and organization.research_question != asked:
        raise ValueError('Linked run organization question differs from the run question')
    if organization is None:
        preparation_path = at_material(material_delivery.get('preparation_file'))
    elif followup_execution:
        preparation_path = at_organization(followup.get('prepared_input_file'))
        if preparation_path is None and unchanged:
            # Interrupted before the follow-up preparation write, no call appended: the original pair still holds.
            preparation_path = at_organization(organization.prepared_input_file)
    else:
        preparation_path = (at_organization(organization.prepared_input_file)
                            or at_material(material_delivery.get('preparation_file')))
    for d, at in deliveries:
        if d.get('preparation_file') is not None and not _same_file(at(d['preparation_file']), preparation_path):
            raise ValueError('Linked run material delivery preparation file is not the effective preparation')
    preparation = files.json(preparation_path) if _saved(preparation_path) else None
    bound = set()
    for label, artifact, directory in (('summary', summary, path.parent),
                                       ('organization', organization, organization_dir)):
        if artifact is None or artifact.source_version != artifact.CURRENT:
            continue  # prior versions carry no content hashes
        document = artifact.document()
        links = artifact.links(document, directory)
        recorded = (artifact.content_holder(document) or {}).get('content_sha256') or {}
        if set(recorded) != set(links):
            raise ValueError(f'Linked run {label} content hashes {sorted(recorded)} do not bind its linked files '
                             f'{sorted(links)}')
        for role, p in links.items():
            if not _saved(p) or files.sha256(p) != recorded[role]:
                raise ValueError(f'Linked run {role} file differs from the content the {label} recorded')
            bound.add(_identity(p))
    if current:
        for role, p in (('execution', base), ('effective execution', execution_path), ('preparation', preparation_path)):
            if p and _identity(p) not in bound:
                raise ValueError(f'Linked run {role} file is bound by no content hash')
    return LinkedRun(summary_path=path, summary=summary, organization_path=organization_path,
                     organization=organization, material_delivery=material_delivery,
                     execution_path=execution_path, execution=execution, preparation_path=preparation_path,
                     preparation=preparation)

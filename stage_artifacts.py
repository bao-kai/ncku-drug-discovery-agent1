"""Typed stage artifacts and their one load / save / version gate.

Artifacts: ExecutionReport (`execution.json`, `*.followup.execution.json`), Agent2Report (Agent 2 `run_*/report.json`);
run layout 1.1 (run_layout.RunDirectory): RunManifest (`summary.json`, the Agent 1 -> Agent 2 handoff entry naming the
run's effective files), OrganizationReport 1.1 (`organization.<r>.json`); legacy layout (unversioned / 1.0):
LegacyRunSummary (`summary.json`, read only: no writer), LegacyOrganizationReport (`organization.json`, written only by
the bare-file organize commands).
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
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, ClassVar, Literal, Union

from pydantic import BaseModel, ConfigDict, PrivateAttr, ValidationError, ValidationInfo, model_validator

from run_records import same_json, save, write_text

Number = Union[int, float]  # strict union keeps the saved type; strict `float` would turn 2 into 2.0
UNVERSIONED = '0'  # label of a document written before its artifact carried schema_version
MANIFEST = 'summary.json'  # run entry file: the legacy summary or the layout 1.1 RunManifest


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
    write_text(path, text, encoding)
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


# Layout 1.1 file name = the only spellings run_layout links or writes: lowercase ASCII start, [a-z0-9._-], fixed
# .json / .md suffix. -> one name = one directory entry, so name equality is file identity: no directory part, drive
# or stream (`/ \ :`), no case variant (NTFS / APFS are case-insensitive), no trailing dot or space (Win32 strips them:
# `execution.json.` opens execution.json), no `~` (8.3 short names like EXECUT~1.JSO; write_text temps), no reserved
# device stem (`nul.json` opens a device on Windows). Admits every R2 layout name (summary.legacy.json,
# planner_call_<n>.input.json, organization.<r>.supplement.<k>.preparation.json, organization.<r>.answer.md).
_RUN_FILE = re.compile(r'[a-z0-9][a-z0-9._-]*\.(?:json|md)')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)')


def run_file_name(name) -> bool:
    """Layout 1.1 link or write target: a name of the run file grammar above."""
    return isinstance(name, str) and _RUN_FILE.fullmatch(name) is not None and _DEVICE.match(name) is None


def sealed_run_file(path) -> bool:
    """Effective 1.1 file on disk: a regular file entry, never a link -> a link could let a working file (replaced by
    ckpt) stand behind committed evidence; os.replace protects a link at the destination, not one pointing at it."""
    path = Path(path)
    return path.is_file() and not path.is_symlink()


def _require_run_files(names, label):
    bad = sorted(repr(n) for n in names if not run_file_name(n))
    if bad:
        raise ValueError(f'{label}: links must be run file names (lowercase [a-z0-9._-], .json or .md suffix, no '
                         f'directory part), got {", ".join(bad)}')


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
    # Open Targets calls since the 26.12 pin: data release the call required (pinned endpoint + response meta check)
    # and the query schema contract. Absent on earlier calls = not recorded, never inferred from source_url.
    data_release: str | None = None
    api_contract: str | None = None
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


class LegacyOrganizationReport(_Artifact):
    """Legacy layout `organization.json`. '1.0' from 2026-12-20; unversioned = prior generations (fields added over
    time, `initial_*` re-organization keys) -> read through the identity adapter; written only by a retry that continues
    a legacy run (save_organization)."""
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
    target_comparisons: list[dict[str, Any]] | None = None  # research_comparison.plan_comparisons; only Plan-requested
    initial_groups: list[dict[str, Any]] | None = None
    initial_prepared_input_file: str | None = None
    initial_source_execution_file: str | None = None


def upgrade_organization(report):
    """Once, before a finish_followup retry writes anything: an unversioned report (checkpoint saved before 1.0) that
    validates as 1.0 becomes current in place; any other stays legacy for the whole retry (as main wrote it)."""
    if 'schema_version' not in report:
        candidate = dict(report, schema_version=LegacyOrganizationReport.CURRENT)
        try:
            LegacyOrganizationReport.model_validate(candidate, context={'current': True})
        except ValidationError:
            return report
        report['schema_version'] = LegacyOrganizationReport.CURRENT
    return report


def load_organization(path) -> LegacyOrganizationReport:
    return _load(LegacyOrganizationReport, path)


def save_organization(document, path):
    """Current report as 1.0. Unversioned (legacy run continued by a retry, see upgrade_organization): must be a
    loadable prior shape; written unversioned, as main did."""
    document = document.document() if isinstance(document, BaseModel) else document
    if isinstance(document, dict) and 'schema_version' not in document:  # only an absent key is the prior version
        _validate(LegacyOrganizationReport, document, str(path))
        save(path, document)
        return document
    return _save(LegacyOrganizationReport, document, path)


class OrganizationReport(_Artifact):
    """Layout 1.1 `organization.<r>.json`: one organizer attempt. Legacy 1.0 minus `material_delivery` (the manifest
    names the Agent 2 pair); links are bare names, provenance only (what this attempt read and wrote) -> no reader
    selects through them. Every attempt reads the manifest's base execution -> source_execution_file never null."""
    KIND: ClassVar[str] = 'organization report'
    CURRENT: ClassVar[str] = '1.1'
    NULLABLE = frozenset()
    schema_version: Literal['1.1']
    source_run_id: str
    status: Literal['running', 'references_validated', 'incomplete', 'no_material']
    research_question: str
    prepared_input_file: str
    source_execution_file: str
    source_integrity: dict[str, Any]
    execution_status: str
    groups: list[dict[str, Any]]
    source_collections: list[dict[str, Any]]
    execution_calls: list[dict[str, Any]]
    execution_coverage: list[dict[str, Any]]
    limitations: list[str]
    target_selection_results: list[dict[str, Any]]
    target_identity_inventory: list[dict[str, Any]]
    assessed_filters: list[dict[str, Any]]
    plan_material_status: list[dict[str, Any]]
    material_requirements: dict[str, Any]
    resumed_from: str | None = None  # attempt whose completed first pass this attempt continues
    initial_coverage_decisions: list[dict[str, Any]] | None = None
    followup: dict[str, Any] | None = None
    supplements: list[dict[str, Any]] | None = None
    planned_material_gaps: dict[str, Any] | None = None
    gap_availability: Any = None
    target_comparisons: list[dict[str, Any]] | None = None  # research_comparison.plan_comparisons; only Plan-requested

    @model_validator(mode='after')
    def _bare_links(self):
        followup = self.followup or {}
        failed = followup.get('failed_supplements', [])  # free-form follow-up record: its packet list checked here
        if not isinstance(failed, list) or not all(isinstance(p, dict) for p in failed):
            raise ValueError(f'{self.KIND}: followup.failed_supplements must be a list of objects')
        nested = [followup[k] for k in ('execution_file', 'prepared_input_file') if k in followup]
        nested += [p['prepared_input_file'] for p in (self.supplements or []) + failed if 'prepared_input_file' in p]
        top = [self.prepared_input_file, self.source_execution_file] + (
            [] if self.resumed_from is None else [self.resumed_from])  # present = a link; '' is no run file name
        _require_run_files(top + nested, self.KIND)
        return self


def load_organization_attempt(path) -> OrganizationReport:
    return _load(OrganizationReport, path)


def organization_text(document) -> str:
    """JSON text of a layout 1.1 organization report, checked as current (RunDirectory seal / ckpt input)."""
    return _encoded(OrganizationReport, document, 'organization report')[1]


def execution_text(document) -> str:
    """JSON text of an execution report, checked as current; same bytes save_execution writes."""
    return _encoded(ExecutionReport, document, 'execution report')[1]


# --- Legacy run summary: read only (written by agent1_workflow before layout 1.1) ---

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


RunStatus = Literal['running', 'blocked_at_planner', 'blocked_at_execution', 'references_validated', 'incomplete',
                    'no_material', 'workflow_error']
# 1.1 adds 'completed': execute-plan --run without --organize, execution completed (its report's status), not organized.
ManifestStatus = RunStatus | Literal['completed']


class LegacyRunSummary(_Artifact):
    """Legacy layout `summary.json`. '1.0' from 2026-12-20; unversioned with run_id = same shape, question and delivery
    details optional (identity adapter, as main's Agent2MaterialReader read it); without run_id = rejected."""
    KIND: ClassVar[str] = 'run summary'
    PRIOR = {None: _prior_summary}
    REQUIRED = frozenset({'schema_version', 'question', 'output_dir', 'elapsed_seconds', 'stages'})
    NULLABLE = frozenset()
    schema_version: Literal['1.0'] | None = None
    run_id: str
    question: str | None = None  # unversioned: may be absent -> the execution's question is the run's
    status: RunStatus
    output_dir: str | None = None
    elapsed_seconds: Number | None = None
    stages: SummaryStages | None = None
    research_clarification: dict[str, Any] | None = None
    scope_basis: Literal['explicit_user_scope_confirmation'] | None = None
    requirement_findings: list[dict[str, Any]] | None = None
    delivery: SummaryDelivery | None = None
    original_error: dict[str, Any] | None = None
    diagnosis: dict[str, Any] | None = None


def load_summary(path) -> LegacyRunSummary:
    return _load(LegacyRunSummary, path)


# --- Run manifest (layout 1.1): run_layout.RunDirectory.commit ---

class ManifestPlannerStage(_Model):
    NULLABLE = frozenset()
    status: str
    execution_checked: bool
    calls: int
    elapsed_seconds: Number


class ManifestExecutionStage(_Model):
    NULLABLE = frozenset()
    status: str
    calls: int
    uniprot_calls: int
    elapsed_seconds: Number


class ManifestOrganizationStage(_Model):
    """Current organizer attempt; the full follow-up record stays in its organization file."""
    NULLABLE = frozenset()
    status: str
    attempt: int
    groups: int
    elapsed_seconds: Number | None = None  # absent while the attempt runs
    followup_status: str | None = None  # absent until the attempt's follow-up part ran


class ManifestStages(_Model):
    NULLABLE = frozenset()
    planner: ManifestPlannerStage | None = None
    execution: ManifestExecutionStage | None = None
    organization: ManifestOrganizationStage | None = None


class ManifestDelivery(_Model):
    status: Literal['ready', 'empty'] | None = None
    record_count: int | None = None
    plan_material_status: list[dict[str, Any]] | None = None
    followup: dict[str, Any] | None = None
    NULLABLE = frozenset()
    analysis_step_ids: list[str]
    scope: str


class ManifestFiles(_Model):
    """Sealed effective files: never written again while a committed manifest names them. `execution` = base
    PlanExecutor output, input of every organizer attempt."""
    NULLABLE = frozenset()
    plan: str | None = None
    planner_report: str | None = None
    execution: str | None = None
    organization: str | None = None
    answer: str | None = None
    research_clarification: str | None = None
    human_confirmed_context: str | None = None
    converted_from: str | None = None  # sealed pre-conversion legacy summary


class ManifestMaterial(_Model):
    """The (execution, preparation) pair Agent 2 reads; one object -> switches in one commit. preparation null =
    source-only partial."""
    NULLABLE = frozenset({'preparation'})
    execution: str
    preparation: str | None


class ManifestWorking(_Model):
    """At most one progress file per stage, checkpointed by atomic replace; may not exist yet. Agent 2 never reads it."""
    NULLABLE = frozenset()
    planner_report: str | None = None
    execution: str | None = None
    organization: str | None = None


class RunManifest(_Artifact):
    """Layout 1.1 `summary.json`: run identity, status, stages and the names of its effective files, replaced
    atomically only after every file it names is complete (RunDirectory.commit). No prior version: legacy summaries are
    read by LegacyRunSummary (load_linked_run dispatches on schema_version)."""
    KIND: ClassVar[str] = 'run manifest'
    CURRENT: ClassVar[str] = '1.1'
    NULLABLE = frozenset({'material'})
    schema_version: Literal['1.1']
    run_id: str
    question: str
    status: ManifestStatus
    elapsed_seconds: Number
    stages: ManifestStages
    files: ManifestFiles
    material: ManifestMaterial | None  # null = nothing deliverable yet
    working: ManifestWorking
    research_clarification: dict[str, Any] | None = None
    scope_basis: Literal['explicit_user_scope_confirmation'] | None = None
    requirement_findings: list[dict[str, Any]] | None = None
    delivery: ManifestDelivery | None = None
    original_error: dict[str, Any] | None = None
    diagnosis: dict[str, Any] | None = None

    def effective_names(self) -> set[str]:
        """Names of the sealed files this manifest makes effective (`files` + `material`)."""
        material = self.material.model_dump(exclude_none=True).values() if self.material else ()
        return set(self.files.model_dump(exclude_none=True).values()) | set(material)

    def working_names(self) -> set[str]:
        return set(self.working.model_dump(exclude_none=True).values())

    @model_validator(mode='after')
    def _names(self):
        """Run file names only (run_file_name) -> one name = one file: a working name never aliases a sealed one."""
        working, effective = self.working_names(), self.effective_names()
        _require_run_files(effective | working, self.KIND)
        if MANIFEST in effective | working:
            raise ValueError(f'{self.KIND}: a link may not name the manifest {MANIFEST} itself')
        if working & effective:
            raise ValueError(f'{self.KIND}: working files {sorted(working)} are also named as effective (sealed) files '
                             f'{sorted(effective)}')
        return self


def check_manifest(document) -> RunManifest:
    """Version gate + shape of an in-memory manifest document."""
    return _validate(RunManifest, document, 'run manifest')


def load_manifest(path) -> RunManifest:
    return _load(RunManifest, path)


def save_manifest(document, path):
    return _save(RunManifest, document, path)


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

    Pair: layout 1.1 = the manifest's `material`; legacy = the legacy pair rule (_load_legacy_run). Integrity within a
    run = run/question binding (here: versions, run ids, question, question context) + the consumer's recompute of the
    preparation from the execution (Agent2MaterialReader).
    """
    summary_path: Path
    summary: RunManifest | LegacyRunSummary
    organization_path: str | None
    organization: OrganizationReport | LegacyOrganizationReport | None
    material_delivery: dict  # legacy, as saved: the summary's entry, else the organization's; {} when none or 1.1
    execution_path: str | None  # 1.1: material.execution; legacy: material_delivery.execution_file, else the summary's delivery.execution_file
    execution: dict  # validated document of execution_path; {} when it is not saved
    preparation_path: str | None
    preparation: dict | None  # raw JSON object of preparation_path; None exactly when preparation_path is None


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


def _linked_preparation(path):
    """Raw JSON of a linked preparation. Only a missing link means a source-only partial: a linked file holding
    anything but an object (JSON null included) is refused, never read as "no preparation"."""
    if path is None:
        return None
    raw = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(raw, dict):
        raise ValueError(f'{path}: linked preparation must be a JSON object, got {type(raw).__name__}')
    return raw


def _check_execution_binding(summary, execution, run_question):
    """Saved execution vs its run entry: run id, (trimmed) question, research clarification, human-confirmed scope.
    Returns the execution's question."""
    run_id = summary.run_id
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
    return asked


def load_linked_run(summary_path) -> LinkedRun:
    """summary.json -> the pair Agent 2 reads. schema_version '1.1' = run manifest (_load_manifest_run); anything else
    = legacy layout (_load_legacy_run), whose version gate rejects what it does not support."""
    path = Path(summary_path).resolve()  # a summary opened through a link finds its real siblings
    raw = json.loads(path.read_bytes().decode('utf-8'))
    if is_run_manifest(raw):
        return _load_manifest_run(path, raw)
    return _load_legacy_run(path)


def is_run_manifest(raw) -> bool:
    """Layout dispatch of a parsed summary.json: '1.1' = run manifest; anything else = legacy layout."""
    return isinstance(raw, dict) and raw.get('schema_version') == RunManifest.CURRENT


def check_linked_manifest(summary_path, document) -> LinkedRun:
    """What load_linked_run would read once `document` (a 1.1 manifest, not committed yet) is summary_path."""
    return _load_manifest_run(Path(summary_path).resolve(), document)


def _load_manifest_run(path, raw) -> LinkedRun:
    """Layout 1.1: pair = manifest `material`, names resolved in the summary's directory; every file in `files` and
    `material` must exist; `working` is never read. The organization is loaded for run binding only, never content."""
    manifest = _validate(RunManifest, raw, str(path))
    run_id, run_question = manifest.run_id, manifest.question.strip()  # planner plans question.strip()
    _bound(manifest.research_clarification, run_id, manifest.question, 'summary research clarification')
    missing = sorted(n for n in manifest.effective_names() if not sealed_run_file(path.parent / n))
    if missing:
        raise ValueError(f'{path}: files named by the run manifest are missing: {missing}')
    at_run = lambda name: str(path.parent / name) if name else None
    organization_path = at_run(manifest.files.organization)
    organization = _load(OrganizationReport, organization_path) if organization_path else None
    if organization is not None:
        if organization.source_run_id != run_id:
            raise ValueError('Linked run organization belongs to a different run')
        if organization.research_question != run_question:
            raise ValueError('Linked run organization question differs from the run question')
    material = manifest.material
    execution_path = at_run(material and material.execution)
    preparation_path = at_run(material and material.preparation)
    execution = _load(ExecutionReport, execution_path).document() if execution_path else {}
    if execution:
        _check_execution_binding(manifest, execution, run_question)
    preparation = _linked_preparation(preparation_path)
    return LinkedRun(summary_path=path, summary=manifest, organization_path=organization_path,
                     organization=organization, material_delivery={}, execution_path=execution_path,
                     execution=execution, preparation_path=preparation_path, preparation=preparation)


def _load_legacy_run(path) -> LinkedRun:
    """Legacy layout (unversioned / 1.0 summary): the pair Agent2MaterialReader read before layout 1.1, in every state
    a legacy writer leaves (retries and hard stops included): delivery = summary material_delivery, else the
    organization's; execution = its execution_file, else the summary's delivery.execution_file; preparation = its
    preparation_file, else organization prepared_input_file. A preparation that does not match its execution fails the
    consumer's recompute."""
    summary = _load(LegacyRunSummary, path)
    run_id, question = summary.run_id, summary.question  # question: None only in unversioned summaries
    # Planner (run_with_report) plans question.strip(): execution and organization carry the trimmed question.
    run_question = None if question is None else question.strip()
    _bound(summary.research_clarification, run_id, question, 'summary research clarification')
    saved = summary.document().get('delivery') or {}
    # Every path is anchored on the directory of the artifact that names it, never on this process's cwd.
    at_summary = lambda p: _anchored(p, path.parent)
    organization_path = _saved(at_summary(saved.get('organization_file')) or path.with_name('organization.json'))
    organization = _load(LegacyOrganizationReport, organization_path) if organization_path else None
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
        asked = _check_execution_binding(summary, execution, run_question)
    # Summary question, else (unversioned summary) the execution's.
    if organization is not None and None not in (organization.research_question, asked) \
            and organization.research_question != asked:
        raise ValueError('Linked run organization question differs from the run question')
    preparation_path = _saved(at_material(material_delivery.get('preparation_file'))
                              or (at_organization(organization.prepared_input_file) if organization else None))
    preparation = _linked_preparation(preparation_path)
    return LinkedRun(summary_path=path, summary=summary, organization_path=organization_path,
                     organization=organization, material_delivery=material_delivery,
                     execution_path=execution_path, execution=execution, preparation_path=preparation_path,
                     preparation=preparation)


def legacy_manifest(summary_path, converted_from) -> dict:
    """First layout 1.1 manifest document of a legacy run (R2 §6, decision Q3 a); reads only, run_layout commits it.
    From the legacy summary: identity (question: the summary's, else -- unversioned -- the base execution's), status,
    binding (research_clarification, scope_basis), requirement_findings, delivery scope, and the stages a 1.1 stage
    model accepts as recorded (others stay in `converted_from` only: no value invented). original_error / diagnosis
    belong to the legacy attempt -> kept in `converted_from`, not carried. files.execution = base execution
    (delivery.execution_file, anchored, else execution.json); material = the pair the legacy pair rule reads, else
    {base, null}. Every file conversion reads or names (pair, base, the rule's organization) must be a run file of this
    directory -> never an absolute path. The base execution must bind to the converted manifest as the 1.1 reader binds
    its material execution (run id, question, clarification, scope): an organizer error commits {base, ...} as the pair.
    Refused: no base execution, a base not bound to this run, a file outside the directory or not a run file name."""
    path = Path(summary_path).resolve()
    directory = path.parent
    summary = _load(LegacyRunSummary, path)
    document = summary.document()
    saved = document.get('delivery') or {}
    name = lambda link: _run_file_of(link, directory, f'{path}: legacy file', 'so this run cannot be converted')
    base = _saved(_anchored(saved.get('execution_file'), directory)) or _saved(directory / 'execution.json')
    if base is None:
        raise ValueError(f'{path}: legacy run has no base execution (delivery.execution_file or execution.json); '
                         'nothing to organize')
    execution = _load(ExecutionReport, base).document()
    try:
        linked = _load_legacy_run(path)
    except ValueError:  # the legacy pair rule reads nothing -> source-only partial on the base execution
        linked = None
    if linked is not None and linked.organization_path:
        name(linked.organization_path)  # resume reads it (legacy_checkpoint)
    if linked is not None and linked.execution_path:
        material = dict(execution=name(linked.execution_path),
                        preparation=linked.preparation_path and name(linked.preparation_path))
    else:
        material = dict(execution=name(base), preparation=None)
    stages = {}
    for key, model in (('planner', ManifestPlannerStage), ('execution', ManifestExecutionStage)):
        recorded = (document.get('stages') or {}).get(key)
        try:
            stages[key] = model.model_validate({k: v for k, v in (recorded or {}).items() if k in model.model_fields}
                                               ).model_dump(exclude_unset=True)
        except ValidationError:  # absent, or a prior shape (null elapsed, no uniprot_calls)
            continue
    question = summary.question if summary.question is not None else execution['manifest']['original_question']
    manifest = dict(schema_version=RunManifest.CURRENT, run_id=summary.run_id, question=question, status=summary.status,
                    elapsed_seconds=summary.elapsed_seconds or 0,  # unversioned may lack it: unrecorded -> 0
                    stages=stages, files=dict(execution=name(base), converted_from=converted_from),
                    material=material, working={})
    for key in ('research_clarification', 'scope_basis', 'requirement_findings'):
        if document.get(key) is not None:
            manifest[key] = document[key]
    if saved.get('analysis_step_ids') is not None and saved.get('scope') is not None:
        manifest['delivery'] = dict(analysis_step_ids=saved['analysis_step_ids'], scope=saved['scope'])
    checked = check_manifest(manifest)
    try:
        _check_execution_binding(checked, execution, checked.question.strip())
    except ValueError as exc:
        raise ValueError(f'{path}: legacy base execution {base} is not bound to this run ({exc}); conversion '
                         'refused') from exc
    return checked.document()


def _run_file_of(link, directory, what, consequence):
    """Name of `link` (anchored) as a run file of `directory`; a file elsewhere or not of the run file grammar ->
    ValueError: a 1.1 manifest and a resume read or name run files only."""
    real = Path(link).resolve()
    if real.parent != Path(directory) or not run_file_name(real.name):
        raise ValueError(f'{what} {link} is not a run file of this directory; a 1.1 run names only run files, '
                         f'{consequence}')
    return real.name


def legacy_checkpoint(summary_path):
    """Organization checkpoint of a converted legacy run: the one the legacy pair rule reads beside its sealed legacy
    summary -> (run file name, document, source_execution_file and prepared_input_file run file names, anchored as
    that rule anchors them, each None when not recorded). Refused: unreadable by the rule, no organization, any of the
    three outside the run directory."""
    path = Path(summary_path).resolve()
    linked = _load_legacy_run(path)
    if linked.organization is None:
        raise ValueError(f'{path}: the legacy run has no organization checkpoint')
    name = lambda link, what: link and _run_file_of(link, path.parent, what, 'so it cannot be resumed')
    checkpoint = name(linked.organization_path, 'legacy organization checkpoint')
    document = linked.organization.document()
    at = lambda key: name(_anchored(document.get(key), path.parent), f'legacy organization {key}')
    return checkpoint, document, at('source_execution_file'), at('prepared_input_file')

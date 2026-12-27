# Agent 1 Architecture

Current hosted executable entry: `agent.py run-query`: runtime-checked V2 planning (`natural_language_planner.py`), source execution (`plan_execution.PlanExecutor`), Python evidence inventory/ranking, hosted organization (`execution_organization.py`, `evidence_organizer.py`) and one append-only follow-up round (`automatic_followup.py`). Agent 2 (`agent2_workflow.Agent2EvidenceWorkflow.run_saved`) reads a saved run through `agent2_material.Agent2MaterialReader`; the `agent2` command invokes it and can return selected requests to Agent 1 for [one additional round](AUTOMATIC_FOLLOWUP.md#agent-2-proposal-handoff-2026-12-26). The target workflow below is broader than this executable subset; the table gives each layer's status. Project-wide state: "Current state" in [PROJECT_STATUS](../PROJECT_STATUS.md). The dated updates at the end record design steps; a newer entry supersedes an older one.

## Target workflow

```text
Research question
  -> deterministic or complex planning route
  -> Query Manifest
  -> structural and semantic validation
  -> deterministic entity resolution
  -> execution compiler
  -> bounded source tools
  -> evidence validation
  -> persistent evidence store
  -> deterministic review
  -> structured synthesis
  -> run manifest (summary.json, stage_artifacts.RunManifest)
  -> Agent 2
```

The Natural-language Planner has no retrieval tools. It creates a plan and Python validates it. `plan_execution.py` maps supported V2 operations to source calls through `agent.py execute-plan`; unsupported operations are reported before retrieval. See `PLAN_TOOL_EXECUTION.md` for the supported subset and limits.

| Layer | Main files | Status |
| --- | --- | --- |
| CLI | `agent.py` | Implemented |
| Natural-language planning | `natural_language_planner.py` | Implemented; real-model experimental |
| Staged planning | `staged_planner.py` | Experimental |
| Operation vocabulary | `operation_registry.py`: canonical names, aliases, contracts, executable source bindings + executor handler ids, planner groups, ranking/filter/review metric fields, repair areas; pure metadata. Consumers derive vocabulary sets, dispatch, catalogs and field lists from it; operation-specific behaviour (executor branches, runtime checks, runtime-contract prose) still names operations in code | Implemented |
| Operation contracts | `operation_rules.py` | Implemented |
| Acceptance | `planner_acceptance.py` (hidden rubric only; reads vocabulary from the registry) | Implemented |
| Open Targets retrieval | `query_opentargets.py` | Partial |
| ChEMBL retrieval | `query_chembl.py` | Partial/legacy |
| Europe PMC adapter | `query_europepmc.py` | Bounded search connected to V2 execution; PMID/full text remain separate follow-up adapters |
| ClinicalTrials.gov adapter | `query_clinicaltrials.py` | Bounded search connected to V2 execution; exact NCT remains a separate follow-up adapter |
| Validation/review | `expert_review.py`, `evidence_pipeline.py` | Partial; legacy disease-target path (`agent1`/`evidence`), not used by `run-query` |
| Evidence data models | `evidence_models.py`: `EvidencePreparation`, `EvidenceGroup`, `PreparedSourceRecord`, organized-output models, JSON-pointer resolution, record inventories, field value states | Bottom of the evidence stage; imports no repository module |
| Evidence catalog/scope | `evidence_selection.py` (catalog units, subjects, filter scope, selection models and assembly), `evidence_packet.py`, `organizer_wire.py` | Depends only on `evidence_models` |
| Evidence group/input preparation | `evidence_preparation.py` | Offline source-linked groups and model messages implemented; no model invocation |
| Organizer call + assembly | `evidence_organizer.py`: `run_prepared_group` (one organizer request per group), `assemble_organizer_selection` (also replayed by verification) | Library; used by `execution_organization` and the script |
| NIM evidence organization entry | `run_nim_evidence.py` (script: `main` only) | Live-tested on saved LECANEMAB and NCT04241068 evidence; content defects remain |
| Generic run records | `run_records.py` (atomic text/JSON write, exclusive run subdirectory, append journal, read, digest, redaction, `error_record`), `strict_json.py` (strict one-object JSON parser) | Leaf utilities for sources, inference, workflows and diagnosis; `diagnosis_stream.py` keeps only the diagnosis subprocess |
| Source verification report | `evidence_verification.py` | Automated structural/source checks plus explicit per-item wording review; semantic review not automated |
| Model initial semantic check experiment | `evidence_semantic_checker.py` | Removed from default runner at user's request; code and failed experiments retained |
| V2 execution compiler | `plan_execution.py`, `agent.py execute-plan` | Source-operation subset live-tested across four sources; arbitrary analysis/filter/aggregation not implemented |
| Execution -> organization bridge | `execution_organization.py` | Four-source preparation and provenance checks; native target grouping; hosted organizer integration live-tested on PDAC–KRAS |
| Conditional source follow-up | `automatic_followup.py` (candidates incl. `planned_candidates`, execution), `execution_organization.py` | Grounded candidate selection (Plan required fields via `operation_registry.FIELD_EXACT_LOOKUPS`), exact-ID cache reuse, one supplemental round, `followup.plan_gaps` for unresolved Plan reasons, affected-group re-organization; PMID path live-tested |
| Hosted model roles | `model_roles.py` (`ROLES`: planner, organizer, agent2, semantic_checker, diagnoser; `nim_client`), `nim_inference.py` | Implemented; see [MODEL_CONFIGURATION](MODEL_CONFIGURATION.md) |
| Agent 2 complete evidence | `agent2_material.py` (reader trust boundary), `agent2_workflow.py`, `agent2_nim.py` | Offline-validated only; see [AGENT2_COMPLETE_EVIDENCE](AGENT2_COMPLETE_EVIDENCE.md) |
| Stage artifacts + Agent 1 -> Agent 2 handoff | `stage_artifacts.py`: `RunManifest`, `ExecutionReport`, `OrganizationReport`, `Agent2Report`, read-only `LegacyRunSummary` / `LegacyOrganizationReport`, `load_linked_run`; `run_layout.py`: `RunDirectory` | Implemented; contract and run layout 1.1 below |

Evidence-stage import layers, bottom -> top (enforced by `tests/test_import_layers.py` over root modules and root packages such as `tools/`: no runtime import cycle incl. function-local, relative, self and literal `importlib.import_module`/`__import__` imports, `TYPE_CHECKING` imports excluded as non-runtime; no upward or function-local import between these modules; no library imports a script. Not seen: non-literal dynamic imports and `sys.modules` manipulation): `evidence_models` -> `evidence_selection`, `evidence_packet`, `organizer_wire` -> `execution_coverage`, `automatic_followup`, `filter_assessment` -> `local_material` -> `evidence_preparation` -> `evidence_organizer` -> `evidence_verification` -> `execution_organization`.

## Stage artifacts and the Agent 1 -> Agent 2 handoff

`stage_artifacts.py` owns, per artifact, the Pydantic model, `load_*`, `save_*` / `check_*` and the version gate; it imports only `run_records`, and every stage imports it (`tests/test_import_layers.py`). Writers build the JSON document and the gate validates it against the current model before it is written unchanged; `load_*` returns the typed model, whose `document()` equals the saved JSON values (strict types, no coercion, absent keys stay absent). Diagnosis (`compact_error_diagnosis.py`) reads partial artifacts raw on purpose.

| Artifact | File | Writer | Current version | Read-only and legacy versions |
| --- | --- | --- | --- | --- |
| `RunManifest` | `summary.json` of a run directory | `run_layout.RunDirectory.commit` (`run_query`, `execute-plan --run`, `organize-evidence --run`, `resume_organization`, legacy conversion) | `1.1` | `LegacyRunSummary` (`1.0`; unversioned with `run_id`: identity adapter, `question` and `delivery` `execution_file`/`analysis_step_ids`/`scope` optional; without `run_id`: rejected): no writer, read by the legacy pair rule |
| `ExecutionReport` | `execution.json`, `organization.<r>.followup.execution.json` (legacy: `*.followup.execution.json`) | `PlanExecutor.run`, `automatic_followup.execute_followups` | `1.0` | none; fields missing in earlier 1.0 writers are optional; fixture/replay top-level keys kept |
| `OrganizationReport` | `organization.<r>.json` | `organize_execution(run, client)`, `resume_organization` | `1.1` | `LegacyOrganizationReport` (`organization.json` or the bare `--output` file; `1.0`, unversioned: identity adapter, `initial_*` keys only there): written by the bare-file writers only |
| `Agent2Report` | Agent 2 `run_*/report.json` | `Agent2EvidenceWorkflow.run` | `1.0` | unversioned: identity adapter |

Only an absent `schema_version` key means unversioned; any other value (an explicit `null` included) raises `ArtifactVersionError` naming file, found and supported versions, and so does a prior-version document its adapter does not accept. A present key holds no `null` except manifest `material` (nothing deliverable yet) and `material.preparation` (source-only partial); legacy `1.0` documents also admit organization `source_execution_file` and summary delivery `execution_file` (organized without a saved execution path), and there keys a prior version may lack are required.

Standalone CLI JSON outputs, `plan-query` and `plan-query-staged` diagnostics and plans, and staged planner checkpoints use `run_records.write_text` for atomic replacement per file. A report and plan are published independently. An interruption between writes can leave different generations.

### Run directory (layout 1.1)

A run directory is write-once files plus one mutable pointer: `summary.json`, the `RunManifest` (run identity, status, stages, and the names of the effective files). `run_layout.RunDirectory` is its only writer, built by `create` (new or empty directory) or `open` (existing run; directory resolved to an absolute path once):

- `seal(name, text)` writes a file once and refuses any name taken on disk (`os.path.lexists`) or linked.
- `ckpt(name, text)` replaces a working file atomically: a `working` name of the committed manifest, or a new name this writer created since its last commit. Sealed files, current or superseded, `summary.json` and orphans are never replaced.
- `commit(document)` gates the manifest, keeps run id and question, refuses effective names not yet on disk and working names already taken, then replaces `summary.json` atomically. Seal before commit: a hard stop leaves the previous or the next manifest, each naming a complete set.

Manifest links: `files` = sealed effective files (`plan`, `planner_report`, `execution` = the base PlanExecutor output every organizer attempt reads, `organization`, `answer`, `research_clarification`, `human_confirmed_context`, `converted_from`); `material` = the (execution, preparation) pair Agent 2 reads, one object, so it switches in one commit; `working` = at most one progress file per stage (`planner_report`, `execution`, `organization`), may not exist yet, never read by Agent 2. Every link is a bare run file name (`stage_artifacts.run_file_name`: lowercase `[a-z0-9]` start, `[a-z0-9._-]`, `.json` / `.md`, no Windows device stem), so one name = one directory entry and no Windows alias can be linked or written; working names are disjoint from effective names and no link names `summary.json`. Links resolve against the manifest's directory, so the run can be moved. Single writer per run (no lock).

| File | Writer | Class |
| --- | --- | --- |
| `summary.json` | `RunDirectory.commit` | manifest, atomic replace |
| `research_clarification.json`, `human_confirmed_context.json` | `agent1_workflow.begin_run` | sealed before the first commit |
| `planner_call_<n>.input.json`, `planner_call_<n>.result.json` | hosted planner (`agent1_workflow`) | sealed |
| `planner.report.json` | planner checkpoint | working, sealed by the planner phase commit |
| `plan.json` | `run_query`, `execute-plan --run` | sealed |
| `execution.json` | `PlanExecutor` | working (checkpoint per call), sealed by the execution phase commit |
| `preparation.json`, `followup.execution.json`, `followup.preparation.json`, `answer.md` | Python delivery | sealed as applicable |
| `organization.<r>.json` | organizer attempt r | sealed appendix or checkpointed legacy report |
| `organization.<r>.preparation.json`, `.followup.execution.json`, `.followup.preparation.json`, `.supplement.<k>.preparation.json`, `.answer.md` | organizer attempt r | sealed |
| `summary.legacy.json` | legacy conversion | sealed byte copy of the pre-conversion summary |
| `diagnosis/` | `compact_error_diagnosis.diagnose_failure` | directory created once per failed run, linked from manifest `diagnosis`; the one exempt subdirectory: outside the run file name grammar (no `.json` / `.md` suffix, so never sealed, checkpointed or linked as a run file), free-form post-mortem files, never Agent 2 material, never named by `files` / `material` / `working` |

Legacy Organizer-driven delivery only (runs without `delivery.status`): attempt r = 1 + the highest `organization.<n>` number on disk or recorded by the manifest, orphans of crashed attempts included, so a number is never reused (`RunDirectory.next_attempt`). `organize_execution(run, client)` runs a new attempt on `files.execution`. `resume_organization(run, client)` continues the committed working attempt whose first pass finished, as a new attempt with `resumed_from`; the copied first pass must hold against its recompute (preparation byte-equal bar `generated_at`, groups one-to-one and in order with the prepared groups, each verification equal to `verify_evidence_result` recomputed), otherwise it is refused with "re-organize" and nothing is written. Pair switch: a run with no committed preparation commits each pair as it is written (base, then follow-up; no window where execution and preparation disagree); otherwise the new attempt's pair becomes effective at the attempt's end (final commit, or a caught error, committed and re-raised), and a hard stop leaves the previous attempt's pair. A finished re-organize is Agent 2's pair. Superseded attempt files stay on disk (no automatic prune); a file not named by `files` / `material` / `working` is identifiable from the manifest alone.

**Python delivery (45-1 through 45-6).** After planning, `run_query` and `execute-plan --run` seal the base execution. For executable Plans, including partial retrieval, `deliver_material` verifies and commits `execution.json` with `preparation.json` before dispatch. Native records, source identifiers, group scopes, Plan coverage, truncation and filter results are preserved. Agent 2 reconstructs the inventory from these records without generating Organizer prompts. Semantic interpretation belongs to Agent 2.

- `delivery.status` is `ready` when records exist and `empty` otherwise. `record_count` counts native records. `plan_material_status` tracks coverage separately. `delivery.followup` records requests, network calls and unresolved Plan gaps. A completed round can include failed lookups.
- During follow-up the base pair stays committed. After verification, one commit switches both material links to the follow-up files. An interrupted write keeps the last committed pair. Overall status is `completed`, `no_material` or `incomplete` for partial execution. None implies scientific acceptance.
- `organize-evidence --run DIR`, `execute-plan --run DIR --organize` and explicit Plan comparisons run the hosted Organizer on the base scope after delivery. A separate numbered report records verification and any comparison. Its `stages.organization.status` is independent. Running this appendix never repeats Plan follow-up or switches the material pair.
- To reproduce the coupled workflow use `agent1_workflow.run_query(question, client, output_dir, legacy_organizer=True)` in a new directory. Older saved runs and bare-file writers use their existing rules.

Writes: every run file is written through `run_records.write_text`: a uniquely named, exclusively created temp file in the same directory (`~` + 8 random characters, never longer than an artifact name, so any path a plain write can open stays writable), then `os.replace`, so a stop mid-write leaves the previous file whole, a sibling file is never overwritten and concurrent writers of one path each publish whole JSON (last replace wins); bytes equal a plain `Path.write_text`. Two run_records helpers write without a temp: `make_directory` (exclusive mkdir of `diagnosis/`) and `journal` (append handle of the diagnosis stream's `progress.jsonl`, `events.jsonl` and `worker.log`: a stop tears at most the last line, which the line readers skip). Stage artifacts, preparations and Agent 2 files outside a run directory use the same helper.

### Reading a run: the Agent 2 entry point

`summary.json` is the entry point of a linked run: `load_linked_run(summary)` resolves the summary path first (a summary opened through a link finds its real siblings) and dispatches on `schema_version`. `1.1` -> `_load_manifest_run`: the pair is `material`; every named file must exist; `working` is never read; the organization (`files.organization`) is loaded only to check its run binding, never for content. Anything else -> `_load_legacy_run`, the legacy pair rule below. Checks in both layouts: the material execution (and in legacy runs the organization and both saved deliveries) carry the summary `run_id`; execution `manifest.original_question` (and organization `research_question`) equal the summary `question` as the planner plans it (`str.strip()`; unversioned summaries: the execution's); research clarification and human-confirmed scope are bound to the run and agree between summary and execution (`_check_execution_binding`). A preparation that does not match its execution fails `Agent2MaterialReader`'s recompute. On a 1.1 run the view's `material_delivery` is `execution_organization.material_delivery_metadata` of the manifest's pair, with the same keys as a legacy view and no basic-record index.

Integrity within a run = run/question binding + `Agent2MaterialReader`'s recompute of the preparation from its execution. In layout 1.1 a file a manifest named is never written again, so the preparation a saved Agent 2 output cites cannot change under it.

### Legacy runs (unversioned / `1.0` summary)

Legacy pair rule (`stage_artifacts._load_legacy_run`; the rule `Agent2MaterialReader` applied at 6206aad), in every state a legacy writer leaves (retries and hard stops included): organization = `delivery.organization_file`, else the sibling `organization.json`; delivery = the summary's `material_delivery`, else the organization's; execution = its `execution_file`, else the summary's `delivery.execution_file`; preparation = its `preparation_file`, else the organization's `prepared_input_file`; no saved preparation = a source-only partial. Legacy writers rewrite files in place before the artifact that links them is re-saved, so no recorded content check binds legacy file content (it would reject normal mid-retry states). Linked paths are anchored on the directory of the artifact that names them, never on the process cwd, and never rewritten through `realpath`: legacy writers record absolute paths; a relative one (pre-1.0 `prepared_input_file` under a relative output path, always beside its report) names the file of that name in the artifact's directory.

Conversion on touch: `RunDirectory.open`, the writers' handle (`organize-evidence --run`, `resume_organization`), converts a legacy run before its first write. It seals `summary.legacy.json` = the old summary bytes, then commits the first manifest from `stage_artifacts.legacy_manifest`: identity, status, binding, `requirement_findings`, delivery scope and the stages the 1.1 stage models accept (the rest stays in `files.converted_from`); `files.execution` = the base execution (`delivery.execution_file`, else `execution.json`), which must bind to the run; `material` = the pair the legacy pair rule reads, else `{base, null}`; the 1.1 reader must load the manifest before the commit. Refused, nothing written: no base execution, a base execution not bound to the run, a file the conversion reads or names outside the run directory, an existing `summary.legacy.json` with other bytes or not a regular file. A stop between seal and commit leaves the legacy summary effective; the next open reuses the byte-equal seal. Reading never converts, legacy files stay as written, attempts start at `organization.1`. A converted run with no 1.1 attempt resumes the organization checkpoint the legacy pair rule reads (`stage_artifacts.legacy_checkpoint`) through `execution_organization.legacy_organization_first_pass`: its preparation must equal the base execution's recompute on every field Agent 2 reads (`verify_saved_preparation`) and every copied group must hold (`reverify_first_pass`); an `initial_*` checkpoint, an unfinished first pass or a failed check is refused with "re-organize".

Bare-file forms (no run directory) keep the legacy in-place layout: `organize-evidence --execution F --output O` and `execute-plan --plan P --output F [--organize]` (organization beside `F` as `F.with_suffix('.organization.json')`), plus the Python retry `finish_followup(execution, report, client, output_path)`. They share the organizer core with layout 1.1 (`organize_execution(execution, client, output_path, execution_path=...)`) and keep its legacy files, links and write order; a `finish_followup` retry on a checkpoint saved before `1.0` calls `upgrade_organization` once at its start: an unversioned report that validates as `1.0` becomes current, any other stays unversioned for the whole retry.

### Interrupt testing

- `tests/test_run_interrupts.py`, layout 1.1 hard-stop property: rows (flow x follow-up clock x PMID 456 behaviour) through the real `run_query`, `organize-evidence --run`, `resume_organization` and `execute-plan --run --organize`, plus legacy fixtures converted on touch. Each row's uninterrupted phase is measured first (helper write count, commit list; never frozen), then rerun with a hard stop at both sides of every `run_records.write_text` replace (`tests/interrupt_flows.guarded`). P1: `summary.json` is absent or equals the last completed commit. P2: every effective file is sealed, loads through its gate and binds to the run. P3: Agent 2 loads it, partial iff no preparation is committed, else the base or follow-up record set (literal digests). P4: the outcome tokens over the stop points follow the flow's spec (e.g. initial `N+P+(B1)+(F1)+`, re-organize `(F1)+(F2)+`). The bypass guard fails any other write, rename, remove, mkdir, link or truncate inside the run directory (`run_records.make_directory` / `journal` excepted), so writer order may change without a table to regenerate.
- `tests/test_interrupt_matrix.py`, live legacy writers (bare-file `organize-evidence`, `finish_followup`): each flow (re-organize after an Organizer failure, both retries, in-place re-organize, caught error after the follow-up preparation, the last also with PMID timeout / not-found on both attempts) is seeded from a legacy fixture, hard-stopped after each file write, with files from both writers (current and as 6206aad wrote them); Agent 2 reads what 6206aad read.
- `tests/test_legacy_runs.py`: the legacy pair rule on `tests/fixtures/legacy_runs/` (run states 861c5a1's writers left) and conversion on touch (Agent 2's outcome and record set unchanged, legacy files untouched, refusals, legacy resume).

## Execution policy

The source organizer uses `source_material_v2`. Agent 1 supplies source references,
native observations with their conditions, and retrieval gaps linked to locators.
Python copies and checks those fields and separates references, registry outcome
tables and other native fields. Agent 2 handles scientific sufficiency, strength,
efficacy and causality, and may request additional evidence through EvidenceRequest.
The organizer produces retrieval-gap records; selected source-grounded requests
now execute through the one-round flow in `AUTOMATIC_FOLLOWUP.md`. Arbitrary
scientific gap re-planning remains unimplemented. Earlier component tests are in
`EVIDENCE_PREPARATION.md` and `EVIDENCE_SELECTION_PILOT.md`.

For NCT studies, Python builds subject-to-locator bindings from saved native
identifiers and explicit study IDs in the question. A single subject is inherited
by its gaps; mixed-study gaps require an explicit subject selection. Gap prose
does not need to repeat the identifier. Unknown source locations stay unlinked.

The Planner follows the same boundary. `stratify_target_evidence_layers`
organizes overlapping source-grounded evidence dimensions, not scientific
strength tiers. Its existing `aggregation.target_translation_layer` key is
retained as an inventory-format name, not a support score. Source-reported
categories, scores, indications and observation conditions remain attributable
to their sources. Positive/negative/inconclusive labels are preserved only if
the source explicitly supplies them; otherwise native observations remain
unjudged. Combining drug evidence with tractability does not authorize Agent 1
to create a highest-support group. Source-based sorting remains allowed under
the existing operation and data-dependency contracts. Agent 2 owns scientific
sufficiency, strength, efficacy and causality assessments.

- Use deterministic templates for common disease-only and exact-pair questions.
- Use QueryManifestV2 for genuinely multi-step questions.
- Resolve identifiers before dependent retrieval.
- Run independent source calls concurrently only after prerequisites pass.
- Enforce record, page, byte, retry, and wall-time limits per source.
- Record success, partial, empty, error, and not-executed states.
- Keep `no_records` separate from a supported negative conclusion.

## Proposed persistence

Use Parquet plus DuckDB. Preserve source-native records under a stable metadata envelope. Keep source records, scores, run metadata, structured claims, and review flags separate. Exclude numerical model confidence until the team approves a calculation.

## Dated updates (newest first)

2026-12-21 Plan collection contract (stage one): steps declare `collection` (scope bounded/complete/exact, limit, required_fields) and target entities `requested_level`; the registry states per-binding capability, discovery pages to the native count on `complete`, and `plan_material_status` reports per (step, source) collection state, field states, molecular level and completion met/not_met. Follow-up candidates come from Plan required fields through `FIELD_EXACT_LOOKUPS`; unmet reasons without a route are recorded in `followup.plan_gaps`. Details: [PLAN_TOOL_EXECUTION](PLAN_TOOL_EXECUTION.md#collection-contract). No new source or scientific classification.

2026-12-03 complete-evidence Agent2: `Agent2EvidenceWorkflow` adds native Python
cards, whole-record/positioned-text batches, traceable hierarchical synthesis and
one bounded local-original readback round over all selected saved records. Python
owns native values/scope/rankings/provenance; one 550B model extracts research text
and synthesizes evidence. Every material retains a processing status. Next-level
full request estimates must shrink, or synthesis remains incomplete. This is one
Agent2, not a multi-agent system. Only new analysis entries default to NIM550B;
the legacy interpreter/CLI is unchanged. Ordinary-message JSON, strict parsing
and socket-blocked mocks do not establish hosted capacity or biomedical quality.
Superseded 2026-12-24: the staged Agent 2 now sends hosted `response_format` json_schema by default (per-batch id-restricted wire schema); ordinary-message JSON remains a per-run option, and the legacy interpreter keeps it.
See [complete-evidence interface](AGENT2_COMPLETE_EVIDENCE.md). Earlier prototype
and historical Agent1 delivery notes below describe their respective versions.

2026-12-03 Agent2 prototype: `agent2_material.Agent2MaterialReader` reads and
source-checks a local run-query handoff, retaining the full ledger locally and
supplying a scoped view. `agent2.TargetDrugEvidenceAnalysisAgent` invokes a
structured model over that view and assembles source-linked TargetDrugLinkCard
and proposed-not-executed EvidenceRequest outputs. Python supplies provenance,
identity/filter/availability scope and existing ranking references. The legacy
Agent2 class/CLI remain separate. No retrieval dispatch, Agent1 rule changes,
new model configuration, confidence scoring or true-model acceptance is added.
Offline mock/reference tests are not biomedical interpretation validation.
See [Agent2 initial implementation](AGENT2_INITIAL.md).

Superseded 2026-12-24 (layout 1.1, see the run directory section above) for the two `material_delivery` entries below: a 1.1 run names Agent 2's material by the manifest's `material` pair; `material_delivery` is written only by the bare-file legacy writers and read by the legacy pair rule.

2026-11-29: the material-delivery entry includes Python basic-record indexes.
Each row references unchanged native fields in the existing preparation, with
stable snapshot/call/pointer and actual Plan/source/entity/group scope. Group
filter/background state remains explicit; unknown requirements are not guessed.
This is structured material organization, not research interpretation, model
all-selection or an Agent2 implementation. Existing Plan-bounded follow-up reuses
local source identity matches and only fetches missing material under the
approved source/operation contract. Original groups remain append-only.


2026-11-27 delivery update: `material_delivery` is generated by Python before
Organizer calls, referencing the existing full preparation/source-record ledger,
Plan/source/filter/isoform context and collection states. Model choices annotate
selected inventory; they do not determine which Plan-returned material remains
available for handoff. A supplemental full ledger replaces only this authoritative
entry; original preparation, groups and raw files remain immutable. Partial
execution and Organizer failure retain available source-file delivery and remain
failed/incomplete. A failed supplement does not discard its acquired raw source.

The existing `agent2.py` consumes `DiseaseTargetEvidence` on a separate older
path. It does not yet read this run-query handoff (superseded 2026-12-03: `agent2_material.Agent2MaterialReader` and `Agent2EvidenceWorkflow` read it; the legacy interpreter CLI, `agent2-legacy` since 2026-12-25, still does not). No Agent 2 implementation,
whole-ledger model input, efficacy judgment or automatic qualification of excluded/
background material is introduced. Technical source availability and scientific
acceptance remain distinct.


2026-11-25 update: `query_uniprot.py` supplies named-target protein identity and
isoform lists during PlanExecutor execution; discovered target sets do not
trigger it. UniProt source snapshots and original mentions are preserved.
`local_material.py` provides Plan-grounded availability/field states, compact
Organizer views, and Python expression inventory/ranking. Source-backed parent
relationships permit gene-background retrieval, never isoform-specific claims.
The full source ledger stays local and all initial results remain immutable
across append-only supplementation. There is no additional gap-finding model.
Missing abstracts and explicit question locators can use existing exact-ID
tools; other needs stay unresolved unless a supported binding exists.

Current hosted executable entry: `agent.py run-query`. It connects runtime-checked
V2 planning, source execution, native evidence inventory/ranking and initial
organization. As of 2026-11-23, bounded follow-up appends separately verified
new-material packets linked to original gaps; it never regenerates original
groups. Gap resolution and conflicts remain unassessed pending review/scoring.
Reference validation, delivery and failure diagnosis remain active.
See `GTC_EXECUTABLE_WORKFLOW.md` for historical live results
and unresolved source gaps; the target architecture below is broader than the
currently executable subset.

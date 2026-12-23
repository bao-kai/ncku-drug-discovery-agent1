# Agent 1 Architecture

Current hosted executable entry: `agent.py run-query`: runtime-checked V2 planning (`natural_language_planner.py`), source execution (`plan_execution.PlanExecutor`), Python evidence inventory/ranking, hosted organization (`execution_organization.py`, `evidence_organizer.py`) and one append-only follow-up round (`automatic_followup.py`). Agent 2 (`agent2_workflow.Agent2EvidenceWorkflow.run_saved`) reads a saved run through `agent2_material.Agent2MaterialReader`; it is a Python API, not a CLI subcommand. The target workflow below is broader than this executable subset; the table gives each layer's status. Project-wide state: "Current state" in [PROJECT_STATUS](../PROJECT_STATUS.md). The dated updates at the end record design steps; a newer entry supersedes an older one.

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
  -> run summary (summary.json, stage_artifacts.RunSummary)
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
| Generic run records | `run_records.py` (atomic JSON save/read, digest, redaction, `error_record`), `strict_json.py` (strict one-object JSON parser) | Leaf utilities for sources, inference, workflows and diagnosis; `diagnosis_stream.py` keeps only the diagnosis subprocess |
| Source verification report | `evidence_verification.py` | Automated structural/source checks plus explicit per-item wording review; semantic review not automated |
| Model initial semantic check experiment | `evidence_semantic_checker.py` | Removed from default runner at user's request; code and failed experiments retained |
| V2 execution compiler | `plan_execution.py`, `agent.py execute-plan` | Source-operation subset live-tested across four sources; arbitrary analysis/filter/aggregation not implemented |
| Execution -> organization bridge | `execution_organization.py` | Four-source preparation and provenance checks; native target grouping; hosted organizer integration live-tested on PDAC–KRAS |
| Conditional source follow-up | `automatic_followup.py` (candidates incl. `planned_candidates`, execution), `execution_organization.py` | Grounded candidate selection (Plan required fields via `operation_registry.FIELD_EXACT_LOOKUPS`), exact-ID cache reuse, one supplemental round, `followup.plan_gaps` for unresolved Plan reasons, affected-group re-organization; PMID path live-tested |
| Hosted model roles | `model_roles.py` (`ROLES`: planner, organizer, agent2, semantic_checker, diagnoser; `nim_client`), `nim_inference.py` | Implemented; see [MODEL_CONFIGURATION](MODEL_CONFIGURATION.md) |
| Agent 2 complete evidence | `agent2_material.py` (reader trust boundary), `agent2_workflow.py`, `agent2_nim.py` | Offline-validated only; see [AGENT2_COMPLETE_EVIDENCE](AGENT2_COMPLETE_EVIDENCE.md) |
| Stage artifacts + Agent 1 -> Agent 2 handoff | `stage_artifacts.py`: `ExecutionReport`, `OrganizationReport`, `RunSummary`, `Agent2Report`, `load_linked_run` | Implemented 2026-12-20; contract below |

Evidence-stage import layers, bottom -> top (enforced by `tests/test_import_layers.py` over root modules and root packages such as `tools/`: no runtime import cycle incl. function-local, relative, self and literal `importlib.import_module`/`__import__` imports, `TYPE_CHECKING` imports excluded as non-runtime; no upward or function-local import between these modules; no library imports a script. Not seen: non-literal dynamic imports and `sys.modules` manipulation): `evidence_models` -> `evidence_selection`, `evidence_packet`, `organizer_wire` -> `execution_coverage`, `automatic_followup`, `filter_assessment` -> `local_material` -> `evidence_preparation` -> `evidence_organizer` -> `evidence_verification` -> `execution_organization`.

## Stage artifacts and the Agent 1 -> Agent 2 handoff

`stage_artifacts.py` owns, per artifact, the Pydantic model, `load_*`, `save_*` and the version gate; it imports only `run_records`, and every stage imports it (`tests/test_import_layers.py`). Writers build the JSON document and `save_*` validates it against the current model before writing it unchanged; `load_*` returns the typed model, whose `document()` equals the saved JSON values (strict types, no coercion, absent keys stay absent). Diagnosis (`compact_error_diagnosis.py`) still reads partial artifacts raw on purpose.

| Artifact | File | Writer | Current version | Prior versions |
| --- | --- | --- | --- | --- |
| `ExecutionReport` | `execution.json`, `*.followup.execution.json` | `PlanExecutor.run`, `automatic_followup.execute_followups` | `1.0` (unchanged) | none; fields missing in earlier 1.0 writers are optional; fixture/replay top-level keys kept |
| `OrganizationReport` | `organization.json` | `organize_execution`, `finish_followup` | `1.0` | unversioned: identity adapter; `initial_*` keys accepted only there |
| `RunSummary` | `summary.json` | `agent1_workflow._run_query`, `run_query` error path | `1.0` | unversioned with `run_id`: identity adapter, `question` and `delivery` `execution_file`/`analysis_step_ids`/`scope` optional; without `run_id`: rejected |
| `Agent2Report` | Agent 2 `run_*/report.json` | `Agent2EvidenceWorkflow.run` | `1.0` | unversioned: identity adapter |

Only an absent `schema_version` key means unversioned; any other value (an explicit `null` included) raises `ArtifactVersionError` naming file, found and supported versions, and so does a prior-version document its adapter does not accept. In the current version, keys a prior version may lack are required and non-null, and summary, summary stages (stage entries included)/delivery and organization keys hold no `null` except organization `source_execution_file` and delivery `execution_file` (organized without a saved execution path).

Every stage artifact, preparation (initial, follow-up, supplement) and Agent 2 file is written through `run_records.write_text`: a uniquely named, exclusively created temp file in the same directory (`~` + 8 random characters, never longer than an artifact name, so any path a plain write can open stays writable), then `os.replace`, so a stop mid-write leaves the previous file whole, a sibling file is never overwritten and concurrent writers of one path each publish whole JSON (last replace wins); bytes equal a plain `Path.write_text`.

`summary.json` is the entry point of a linked run: `load_linked_run(summary)` loads summary, organization (`delivery.organization_file`, else the sibling `organization.json`) and execution through their gates. Pair rule, the one 6206aad's `Agent2MaterialReader` applied, in every state a writer leaves (retries and hard stops included): delivery = the summary's `material_delivery`, else the organization's; execution = its `execution_file`, else the summary's `delivery.execution_file`; preparation = its `preparation_file`, else the organization's `prepared_input_file`; no saved preparation = a source-only partial. A preparation that does not match its execution fails `Agent2MaterialReader`'s recompute, as on main. Checks: the organization, both saved deliveries and the execution carry the summary `run_id`; organization `research_question` and execution `manifest.original_question` equal the summary `question` as the planner plans it (`str.strip()`; unversioned summaries: the execution's); research clarification and human-confirmed scope are bound to the run and agree between summary and execution. `tests/test_interrupt_matrix.py` pins the rule: for every flow (initial run, both retries, in-place re-organization, caught error after the follow-up preparation, the last also with the same PMID timeout or not-found on both attempts), driven through the real `agent1_workflow._run_query` with mocked planner, executor, Organizer and tools and hard-stopped after each file write, with files from both writers, Agent 2 reads what 6206aad read.

Integrity within a run = run/question binding (the checks above) + `Agent2MaterialReader`'s recompute of the preparation from its execution. Nothing else binds file content: writers rewrite files in place before the artifact that links them is re-saved (a `finish_followup` retry, `organize-evidence` in place), so a recorded content check would reject normal mid-retry states that 6206aad read. A `finish_followup` retry on a checkpoint saved before `1.0` calls `upgrade_organization` once at its start: an unversioned report that validates as `1.0` becomes current; any other stays legacy for the whole retry, written unversioned as main wrote it. The summary path is resolved first, as 6206aad did, so a summary opened through a link finds its real siblings; linked paths are anchored on the directory of the artifact that names them, never on the process cwd, and never rewritten through `realpath`: writers record absolute paths; a relative one (pre-1.0 `prepared_input_file` under a relative output path, always beside its report) names the file of that name in the artifact's directory.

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
path. It does not yet read this run-query handoff (superseded 2026-12-03: `agent2_material.Agent2MaterialReader` and `Agent2EvidenceWorkflow` read it; the legacy `agent2` CLI still does not). No Agent 2 implementation,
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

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
| Conditional source follow-up | `automatic_followup.py` (candidates incl. `planned_candidates`, execution), `execution_organization.py` | Grounded candidate selection, exact-ID cache reuse, one supplemental round and affected-group re-organization; PMID path live-tested |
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

`summary.json` is the entry point of a linked run: `load_linked_run(summary)` loads summary, organization (`delivery.organization_file`, else the sibling `organization.json`) and execution through their gates and checks: organization, every saved material delivery (summary's and organization's) and execution carry the summary `run_id`; organization `research_question` and execution `manifest.original_question` equal the summary `question` (an unversioned summary without one: the organization's equals the execution's); summary `research_clarification` equals the execution's, each saved clarification and `human_confirmed_context` names this `run_id` and question, and `scope_basis` is present iff the execution has a `human_confirmed_context` with that `approval_basis`. The effective (execution, preparation) pair comes from the organization: (follow-up execution, follow-up preparation) when it saved a follow-up execution, else (original execution, `prepared_input_file`); without an organization, the summary's delivery. The organization's delivery owns that pair (every Organizer write re-saves it) and must name it, `Agent2MaterialReader` forwards it; the summary's copy is a run-query-time record that a retry or `organize-evidence` in place leaves stale, so it is only run-id checked, and it is forwarded and must name the pair only when the organization has no delivery. A forwarded delivery's `execution_file` may be `null` only for an organization without a saved execution (no `source_execution_file`, no follow-up). Known transient: an in-place re-organization of a finished follow-up run, interrupted before its follow-up, delivers its own checkpoint's base pair (fewer records than the previous revision, which main read through the summary) until it finishes.

Current runs are content-bound: each `1.0` artifact records the SHA256 of the raw bytes of the files it binds, read by its own save in the same write that publishes the link. An artifact binds only files whose writer re-saves that artifact after (re)writing them, so no writer path leaves a stale hash. Summary `delivery.content_sha256` (`save_summary`, run-query writer): `execution` only (base, `delivery.execution_file`). The summary binds neither the preparation and follow-up files nor `organization.json`: `organize-evidence` in place and a `finish_followup` retry rewrite them without re-saving the summary. Organization `content_sha256` (`save_organization`, every checkpoint): `execution` (`source_execution_file`), `preparation` (`prepared_input_file`), `followup_execution` and `followup_preparation` (`followup.execution_file` / `prepared_input_file`). So the bindings of every published checkpoint are self-consistent, also while the Organizer runs or after a hard stop, when the summary still binds the execution alone; a checkpoint loads when its pairing checks pass too (the one after the follow-up execution write and before its preparation write, with calls appended, is rejected by the pairing check, as on main). A save always rebinds the files as they are and never checks earlier hashes, so a `finish_followup` retry (also after a caught error that saved a `workflow_error` summary), a re-organization in place and a second run at the same path write and load as on main. A `finish_followup` retry on a checkpoint saved before `1.0` calls `upgrade_organization` once at its start: an unversioned report that validates as `1.0` becomes current; any other stays legacy for the whole retry, written unversioned without hashes as main wrote it, and loads through the legacy checks. Paths are anchored on the directory of the artifact that names them, never on the process cwd, and never resolved through symlinks or junctions: writers record absolute paths; a relative one (pre-1.0 `prepared_input_file` under a relative output path, always beside its report) names the file of that name in the artifact's directory. `load_linked_run` reads each file once and parses and hashes the same bytes (`LinkedRun.preparation` carries the preparation `Agent2MaterialReader` checks); for each current summary or organization the recorded roles must equal the linked ones and every hash must match, and every effective file (base, effective execution, effective preparation) must be bound by one of them, else reject (missing `content_sha256` fails the gate). The base is the summary's `delivery.execution_file`, and the organization's `source_execution_file` must name it.

Guarantee: accidental mismatch only. A stale, partial or other-run file that differs from what the artifacts' last saves read is rejected at load. Hashes are unkeyed, so whoever can write the files can rewrite the hashes; accepted limits:

- A byte-identical copy at another path the artifacts name passes (hashes bind content, not location).
- Restoring older linked files and saving the matching older report again rebinds them (re-review finding 13).
- Saving an old unversioned report over a current one makes the run legacy, which carries no hashes (re-review finding 21).

Unversioned (legacy) runs carry no hashes: their chain checks guard against accidental mismatch, not deliberate forgery (a renamed, markerless follow-up copy with the organization hidden passes). Two linked paths are the same file when they are lexically equal, case-normalized (`os.path.normcase(os.path.abspath(...))`), or name the same existing file (`os.path.samefile`); recorded paths are never rewritten through `realpath`, so a run written through a junction or symlink loads through either name. A follow-up is the organization's `followup.execution_file`, a file named `*.followup.execution.json` or an execution with a `followup_round` call (no original carries one). The base is the original execution named by every declaration that is not a follow-up: summary `delivery.execution_file`, organization `source_execution_file` (prior organizers named the follow-up there and kept the original as `initial_source_execution_file`) and `initial_source_execution_file`; these must name one file. A follow-up is never a base.

Either way only the base stands unverified: any other effective execution must extend the saved base by appending only, every original call, step and top-level value unchanged, status changed only by the follow-up writer's downgrade (an appended `error` call -> `incomplete`); a hidden or missing base rejects it. A follow-up interrupted before its preparation write keeps the original preparation only while it appended nothing. Native values of the preparation are then checked by `Agent2MaterialReader` against a recompute ([AGENT2_COMPLETE_EVIDENCE](AGENT2_COMPLETE_EVIDENCE.md)).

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

2026-12-03 complete-evidence Agent2: `Agent2EvidenceWorkflow` adds native Python
cards, whole-record/positioned-text batches, traceable hierarchical synthesis and
one bounded local-original readback round over all selected saved records. Python
owns native values/scope/rankings/provenance; one 550B model extracts research text
and synthesizes evidence. Every material retains a processing status. Next-level
full request estimates must shrink, or synthesis remains incomplete. This is one
Agent2, not a multi-agent system. Only new analysis entries default to NIM550B;
the legacy interpreter/CLI is unchanged. Ordinary-message JSON, strict parsing
and socket-blocked mocks do not establish hosted capacity or biomedical quality.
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

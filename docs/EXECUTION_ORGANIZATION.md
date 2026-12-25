# Plan tools -> evidence organization

Implemented 2026-11-08 in `execution_organization.py`. The bridge uses the existing
NVIDIA hosted `source_material_v2` organizer and source verifier. Conditional,
source-grounded one-round supplementation is now connected; see
`AUTOMATIC_FOLLOWUP.md`. No additional model reviewer is added.

## Entry points

Execute a Plan into a new empty run directory (layout 1.1, see [ARCHITECTURE](ARCHITECTURE.md)), then automatically organize the successfully collected material:

```powershell
.venv\Scripts\python.exe agent.py execute-plan --plan YOUR_PLAN.json --run outputs/YOUR_RUN --organize
```

Organize an existing run again without repeating its source queries: each call is a new organizer attempt on the run's base execution; a legacy run directory is converted to layout 1.1 first (the follow-up round can still send new Europe PMC / ClinicalTrials.gov requests, see [AUTOMATIC_FOLLOWUP](AUTOMATIC_FOLLOWUP.md)):

```powershell
.venv\Scripts\python.exe agent.py organize-evidence --run outputs/YOUR_RUN
```

Bare-file forms write the legacy in-place files instead of a run directory: `execute-plan --plan P --output EXECUTION.json [--organize]` and `organize-evidence --execution EXECUTION.json --output ORGANIZATION.json`.

Both use `NVIDIA_API_KEY` in the existing project `.env` and the existing hosted
model. Each group gets one initial model request, with no hidden SDK retries or
automatic repair calls. Groups receiving supplemental context get one additional
organization request. The full 13-group PDAC collection uses 13 initial requests.
There is no forced truncation of model input or source records; very large groups
may encounter provider context limits and remain explicit failures.

## Transfer and provenance

The bridge consumes native association rows, target-drug rows, tractability,
ChEMBL mechanisms, ClinicalTrials.gov studies and Europe PMC core records.
Identity and target-mapping responses remain in the original execution audit;
they are not presented as additional drug or efficacy observations.

Each prepared record retains `execution_origin` with run ID, call ID and its
JSON Pointer into the original response. Its source, URL, retrieval timestamp
and exact native value are checked against that response before model inference.
The output links to the saved execution file and preparation file. Selected
`source_facts` provide field pointers relative to each prepared record, so the
original path is `execution_origin.json_pointer + source_fact.json_pointer`.

The model selects evidence IDs and identifies missing material. Python copies
the actual fields into `claims`/`review_flags` and `source_facts`; it does not ask
the model to transcribe values. Model text is re-parsed and assembled again by
the existing verifier. Raw model text, reasoning, source records and verification
results are saved. Results are checkpointed after each group.

Open Targets calls sharing a **native returned target ID** are combined into
one group: association, drugs and tractability for KRAS can be seen together.
Different endpoint record shapes do not create synthetic absent-field evidence.
Other sources retain their call groups; no cross-source identity is inferred
from similar names or membership in a ChEMBL protein complex.

Truncation, successful empty searches, failed calls and partial operations remain
in the collection ledger. Failed retrieval is not fabricated into an empty fact.
`references_validated` means assembly/reference checks passed, not scientific
approval. Verification can still be `needs_review`. Group-local missing-material
flags are not globally confirmed gaps. Only explicitly selected, source-grounded
requests can trigger the bounded follow-up flow after checking collected records.

## Research-content classification (`research_content_v1`)

Added 2026-12-23 in `research_classification.py`; used by `evidence_preparation.selection_input`, `evidence_organizer.run_prepared_group` / `assemble_organizer_selection`, `organizer_wire.prepare_selection_request` and `evidence_verification.verify_evidence_result`.

- Axes, kept apart: data source (Python, from the record: adapter, native `datasource_id` (never inferred from a call ID), `record_id`, `snapshot_id`, run, URL, `call_id`, origin pointer); study type (model: `original_research`, `review`, `trial_registration`, `database_record`, `undetermined`); evidence types (model, multi-label subset of `mutation`, `rna`, `protein`, `functional`, `clinical`).
- Model output: `research_classifications[]`, one item per `record_index` (packet `records.rows` order). Every label cites `support[]` = native catalog `evidence_id` + verbatim `quote`.
- Python verification per support: populated `raw_record` unit, unit contains that record, quote (whitespace-normalised, case-sensitive) found in a string leaf of that record's native field, leaf key not a source/locator key (`PROVENANCE_KEYS`: `id`, `source`, `pmid`, `doi`, `nctId`, `datasourceId`, `datatypeId`, ...), quote not contained in a string argument of the retrieving call (search terms). Output keeps `field_pointer`, record-relative `quote_pointers` and `origin_quote_pointers` (= `execution_origin.json_pointer` + leaf pointer).
- Failed support -> label dropped into `rejected_model_labels` with a reason code; a study type without verified support becomes `undetermined` (`support_failed_verification` / `model_label_without_support`). Every group record gets an entry: unclassified ones carry `not_classified_by_model` or `no_quotable_native_text_in_packet`. Unlisted evidence types mean "not established from cited text", never a negative finding.
- Structural errors (record index outside the packet, duplicate record, duplicate evidence type, unknown evidence ID) make the response `invalid_response`.
- Python checks traceability only; label semantics stay model interpretation. No source-name, datasource or search-hit inference, no efficacy judgment, no ranking, no score.
- Contract: default on for `references_v1` preparations; the model result records `research_classification_contract`; verification replays with the saved value (absent = legacy output). Ablation: `query_context['research_classification_contract'] = None` before `selection_input` -> legacy schema, prompt and assembly without classification; the setting is never sent to the model.
- Known limit: a database row (e.g. Open Targets association) usually has no native text that states its study type, so it stays `undetermined` unless a non-locator field says so.

## Cross-target comparison (`research_target_comparison_v1`)

Added 2026-12-23 in `research_comparison.compare_targets(execution, preparation, organization, target_refs)`; pure Python, no model or source call.

- Trigger: only an explicit Plan step `compare_evidence_types`. `research_comparison.plan_comparisons`, called by `execution_organization._complete` after the follow-up (every organize path: run-query, `organize-evidence`, `execute-plan --organize`, layout 1.1 attempts, `resume_organization`), writes one entry per such step into the organization report key `target_comparisons`; no such step -> key absent, report unchanged. Targets = the step's `entity_refs` of Plan type `target` (other refs ignored).
- Entry: `step_id`, `target_refs`, `execution_step_status`, `status` (`compared` + `comparison`, or `not_run` + `reason`: executor step not `success`, or `compare_targets` rejected the refs/inputs), `material_scope` and `followup_material_not_compared` (follow-up status, accepted/failed supplement and network-call counts). Only records from the direct and transitive dependencies listed in `input_step_ids` contribute. Compared on the first-pass pair (base execution + its preparation) only; follow-up material is never counted.
- Shared original studies use the union of linked citation IDs across targets. A shared PMID still matches when just one source adds a DOI. Conflicting IDs of the same kind prevent a shared-study claim.
- Resume: `target_comparisons` is a follow-up-stage key -> a resumed attempt drops the interrupted attempt's copy and recomputes it.
- The executor records a pending request. When retrieval conditions differ, the Organizer retains each inventory and reports the comparison limits.

- Inputs, one run (run IDs must match, else `ValueError`): the saved execution dict (resolved entities in `steps[].result.entities`, step status), its first-pass `EvidencePreparation` (or dict), the organization report dict (`groups[].result` + `groups[].verification`), and >= 2 Plan `entity_refs` of type `target` with distinct resolved native IDs. Callers pass a pair already verified by the existing readers (`Agent2MaterialReader` / organization pair); this function does not recompute the preparation. `supplements` (follow-up material) are not compared and appear as a gap.
- Record -> target: Open Targets via `query_context['native_target_scopes']` (native target ID = the target's resolved ID); other sources via `retrieval_subject_scopes` of the record's call naming exactly one target. A call naming two compared targets -> `shared_records_not_attributed`; a Plan step naming two -> `shared_steps_not_attributed` (its gaps and profile not attributed). Never from names in text.
- Usable classification: group `references_validated`, verification `needs_review` or `source_reviewed_within_scope`, result `research_classification_contract == research_content_v1`. Otherwise the record counts under `records_without_usable_classification` (`group_not_organized`, `group_not_verified`, `no_current_classification_contract` = legacy/ablation output or Python expression group).
- Study unit: stable citation IDs from the record (`pmid`, `pmcid`, `doi`, single-PMID `literature`); records sharing any ID merge into one study, every source record kept. No ID -> `no_stable_citation_id`; several PMIDs -> `record_cites_multiple_publications`. Study type = the verified labels of its records (`undetermined` ignored); two different labels or IDs -> `conflicting_study_type`.
- Counts per target: `distinct_citable_studies`, `study_type_counts`, `study_type_coverage` (determined / citable), `original_research_studies` = denominator, `evidence_types[t]` = {numerator, denominator, proportion} (multi-label, once per study; denominator 0 -> `NA`), `original_studies_without_evidence_type`, `original_studies[]` with citation IDs and source records (data source, verified supports). Reviews, trial registrations, database records, undetermined, conflicting and unclassified never enter the denominator; unknown is reported apart, never as zero.
- Comparability axes, each `consistent` / `different` / `not_established` with per-target values and reason: `disease` (verified disease entities of the target's own Plan steps), `query` (source, tool, arguments of attributed calls with the target's own ID/names masked), `search_period` (matching Europe PMC searches have no implicit date filter; other periods remain unverified; retrieval times listed), `inclusion` (operation, sources, filters, collection, ranking, aggregation of own steps, target masked), `molecular_level` (Plan `requested_level` + subject `evidence_scope`; missing level -> `not_established`), `classification` (contract of every attributed record), `truncation` (truncated attributed collections), `gaps` (unsuccessful own steps/calls, unusable classifications, supplements). `status = comparable` only when all are `consistent`; otherwise `not_comparable_axes` lists why.
- Counts are an inventory under model-interpreted labels verified for quote traceability only: not evidence strength, efficacy or ranking; no score or weight. `studies_attributed_to_several_targets` lists studies counted under more than one target.
- Known limits: masking replaces only whole target names/IDs; studies cited only inside nested native fields are not counted; Open Targets rows rarely carry verified `original_research` labels (see the classification limit above).

## Selection audits (opt-in, 2026-12-24)

- `prepare_execution` writes `query_context['selection_audits']` = `filter_assessment.selection_audit_ledger(execution)` only when a filter/rank step result carries `selection_audit`; `verify_execution_preparation` compares it (missing = empty). Contract, scope and reader behaviour: [AGENT2_COMPLETE_EVIDENCE](AGENT2_COMPLETE_EVIDENCE.md) (Selection audits).
- The ledger is compact (counts, state, `audit_pointer`); per-row audits stay in the execution so the per-group model context does not repeat them. `executed_filters` (and the report's `target_selection_results`) omit the stored `selection_audit` annex.
- The Executor stores the full audit in each successful filter or rank result. The organization report and `filter_answer` omit per-row details.

## Tests and real runs

- Final full offline suite: **288 passed in 5.51 seconds**.
- Offline tests cover four-source transfer, raw-value and provenance tampering,
  native target grouping, absence semantics, failed/empty sources, invalid model
  references, no hidden retries, and preservation of the original execution file.
- Complete earlier PDAC execution: **223 native records, 13 groups** prepared and
  checked against saved responses, without additional model calls.
  Artifact: `outputs/plan_organization_20261108/four_sources_v3.preparation.json`.
- Small PDAC–KRAS integration: 4 real database calls, then source organization.
  Initial call-level grouping produced false missing-material flags for the other
  packet. A scope prompt alone still left one such flag; native target grouping
  fixed this concrete case. Initial/v2 results are retained for audit.
- Final `organization_v3.json`: **one NIM call, 14.938 s**, association score,
  datasource scores and tractability selected from exact native fields; **zero
  review_flags**, automatic reference checks passed. Overall verification remains
  `needs_review` because no named semantic reviewer has approved the wording/scope.
- Three live iterations used **5 NIM calls total** (2 + 2 + 1). The final grouping
  change did not repeat database retrieval. This is an integration smoke test,
  not a generalization or quality benchmark across all 13 full-data groups.

Exact-ID cache reconciliation and organizer-to-follow-up execution are now
connected in `AUTOMATIC_FOLLOWUP.md`; unrestricted semantic gap reconciliation
remains outside scope. Unsupported Plan operations remain unsupported by the
source executor, as documented in `PLAN_TOOL_EXECUTION.md`.

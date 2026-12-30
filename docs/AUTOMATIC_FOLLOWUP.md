# One-round evidence follow-up

## Collection direction (51-15)

Agent 2 derives `collection_directions` for referenced Open Targets nodes from original row pointers. A disease's associated targets give `disease_to_targets`. A target's drug candidates give `target_to_drugs`. Its baseline expression rows give `target_to_expression`. A merged node carries every recognized direction among its records.

A proposal without a lookup ID that references these lists must declare a single matching `collection_direction`. Missing direction gives `collection_direction_unspecified`. Reversed, unknown, unrelated or mixed directions give `collection_direction_mismatch`. Rejection applies only to that request. The direction cannot authorize retrieval. Requests with a lookup ID must omit the direction and still use the existing selected lookup contract. Neither a matching label nor an allowed lookup ID verifies arbitrary request prose. There is no inference about unreturned rows. See [controls](AGENT2_COMPLETE_EVIDENCE.md#citation-fields-and-collection-direction-51-14-and-51-15).

## Proposal isolation (58)

Agent 2 checks each `evidence_requests` row in the original model response before propagating needs or linking question gaps. The synthesis call in `model_calls.json` and the report records `rejected_requests` with zero-based indices and reasons. A non-list value rejects the field with `invalid_list` and null index. An invalid row, unknown reference, unknown request ID or unrelated option drops only that row. See `raw_result.json` for the original reply and `parsed.json` for accepted proposals. Valid claims and other requests survive. A request without an ID remains a proposal only. Reanalysis has no available options, so any repeated lookup ID is rejected and cannot start a second round.

## Question links (49-10 to 12)

For [full Agent 2 question coverage](AGENT2_COMPLETE_EVIDENCE.md#question-feedback-and-final-report-49-10-to-12), a selected proposal can serve multiple questions. Each linked proposal origin in `requests.json` and the saved execution carries its `request_id` and a `question_gaps` mapping from question ID to the original gap. One native call serves all origins of the same request. Only validated explicit research requests initiate lookups. An assessment by itself cannot dispatch anything. This leaves the earlier Agent 1 Plan round unchanged.

## Python delivery (2026-12-27)

Agent 1 commits the original verified pair before issuing Plan lookups. Python uses the existing question identifiers and Plan-required missing abstracts, deduplicates requests and dispatches at most one round. Other gaps such as truncation remain visible without expanding retrieval. Inspect `summary.json` under `delivery.followup` and the effective execution for actual outcomes. A lookup attempt alone does not resolve a gap. The optional Organizer appendix cannot request another round. Organizer-driven supplementation below describes the legacy path.

For each dispatched Plan lookup returning `error`, `not_found` or `unavailable`, `delivery.followup.plan_gaps` includes one `unresolved_lookup` outcome. The call ID links to the execution for details. A field-level `lookup_dispatched` row describes routing only. The separate outcome retains the source, tool, identifier arguments and status even when the original run lacks a collection contract. A failed lookup cannot establish absence of evidence.

For each unresolved lookup, `step_id` still identifies the follow-up itself. `origin_step_ids` lists distinct base steps whose returned data contained the identifier, in first locator order. A step may merely cite the identifier. Its presence here does not establish that its Plan requirements triggered the lookup. `from_original_question` is true only for an explicit manifest locator at `/original_question`. Both can apply to a single deduplicated lookup. Unresolved links contribute no step ID. An empty list alone does not imply a question origin.

When the base execution completed, `execute-plan --run` still runs a requested `--organize` or explicit comparison after a failed lookup. An incomplete run still exits nonzero. A failed base execution remains ineligible.

## Agent 2 proposal handoff (2026-12-26)

The full `agent2` command and unscoped `Agent2EvidenceWorkflow.run_saved` first analyze the saved material. The Agent 1 Plan pass remains independent. [lookup_options](../evidence_feedback.py) offers ready lookups for native NCT, PMID and PMCID identifiers and the next page of an existing search. Each synthesis batch sees only options linked to its nodes or explicit question identifiers. Agent 2 supplies the missing material, reason, references and optional request_id. Python rejects unknown or unrelated IDs before any retrieval. No free-text arguments are executed.

After a completed first analysis, Agent 1 executes all distinct selected IDs once as a single round, preserving every proposal origin. One round can mean multiple source calls. Already available or attempted lookups are excluded. No new source call occurs for an unbound proposal, an incomplete analysis or a scoped analysis. The initial report captures proposals as of synthesis. `feedback/requests.json` records actual outcomes. The snapshot at `feedback/summary.json` preserves the original run ID and separate call history. The original Agent 1 run stays unchanged.

New records trigger one incremental analysis under `feedback/analysis/`. Agent 2 reuses eligible extractions from the initial pass, extracts new or changed text and synthesizes the entire augmented snapshot again. See [reuse conditions](AGENT2_COMPLETE_EVIDENCE.md#incremental-feedback-analysis-2026-12-26). No further automatic lookup follows it. When nothing new is delivered the initial answer stands. In either case see the returned report's `material_status.agent2_feedback` for outcomes and paths if a pass ran. Source failure does not mean negative evidence. The analysis status concerns selected material only. Rerunning from the original summary starts a separate analysis and can repeat calls.

### Explicit lookup API

The separate [feedback API](../evidence_feedback.py) consumes an existing Agent 2 report in its original directory and the unchanged Agent 1 summary. Proposal numbers start at 1 in report.evidence_requests. Agent 1 checks the input fingerprint, question, proposal text and synthesis dependencies. Candidate IDs come from the existing source catalog, never from generated arguments or instructions.

```python
from evidence_feedback import proposal_candidates, run_feedback

reader, proposal, candidates = proposal_candidates(summary, report_path, number)
# Only after selecting a ready catalog ID for the requested material and authorizing the source call:
result = run_feedback(summary, report_path, number, request_id, empty_output_dir)
```

A candidate is a possible lookup, not a semantic match. Its origin must be a native record in a referenced input node, a continuation of that record's search, or an explicit original-question identifier. Multiple candidates can refer to different subjects. Compare the proposal with the actual identifier, requested fields and scope before dispatch. Empty, available and attempted choices cause no new call. Unmapped needs stay proposals. One invocation executes one selected lookup. No prose-based search, automatic loop or automatic model rerun.

Use the new directory's summary.json for subsequent analysis. The snapshot preserves the source run ID, appends a call with the proposal origin and rebuilds preparation. Source errors are recorded as incomplete. A returned record alone does not resolve the research question. Duplicate checks apply to the supplied snapshot, not to independent branches of the same earlier snapshot. The existing Plan-driven pass below is unchanged.

## Current dispatch (2026-11-25)

Source records are saved first. Python compares Plan/source availability and
native fields, preserving zero, false, null, absent, empty result, unqueried and
source failure as distinct states. The model does not decide new research needs.
`planned_material_gaps` links Python-selected requests to supplements; original
model review flags remain unchanged and do not themselves trigger retrieval.

Executable gap bindings currently cover exact NCT/PMID/PMCID locators explicitly
requested in the question and Plan-required fields missing from returned records that have a registered exact lookup (`operation_registry.FIELD_EXACT_LOOKUPS`; today only `europe_pmc` `/abstractText` -> `get_publication_by_pmid`).
A field is Plan-required when the origin step's `collection.required_fields` names it, else when the binding default does (`operation_registry.plan_required_fields`).
Complete cached abstracts are reused; an attempted identical lookup is not repeated.
After the one round, `followup.plan_gaps` lists every unmet Plan completion reason (`local_material.plan_gap_followup`): `lookup_dispatched` / `lookup_not_dispatched` for fields with an exact lookup, `unresolved_no_followup_route` for everything else (collection scope, unsupported requests, molecular level, fields without a lookup).
Other missing fields and unavailable/unexecuted sources remain visible in `material_requirements` and `plan_material_status`.
A generic new source query or scientific sufficiency decision is not inferred; exhaustive pagination happens only in execution when the Plan declares `collection.scope="complete"` (docs/PLAN_TOOL_EXECUTION.md). Existing one-round limits remain.

Gap accounting and dispatch are independent of Organizer JSON success. A failed
initial group remains failed even when its grounded supplement succeeds. Empty
initial material can still dispatch an explicit question locator. New records
are appended, never used to rewrite old claims or citations.

Q6-style normal-tissue expression is a Python-produced native inventory with
the already requested source/method/unit-specific relative ranking. All rows
and source pointers are retained and independently checked; this is not model
interpretation or a biological safety conclusion. Other Organizer inputs use
Plan-local field views and local selectors, with full-run availability summaries
to avoid confusing outside-packet material with missing source data. The full
source ledger is saved locally. No live validation has been performed for this
revision. Evidence: `outputs/plan_local_material_20261124/`.

The sections below describe the previous model-selected dispatch and the
unchanged source bindings/append-only storage. Current workflow dispatch follows
the narrower Python selection described above.

**Current status (2026-11-23): reconnected as append-only supplementation at the
user's request.** Initial organized content, citations and verification remain
unchanged. Only newly supplied material is organized; accepted supplements are
appended with original gap links. Failure diagnosis remains active. No scoring
mechanism or automatic conflict/gap-resolution decision has been introduced.

Implemented 2026-11-08. Both `agent.py execute-plan --organize` and
`agent.py organize-evidence` use the same conditional follow-up flow:

**organization -> grounded request selection -> cache check -> source tool ->
organize only supplemental material -> verify -> append accepted packets.**

## Request binding

`automatic_followup.py` builds candidates from native NCT/PMID/PMCID fields,
native continuation tokens, and identifiers explicitly present in the original
user question. It does not extract commands or guessed IDs from model gap prose.

The existing organizer may select `followup_request_id` on a `review_flags` item.
Python supplies the source/tool/parameters and original locator. The response
schema enumerates valid candidates, and runtime verification checks them again.
The model does not receive permission to invent a new tool or search expression.

| Selected material | Binding |
| --- | --- |
| Study record | `get_clinical_trial(nct_id)` |
| Publication metadata/abstract | `get_publication_by_pmid(pmid)` |
| Available full text | `get_open_access_full_text(pmcid)` |
| More studies for an existing search | Same `search_clinical_trials` parameters + native next page token |
| More publications for an existing search | Same `search_publications` query + native next cursor |

Search continuation is one further page of up to 20 records, only if selected.
It is not automatic exhaustive pagination. The bridge does not broaden keywords,
change ranking/date filters, or invent another database query to answer a gap.
Unmapped scientific questions remain explicit unresolved flags.

## Cache, limits and append-only organization

Before calling a tool, Python checks **all records in the current execution**,
including records outside the current organizer group. It does not claim to
search every historical file in the workspace. A cached exact-ID result is
organized as supplemental material without another source request; only the
requested matching record is used, not every study in its search page. Records
already visible to the originating group do not trigger another Organizer call.

Duplicate requests across groups are merged. An already attempted identical
request is not silently retried. At most one supplemental network round is run;
subsequent generated requests remain unresolved with their disposition. A new
PMCID learned from a PMID supplement cannot initiate a second supplemental round.

Initial `groups`, their preparation file and source execution reference remain
unchanged. Accepted packets are appended under `supplements`; each has its own
group ID, preparation file, result, verification and `origin_flags` identifying
the original group and flag index. Evidence IDs are local to each packet and
are never merged into the original ID namespace. The model receives only the
supplemental records and original gap descriptions, not the old organized result.
The complete source ledger remains in local preparation files to verify native
collection counts; it is not all sent as record content to the model.

Failed packets remain in `followup.failed_supplements`, are not added to accepted
content, and keep the overall workflow incomplete for failure diagnosis. They do
not invalidate or overwrite an accepted original packet. Original review flags
are retained, with `gap_resolution` and `comparison_with_original` recorded as
`not_assessed`. Receiving new evidence does not prove the gap is resolved. Old
and new findings coexist for review, including potential conflicts; neither
supersedes the other automatically. No second supplemental round is triggered.

Transport errors, not-found records and unavailable full text remain distinct.
They never become fabricated empty evidence or a resolved gap. Other validated
groups can still request follow-up when a group has an invalid model response.

## Saved chain

For an organization output `result.json`, retain:

- `result.preparation.json`: initial model input and records.
- `result.followup.execution.json`: original source calls plus supplemental raw
  responses, original locator/flag links and `followup_round=1`.
- `result.followup.preparation.json`: augmented source ledger.
- `result.supplement.N.preparation.json`: independent supplemental group and its
  input/catalog; original group records are not added to its selectable content.
- `result.json`: original groups, accepted supplements, failed supplement records,
  request decisions, returned snapshot IDs, verification and unresolved flags.

Follow-up files are written only when requests/flags need processing. Existing
source execution files cannot be overwritten by these derived output paths.
No API keys are included in the audit.

## Validation

Append-only offline validation (2026-11-23) covers exact original-result
preservation, new-record-only model inputs, separate independently verifiable
citations, cached record reuse, rejected references, verification/transport
failures, Diagnoser visibility and stopping after one round. No new live calls
were made for this change. See `outputs/append_followup_20261123/`.

The following live results describe the historical replacement flow, not live
validation of the new append-only implementation.

Full offline suite: **303 passed in 5.24 seconds**.

Live fixture replays the previously collected NCT01767311 native record and asks
for the original abstract of its cited PMID40042496. It is a follow-up integration
test, not a newly generated Planner benchmark or a biomedical efficacy evaluation.

`outputs/automatic_followup_20261108/organization.json` demonstrates:

1. Initial organizer identifies missing abstract and selects the grounded PMID
   request, linked to the original trial reference and NCT subject.
2. One live Europe PMC lookup returns PMID40042496 core metadata and abstract.
3. The affected group is re-organized with the new publication as context.
4. Final output selects native `/abstractText` plus citation metadata; zero
   remaining flags. Automatic source/reference checks pass; semantic review
   remains `needs_review` rather than claiming expert approval.

Live cost: **2 NIM calls** (23.375 s and 9.000 s), **1 source lookup**, no repeated
trial retrieval or second supplemental round. Historical artifacts remain intact.

Offline coverage includes exact routing, native and user-provided locators,
unknown request rejection, study conflicts, cache reuse, duplicate merging,
same-query pagination, one-round stopping, source failures/not-found/unavailable,
XML preservation, source pointers and prevention of overwriting source artifacts.

Boundaries: full-text orchestration is covered offline but its successful live
retrieval has not been demonstrated; previous Europe PMC full-text requests
returned HTTP 500. Free-form re-planning, cross-source scientific equivalence and
global scientific sufficiency judgments remain outside this source-material loop.

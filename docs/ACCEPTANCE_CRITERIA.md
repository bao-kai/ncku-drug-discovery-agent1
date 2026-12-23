# Agent 1 Acceptance Criteria

## Level 1 — Structural

- Objects pass versioned schemas.
- Entity IDs are tool-verified.
- Operations are approved or blocked.
- The plan is acyclic and dependencies reference prior step IDs.
- Filters, metrics, aggregation, safeguards, and outputs match contracts.
- Facts, derivations, and interpretations remain separate.

## Level 2 — Execution

- Every approved operation maps to an adapter.
- Every source records parameters, time, pagination, limits, truncation, validation, and errors.
- Retries and timeouts are bounded.
- Partial failure preserves successful results.
- Reruns add snapshots without altering prior runs.
- Stage 1 references the records it summarizes.
- Plan-only acceptance performs zero retrieval.

## Level 3 — Scientific review

- Every claim is traceable to source evidence.
- Missing evidence remains unknown unless a bounded negative claim is justified.
- Association scores are not presented as causality, efficacy, or success rates.
- Conflicts and low coverage are surfaced.
- Scientific claims use team-approved sources.
- Results answer the original question within declared scope.

## Stage 4 expert cases and generalization

Run `python -m pytest tests/test_expert_acceptance.py -q -p no:cacheprovider` for the saved-artifact checks. Use the repository's Windows basetemp convention when required. These cases supply Plans, mock source responses and, for the comparison, mock Organizer output. Q1-Q4 use a saved delivery fixture and the actual Agent 2 reader. Q5 reloads the actual Organizer report. A passing result establishes the tested data boundaries only.

| Case | Offline acceptance | Review with fresh evidence |
|---|---|---|
| Q1 | Change disease and check the requested ID, retained associations, complete empty collection and second-page failure. Preserve partial rows and the unmet status. | Verify the population and directness. Require separate treatment evidence for each therapeutic claim. |
| Q2 | Selecting a drug preserves an indication for another disease. The full view retains collection truncation. | Check indication, activity, mechanism, development phase and clinical outcomes before assessing potential benefit. |
| Q3 | Direct gene evidence leaves isoform and variant requests unmet. Q5 also traces study and evidence labels back to native text. | Verify molecular specificity and whether the cited text supports each interpretation. |
| Q4 | Keep the strict boundary and pocket condition together. Scope an empty selection to retrieved rows. Rephrasing and changing bounds preserve explicit predicates and their origin. A bare threshold mention remains uncertain. | Confirm which structural evidence qualifies and whether the retrieved population answers the question. |
| Q5 | Re-read study denominators and citations, flag unequal collection limits, and keep conflicting IDs out of the denominator. An empty denominator yields NA. | Check search windows, classification, shared studies, exclusions and relevance of uncounted follow-up material. |

The full suite also exercises conflicting source flags in `test_selection_audit.py`, unsupported quotes in `test_research_classification.py`, and failed versus genuinely empty selections in `test_evaluated_empty_result.py`.

For a saved run, reopen its workflow summary with `Agent2MaterialReader`, inspect `select()` and the full `plan_material_status`, then reproduce selection checks with `selection_audits(reader.execution)`. Compare claims only within recorded coverage. Historical results and their limits are in [project status](../PROJECT_STATUS.md).

Live acceptance requires manager authorization. Re-run the five questions and variations through the hosted Planner, sources and Organizer, retaining run IDs and checking generated Plans against the original requests. Biomedical reviewers then assess the fresh answers and cited records against the last column. Record unresolved questions separately from software test results.

## Release evidence

A release records the commit, dependency versions, model digest, schema versions, test count, representative runtime, known limitations, and unresolved team decisions.
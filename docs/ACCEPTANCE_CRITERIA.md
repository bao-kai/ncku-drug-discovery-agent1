# Agent 1 and Agent 2 Acceptance Criteria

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

Run `python -m pytest tests/test_expert_acceptance.py -q -p no:cacheprovider` for the saved-artifact checks. Use the repository's Windows basetemp convention when required. These cases supply Plans, mock source responses and, for the comparison, mock Organizer output. Q1-Q4 and Q6 use a saved delivery fixture and the actual Agent 2 reader. Q5 reloads the actual Organizer report. A passing result establishes the tested data boundaries only.

| Case | Offline acceptance | Review with fresh evidence |
|---|---|---|
| Q1 | Change disease and check the requested ID, retained associations, complete empty collection and second-page failure. Preserve partial rows and the unmet status. | Verify the population and directness. Require separate treatment evidence for each therapeutic claim. |
| Q2 | Selecting a drug preserves an indication for another disease. The full view retains collection truncation. | Check indication, activity, mechanism, development phase and clinical outcomes before assessing potential benefit. |
| Q3 | Direct gene evidence leaves isoform and variant requests unmet. Q5 also traces study and evidence labels back to native text. | Verify molecular specificity and whether the cited text supports each interpretation. |
| Q4 | Keep the strict boundary and pocket condition together. Scope an empty selection to retrieved rows. Rephrasing and changing bounds preserve explicit predicates and their origin. A bare threshold mention remains uncertain. | Confirm which structural evidence qualifies and whether the retrieved population answers the question. |
| Q5 | Re-read study denominators and citations, flag unequal collection limits, and keep conflicting IDs out of the denominator. An empty denominator yields NA. | Check search windows, classification, shared studies, exclusions and relevance of uncounted follow-up material. |
| Q6 | Reload four synthetic measurements. TPM 4 and 0 have positions 1 and 2, null has no position. FPKM 90 starts a separate group. Both unqueried safety sources stay unmet. | For each target separately, check comparable tissue measurements and independent safety evidence. Distinguish observed events, trial stopping reasons and causal attribution. Expression alone cannot establish toxicity or safety. |

The full suite also exercises conflicting source flags in `test_selection_audit.py`, unsupported quotes in `test_research_classification.py`, and failed versus genuinely empty selections in `test_evaluated_empty_result.py`.

For a saved run, reopen its workflow summary with `Agent2MaterialReader`, inspect `select()` and the full `plan_material_status`, then reproduce selection checks with `selection_audits(reader.execution)`. Compare claims only within recorded coverage. Historical results and their limits are in [project status](../PROJECT_STATUS.md).

Live acceptance requires manager authorization. Re-run the six questions and variations through the hosted Planner, sources and Organizer, retaining run IDs and checking generated Plans against the original requests. Biomedical reviewers then assess the fresh answers and cited records against the last column. Record unresolved questions separately from software test results.

## Agent 2 review protocol (01, proposed for team approval)

Use the original question and its explicit constraints as the checklist before reading the answer. Keep the run ID, scope, report and cited source locations together. Review one independently checkable claim at a time, splitting statements that combine different subjects or outcomes. Resolve retained claims through the report graph to the original field or text span. Inspect the cited record and relevant counterevidence in the delivered material. If a run failed, retain the failure and mark inaccessible judgments unassessable.

| Check | Evidence for a pass | Example failure |
|---|---|---|
| Source and subject | Each citation resolves to the intended record, subject, indication and level of specificity. | Correct drug, wrong disease. |
| Support | The cited field or passage supports the precise direction and strength of the claim. | A trial registration is cited as a positive outcome. |
| Citation completeness | Every factual component that needs evidence has a traceable basis. | One citation covers only the first of two claims. |
| Coverage and relevance | Each requested comparison or constraint is answered or explicitly left unresolved with its reason. | Only one requested target is discussed. |
| Conflicts and limits | Relevant opposing evidence, selection limits and gaps are disclosed. | A failed page becomes a negative conclusion. |

Record pass, fail or unassessable for each applicable check with a reason and locator. Report checked and failed citation links, claims missing support, unanswered question components and unassessable items separately with their denominators. Do not count an empty denominator as success. Keep a justified abstention distinct from an answered question. An unsupported claim fails its check even if all IDs resolve. Preserve reviewer disagreements for research-team adjudication. No aggregate score or scientific acceptance threshold has been approved.

Separate execution (report status and errors), traceability (ledger, graph, references) and scientific review. In [Agent2EvidenceWorkflow.run](../agent2_workflow.py), completed_selected_scope describes processing of selected material. scientific_acceptance remains not_validated. A reader rejection before analysis is an input failure, never a negative research result.

## Six question checks (02)

Use the [six case descriptions](PROJECT_HANDOFF_ZH.md) for context and the actual question for each run. In addition to the table above, apply the following counterexamples when reviewing the final answer. These are reviewer checks, not six hard-coded model rules.

| Case | What the reviewer should be able to reconstruct | Reject this inference |
|---|---|---|
| Q1 | Trace each claimed established treatment target to disease-specific treatment evidence and identify the searched population. | High association alone establishes treatment. |
| Q2 | Trace each candidate through the target, mechanism, drug and requested indication. Label evidence from other indications. | A drug in another indication has demonstrated benefit here. |
| Q3 | Separate direct isoform evidence from parent-gene context and unverified variants. | Parent-gene scores establish the dominant isoform evidence type. |
| Q4 | Reapply the exact comparison operator and pocket criterion together. Split predicted and experimental support and report the population examined. | Equality satisfies a strict lower bound or an empty page excludes all targets. |
| Q5 | Reproduce both denominators, category assignments and overlap from study identifiers. Report search windows and unequal limits. | Raw record counts establish a difference between independently sampled studies. |
| Q6 | Trace each target's tissue comparisons to the source method, unit and cell type. Review trial and literature evidence separately, including missing sources. | A relative rank provides an absolute toxicity threshold or missing safety records prove safety. |

## Cross-source scope audit (03)

| Evidence | What survives delivery | Remaining review boundary |
|---|---|---|
| Open Targets | Pair evidence carries disease relation on verified pages. Candidate rows and nested drug maxima retain their own scope. Recorded releases travel with references. | A disease list does not allocate a maximum stage to each disease. Do not join evidence IDs across missing or different releases. |
| ChEMBL | Molecule and indication fields retain native scope. Indication lookups use parent IDs and may be truncated. | Check parent mapping, indication and assay context before combining rows. A missing parent can prevent retrieval. |
| ClinicalTrials.gov | Study phase, intervention, population and status remain trial-level fields when present. | Match intervention and indication. Phase, outcome and regulatory approval are different claims. |
| Europe PMC | Source identifiers and extracted passages allow a return to the original text. | Check negation, population and shared studies. Several publications can describe one trial. |
| UniProt and target mappings | Verified identities and parent relationships constrain direct citation. | An unresolved mapping stays uncertain. A parent identity alone cannot prove isoform-specific evidence. |

Audit basis: [source queries](../query_opentargets.py), [PlanExecutor](../plan_execution.py), [field meanings](../agent2_evidence.py), [scope_catalog and check_use](../agent2_scope.py). The identity check covers known genes, isoforms, drugs and targets. It does not generally validate indication-specific stage, population, causality or semantic support. Retain these as reviewer checks. For US approval claims see the [FDA explanation of approved uses](https://www.fda.gov/patients/learn-about-expanded-access-and-other-treatment-options/understanding-unapproved-use-approved-drugs-label) and [trial phase definitions](https://www.clinicaltrials.gov/policy/protocol-definitions). The team still decides acceptable primary approval evidence.

## Handoff and Organizer assessment (04, 12)

1. Agent 1 owns acquisition. Compare the original question and Plan against the effective execution and preparation linked by summary.json. Check failed, unqueried, empty and truncated sources separately, including steps with no records. A successful lookup alone cannot establish that a requirement was met.
2. [Agent2MaterialReader](../agent2_material.py) reconstructs the material from the execution and checks the saved preparation. For a sampled claim, follow its reference to the call and native pointer, or for a Python result to the saved derivation and source rows. Check scope, release when present and the distinction between collected, read and cited records. A matched saved copy establishes internal consistency only.
3. Agent 2 owns interpretation. It can reread local originals once. Check each inline decision against the cited content independently. Follow selected requests through the single Agent 1 feedback round and verify that duplicate IDs execute once, unbound needs remain proposals and only new material triggers reanalysis. The two commands run separately. A pending request must not appear as acquired evidence.
4. The Organizer produces review material for Agent 1. Its research labels do not enter the reader as evidence. In the current plan_scoped_v1 path, [plan_followup_report](../local_material.py) derives requests from Plan gaps and saved sources. [The dispatch code](../execution_organization.py) also retains a separate flag-based path. Numeric inventory can bypass model inference. Omitting model labels is different from removing preparation, verification, saved delivery or follow-up.

Decision (45-1 through 45-6): Python owns delivery. Keep the Organizer as a separate optional report and preserve the legacy path for comparison. Passing its labels to Agent 2 could bias the second reading. Removing the whole stage could change saved materials and confound the comparison. For a future decision, hold the execution, preparation, follow-up results and Agent 2 input constant. Compare reviewers' ability to locate omissions and classification errors with and without the Organizer report, plus review time, model calls and failures. If inputs are identical, final-answer differences alone cannot establish label utility. No such benefit has yet been measured.

## Release evidence

A release records the commit, dependency versions, model digest, schema versions, test count, representative runtime, known limitations, and unresolved team decisions.
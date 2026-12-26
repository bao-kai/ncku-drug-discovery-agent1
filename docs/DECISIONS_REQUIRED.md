# Decisions Required from the Research Team

Engineering contributors must not silently decide these items.

## Evidence collection

- Record, page, byte, and time limits per source.
- Required first-round versus supplemental evidence.
- Maximum Agent 2 supplemental requests.
- Source priorities and partial-failure behavior.
- Scientific sufficiency for Stage 1 completion.

## Interpretation

- Approved claim and review-flag taxonomy.
- Taxonomy versioning.
- Evidence-quality weights.
- Whether numerical confidence is needed and its calculation.
- Rules for conflicts, missing evidence, negative findings, and expert escalation.

## Target and drug analysis

- Selection thresholds beyond the initial top 10.
- How association and translational/drug support are combined.
- Definitions of tractability, clinical maturity, selectivity, and acceptable ADMET evidence.
- Sources required for approval claims.

## Accepted review rules (18, 20, 21)

The project owner accepted these interpretation rules on 2026-12-26 for the six [expert cases](ACCEPTANCE_CRITERIA.md). This records project agreement only. Expert validation and the specific scope decisions below remain open. The rules change no runtime filters, weights, ranking, source priorities or approval status. Review against the original question and the source version actually retrieved.

### 18. Clinical development stage

| Observation | Proposed interpretation | Counterexample to reject |
|---|---|---|
| Open Targets `drug.maximumClinicalStage` or ChEMBL molecule `max_phase` | Report the molecule-level maximum with its source and date. | Assigning this value to every disease in a list. |
| Open Targets candidate `maxClinicalStage` or evidence `clinicalStage` | Keep the candidate or individual evidence record as the unit of observation. Require an explicit link for an indication-specific statement. | Promoting a row maximum to every target?indication pair. |
| ChEMBL `max_phase_for_ind` | Keep the parent molecule and mapped indication together. Document uncertainty in disease mapping. | Propagating a parent value to another formulation or related disease without evidence. |
| ClinicalTrials.gov study phase | Preserve phase, study identifier, intervention, condition, recruitment status and outcome availability separately. | Treating a completed Phase 2 study as a positive result. |

For Q2, if a drug has a high overall maximum and a Phase 2 trial in the requested indication, report both observations at their own scopes. The trial alone does not establish the maximum for that indication. Keep mixed phases as recorded. Missing, not applicable, preclinical and withdrawn are distinct. Do not silently convert them into a numeric order. See [ClinicalTrials.gov protocol definitions](https://www.clinicaltrials.gov/policy/protocol-definitions).

**Decision needed.** Agree on acceptable indication mappings and how mixed phases qualify for a question with a threshold. Item 19 supports [explicit candidate phases across indications](PLAN_TOOL_EXECUTION.md#candidate-phase-selection) only. It leaves mixed labels unordered.

### 20. Regulatory approval

For a positive approval claim, propose checking an applicable regulator's product label or approval decision for the jurisdiction and date asked about. Record product, formulation, indication, population, restrictions, decision date, current status and source passage when available. Distinguish historical approval from current authorization. If no jurisdiction or date is supplied, state the actual scope reviewed and leave broader status unresolved.

| Evidence available | Proposed wording |
|---|---|
| Matching current regulatory indication and conditions | State the supported use, jurisdiction and date. Preserve the stated restrictions. |
| Positive trial, database stage, or approval for another disease only | Approval for the requested use remains unverified. |
| Historical decision with later withdrawal or changed label | Describe the dated change and its scope. Do not extend it to unrelated uses. |
| Missing, incomplete or conflicting regulatory records | Identify the missing check or conflicting documents. Absence from a search does not establish nonapproval. |

US example only: [Drugs@FDA coverage](https://www.fda.gov/drugs/drug-approvals-and-databases/about-drugsfda) and [FDA guidance on unapproved uses](https://www.fda.gov/patients/learn-about-expanded-access-and-other-treatment-options/understanding-unapproved-use-approved-drugs-label). The existing workflow does not fetch those regulatory documents automatically.

**Decision needed.** Specify the jurisdictions, acceptable primary documents and product coverage for Q1 and Q2. Decide how to handle historical, conditional and withdrawn uses when the question omits a date.

### 21. Limits of interpretation by evidence type

| Evidence type | Proposed scope of claim | Review example |
|---|---|---|
| Association or prediction | Source-specific relationship or prediction, with its scope and method. | Q1/Q4: association is insufficient for clinical benefit. Distinguish predicted pockets from experimentally observed ones. |
| Identity, assay or mechanism | Exact entity, tested system, method, conditions and units. | Q3: parent-gene observations alone cannot establish an isoform-specific result. |
| Expression or distribution | Compare only compatible measurements. State population, tissue, unit and method. | Q6: relative expression cannot independently establish clinical harm. |
| Trial registration or protocol | Planned design, eligibility, intervention and outcomes. | Q2: a planned endpoint is not an observed response. |
| Reported result or adverse event | Identify the study, comparator, denominator, endpoint and follow-up. Separate observation from causal attribution. | Q6: check the actual stopping reason before attributing termination to safety. |
| Literature or database summaries | Trace the underlying study and distinguish repeated reports from independent observations. | Q5: compare search coverage and shared studies before comparing counts. |

For apparently opposing results, identify the exact proposition and subject first. Compare intervention, population, endpoint, timing and methods. Explain material differences or missing context. Preserve both sides when comparable results disagree. Do not settle conflicts by counting records or giving a database automatic precedence. Distinguish a measured null result from an unreported outcome or an unqueried source. See [Cochrane Handbook, chapter 10](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-10) and [chapter 15](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-15).

**Decision needed.** Specify the minimum evidence for each requested conclusion, which sources are acceptable for that conclusion, and when conflicting evidence needs expert adjudication. No numerical confidence or automatic evidence hierarchy is proposed.

## Data governance

- Required source release/API/schema metadata.
- Snapshot retention and deduplication.
- Redistribution and licensing rules.
- Public-repository policy for raw records and model diagnostics.
- Retention of prompts, model output, and expert annotations.

## Recommended defaults pending approval

- Partition evidence by datasource and run.
- Preserve immutable snapshots plus a latest/deduplicated view.
- Keep nulls in stable schemas.
- Preserve source-native records under common metadata.
- Use structured claims without numerical confidence in v1.
- Treat live exploration as informal until Agent 1 validation promotes it.
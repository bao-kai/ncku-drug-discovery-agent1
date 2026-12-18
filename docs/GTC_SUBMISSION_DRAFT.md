# GTC 2027 submission working draft

## Authoritative scope correction — 2026-11-08

The user requires an end-to-end Agent 1 demonstration:
natural-language question -> model-generated Plan -> automatic tool execution
-> source-linked organization -> necessary automatic supplemental retrieval
-> reorganization and final delivery. The narrower organizer-only submission
scope below is superseded; its measured results remain valid as component tests.
Poster/material production remains deferred until this implementation/evaluation
work is complete. Agent 2 remains outside submission scope.

Acceptance must demonstrate operation-to-tool mapping, resolved input IDs,
source-native results and provenance, scoped gap detection across all supplied
sources, structured supplemental execution, and a final resolved/unresolved gap
state. A successful HTTP request alone does not resolve a gap. Supplementation
is conditional: a complete input must not trigger an artificial lookup merely
to show the feature. Preserve the existing at-most-one supplemental-round policy.

Current blockers: V2 execution compiler is not implemented; current ChEMBL helper
functions cover drug properties rather than the target-drug retrieval operation;
the organizer does not yet translate its gaps to executed supplemental requests;
packet-level gap detection has a known false-positive case. Existing source
retrieval, source snapshots, NCT lookup and NIM organization can be reused.
No end-to-end completion or validated research outcome is claimed yet.

Status: working draft, not submission-ready. Scope: Agent 1 and its internal
Planner/evidence organizer only. Agent 2 is outside the submitted implementation.

Latest update: study-subject binding passed 3/3 applicable live gap-link checks
in a separate six-call revision batch. One result-bearing run still emitted a
source-specific absence as a packet gap. Use the revision section of
`GTC_PILOT_RESULTS.md`; neither batch establishes full general reliability.

2026-11-07 scope and fixed-case pilot completed: see `GTC_PILOT_RESULTS.md` and
`GTC_EVALUATION_PROTOCOL.md`. Six frozen requests demonstrate reference/observation
selection but fail direct gap-to-locator linkage in all three applicable runs.
The evaluation is complete; full protocol success is not achieved. Poster and
submission-material production are deferred at the user's request until the
preceding work is resolved. Historical examples below must not replace this
new batch or be pooled as independent successes.

## Deadline and requirements

Official call: https://www.nvidia.com/gtc/call-for-submissions/
Checked 2026-11-07. GTC San Jose: March 15–18, 2027.
Deadline: November 10, 2026, 5 p.m. Pacific / November 11, 2026, 9 a.m. Taiwan.
Internal target: finish submission materials November 10 Taiwan time.
The official call requires technical outcomes, NVIDIA technology application,
benchmarking methodology, and results. Conceptual submissions are not sufficient.
Earlier user-provided portal screenshots require a final PDF, title of at most
12 words (field limit 120 characters), and 3–5 takeaways (260 characters each).
Current portal/template dimensions and all required fields still need confirmation.

## Provisional title

Traceable Biomedical Evidence Organization for Drug Target Research

## Core contribution draft

Drug-target research requires preserving the connection between structured
evidence and its source records. We prototype an Agent 1 workflow that uses
NVIDIA-hosted Nemotron inference to select source-linked evidence and identify
missing raw material. Python assembles native observations and provenance,
checks references, and links explicitly identified gaps to retrieved locators.
Scientific efficacy and causality judgments are outside this organizer's scope.

## Draft takeaways

- Preserve native observations, conditions, and provenance while organizing biomedical evidence with NVIDIA-hosted Nemotron inference.
- Separate source-reference validation from scientific interpretation; valid links alone do not establish efficacy or causality.
- Evaluate reference-only and result-bearing inputs from the same study to test evidence selection and missing-material handling.

## Evidence available for the poster

- Hosted model: nvidia/nemotron-3-ultra-550b-a55b, through the NVIDIA API endpoint.
- Same-study NCT01767311 pair: reference-only input versus full registry snapshot
  containing 15 outcome tables. Third paired round selected the requested Month
  12 ADCOMS table and the same-study registry ID and six PMIDs.
- Offline comparison confirmed preservation of six groups' values, dispersion,
  denominators, units, population and time frame.
- Explicit-ID gap linkage was repaired and replayed offline without a new model
  call. This must not be described as a fresh successful live-model trial.
- Current offline suite: 236 passed. This is software validation, not a model
  accuracy rate. Latest responsibility-boundary wording has not been live-tested.
- Single-study registry supplementation has been demonstrated separately.
- Planner generates candidates, but the latest NIM candidate failed a dependency
  rule. It is not evidence of a reliable executable end-to-end pipeline.

## Results that must not be claimed

- Generalized accuracy, biomedical discovery, clinical effectiveness, or superiority
  over other models without an appropriate fixed evaluation.
- NIM-specific acceleration based on changing both model and hardware/provider.
- A completed V2 Plan-to-tools compiler or automatic organizer-gap supplementation.
- A complete Agent 2 implementation as part of this submission.

## Remaining submission work

1. Freeze the implemented demonstration boundary and evaluation inputs.
2. Run a small fixed evaluation of evidence selection, native-value fidelity,
   missing-material handling and latency; report failures and denominator counts.
3. Document NVIDIA's actual role as hosted inference; distinguish deployment
   benefit from unmeasured comparative performance.
4. Produce the implemented architecture diagram, methods/results figures, final
   English poster and PDF, with future work visually separate and brief.
5. Confirm authors, affiliation, contact, presentation availability, current
   poster specifications, and submission fields before finalizing.

## Existing result references

- outputs/evidence_organization/material_pair_review_20261107.json
- outputs/evidence_organization/material_gap_link_review_20261107.json
- outputs/plans/pdac_known_targets_nim_contract_v4_20261107.report.json

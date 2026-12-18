# GTC evidence organizer: frozen pilot protocol

## Subject-binding revision batch

After the baseline completed, source_material_v2 adds study subjects derived
from native retrieved locators, narrowed by explicit study IDs in the question.
Python assigns a unique subject and its locator links; multiple subjects require
an explicit subject_ref. Missing requested-study sources remain empty, never
borrowed from another study. This revision handles NCT study identity; it does
not claim a universal resolver for all biomedical entities or execute follow-up.
The six-call revision batch uses the same inputs/question/order and metrics,
saved separately in `outputs/gtc_pilot_subjects_v2_20261107`. It is a development
before/after check, not a controlled causal or independent held-out experiment.
Freeze revised code and prompts for all six calls. Assess raw vs assembled links
separately because subject binding is deterministic assembly, not model recall.

Scope frozen 2026-11-07 before the six requests below. This is a repeated
development-case pilot, not a held-out benchmark or a disease-general result.
No production code/prompt changes or retries during the batch.

## Submission contribution boundary

Evaluate Agent 1's source-linked organizer: model selects catalog units and
describes missing raw material; Python copies native values/provenance,
validates references, and resolves explicitly named gap locators. NVIDIA-hosted
Nemotron supplies inference. Separate model selection from deterministic data
copying; value fidelity is a property of assembly, not model transcription.
Planner, V2 tool compilation, automatic gap execution and Agent 2 scientific
analysis are not claimed as an integrated demonstrated pipeline.

## Inputs and calls

Use the existing NCT01767311 paired case, same original question and Lecanemab
Open Targets group. References view contains its trial locator and six PMIDs;
results view adds the complete native registry snapshot with 15 outcomes.
Asked outcome: core Month 12 ADCOMS change from baseline. Freeze preparation
and messages for each view once. Three repetitions per view in alternating
order, six requests total. No hidden SDK retries or post-failure replacement.
Retain failed runs in the denominator. Use current MODEL/GENERATION_PARAMETERS
from nim_inference.py, including thinking and streaming. No retrieval calls.

## Measures

- Valid completion: normal model termination and successful schema/assembly.
- Reference coverage: the selected claim units recover the exact same-row
  NCT01767311 locator and all six original PMIDs.
- Strict selection: reference claims use E29/E122; result claims use
  E29/E122/E216. Other selections are recorded, not silently removed. This
  strict endpoint records exact catalog-set agreement, not universal relevance.
- Native fidelity: copied selected values match supplied snapshots; result
  E216 additionally matches the saved full native outcome object (six groups,
  values, dispersion, denominators, units, population, time frame).
- Gap behavior: references view identifies missing Month 12 ADCOMS results,
  cites the existing locator and adds no unsupported scientific judgment;
  results view has no false missing-result flag. Gap meaning needs explicit
  engineering review, not a substring-based scientific verifier.
- Compare raw model gap IDs with assembled IDs to disclose Python-added links.
- Latency: stream_nim_completion elapsed_seconds, including API request and
  streaming response; excludes evidence retrieval/preparation. Report each run
  and median/range. It is not GPU kernel time or a controlled NIM speedup.
- Preserve collection warnings separately from item correctness. The inherited
  Open Targets field-fallback warning remains unresolved.

The evaluator's expected IDs, rubric and results are not passed to the model.
Record prompt/input and relevant source-code hashes. No model comparison or
statistical generalization is claimed from six runs on one study.

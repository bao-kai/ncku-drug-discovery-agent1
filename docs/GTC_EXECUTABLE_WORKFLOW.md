# Hosted executable workflow — 2026-11-08

> Dated record (2026-11-08 run results), not maintained. Current commands and state: [USER_GUIDE](USER_GUIDE.md), "Current state" in [PROJECT_STATUS](../PROJECT_STATUS.md).

```powershell
.venv\Scripts\python.exe agent.py run-query --question "胰臟癌(pancreatic ductal adenocarcinoma, PDAC)目前有哪些已知的治療標的?" --output-dir outputs/new_hosted_run
```

Uses the configured NVIDIA_API_KEY and hosted NIM model. Use a new output folder.
`agent1_workflow.py` runs Planner -> runtime validation -> source tools -> evidence
organization -> existing conditional one-round follow-up. `plan-query` remains
research planning only: passing that mode is not a claim of executability.

## What changed

- `execution_capabilities.py` shares supported operations, sources, aggregation
  and metrics between Planner validation and executor preflight. Unsupported
  runtime choices receive concrete repair feedback before source calls.
- `target_evidence_inventory.py` implements
  `target_translation_layer: {method: source_evidence_inventory_v1}`. It retains
  candidates and joins available association, drug and tractability records by
  native disease/target IDs. Evidence presence is descriptive, not clinical strength.
- `known_drug_count` counts distinct Open Targets native drug IDs in retrieved
  rows across all reported indications. It does not count PDAC-approved drugs.
  Truncation makes the count a lower bound; missing collection is null, an empty
  successful collection is zero. ChEMBL component mappings remain separately
  sourced context and do not enter this count.
- Native tractability label/modality/value is retained, including false values.
  No scalar tractability_score is defined. Ranking supports association scores
  and the defined drug count, with missing values last and native-ID tie breaks.
- Literal parenthetical entity aliases can resolve the supplied PDAC subtype;
  resolution does not silently substitute the broader disease name.

## Observed live result

Artifacts: `outputs/gtc_complete_workflow_20261108/`.
Model: `nvidia/nemotron-3-ultra-550b-a55b`, thinking enabled; parameters and source
hashes are in configuration.json. Original question is recorded in summary.json.

| Stage | Result | Time |
| --- | --- | --- |
| Planner | 2 calls; passed after one local repair | 38.501 s |
| Execution | 6 successful steps; 35 database calls | 18.691 s |
| Organization and follow-up assessment | 11 groups, reference checks passed | 373.770 s |
| Total | references_validated, unresolved gaps retained | 430.965 s |

This test supplied the existing PDAC development acceptance case. Its feedback
required ranking, which the initial candidate omitted. Thus this is an
acceptance-guided repaired success, not a blind first-pass result. The normal CLI
uses generic runtime validation without that case rubric. No Plan was manually
edited. There were 13 model calls: 2 planning and 11 initial organization calls.

Five review flags remained unmapped. They concern truncated Open Targets target
discovery (10 of 7656), truncated ChEMBL mechanisms (20 of 126), and missing
CDKN2A drug material. Some flags repeat the same source limitation across groups.
The registered follow-up catalog does not yet map these gaps to the required
source operations: this run made **zero supplemental network calls** and did not
reorganize any group. `one_round_finished` means the bounded assessment ended,
not that every gap was filled. Reference validation is not scientific approval;
the retrieved candidates are not a certified list of effective PDAC treatments.

The previous NCT -> PMID abstract fixture separately demonstrated one real
supplemental lookup and reorganization. Do not combine the two tests into a claim
that fresh PDAC planning has already demonstrated successful automatic supplementation.

## Verification and remaining work

Offline suite: 316 passed in 5.88 s, including runtime contract agreement, inventory
semantics, dependency-aware metrics and orchestrator success/blocking cases.
All captured runtime source hashes matched after the live run.

The next source-coverage gap is mapping relevant Open Targets/ChEMBL truncation
to bounded follow-up while keeping the existing limits and original source links.
The CDKN2A zero-result flag also needs review: zero returned records alone does
not establish that another lookup must exist or that the target has no drugs.
No Qwen benchmark or general scientific-quality claim is made from this single case.

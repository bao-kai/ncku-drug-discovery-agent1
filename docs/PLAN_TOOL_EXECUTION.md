# QueryManifestV2 source execution

Updated 2026-11-08. `plan_execution.PlanExecutor` connects a saved Plan to
deterministic source calls. The Planner still has no tools; this entry does not
invoke a model or consume NIM credits.

```powershell
.venv\Scripts\python.exe agent.py execute-plan --plan outputs/plan_execution_20261108/plan.json --output outputs/my_plan_execution.json
```

Python orchestration can call `PlanExecutor().run(plan, output_path)` immediately
after obtaining a validated `QueryManifestV2`. `plan-query` remains plan-only.
The historical `agent1-planned` command uses a different V1 contract and remains
unchanged; it is not the V2 execution entry.

## Executable bindings

| Operations | Tool/data binding |
| --- | --- |
| resolve_disease(s), resolve_target(s), resolve_disease_target(s) | Open Targets search/identity; ambiguous names fail with saved candidate response |
| discover_targets, discover_targets_per_disease | Native disease associatedTargets, existing top-ten policy, IDs and count retained |
| retrieve_exact_pair(s), retrieve_datasource_scores | Native exact disease/target query; no first-100 ranking window |
| retrieve_target_drugs | Open Targets native drugAndClinicalCandidates and/or ChEMBL mechanisms |
| retrieve_tractability | Open Targets native label/modality/value; no invented tractability score |
| retrieve_clinical_trials, retrieve_clinical_stage, retrieve_trial_status_and_stop_reasons | ClinicalTrials.gov native study records including their phase/status modules |
| retrieve_trial_terminations | Same search with explicit TERMINATED native status; no inferred reason |
| retrieve_safety_evidence | ClinicalTrials.gov records and/or Europe PMC candidate literature |
| retrieve_negative_publications | Europe PMC candidate literature; not certified negative findings |
| stratify_target_evidence_layers | Native-ID source inventory via target_translation_layer method source_evidence_inventory_v1; no efficacy classification |
| rank_targets | Retrieved association_score/overall_association_score and native Open Targets distinct known_drug_count; missing last |

The operation table describes more research capabilities than this executable
registry. Unimplemented operations/sources, nonempty filters, unsupported aggregation, and
unsupported ranking metrics are reported **before any network calls**, alongside
existing operation-rule failures. They are never ignored or sent to `eval`.
The table above is `operation_registry._EXECUTABLE_BINDINGS`: each executable operation names its allowed sources and an executor handler id (`resolve`, `exact_pair`, `discover_targets`, `target_material`, `normal_tissue_expression`, `target_inventory`, `text_search`), which `PlanExecutor.HANDLERS` maps to a step function one-to-one. An operation without a handler is rejected by `PlanExecutor._execute_step` before any candidate lookup or source call, also when called outside `run`'s preflight. Adding an executable operation = one registry row (+ a handler if the id is new); runtime validation, planner catalogs and dispatch follow.
Stratification accepts only the registered source inventory method; free-text
classification conditions are not executable. The earlier full PDAC v4 model Plan is still not executable:
its stratification method and ranking are not converted into automatic science
judgments. This is a source-execution integration, not proof that every generated
Plan can run or that the research question has been answered.

`agent.py run-query` now provides the hosted natural-language entry to this
executor and organization/follow-up. The shared runtime capability contract is
applied during planning in that entry. See `GTC_EXECUTABLE_WORKFLOW.md` for count
definitions, the repaired PDAC test, and the remaining unmapped follow-up gaps.

## Data flow and boundaries

- `depends_on` defines accessible ancestors. Typed results carry resolved entities,
  target candidates, or source materials into subsequent handlers. Entity references
  select bindings; raw model-provided IDs are checked at the identity endpoint.
  This verifies existence, not independent expert confirmation of ontology scope.
- Explicit target entities take precedence over discovered candidate sets. Exact
  pair queries require one disease and explicit target(s), with no guessed Cartesian
  product. Related-but-unconnected branches cannot supply data.
- Every call retains its step ID, source, tool, arguments, URL, timestamps, raw
  response and status. Derived target rows reference call IDs and JSON pointers.
  `output_names` preserves the Plan's output labels; handlers consume typed result
  fields rather than interpreting arbitrary output labels as tool names.
- Failed source calls remain errors, not empty evidence. Dependent steps are blocked;
  independent branches may continue. Reports are saved after each step.
- ClinicalTrials.gov and Europe PMC use one 20-record page per source per operation,
  retaining total counts and cursors. No automatic pagination or year restriction.
  ClinicalTrials.gov groups entity mentions by condition/intervention/search term.
  Europe PMC quotes mentions and joins them with AND, adds operation topic terms
  (safety/toxicity/adverse event, or negative/failure/ineffective/terminated), and
  uses native relevance ordering. This is a bounded candidate search, not a
  comprehensive systematic-review search or semantic evidence classification.
- Open Targets drugAndClinicalCandidates exposes no page argument in the live
  schema. Native rows and count are retained, with truncation reported when counts
  differ; the 20-record policy for the two new search sources is not claimed for
  this nonpaginated field. Drug records from other indications are not suppressed.
- ChEMBL mapping uses native Open Targets UniProt accessions, then ChEMBL protein
  components (up to 20 mapping records), then one page of up to 20 mechanism records
  across the mapped targets. Mapping and mechanism truncation are separate. Complexes
  and protein families retain their native type/components; a component match is not
  converted into a single-protein or variant-specific binding claim. Missing mapping
  is `mapping_unavailable`, not evidence that no drug exists.
- `completed` means implemented steps returned successfully, potentially with
  truncation, missing mappings or no records. It does not mean complete evidence,
  a successful treatment, or acceptance of the original research hypothesis.

Exact NCT/PMID and optional PMCID full-text adapters remain available separately
for subsequent follow-up binding. `execute-plan --organize` now connects execution
to hosted evidence organization; saved executions can use `organize-evidence`.
See `EXECUTION_ORGANIZATION.md` and `AUTOMATIC_FOLLOWUP.md` for the connected,
source-grounded one-round supplementation flow.

## Verification

Full offline suite: **277 passed in 5.06 seconds**, including 17 execution tests:
upstream IDs, source pointers, PAI-1 exact-pair regression, unsupported inputs,
ambiguity, mismatched IDs, source failures, dependency isolation, mapping absence,
ChEMBL component identity, limits, native termination status and ranking.

Live fixed integration Plan: `outputs/plan_execution_20261108/plan.json`.
This is a manually authored source-collection fixture, not a new NIM-generated Plan
or a benchmark of Planner quality. Original first-run `execution.json` is retained.
Final CLI verification: `execution_v2.json`, 2026-11-08, **6 successful steps,
37 calls, about 20.43 seconds**, no model calls:

- Disease identity: pancreatic ductal adenocarcinoma, MONDO_0005184.
- Discovery: 10 target candidates, source population/count retained.
- Open Targets drugs and tractability: queried for all ten native target IDs.
- ChEMBL: 20 target mappings (truncated), 20/126 mechanism records (truncated).
- ClinicalTrials.gov: 20/704 study records, continuation retained.
- Europe PMC: 20/21,599 candidate records for the safety-topic query, cursor retained.

Source API contracts consulted:
- https://platform-docs.opentargets.org/data-access/graphql-api
- https://chembl.gitbook.io/chembl-interface-documentation/web-services/chembl-data-web-services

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

| Operations | Handler id | Sources | Tool/data binding |
| --- | --- | --- | --- |
| resolve_disease, resolve_diseases, resolve_target, resolve_targets, resolve_disease_target, resolve_disease_targets | `resolve` | open_targets | Open Targets search/identity; ambiguous names fail with saved candidate response |
| discover_targets, discover_targets_per_disease | `discover_targets` | open_targets | Native disease associatedTargets paged by `pageIndex`; default first 10 (bounded), `collection.scope="complete"` pages to the native count; IDs and count retained |
| retrieve_exact_pair, retrieve_exact_pairs, retrieve_datasource_scores | `exact_pair` | open_targets | Native exact disease/target query; no first-100 ranking window |
| retrieve_datasource_evidence | `pair_evidence` | open_targets | Native `disease.evidences` rows of one verified pair, page-indexed, one collection per datasource; default first 25 direct rows of every datasource; see [Pair evidence records](#pair-evidence-records) |
| retrieve_target_drugs | `target_material` | open_targets, chembl | Open Targets native drugAndClinicalCandidates and/or ChEMBL mechanisms; optional `chembl_query` adds ChEMBL activities / assays / drug_indications, see [ChEMBL on-demand records](#chembl-on-demand-records) |
| retrieve_tractability | `target_material` | open_targets | Open Targets native label/modality/value; no invented tractability score |
| retrieve_normal_tissue_expression | `normal_tissue_expression` | open_targets | Open Targets native baselineExpression, every page per target; optional `expression_median` ranking within one native scope; no high-abundance cutoff or safety inference |
| retrieve_clinical_trials, retrieve_clinical_stage, retrieve_trial_status_and_stop_reasons | `text_search` | clinicaltrials_gov | ClinicalTrials.gov native study records including their phase/status modules |
| retrieve_trial_terminations | `text_search` | clinicaltrials_gov | Same search with explicit TERMINATED native status; no inferred reason |
| retrieve_safety_evidence | `text_search` | europe_pmc, clinicaltrials_gov | Europe PMC candidate literature with safety topic terms and/or ClinicalTrials.gov records searched by entity constraints only |
| retrieve_negative_publications | `text_search` | europe_pmc | Europe PMC candidate literature with negative/failure topic terms; not certified negative findings |
| retrieve_publications | `text_search` | europe_pmc | Europe PMC candidate literature, entity constraints only, no topic terms |
| filter_targets | `target_inventory` | none | Retrieved candidate rows only: `filters={"all":[...]}` with numeric `gt` (strict `>`) or `gte` (inclusive `>=`) on overall_association_score/association_score/known_drug_count/max_candidate_phase and `is_true` on predicted_small_molecule_pocket/small_molecule_pocket_evidence; unknown stays unknown; see [Numeric filter operators](#numeric-filter-operators) |
| stratify_target_evidence_layers | `target_inventory` | none | Native-ID source inventory via target_translation_layer method source_evidence_inventory_v1; no efficacy classification |
| rank_targets | `target_inventory` | none | Retrieved association_score/overall_association_score and native Open Targets known_drug_count or max_candidate_phase; missing last |
| compare_evidence_types | `comparison_request` | none | Saves the explicit research-evidence comparison request and its per-target input scope; no call, no count; see [Research-evidence comparison request](#research-evidence-comparison-request) |

The operation table describes more research capabilities than this executable
registry. Unimplemented operations/sources, filters on any operation other than `filter_targets` or outside its registered predicates, unsupported aggregation, and
unsupported ranking metrics are reported **before any network calls**, alongside
existing operation-rule failures. They are never ignored or sent to `eval`.
The table above mirrors `operation_registry._EXECUTABLE_BINDINGS` (26 operations): each names its allowed sources and an executor handler id. `PlanExecutor.HANDLERS` maps the 9 handler ids to 8 step functions, not one-to-one: `exact_pair` and `discover_targets` share `_disease_target_association`, and the shared functions (`_disease_target_association`, `_target_material`, `_target_inventory`, `_text_search`) still branch on the operation name inside. An operation without a handler is rejected by `PlanExecutor._execute_step` before any candidate lookup or source call, also when called outside `run`'s preflight. Adding an executable operation = one registry row (+ a handler if the id is new, + an operation-specific branch if a shared function must behave differently, + its expected first call in `tests/test_operation_registry.py:EXPECTED`, which fails until added); runtime validation, planner catalogs, dispatch and the Europe PMC abstract contract (`automatic_followup.planned_candidates` and `local_material.required_fields`, both via `operations_with_source`) follow.
Stratification accepts only the registered source inventory method; free-text
classification conditions are not executable. The earlier full PDAC v4 model Plan is still not executable:
its stratification method and ranking are not converted into automatic science
judgments. This is a source-execution integration, not proof that every generated
Plan can run or that the research question has been answered.

`agent.py run-query` now provides the hosted natural-language entry to this
executor and organization/follow-up. The shared runtime capability contract is
applied during planning in that entry. See `GTC_EXECUTABLE_WORKFLOW.md` for count
definitions, the repaired PDAC test, and the remaining unmapped follow-up gaps.

## Candidate phase selection

Use `max_candidate_phase` on `filter_targets` and `rank_targets` only for the highest **explicit numbered phase observed across indications** per target. Both require upstream `retrieve_target_drugs` from Open Targets. Example predicate for a question asking for at least Phase 2 across indications: `{"field":"max_candidate_phase","operator":"gte","value":2}`. There is no default cutoff.

Only candidate row `maxClinicalStage` labels `PHASE_1` through `PHASE_4` contribute numbers. Other labels (including approval, mixed or withdrawn) remain in source material without a numeric conversion. With no numbered observation the filter is undetermined and ranking places it last. Selection audits retain per-page labels, truncation and raw row references. Only retrieved rows contribute, even for incomplete collections.

The disease that selected a target does not restrict its drug rows. Do not use this metric to answer indication-specific, trial-level, approval or molecule-level questions. See [review rules](DECISIONS_REQUIRED.md#accepted-review-rules-18-20-21).

## Numeric filter operators

`operation_registry.NUMERIC_FILTER_OPERATORS` is the one list: `gt` = strict `>`, `gte` = inclusive `>=`. Each layer keeps the operator the question states and never substitutes one for the other.

| Layer | Behaviour |
|---|---|
| Planner | `execution_capabilities.runtime_contract_prompt` names both operators and forbids converting a stated bound or adding a threshold, field or operator the question does not state |
| Question check | `plan_requirements._filter_requirements` maps a stated association operator: `>`, 大於, 嚴格大於, greater than -> `gt`; `>=`, `≥`, `≧`, 大於等於, 大於或等於, 至少, 不低於, at least, greater than or equal (to) -> `gte`, and the number-first form `0.5 以上` -> `gte` (NFKC first, so full-width `＞＝` counts). A plan with the other operator or another value is `violated`, its correction names the stated predicate; `<`, `<=`, `=`, `!=`, 小於, less than stay `unsupported`. The requirement keeps `origin=original_question` and the question excerpt; clarification-derived pocket conditions keep `origin=clarification` |
| Covered condition | A `covered` finding carries `requirement_predicate` = the stated `{field, operator, value}` (field `overall_association_score` even when the plan uses the `association_score` alias; value an exact JSON number from the stated Decimal, int for an integer literal, or bool `true` for pocket, never `1`) and `step_id` = the chained `filter_targets` step whose own predicate applies it, not the chain's last filter; the same condition in several chained steps binds to the first. Other findings and findings saved before this field have none |
| Preflight | `target_evidence_inventory.validate_numeric_filters` rejects any other operator before a source call |
| Execution / recompute | `filter_inventory` compares with the stated operator; `filter_assessment.assessed_filters` recomputes from the saved manifest predicate, so a saved result under a different operator fails reproduction |
| Selection audit | `PlanExecutor._target_inventory` stores `selection_audit` on every `filter_targets` (`selection_audit.filter_audit`) and `rank_targets` (`ranking_audit`) result: same evaluated rows, `step_id`, `input_population` and, for filters, `condition_origin` per predicate from the run's `requirement_findings` (`recorded` only when a covered finding names this step and this predicate). Records the existing decision and order only; no score, threshold or ordering of its own. `filter_assessment.selection_audits` recomputes it from the saved file, requires type-strict equality and re-reads every cited value from the call `raw_response`; runs saved without it are recomputed (`stored_audit=absent_recomputed`) |
| Answer | `filter_answer` renders `gt` as 嚴格大於 and `gte` as 大於或等於 |

Method id stays `source_numeric_filter_v1`: `gt` results are unchanged, so saved runs still reproduce.

## Research-evidence comparison request

`compare_evidence_types` is executable only as a request: the organizer (`research_comparison.compare_targets`, keyed by `operation=compare_evidence_types` + `step.entity_refs`) classifies and counts after organization. A Plan without the step runs the same source calls and is the ablation baseline.

| Layer | Behaviour |
|---|---|
| Question check | `plan_requirements.assess_plan_requirements` key `evidence_comparison_request`: a comparison verb (比較, 對比, compare/comparison, versus/vs) and a research-evidence noun (研究, 證據, 文獻, research, evidence, study, literature, publication) in one clause -> `covered`; conditional or quoted framing -> `uncertain` (review); none -> `violated`, blocks execution |
| Plan scope | `execution_capabilities.comparison_scope`, run by preflight and by the handler: >= 2 distinct target refs (+ optional disease refs); every target needs an ancestor in `operation_registry.RESEARCH_MATERIAL_OPERATIONS` (text_search + pair_evidence) whose only target ref is that target; a step naming several targets is joint and counts for none; the planner aims for matching conditions and the Organizer reports differences in operation, sources, disease scope, collection, evidence_query and filters; comparison disease refs must lie in that scope; sources, filters, ranking, aggregation refused |
| Execution | `PlanExecutor._comparison_request` -> `result.comparison_request` (`evidence_type_comparison_request_v1`, status `requested_pending_organization`): target/disease refs, per target mention, `requested_level` (default gene) and own upstream step ids, joint steps not attributed, shared conditions. No `targets`/`entities` key, so no inventory reads it as rows; no classification, count or comparability verdict |
| Ledger | `local_material.plan_status` state `comparison_requested`, never `computed`: the execution ledger stays `not_met`. Read the organization report `target_comparisons` for the final outcome |

Missing, failed or truncated upstream material, molecular-level differences and differing retrieved results are not resolved at execution; the organizer comparison reports them per axis.

## Collection contract

A step may declare `collection={"required","scope","limit","required_fields"}` (`schemas.CollectionSpecV2`); omitted = the binding default.
`operation_registry.collection_capability` states what each (operation, source) binding supports; `effective_collection` saves requested vs applied scope/limit per step as `collection_contract`.
An unsupported scope or a limit the binding cannot apply (including a smaller limit on a fixed window) runs at the binding capability and stays `requirement_state` != `supported` (never silently downgraded to met).

- Shared Open Targets pager (`PlanExecutor._paged_collection` / `_collect` / `_page_native`) for associatedTargets, baselineExpression, drugAndClinicalCandidates and disease.evidences (page checks `query_opentargets.check_page` / `check_page_rows`, shared with the legacy tool pager `_page_rows`): fixed page size (`OPEN_TARGETS_PAGE_SIZE` 500, or the bounded limit when smaller), `pageIndex` = page number (26.12; saved 26.09 baseline calls keep their recorded `rowOffset`). Collections: `collections` (associations), `expression_collections`, `drug_collections` (one `target_material` packet per drug page call, `truncated` = the collection's).
  A changed native count, repeated row identity (association target id, drug row `id`, whole baseline row), empty page before the count, short page before the count (complete collections; a bounded one records `source_short_page`), oversized page, rows exceeding the native total, or any call failure (network included) marks the collection `pagination_state="failed"`; fetched pages stay in `partial_result` and the call ledger, the step is `error`.
  `pages[]` records each page call and how many of its rows belong to the collection; rows past a bounded limit are dropped from organization records.
- Truncation of a page call is the collection's (`execution_coverage.paged_collections`), never page count vs page rows; the same holds for baseline and drug pages. Saved 26.09 drug calls (one call = whole list) and baseline collections without `pages` are read per call as written.
- Analysis steps (`filter_targets`, `rank_targets`, `stratify_target_evidence_layers`) save `input_population`: `complete_native_collection` only when every upstream discovery collection of their diseases reached the native count, else `retrieved_subset` / `exact_pairs`. `filter_assessment` widens its scope statement only for a complete population.
- Completion ledger (`local_material.plan_status`, saved as `plan_material_status`): one row per (step, source), plus one `source=None` row per analysis step, with `collection_contract`, `collection_state` (complete / limit_reached / truncated / partial_failed / exact / retrieved_subset / not_recorded / not_collected), `field_states` per required pointer (absent / null / empty / false / zero kept apart, false and zero count as present), `entity_scopes` and `completion` met/not_met with `completion_reasons`.
  An execution saved before collection contracts is `collection_contract_not_recorded`, never met.
- Molecular level: a target entity may set `requested_level` (gene / isoform / variant). Records from every executable source are gene-level (Open Targets, ChEMBL) or unverified text (ClinicalTrials.gov, Europe PMC); a verified UniProt isoform binding is recorded as `identity_check` but never lifts another source's records to isoform/variant.
- Question checks (`plan_requirements`): an all/every request makes each complete-capable step `covered` only with `collection.scope="complete"` (else `violated`), and first-page-only bindings `unsupported`; an affirmative isoform/variant request is `violated` until a target entity declares `requested_level`.

## Pair evidence records

`retrieve_datasource_evidence` (`PlanExecutor._pair_evidence`) returns Open Targets single source-evidence records for exactly one disease ref and one target ref, both verified by an upstream resolver in the step's ancestors (`runtime_findings` rejects anything else before any call; discovered candidates never supply the target). Only a Plan step with this operation sends the query: exact-pair, discovery and the other steps are unchanged and send no evidence call.

- Endpoint: `query_opentargets.ENDPOINT` = `https://api.2612.platform.opentargets.org/graphql`, the Open Targets 26.12 per-release address of the new API (`platform-api-nextgen`; https://community.opentargets.org/t/platform-graphql-api-changes/2143, posted 2026-12-03), for every Open Targets query here. Every query selects `meta` (`META_SELECTION`); `_graphql` fails the call unless `meta.dataVersion` / `meta.dataNamespace` equal `DATA_RELEASE` 26.12 / `DATA_NAMESPACE` `platform2612`, and `PlanExecutor._call` records `data_release` + `api_contract` on each Open Targets call (absent on earlier saved calls = not recorded). Every query constant is validated offline against the checked-in 26.12 introspection snapshot (`tests/test_opentargets_schema.py`), which also fails on GraphQL operation text outside those constants and on any call of the query functions whose query is not one of them. Saved 26.09 runs (legacy address `https://api.platform.opentargets.org/api/v4/graphql`, cursor contract) stay readable and re-verifiable (Coverage below).
- API contract `API_CONTRACT` (`opentargets/platform-api-nextgen` v26.12.0, 2026-12-03: `src/entity/evidence.rs` EvidenceLoader, `src/entity/disease.rs`; migration probes of 2026-12-25): `disease.evidences(ensemblIds:[String!]!, datasourceIds:[Datasource!], page:Page!={index:0,size:10}) -> {count, rows}`. Scope is always the queried disease plus its ontology descendants; no argument turns it off (AD/APP `eva`: count 450 = 415 rows of MONDO_0004975 + 35 of a descendant). Order score descending, then evidence id ascending; `page.index` = page number; a page past the end returns `rows: []` with the count unchanged. A scope over about 24k evidence ids (descendants included) fails on the source with GraphQL error `Code: 62 ... Max query size exceeded` whatever the page size (AD/APP: every datasource together, and `europepmc` alone) -> `OpenTargetsQuerySizeError`. Sibling `evidences` fields of one disease share one source batch (one failing key fails all) -> exactly one datasource per request. An unknown datasource is a request-level enum error.
- Legacy path: `query_opentargets.get_datasource_evidence_records` (`agent1`, `evidence` and `chat` commands via `get_disease_target_evidence`, `clinical_precedence` only) sends the same `PAIR_EVIDENCE_QUERY` on the legacy tool pager `_page_rows` (first `max_records` rows, page size `LEGACY_TOOL_PAGE_SIZE` 500 or the limit when smaller, no run ledger) with the shared page checks plus disease, target and datasource identity and repeated or missing evidence id: a contradiction or a short page before the count raises `OpenTargetsError`, a source size failure propagates as `OpenTargetsQuerySizeError`, a datasource outside `EVIDENCE_DATASOURCES` raises `ValueError` before any call. Its scope is unchanged from 26.09: the old call omitted `enableIndirect`, whose legacy default was true (`platform-api` v26.9.0 `Objects.scala` `evidences`: `getOrElse(true)` -> queried id + descendants). `total_evidence_count` counts disease + descendants, each row's `disease.id` names its own disease (null when the source records none), no relation filter; `get_disease_target_evidence` states this in `limitations`. `evidence_fields` = the top-level selected fields; `collection_warnings` stays empty (no selection retry).
- Query: `query_opentargets.PAIR_EVIDENCE_QUERY`, fixed selection `PAIR_EVIDENCE_ROW_FIELDS`: 54 scalar/list fields + `disease{id name}`, `target{id approvedSymbol}`, `drug{id name}`, `urls{niceName url}` (the 26.09 selection minus `pubMedCentralIds`, not served, and `warningMessage`, deprecated). Object-list fields (biomarkers, mutatedSamples, textMiningSentences, pathways, credibleSet, variant, ...) are not selected: absent from the raw response, not empty.
- Plan arguments: optional `evidence_query={"datasource_ids": [...], "relation": "direct"|"direct_and_indirect"}` (`schemas.EvidenceQuerySpecV2`; other operations may not carry it). Each datasource is its own collection with its own count and pages; `[]`/omitted = one collection per `EVIDENCE_DATASOURCES` value (the release's 20 `Datasource` enum values, snapshot order), never one all-datasource request (that fails on the source for well-studied pairs). `runtime_findings` refuses a datasource outside that enum before any call. `relation` default `direct`: the source always includes descendants, so rows are filtered here by row disease; `direct_and_indirect` keeps every row.
- Collection: `bounded` (default limit `EVIDENCE_DEFAULT_LIMIT` 25, the project's own window per datasource collection) or `complete` (`operation_registry.collection_capability`, page size `OPEN_TARGETS_PAGE_SIZE` 500, or the bounded limit when smaller), on the shared pager with a relation `select`: every fetched row is checked and labelled, the limit counts kept rows only, and a row of another relation past the limit never truncates a fully fetched collection. Changed count, repeated evidence ID, a row for another target or datasource, an empty page or (complete) short page before the count -> `PaginationError`, collection `failed`, fetched pages kept in `partial_result`, datasources after it `not_queried`. A failed page call is named in the collection's `failed_call_id`; only a source size failure (`failure_reason` = `source_query_size_limit`) allows subsequent planned datasources to continue. The oversized collection remains failed without a narrower fallback. The step retains all successful pages in its partial result and remains incomplete. Replay uses `size_limit_policy` = `continue_other_datasources` on these partial results. Older snapshots without this marker stop at the first failure. The partial result is kept also when the first page call of the first datasource fails (ledger: `source_failed`, `partial_failed`). A bounded collection whose page ends short of the count is `source_short_page` (truncated, never complete).
- Result: `pair_evidence` (one index row per kept native record: evidence/datasource/datatype IDs, `native_score`, `native_resource_score` copied unchanged, `row_disease_id`, `relation` + `relation_basis`, `source_ref` call ID + JSON `pointer` into its raw response) and `evidence_collections` (per datasource: request incl. `relation_request` and `count_scope` `disease_and_descendants`, native `total_count`, pages with `page_index`, `rows_used` and `row_offsets` = offsets of the kept rows, `relation_counts` of kept rows, `excluded_relation_counts` of rows the relation filter left raw-only, `datasource_counts`, `failure_reason`, pagination state). Relation per row: `direct` = row disease is the queried disease; `indirect` = another disease (descendant by the source contract, not re-verified); `undetermined` = row disease missing. Under `direct`, indirect and undetermined rows are excluded, never counted as direct; association scores of the pair are not mixed in (separate `exact_pair` steps).
- Records are gene-level (Ensembl gene); they never satisfy an isoform/variant `requested_level`. No score is recomputed or weighted and no scientific verdict is attached.
- Completion ledger: `local_material.plan_status` reads `evidence_collections` for `collection_state`; `execution_coverage.paged_collections` treats their pages like other multi-call collections.
- Coverage (`execution_coverage.coverage_index`): each `disease.evidences` call, found by its collection (`source_refs` + `failed_call_id`, never by response shape, so a page is never read as a disease identity lookup), is one entry with `subject_ref` `pair:<disease>:<target>`, `material_kind` `pair_evidence`, pointer `/disease/evidences`, `total_count` = native count (disease + descendants): `collected` (complete collection), `empty_result` (complete collection without a kept row: count 0, or under `direct` only rows of another relation; the entry then carries `excluded_relation_counts`), `partial` (bounded limit, short page or a failed collection's fetched pages), `source_error` (the failed call). `returned_count` = the page's `rows_used` (= its organization records).
- Re-verification (`execution_coverage._pair_evidence_pages`) dispatches on the contract the step's calls recorded, never on response shape: `api_contract` = `API_CONTRACT` -> `PlanExecutor._evidence_pages` replayed over the saved calls (requests, release markers, collections and index must equal the replay); no release marker + the 26.09 address + no response `meta` -> the 26.09 cursor verifier (`_legacy_pair_evidence_pages`, rows checked by `PlanExecutor._evidence_row`, page size `LEGACY_EVIDENCE_PAGE_SIZE` 500); mixed or unknown -> `EditedCopyError`.
- Organization (2026-12-23): see [Verified native pages in organization](#verified-native-pages-in-organization).

## ChEMBL on-demand records

`retrieve_target_drugs` with source `chembl` may carry `chembl_query={"records": [...]}` (`schemas.ChemblQuerySpecV2`; any non-empty unique subset of `activities`, `assays`, `drug_indications`; `assays` requires `activities`). Omitted = mechanisms only, the request set unchanged (ablation baseline). `runtime_findings` rejects it on any other operation or without source `chembl`, before any call. Added 2026-12-23.

- Executor: `PlanExecutor._chembl_on_demand`, after `_chembl_drugs`; one `_call` per kind with `query_chembl.page_request(kind, ids)` (offset 0) and `read_page`; order activities -> assays -> drug_indications. No further page is requested; `truncated` + `next_offset` stay in the entry.
- IDs only from returned source records (`query_chembl.native_ids`): activities = `molecule_chembl_id` + `parent_molecule_chembl_id` AND `target_chembl_id` of the returned mechanism page; assays = `assay_chembl_id` of the returned activity page; drug_indications = `parent_molecule_chembl_id` of the mechanism page only. `id_basis` states the basis and whether an upstream page was truncated.
- Parent check: a mechanism record without a `CHEMBL\d+` `parent_molecule_chembl_id` is listed in `drug_indications.parent_gaps` (`molecule_chembl_id`, mechanism `source_ref`, `pointer` `/mechanisms/<i>`) and its child ID is never sent. Saved live mechanism page (2026-11-09): every record carried a parent ID, 8 of 20 differing from `molecule_chembl_id`.
- Entry states (`chembl_material.on_demand[kind]`): `success` | `empty` (valid page, total 0) | `past_end` | `no_source_ids` (no ID to query: not queried, not empty) | `parent_unconfirmed` (indications: mechanisms exist, none with a parent ID) | `failed` | `not_queried` (an earlier kind failed). Transport failure -> `failed_call_id`; a malformed page or a record outside the requested IDs -> `failed` with `source_ref` and `error` (call stays HTTP success). Any failure raises `PartialStepError`: step `error`, `partial_result` keeps Open Targets material, mechanisms and fetched kinds.
- Entry fields: `kind`, `tool`, `status`, `request_ids` (filter field -> IDs), `id_basis`, `source_ref` (call ID), `pointer` (`/activities` | `/assays` | `/drug_indications`), `records` (native rows, untouched), `total_count`, `returned_count`, `truncated`, `next_offset`, `failed_call_id`, `error`; indications also `parent_gaps`.
- Coverage (`execution_coverage.coverage_index`): each on-demand call, found by its entry (never by response shape), is one entry with `subject_ref` `call:<id>`, `material_kind` `chembl_activities` | `chembl_assays` | `chembl_drug_indications`, `json_pointer` = entry pointer, `total_count` = native `page_meta.total_count`: `collected` | `partial` (truncated) | `empty_result` | `source_error`. `returned_count` = the entry's when the call has no organization record (failed or invalid page).
- Completion ledger (`local_material.plan_status`, chembl row): `completion_reasons` adds `chembl_query:<kind>:<status>` for each requested kind not `success`/`empty`, and `chembl_query:drug_indications:parent_unconfirmed:<n>` for parent gaps. No `collection.required_fields` pointer is registered for these kinds (one binding, three record shapes): field-level checks wait for organization records.
- Records are ChEMBL target/molecule level; `local_material._entity_scopes` keeps ChEMBL at `gene`, so an isoform/variant `requested_level` stays `not_met` (UniProt isoform binding unchanged, `identity_check` only). No score, threshold, unit conversion, ranking or verdict; `confidence_score`, `max_phase_for_ind`, `data_validity_comment`, `pchembl_value` stay source fields.
- Organization (2026-12-23): see [Verified native pages in organization](#verified-native-pages-in-organization).

## Verified native pages in organization

`execution_organization.prepare_execution` takes pair-evidence and ChEMBL on-demand records only from `execution_coverage.native_pages(execution)`, never from `_native_rows` or a step copy.

- `native_pages` re-derives each page from the saved raw call with `plan_execution`'s own checks (pair evidence: the contract dispatch of [Pair evidence records](#pair-evidence-records) Re-verification, request variables and Plan scope; ChEMBL: request IDs from the raw mechanism / activity page, `query_chembl.read_page`). Step copies (`pair_evidence`, collections, on-demand entries, request IDs) are only compared: any difference -> `EditedCopyError`, and preparation fails.
- Per call: value `None` (failed call, page failing validation, ChEMBL `past_end`) -> no record; the coverage entry keeps `source_error` / `partial`. A page that failed after valid rows keeps its validated prefix (`rows_used`). Pair evidence: only the page's kept rows (26.12: at its `row_offsets`, rows of another relation stay raw-only; 26.09: the `rows_used` prefix; bounded: rows past the limit stay raw-only). ChEMBL: `success` / `empty` pages.
- Record: `call_id` + `json_pointer` into the raw page; `record_id` = native identity field as a string (`evidence id`, `activity_id` (0 -> `'0'`), `assay_chembl_id`, `drugind_id`), never a molecule ID standing in. Collection `truncated` = the page's (collection-level for pair evidence).
- `query_context.native_record_identities` (snapshot_id -> identity): `material_kind`, `subject_ref`, `record_id`; pair evidence `evidence_id`, `datasource_id`, `datatype_id`, `target_id`, `requested_disease_id`, `row_disease_id`, `relation_request`, `relation` (`direct` / `indirect` / `undetermined`), `relation_basis`; ChEMBL `identity_field`, the identity and the kind's filter fields present in the row. Source facts only, no Organizer label.
- `verify_execution_preparation` recomputes `native_pages`: records per verified call = exactly its rows in order (none for a `None` page), `record_id` = native identity, identity map equal. Supplement deltas keep the full record ledger, so the same check holds.
- Other calls (mechanisms, associations, searches) keep `_native_rows` and get no identity entry.
- Ablation: pair evidence and on-demand records exist only when a Plan asks (`retrieve_datasource_evidence`, `chembl_query`); without them the request set and preparation are unchanged.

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
- Open Targets drugAndClinicalCandidates (26.12: paged, default page 10) is paged
  to the native count with explicit sort max clinical stage desc, clinical report
  count desc, drug name asc. The registered scope stays `bounded` (no row limit)
  because the runtime contract is part of the pinned planner prompt. Drug records
  from other indications are not suppressed.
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

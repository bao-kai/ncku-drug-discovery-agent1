# ClinicalTrials.gov, Europe PMC and ChEMBL tool capabilities

Updated 2026-12-01. User-selected policy: first page up to 20 records per source
per operation; further pages only when needed. Europe PMC initially returns
bibliographic metadata, abstracts and full-text links, relevance ordering and no
implicit year restriction. Do not automatically fetch every full text.

## Callable tools

These tools are registered in `tools.DISEASE_TARGET_TOOLS`, used by the existing
disease-target worker. The tool-free Planner remains tool-free. The separate
`plan_execution.py` now binds supported V2 operations to bounded search adapters;
see `PLAN_TOOL_EXECUTION.md`. Exact lookup/full text remain follow-up adapters.

| Tool | Input | Native output |
| --- | --- | --- |
| clinicaltrials_gov_search | condition, intervention, term, optional overall statuses; continuation page token | Up to 20 full study records, total count, next token, source/time/status |
| get_clinical_trial_tool | exact NCT ID | Full study record with identity check and provenance |
| europe_pmc_search | explicit Plan search expression; continuation cursor | Up to 20 core publication records, native abstracts/full-text links, total and cursor |
| get_publication_by_pmid_tool | exact PMID | One matching MED record's core metadata/abstract, identity check and provenance |
| get_publication_full_text_tool | exact PMCID, when needed | Open-access article XML with PMCID check, or explicit unavailable/error |

The adapters fetch one page only, never automatically follow cursors. The V2
executor calls each search source once per operation; it does not follow cursors.
Legacy worker registration itself does not enforce that cumulative operation limit.
No unstated clinical phase, publication date, evidence-quality or efficacy
filter is injected. ClinicalTrials.gov uses native search ordering; Europe PMC
uses its default relevance order unless the Plan explicitly supplies sorting in
the search expression. Search expressions and their returned populations remain
recorded, not hidden behind a generic source label.

The first `requests.ReadTimeout` now receives one more identical request across
Open Targets, ChEMBL, ClinicalTrials.gov, Europe PMC and UniProt. This includes
existing exact/full-text lookups and each UniProt continuation page. Query,
parameters, body, cursor and existing timeout are preserved. A second read timeout
stops; this rule adds no retry for HTTP500, ConnectTimeout, generic Timeout,
ConnectionError or malformed results. No successful page, whole operation or
workflow is replayed. No user setting or timeout increase was added.

As of 2026-12-02, Europe PMC alone also permits one repeat for a real HTTP503.
ReadTimeout and HTTP503 share the same two-request total; they cannot create
separate nested retry budgets. This applies to existing searches/exact/full-text
lookups, without initiating additional material requests. Safe service body and
first error remain in attempts. Retry-After may delay a repeat up to five seconds;
a longer hint defers it. Other sources' status policies are unchanged.

The ordinary Requests GET paths have default transport retry total zero. Open
Targets retains its existing 429/5xx/connect/protocol retry policy, but its
Retry.increment hands ReadTimeoutError directly to the bounded visible retry,
so read retries do not stack. Other Open Targets behavior is preserved.

Envelope `http_attempts` / `http_get_attempt_count`, and the executor's separate
`call.http_attempts` / `http_request_attempt_count`, keep client attempts distinct
from logical calls and evidence records. Each attempt preserves parameters,
elapsed time and safe error/cause. Native GraphQL/ChEMBL payloads remain native;
their audit lives at the logical call. Available underlying retry history is
recorded separately. Counts are client request invocations, not TCP/redirect-hop
counts or an assertion that Open Targets' pre-existing status retries are zero.

## Operation support boundaries

ClinicalTrials.gov supplies source records for retrieve_clinical_trials,
retrieve_clinical_stage, retrieve_trial_status_and_stop_reasons and
retrieve_trial_terminations. Status filters must be explicit: termination is not
automatically safety or efficacy failure. retrieve_interventions reads native
intervention modules in the returned records. Posted outcome/adverse-event tables
can contribute to retrieve_safety_evidence when available. An absent results
module remains absent, not a negative safety finding. Keyword target matches do
not prove drug-target engagement, and trial phase does not establish approval.

Europe PMC supplies candidate documents for literature-backed evidence operations,
including retrieve_negative_publications and retrieve_safety_evidence. A keyword
hit is not verified negative evidence. Determining what the source reports requires
reading the returned abstract or available full text, preserving its scope. It
does not supply Open Targets association scores or a structured normal-tissue
expression matrix. Mechanism/genetic-evidence literature is supporting text,
not a substitute for typed database records or an implemented semantic extractor.

Search/lookup results have source, actual request URL/parameters, retrieval time,
native records and explicit status. An unavailable full text is not evidence that
a publication is absent. Transport/malformed-response/identity errors are distinct
from an empty search. Full-text errors retain their HTTP failure.

## ChEMBL on-demand native records

Added 2026-12-23; wired into `PlanExecutor` only through an explicit Plan `chembl_query` (`PLAN_TOOL_EXECUTION.md`, ChEMBL on-demand records). `query_chembl.py` offers one-page request builders and validators for three resources, each fetched only for ChEMBL IDs already resolved from source records, never unconditionally:

| kind (`ON_DEMAND`) | `_call` tool | Resource, list key | Filters (`__in`) | Identity |
| --- | --- | --- | --- | --- |
| activities | get_activities | `activity.json`, `activities` | molecule_chembl_id, target_chembl_id, assay_chembl_id | activity_id |
| assays | get_assays | `assay.json`, `assays` | assay_chembl_id | assay_chembl_id |
| drug_indications | get_drug_indications | `drug_indication.json`, `drug_indications` | molecule_chembl_id (parent ID) | drugind_id |

Call contract for the executor:

1. IDs: `native_ids(records, field)` collects ChEMBL IDs a returned page itself carries, e.g. `assay_chembl_id` from activity records, molecule IDs from mechanism records. `drug_indication` aggregates on the parent molecule (official docs): pass parent IDs, else an empty page may only mean a salt/child ID was used.
2. `args = page_request(kind, {field: ids}, offset)` -> `{'path', 'params'}`; params = `field__in` (sorted, deduped; ANDed across fields), `order_by=<identity>` for stable offset paging (not an evidence ranking), `limit=20`, `offset`, `format=json`. No ID, a non-`CHEMBL\d+` value or a filter the kind does not offer -> `ValueError` before any request.
3. `raw, ref = self._call(step, 'chembl', ON_DEMAND[kind]['tool'], args, chembl._get)`: unchanged `_call` stores `source_url` (exact page URL incl. offset), the whole native page as `raw_response`, and HTTP attempts. Transport/HTTP failure -> call `status='error'`, exception raised.
4. `page = read_page(kind, args, raw)` -> `status` `success` | `empty` (valid page, `total_count` 0) | `past_end` (offset >= total > 0), `records` (native, untouched), `total_count`, `offset`, `returned`, `truncated`, `next_offset`. Malformed page/page_meta, offset or row count contradicting the request, a record without its identity field or outside the requested IDs -> `ValueError`, distinct from empty and from transport failure.
5. Next page only when the plan needs it: `page_request(kind, ids, page['next_offset'])`, a separate `_call`. Nothing follows `page_meta.next` automatically.

Native fields kept as returned (ChEMBL 37 schema): activities keep published `type/relation/value/units/text_value`, standardized `standard_*`, `pchembl_value`, `data_validity_comment`, `potential_duplicate`, `activity_comment`, `document_chembl_id`, `assay_chembl_id`; assays keep `assay_type`, `assay_test_type`, `assay_category`, `confidence_score`, `relationship_type`, organism/tissue/cell/variant fields, `document_chembl_id`; indications keep `max_phase_for_ind`, `mesh_id/mesh_heading`, `efo_id/efo_term`, `indication_refs` (`ref_type`, `ref_id`, `ref_url`). No score, threshold, unit conversion, efficacy reading, ranking or verdict is derived; `confidence_score` and `max_phase_for_ind` stay source fields. `max_phase_for_ind` is the development phase ChEMBL records for that indication, not trial outcome or approval in a given region.

Field references (fetched 2026-12-23): https://ftp.ebi.ac.uk/pub/databases/chembl/ChEMBLdb/latest/schema_documentation.txt (chembl_37: ACTIVITIES, ASSAYS, DRUG_INDICATION); https://chembl.gitbook.io/chembl-interface-documentation/web-services/chembl-data-web-services (resources, `__in`, `order_by`, `page_meta`, parent aggregation); web-service field names (`drugind_id`, `indication_refs`, `confidence_description`, `data_validity_description`) from https://github.com/chembl/chembl_webresource_client `tests.py` (last commit 2026-03-24; those assertions are commented out there). Not checked against a live response: no source API call was authorized.

## Optional native required_fields of the search records

Added 2026-12-23 to `operation_registry._TRIAL_FIELDS` / `_PUBLICATION_FIELDS`: pointers a Plan may name in `collection.required_fields`; defaults unchanged, no extra request (the search pages already return whole records: ClinicalTrials.gov without a `fields` parameter, Europe PMC `resultType=core`).

- ClinicalTrials.gov: `/protocolSection/statusModule/whyStopped` (native stop reason text; absent for studies that did not stop), `/protocolSection/outcomesModule`, `/resultsSection/outcomeMeasuresModule`, `/resultsSection/participantFlowModule`, `/resultsSection/baselineCharacteristicsModule`, `/resultsSection/moreInfoModule`. A results module exists only when `hasResults` is true: absence is not a negative result.
- Europe PMC: `/pubTypeList`, `/fullTextUrlList`, `/isOpenAccess`, `/pmcid` (present only for PMC-held records), `/inEPMC`, `/hasPDF`; `/abstractText` was already registered. A full-text link is a native link, not fetched full text.
- Basis: keys observed in the saved live responses `outputs/source_tools_20261108/trial_search.json` (20 studies, 3 with results; all six modules seen) and `paper_search.json` (core record keys). The public field-reference pages could not be read on 2026-12-23 (ClinicalTrials.gov structure page renders client-side; europepmc.org docs returned HTTP 403). Pre-existing `/journalTitle` is not a key of those core records (`journalInfo` is): unverified, left unchanged.

## Validation

Offline suite: **260 passed in 5.42 s**, covering preservation, parameters,
empty/malformed/wrong-ID responses, full-text identity and registration.

Live calls on 2026-11-08 (no model requests):

- ClinicalTrials.gov condition `pancreatic ductal adenocarcinoma`: 20/792 studies,
  next-page token present, truncated=true.
- NCT01767311 exact lookup: success.
- Europe PMC `"pancreatic ductal adenocarcinoma" AND KRAS`: 20/16725 publications,
  next cursor present, truncated=true. Search hits are not curated evidence.
- PMID33865446 exact lookup: success, including native metadata/abstract.
- Full-text calls for PMC8053280 and another returned OA article PMC13539521:
  both returned HTTP 500. Native metadata marks OA, but live full-text retrieval
  is **not verified successful**. No retry loop or silent replacement.

Raw live artifacts: `outputs/source_tools_20261108/`. Both HTTP errors are retained.
Execution initially did not start because automatic approval review hit a usage
limit; after the user asked to continue, normal approval succeeded and these calls
ran. The earlier rejected launch was not counted as an API test.

Official interface references:
- https://clinicaltrials.gov/data-api/api
- https://dev.europepmc.org/RestfulWebService

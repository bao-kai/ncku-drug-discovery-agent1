# ClinicalTrials.gov and Europe PMC tool capabilities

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

"""Open Targets GraphQL queries with timeouts and predictable errors."""

from __future__ import annotations

import json
import re
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from urllib3.exceptions import ReadTimeoutError
from source_http import request, record_failure


# Open Targets Platform API (platform-api-nextgen, 26.12+) pinned to one data release: Open Targets serves each
# release at its own address (migration notes "Platform GraphQL API changes", 2026-12-03, e.g.
# https://api.2612.platform.opentargets.org/graphql); the unversioned https://api.platform.opentargets.org/graphql
# follows the newest release. Every query selects META_SELECTION; _graphql refuses a response whose meta names
# another release -> a release flip fails closed, never mixes. Release bump = one commit: ENDPOINT, DATA_VERSION,
# DATA_NAMESPACE, API_CONTRACT + tests/fixtures/opentargets_<release>/ (introspection snapshot every query is
# validated against, tests/test_opentargets_schema.py).
ENDPOINT = "https://api.2612.platform.opentargets.org/graphql"
# meta.dataVersion of the pin, compared component by component (all three String! in the schema): a missing, moved
# or non-empty component (a data revision) is another release -- never joined first, "26" "" "12" != "26" "12" "".
DATA_VERSION = (("year", "26"), ("month", "12"), ("revision", ""))
DATA_RELEASE = ".".join(value for _, value in DATA_VERSION if value)  # label year.month[.revision], recorded per call
DATA_NAMESPACE = "platform2612"  # meta.dataNamespace
API_CONTRACT = "opentargets/platform-api-nextgen v26.12.0"  # schema the queries are written for; recorded per call
DEFAULT_TIMEOUT_SECONDS = 30
META_SELECTION = "meta { name apiVersion { year month revision } dataVersion { year month revision } dataNamespace }"
# Candidate pool per search: the legacy server default page (25). The 26.12 default is 10 -> explicit, or exact
# name/alias uniqueness would be judged among fewer hits.
SEARCH_PAGE_SIZE = 25

SEARCH_QUERY = """
query Search($queryString: String!, $entityNames: [EntityType!]) {
  %s
  search(queryString: $queryString, entityNames: $entityNames, page: {index: 0, size: %d}) {
    hits { id name }
  }
}
""" % (META_SELECTION, SEARCH_PAGE_SIZE)

DISEASE_IDENTITY_QUERY = """
query DiseaseIdentity($efoId: String!) {
  %s
  disease(efoId: $efoId) { id name }
}
""" % META_SELECTION

TARGET_IDENTITY_QUERY = """
query TargetIdentity($ensemblId: String!) {
  %s
  target(ensemblId: $ensemblId) { id approvedSymbol approvedName }
}
""" % META_SELECTION

TRACTABILITY_QUERY = "query($ensemblId:String!){%s target(ensemblId:$ensemblId){id tractability{label modality value}}}" % (
    META_SELECTION)
PROTEIN_IDS_QUERY = "query($id:String!){%s target(ensemblId:$id){id proteinIds{id source}}}" % META_SELECTION

# Paged collections (associatedTargets, baselineExpression, drugAndClinicalCandidates) take `page: {index, size}` with
# index = page NUMBER on 26.12 (server binds index*size; probes 04, 09, 10). The legacy baselineExpression index was a
# row offset -- saved 26.09 calls keep their own `rowOffset` variables. Variables: $pageIndex, $pageSize
# (plan_execution.PlanExecutor._page_native). Rows of a 26.12 baseline page carry camelCase specificityScore /
# distributionScore; saved 26.09 rows keep snake_case.
BASELINE_EXPRESSION_QUERY = """
query TargetBaselineExpression($ensemblId:String!, $pageIndex:Int!, $pageSize:Int!) {
  %s
  target(ensemblId:$ensemblId) { id approvedSymbol
    baselineExpression(page:{index:$pageIndex,size:$pageSize}) { count rows {
      targetId targetFromSourceId datatypeId datasourceId unit
      min q1 median q3 max qualityControls specificityScore distributionScore
      tissueBiosampleFromSource celltypeBiosampleFromSource
      tissueBiosample { biosampleId biosampleName }
      tissueBiosampleParent { biosampleId biosampleName }
      celltypeBiosample { biosampleId biosampleName }
      celltypeBiosampleParent { biosampleId biosampleName }
    } }
  }
}
""" % META_SELECTION

DISEASE_ALIAS_QUERY = """
query DiseaseIdentityAliases($efoId: String!) {
  %s
  disease(efoId: $efoId) { id name synonyms { terms relation } }
}
""" % META_SELECTION

TARGET_ALIAS_QUERY = """
query TargetIdentityAliases($ensemblId: String!) {
  %s
  target(ensemblId: $ensemblId) { id approvedSymbol approvedName synonyms { label source } }
}
""" % META_SELECTION

DISEASE_SCOPE_QUERY = """
query DiseaseIdentityScope($efoId: String!) {
  %s
  disease(efoId: $efoId) {
    id name description parents { id name } ancestors synonyms { terms relation }
  }
}
""" % META_SELECTION

DISEASE_TARGET_ASSOCIATION_QUERY = """
query DiseaseAssociatedTargets($efoId: String!, $pageSize: Int!, $pageIndex: Int = 0) {
  %s
  disease(efoId: $efoId) {
    id
    name
    associatedTargets(page: {index: $pageIndex, size: $pageSize}) {
      count
      rows {
        target { id approvedSymbol approvedName }
        score
        datasourceScores { id score }
      }
    }
  }
}
""" % META_SELECTION

DISEASE_TARGET_PAIR_QUERY = """
query DiseaseTargetPair($efoId: String!, $ensemblId: String!) {
  %s
  disease(efoId: $efoId) {
    id
    name
    associatedTargets(Bs: [$ensemblId], page: {index: 0, size: 1}) {
      count
      rows {
        target { id approvedSymbol approvedName }
        score
        datasourceScores { id score }
      }
    }
  }
}
""" % META_SELECTION

# 26.12 pages this field (default page 10, probe 10: KRAS count 15, 10 rows) -> paged to the native count. Explicit
# sort adds DRUG_NAME asc to the server default [MAX_CLINICAL_STAGE desc, CLINICAL_REPORT_COUNT desc], but no sort key
# is unique (ClinicalTargetSortField has no id; drugName nullable) -> order at a tie is the server's, not
# deterministic. Completeness does not depend on it: unique row `id`s + native count (pager) -> a tie reshuffled across
# a page boundary fails closed as a repeated row, never a silently missing one. Sort-key fields are selected so
# PlanExecutor._drug_pages records the ties (`sort_ties`).
KNOWN_DRUGS_SORT = ("[{key: MAX_CLINICAL_STAGE, direction: DESCENDING}, {key: CLINICAL_REPORT_COUNT, "
                    "direction: DESCENDING}, {key: DRUG_NAME, direction: ASCENDING}]")
KNOWN_DRUGS_QUERY = """
query KnownDrugs($ensemblId: String!, $pageIndex: Int!, $pageSize: Int!) {
  %s
  target(ensemblId: $ensemblId) {
    id
    drugAndClinicalCandidates(sort: %s, page: {index: $pageIndex, size: $pageSize}) {
      count
      rows {
        id
        drug {
          id name drugType maximumClinicalStage
          mechanismsOfAction { rows { actionType mechanismOfAction } }
        }
        maxClinicalStage
        clinicalReportCount
        drugName
        diseases { disease { id name } }
      }
    }
  }
}
""" % (META_SELECTION, KNOWN_DRUGS_SORT)

# disease.evidences of one verified pair on API_CONTRACT (snapshot-validated, tests/test_opentargets_schema.py):
#   evidences(ensemblIds:[String!]!, datasourceIds:[Datasource!], page:Page!={index:0,size:10}) -> {count rows}
#   scope always = queried disease + ontology descendants (no argument turns it off; probe 06: AD/APP eva count 450 =
#   415 MONDO_0004975 rows + 35 descendant rows) -> relation `direct` is filtered here by row disease, never by the
#   source. Order score desc, id asc; index = page NUMBER; past-end page -> rows [] with the count unchanged.
#   Server fails a scope over ~24k evidence ids with GraphQL error "Code: 62 ... Max query size exceeded" whatever the
#   page size (probes 14, 15) -> OpenTargetsQuerySizeError, never retried or narrowed.
#   Sibling `evidences` fields of one disease share one DataLoader batch: one failing key fails all (probe 05) ->
#   exactly one datasource per request (EVIDENCE_DATASOURCES, one collection each).
# Fixed selection = the 26.09 one minus pubMedCentralIds (gone) and warningMessage (deprecated); probe 07 returned
# every field. Not selected (object lists needing per-type selections): biomarkers, diseaseCellLines, mutatedSamples,
# textMiningSentences, pathways, diseaseModelAssociated*Phenotypes, biomarkerList, assays, validationReadouts,
# credibleSet, variant, variantFunctionalConsequence*, drugResponse.
# Datasource enum of the pinned release, snapshot order (test-checked against the introspection snapshot).
EVIDENCE_DATASOURCES = (
    "clinical_precedence", "gwas_credible_sets", "gene_burden", "eva", "genomics_england", "gene2phenotype",
    "uniprot_literature", "uniprot_variants", "orphanet", "clingen", "cancer_gene_census", "intogen", "eva_somatic",
    "cancer_biomarkers", "crispr_screen", "crispr", "reactome", "europepmc", "expression_atlas", "impc")
PAIR_EVIDENCE_ROW_FIELDS = (
    "id score datasourceId datatypeId resourceScore "
    "disease { id name } target { id approvedSymbol } drug { id name } "
    "diseaseFromSource diseaseFromSourceId diseaseFromSourceMappedId targetFromSource targetFromSourceId "
    "targetModulation literature urls { niceName url } "
    "studyId studyOverview studyStartDate projectId cohortId cohortShortName cohortDescription studySampleSize "
    "studyCases studyCasesWithQualifyingVariants confidence clinicalStage clinicalReportId clinicalSignificances "
    "trialWhyStopped trialStopReasonCategories allelicRequirements alleleOrigins variantRsId "
    "variantAminoacidDescriptions biomarkerName drugFromSource oddsRatio oddsRatioConfidenceIntervalLower "
    "oddsRatioConfidenceIntervalUpper beta betaConfidenceIntervalLower betaConfidenceIntervalUpper "
    "pValueMantissa pValueExponent statisticalMethod statisticalMethodOverview ancestry ancestryId "
    "directionOnTarget directionOnTrait publicationYear publicationFirstAuthor publicationDate evidenceDate "
    "releaseVersion releaseDate"
)
PAIR_EVIDENCE_QUERY = """
query DiseaseTargetPairEvidence($efoId: String!, $ensemblId: String!, $datasourceIds: [Datasource!]!,
                                $pageIndex: Int!, $pageSize: Int!) {
  %s
  disease(efoId: $efoId) {
    id
    name
    evidences(ensemblIds: [$ensemblId], datasourceIds: $datasourceIds, page: {index: $pageIndex, size: $pageSize}) {
      count
      rows { %s }
    }
  }
}
""" % (META_SELECTION, PAIR_EVIDENCE_ROW_FIELDS)
# Page size of the legacy tool pager (_page_rows): the size the 26.12 complexity limit was probed with for
# drugAndClinicalCandidates and for full-row evidences (probes 11, 12).
LEGACY_TOOL_PAGE_SIZE = 500


class OpenTargetsError(RuntimeError):
    """Raised when Open Targets cannot return a usable response."""


class OpenTargetsQuerySizeError(OpenTargetsError):
    """Source-side ClickHouse max_query_size failure (GraphQL error `Code: 62 ... Max query size exceeded`): the
    request's scope is too large for the server, whatever the page size (PAIR_EVIDENCE_QUERY comment)."""


class _SourceRetry(Retry):
    def increment(self, method=None, url=None, response=None, error=None, _pool=None, _stacktrace=None):
        # Only ReadTimeout moves to the single visible retry. ProtocolError,
        # connect failures and status retries retain their existing policy.
        if isinstance(error, ReadTimeoutError):
            raise error
        return super().increment(method, url, response, error, _pool, _stacktrace)


def _session() -> requests.Session:
    retry = _SourceRetry(
        total=2,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"POST"}),
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def _graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
    attempts = []
    try:
        response = request(_session().post, 'POST', ENDPOINT, audit=attempts,
            json={"query": query, "variables": variables},
            headers={"Content-Type": "application/json"},
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("errors"):
            message = "; ".join(
                error.get("message", "GraphQL error")
                for error in payload["errors"]
            )
            size_limit = any("Code: 62." in str(error.get("message")) and "Max query size exceeded" in
                             str(error.get("message")) for error in payload["errors"])
            raise (OpenTargetsQuerySizeError if size_limit else OpenTargetsError)(
                f"Open Targets GraphQL error (HTTP {response.status_code}): {message}"
            )
        response.raise_for_status()
        if not isinstance(payload, dict):
            raise OpenTargetsError(
                "Open Targets returned a non-JSON response "
                f"(HTTP {response.status_code}): {response.text[:500]}"
            )
        data = payload.get("data") or {}
        _check_release(data.get("meta"))
    except OpenTargetsError as exc:
        record_failure(attempts, exc)
        raise
    except requests.HTTPError as exc:
        record_failure(attempts, exc)
        detail = exc.response.text[:1000] if exc.response is not None else ""
        raise OpenTargetsError(
            f"Open Targets request failed: {exc}; response: {detail}"
        ) from exc
    except (requests.RequestException, ValueError) as exc:
        record_failure(attempts, exc)
        raise OpenTargetsError(f"Open Targets request failed: {exc}") from exc
    return data


def meta_release(meta: Any) -> tuple[tuple[tuple[str, Any], ...], Any]:
    """(dataVersion as DATA_VERSION-shaped (component, value) pairs, dataNamespace) of a response's `meta`.

    Values unchanged (absent -> None, never coerced), so only an exact per-component match equals the pin."""
    meta = meta if isinstance(meta, dict) else {}
    version = meta.get("dataVersion") if isinstance(meta.get("dataVersion"), dict) else {}
    return tuple((key, version.get(key)) for key, _ in DATA_VERSION), meta.get("dataNamespace")


def _check_release(meta: Any) -> None:
    # Missing meta counts as a mismatch: a response that does not name its release is never taken as the pinned one.
    version, namespace = meta_release(meta)
    if (version, namespace) != (DATA_VERSION, DATA_NAMESPACE):
        raise OpenTargetsError(
            f"Open Targets data release mismatch at {ENDPOINT}: response meta names dataVersion {dict(version)} "
            f"namespace {namespace!r}, pinned dataVersion {dict(DATA_VERSION)} namespace {DATA_NAMESPACE!r} "
            f"(release {DATA_RELEASE}). No mixing: bump the pin explicitly.")


# Page checks of every 26.12 page-number page, one home for both pagers (plan_execution.PlanExecutor._page_native,
# _page_rows); `error` = the caller's exception. Two steps: the executor records the page's count between them.
def check_page(name: str, data: Any, size: int, total: int | None,
               error: type[Exception] = OpenTargetsError) -> tuple[int, list[dict[str, Any]]]:
    """Page shape + count stability -> (native count, rows): invalid count/rows or page larger than `size`, count
    changed since the previous page (`total`) -> `error`."""
    if data and not isinstance(data, dict):
        raise error(f'Invalid {name} page')
    count, page = (data or {}).get('count'), (data or {}).get('rows')
    if (isinstance(count, bool) or not isinstance(count, int) or count < 0 or not isinstance(page, list)
            or len(page) > size or not all(isinstance(row, dict) for row in page)):
        raise error(f'Invalid {name} page')
    if total is not None and total != count:
        raise error(f'{name} count changed during pagination: {total} -> {count}')
    return count, page


def check_page_rows(name: str, count: int, page: list, fetched: int, error: type[Exception] = OpenTargetsError) -> None:
    """Page rows vs the native count (`fetched` = rows of earlier pages): rows past the count, empty page before the
    count -> `error`."""
    if fetched + len(page) > count:
        raise error(f'{name} rows exceed the native count')
    if not page and fetched < count:
        raise error(f'{name} page returned no rows before the native count')


def _page_rows(query: str, variables: dict[str, Any], name: str, native, row_id,
               limit: int | None = None) -> tuple[int, list[dict[str, Any]]]:
    """Legacy tool pager: rows of one native collection to `limit` rows (None = the native count) -> (count, rows).

    `native(data)` checks the requested entity and returns the page's `{count, rows}`; `row_id(row)` = checked native
    row identity. Every fetched page is checked whole (check_page + repeated identity), also the rows of the last
    page past `limit`, which are not returned. A short page before the count fails closed (never a silent truncation).
    The executor's own pager records calls and collections; this one returns rows only (no run ledger)."""
    size = min(limit, LEGACY_TOOL_PAGE_SIZE) if limit is not None else LEGACY_TOOL_PAGE_SIZE
    rows, seen, total, fetched, index = [], set(), None, 0, 0
    while True:
        data = native(_graphql(query, {**variables, 'pageIndex': index, 'pageSize': size}))
        total, page = check_page(name, data, size, total)
        check_page_rows(name, total, page, fetched)
        for row in page:
            key = row_id(row)
            if key in seen:
                raise OpenTargetsError(f'Repeated row {key} across {name} pages')
            seen.add(key)
        rows.extend(page[:len(page) if limit is None else max(limit - len(rows), 0)])
        fetched, index = fetched + len(page), index + 1
        if fetched == total or (limit is not None and len(rows) >= limit):
            return total, rows
        if len(page) < size:
            raise OpenTargetsError(f'{name} short page before the native count')


def _top_level_fields(selection: str) -> list[str]:
    """Field names at the top level of a GraphQL selection (nested selections skipped)."""
    depth, names = 0, []
    for token in re.findall(r'[{}]|[A-Za-z_]\w*', selection):
        if token == '{':
            depth += 1
        elif token == '}':
            depth -= 1
        elif depth == 0:
            names.append(token)
    return names


def get_datasource_evidence_records(
    efo_id: str,
    ensembl_id: str,
    datasource_id: str,
    *,
    max_records: int = 500,
) -> dict[str, Any]:
    """Raw disease.evidences rows of one datasource and pair, first `max_records` in source order (legacy agent1/chat).

    PAIR_EVIDENCE_QUERY (fixed selection, one datasource per request) on the legacy pager (_page_rows). Scope = the
    disease plus its ontology descendants on 26.12, as on 26.09 where the legacy call omitted `enableIndirect` (legacy
    default true): `total_evidence_count` counts that scope, a row's `disease.id` names its own disease (nullable). Unknown
    datasource -> ValueError before any call; contradicting pages or rows -> OpenTargetsError; a source size failure
    propagates as OpenTargetsQuerySizeError (no narrower retry).
    """
    if max_records < 1:
        raise ValueError("max_records must be at least 1")
    if datasource_id not in EVIDENCE_DATASOURCES:
        raise ValueError(f"Unknown Open Targets {DATA_RELEASE} datasource {datasource_id!r}")

    def native(data: dict[str, Any]) -> Any:
        record = data.get("disease")
        if not record or record.get("id") != efo_id:
            raise OpenTargetsError(f"evidences: disease identity mismatch ({(record or {}).get('id')!r})")
        return record.get("evidences")

    def row_id(row: dict[str, Any]) -> str:
        if (row.get("target") or {}).get("id") != ensembl_id:
            raise OpenTargetsError("evidences: row target identity mismatch")
        if row.get("datasourceId") != datasource_id:
            raise OpenTargetsError(f"evidences: row datasource {row.get('datasourceId')!r} outside {datasource_id!r}")
        if not isinstance(row.get("id"), str) or not row["id"]:
            raise OpenTargetsError("evidences: row without native id")
        return row["id"]

    total, records = _page_rows(
        PAIR_EVIDENCE_QUERY, {"efoId": efo_id, "ensemblId": ensembl_id, "datasourceIds": [datasource_id]},
        "evidences", native, row_id, max_records)
    fetched_bytes = len(
        json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    estimated = None
    if records:
        estimated = round(fetched_bytes / len(records) * total)
    return {
        "datasource_id": datasource_id,
        "total_evidence_count": total,
        "fetched_evidence_count": len(records),
        "truncated": len(records) < total,
        "estimated_complete_size_bytes": estimated,
        "evidence_fields": _top_level_fields(PAIR_EVIDENCE_ROW_FIELDS),
        "collection_warnings": [],
        "records": records,
    }


def _search(name: str, entity: str) -> dict[str, str] | None:
    data = _graphql(SEARCH_QUERY, {"queryString": name, "entityNames": [entity]})
    hits = (data.get("search") or {}).get("hits") or []
    return hits[0] if hits else None


class EntityResolutionError(OpenTargetsError):
    """Raised when a free-text entity query cannot be selected uniquely."""

    def __init__(self, query: str, entity: str, candidates: list[dict[str, str]]):
        self.query = query
        self.entity = entity
        self.candidates = candidates
        choices = ", ".join(f"{item['id']} ({item['name']})" for item in candidates)
        super().__init__(
            f"Ambiguous {entity} query {query!r}. Supply --{entity}-id. "
            f"Candidates: {choices or 'none'}"
        )


def _normalized_entity_name(value: str) -> str:
    value = value.casefold().replace("’", "'").replace("'s", "")
    return "".join(character for character in value if character.isalnum())


def search_entity_candidates(name: str, entity: str, limit: int = 5) -> list[dict[str, str]]:
    if entity not in {"disease", "target"}:
        raise ValueError("entity must be 'disease' or 'target'")
    data = _graphql(SEARCH_QUERY, {"queryString": name, "entityNames": [entity]})
    hits = (data.get("search") or {}).get("hits") or []
    return [{"id": hit["id"], "name": hit["name"]} for hit in hits[:limit]]


def _identity_alias_terms(record, entity):
    for field in ('name',) if entity == 'disease' else ('approvedSymbol', 'approvedName'):
        if record.get(field):
            yield record[field], '/' + field, 'open_targets'
    for i, alias in enumerate(record.get('synonyms') or []):
        if entity == 'disease':
            if alias.get('relation') == 'hasExactSynonym':
                for j, term in enumerate(alias['terms']):
                    yield term, f'/synonyms/{i}/terms/{j}', 'open_targets'
        elif alias.get('label') and alias.get('source'):
            yield alias['label'], f'/synonyms/{i}/label', alias['source']


def choose_source_candidate(names, entity, candidates, fetch_identity):
    """Select only a unique exact source name/alias among returned candidates.

    fetch_identity is injected so the executor records every candidate lookup.
    Related/broad/narrow disease synonyms and fuzzy search rank are not identity.
    """
    normalized = {_normalized_entity_name(name) for name in names}
    candidates = list({c['id']: c for c in candidates}.values())
    exact = [c for c in candidates if _normalized_entity_name(c['name']) in normalized]
    if len(exact) == 1:
        return exact[0], dict(basis='source_search_name', matched_term=exact[0]['name']), None
    if len(exact) > 1:
        raise EntityResolutionError(names[0], entity, candidates)
    matches = []
    for candidate in candidates:
        record = fetch_identity(candidate['id'])
        if not record or record.get('id') != candidate['id']:
            raise OpenTargetsError(f'Candidate identity mismatch or unavailable: {candidate["id"]}')
        match = next(((term, pointer, source) for term, pointer, source in _identity_alias_terms(record, entity)
                      if _normalized_entity_name(term) in normalized), None)
        if match:
            term, pointer, source = match
            matches.append((candidate, dict(basis='source_identity_alias', matched_term=term,
                                           json_pointer=pointer, source=source), record))
    if len(matches) != 1:
        raise EntityResolutionError(names[0], entity, candidates)
    return matches[0]


def resolve_entity(
    name: str, entity: str, entity_id: str | None = None
) -> dict[str, Any]:
    """Resolve a disease or target before any LLM planning occurs."""
    if entity not in {"disease", "target"}:
        raise ValueError("entity must be 'disease' or 'target'")
    if entity_id:
        if entity == "disease":
            record = (_graphql(DISEASE_IDENTITY_QUERY, {"efoId": entity_id}).get("disease"))
            if not record:
                raise OpenTargetsError(f"Disease ID not found: {entity_id}")
            return {"id": record["id"], "name": record["name"], "symbol": ""}
        record = (_graphql(TARGET_IDENTITY_QUERY, {"ensemblId": entity_id}).get("target"))
        if not record:
            raise OpenTargetsError(f"Target ID not found: {entity_id}")
        return {
            "id": record["id"],
            "name": record.get("approvedName") or record.get("approvedSymbol") or "",
            "symbol": record.get("approvedSymbol") or "",
        }
    candidates = search_entity_candidates(name, entity)
    if not candidates:
        raise OpenTargetsError(f"{entity.title()} not found: {name}")
    query = DISEASE_ALIAS_QUERY if entity == 'disease' else TARGET_ALIAS_QUERY
    key = 'efoId' if entity == 'disease' else 'ensemblId'
    candidate, proof, identity = choose_source_candidate(
        [name], entity, candidates, lambda eid: _graphql(query, {key: eid}).get(entity))
    result = {**candidate, 'symbol': (identity or {}).get('approvedSymbol', name) if entity == 'target' else ''}
    if identity is not None:
        result['name'] = identity.get('name') or identity.get('approvedName') or candidate['name']
        result['resolution_evidence'] = dict(source_url=ENDPOINT, query=query,
            variables={key: candidate['id']}, native_identity=identity, match=proof)
    return result


def get_efo_id(disease_name: str) -> str | None:
    hit = _search(disease_name, "disease")
    return hit["id"] if hit else None


def get_ensembl_id(gene_symbol: str) -> str | None:
    hit = _search(gene_symbol, "target")
    return hit["id"] if hit else None


def get_disease_associated_targets(
    efo_id: str, page_size: int = 10
) -> list[dict[str, Any]]:
    data = _graphql(
        DISEASE_TARGET_ASSOCIATION_QUERY,
        {"efoId": efo_id, "pageSize": page_size},
    )
    disease = data.get("disease")
    if not disease:
        return []
    return (disease.get("associatedTargets") or {}).get("rows") or []


def discover_disease_targets(
    disease_name: str, top_n: int = 10, disease_id: str | None = None
) -> dict[str, Any]:
    """Resolve a disease and return its top targets by Open Targets score."""
    if not 1 <= top_n <= 100:
        raise ValueError("top_n must be between 1 and 100")
    disease_hit = (
        resolve_entity(disease_name, "disease", disease_id)
        if disease_id
        else _search(disease_name, "disease")
    )
    if not disease_hit:
        raise OpenTargetsError(f"Disease not found: {disease_name}")
    data = _graphql(
        DISEASE_TARGET_ASSOCIATION_QUERY,
        {"efoId": disease_hit["id"], "pageSize": top_n},
    )
    disease = data.get("disease")
    if not disease:
        raise OpenTargetsError(f"Disease record unavailable: {disease_hit['id']}")
    association = disease.get("associatedTargets") or {}
    rows = association.get("rows") or []
    rows = sorted(
        rows,
        key=lambda row: (
            -(row.get("score") or 0.0),
            (row.get("target") or {}).get("id") or "",
        ),
    )[:top_n]
    targets = []
    for rank, row in enumerate(rows, start=1):
        target = row.get("target") or {}
        targets.append(
            {
                "rank": rank,
                "target_id": target.get("id") or "",
                "target_symbol": target.get("approvedSymbol") or "",
                "target_name": target.get("approvedName") or "",
                "overall_association_score": row.get("score") or 0.0,
                "datasource_scores": [
                    {"datasource_id": item["id"], "score": item["score"]}
                    for item in (row.get("datasourceScores") or [])
                ],
            }
        )
    total = int(association.get("count") or len(targets))
    return {
        "disease_query": disease_name,
        "disease_id": disease["id"],
        "disease_name": disease["name"],
        "requested_target_count": top_n,
        "returned_target_count": len(targets),
        "total_associated_target_count": total,
        "targets": targets,
        "limitations": [
            f"Only the top {top_n} targets were selected for v1 discovery.",
            "No underlying evidence records were downloaded in discovery mode.",
            "The project has not yet defined its own target-selection score or threshold.",
        ],
    }


def get_disease_target_evidence(
    disease_name: str,
    target_name: str,
    page_size: int = 100,
    max_evidence_records: int = 500,
) -> dict[str, Any]:
    """Resolve IDs, query that exact pair, and return scores plus raw evidence."""

    disease_hit = _search(disease_name, "disease")
    if not disease_hit:
        raise OpenTargetsError(f"Disease not found: {disease_name}")
    target_hit = _search(target_name, "target")
    if not target_hit:
        raise OpenTargetsError(f"Target not found: {target_name}")

    data = _graphql(
        DISEASE_TARGET_PAIR_QUERY,
        {"efoId": disease_hit["id"], "ensemblId": target_hit["id"]},
    )
    disease = data.get("disease")
    if not disease:
        raise OpenTargetsError(f"Disease record unavailable: {disease_hit['id']}")
    rows = (disease.get("associatedTargets") or {}).get("rows") or []

    match = next(
        (row for row in rows if (row.get("target") or {}).get("id") == target_hit["id"]),
        None,
    )
    target = (match or {}).get("target") or {}
    limitations = [
        "The verified disease ID and target ID were queried as an exact pair.",
        "Datasource scores are Open Targets association scores, not clinical confidence scores.",
    ]
    if not match:
        limitations.append("Open Targets returned no association row for the exact pair.")

    datasource_scores = [
        {"datasource_id": item["id"], "score": item["score"]}
        for item in ((match or {}).get("datasourceScores") or [])
    ]
    datasource_evidence = []
    clinical_score = next(
        (
            item["score"]
            for item in datasource_scores
            if item["datasource_id"] == "clinical_precedence"
        ),
        None,
    )
    if clinical_score is not None:
        clinical = get_datasource_evidence_records(
            disease["id"],
            target_hit["id"],
            "clinical_precedence",
            max_records=max_evidence_records,
        )
        clinical["aggregated_score"] = clinical_score
        datasource_evidence.append(clinical)
        limitations.append(
            f"Clinical precedence evidence rows (Open Targets {DATA_RELEASE} disease.evidences) cover the queried "
            "disease and its ontology descendants; total_evidence_count counts that scope and each row's disease.id "
            "names its own disease; a row without one has no recorded disease.")
        if clinical["truncated"]:
            limitations.append(
                "Clinical precedence evidence was truncated at "
                f"{max_evidence_records} records; the output includes an estimated "
                "complete JSON size."
            )

    return {
        "disease_query": disease_name,
        "target_query": target_name,
        "disease_id": disease["id"],
        "disease_name": disease["name"],
        "target_id": target_hit["id"],
        "target_symbol": target.get("approvedSymbol") or target_name.upper(),
        "target_name": target.get("approvedName") or target_hit["name"],
        "overall_association_score": match.get("score") if match else None,
        "datasource_scores": datasource_scores,
        "datasource_evidence": datasource_evidence,
        "rank_within_fetched_targets": None,
        "fetched_target_count": len(rows),
        "limitations": limitations,
    }


def get_known_drugs_associated_with_target(
    ensembl_id: str, efo_id: str
) -> list[dict[str, Any]]:
    """Known drugs of one target (legacy chat tool): the whole drugAndClinicalCandidates collection, paged to the
    native count by the legacy pager (_page_rows; the 26.12 default page of 10 would truncate silently)."""
    def native(data: dict[str, Any]) -> Any:
        target = data.get("target") or {}
        if target.get("id") != ensembl_id:
            raise OpenTargetsError(f"drugAndClinicalCandidates: target identity mismatch ({target.get('id')!r})")
        return target.get("drugAndClinicalCandidates")

    def row_id(row: dict[str, Any]) -> str:
        if not isinstance(row.get("id"), str) or not row["id"]:
            raise OpenTargetsError("drugAndClinicalCandidates: row without native id")
        return row["id"]

    _, rows = _page_rows(KNOWN_DRUGS_QUERY, {"ensemblId": ensembl_id}, "drugAndClinicalCandidates", native, row_id)

    def format_row(row: dict[str, Any], matched: bool) -> dict[str, Any]:
        drug = row["drug"]
        return {
            "drug_id": drug["id"],
            "drug_name": drug["name"],
            "drug_type": drug.get("drugType"),
            "max_clinical_stage": row.get("maxClinicalStage"),
            "mechanisms_of_action": [
                item["mechanismOfAction"]
                for item in (drug.get("mechanismsOfAction") or {}).get("rows", [])
            ],
            "disease_indications": list(
                dict.fromkeys(
                    d["disease"]["name"]
                    for d in row.get("diseases", [])
                    if d.get("disease")
                )
            ),
            "exact_disease_match": matched,
        }

    formatted = []
    exact = []
    for row in rows:
        disease_ids = {
            d["disease"]["id"] for d in row.get("diseases", []) if d.get("disease")
        }
        item = format_row(row, efo_id in disease_ids)
        formatted.append(item)
        if item["exact_disease_match"]:
            exact.append(item)
    return exact or formatted

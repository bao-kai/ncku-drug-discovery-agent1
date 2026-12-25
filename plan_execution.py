"""Deterministic QueryManifestV2 -> source tools. No model or prose execution."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import re
from pathlib import Path
from uuid import uuid4
from source_http import capture_http_attempts, record_failure

import query_opentargets as ot
import query_chembl as chembl
import requests
import query_uniprot
from query_clinicaltrials import search_clinical_trials
from query_europepmc import search_publications
from operation_rules import evaluate_operation_rules, evaluate_question_requirements
from schemas import QueryManifestV2
from human_entity_context import HumanConfirmedEntityContext, HumanResearchClarification
from execution_capabilities import COMPARISON_REQUEST_CONTRACT, comparison_scope, runtime_findings
from operation_registry import EXACT_PAIR_OPERATIONS, OPERATION_TABLE, PAIR_EVIDENCE_OPERATIONS, effective_collection, source_collection
from run_records import error_record
from selection_audit import filter_audit, ranking_audit
from stage_artifacts import save_execution
from target_evidence_inventory import target_inventory, rank_inventory, filter_inventory, rank_expression_material


class PartialStepError(Exception):
    """A step failed after a source call; `partial_result` keeps fetched material and collection states traceable
    (never success)."""

    def __init__(self, cause, partial_result):
        super().__init__(f'{type(cause).__name__}: {cause}')
        self.cause = cause
        self.partial_result = partial_result


class PaginationError(ValueError):
    """Native pages contradict each other or the native count."""


def now():
    return datetime.now(timezone.utc).isoformat()


def execution_issues(plan, human_confirmed_context=None, research_clarification=None):
    """Reject non-executable instructions before spending any API calls."""
    requirements = evaluate_question_requirements(plan, research_clarification, human_confirmed_context)
    return _execution_issues(plan, human_confirmed_context, requirements)


def _execution_issues(plan, human_confirmed_context, requirement_findings):
    issues = [f'{f.step_id or "plan"}: {f.problem}'
              for f in evaluate_operation_rules(plan).blocking_findings]
    issues.extend(f"{f['step_id']}: {f['problem']}" for f in runtime_findings(plan,human_confirmed_context))
    issues.extend(f'{f.step_id or "plan"}: {f.problem}' for f in requirement_findings if f.severity != 'warning')
    return issues


class PlanExecutor:
    def __init__(self):
        self.report = None
        self.plan = None
        self.human_confirmed_context = None

    def _call(self, step, source, tool, args, fn):
        call = {'call_id': f'{step.step_id}:call_{len(self.report["calls"]) + 1}',
                'step_id': step.step_id, 'source': source, 'tool': tool,
                'arguments': deepcopy(args), 'started_at': now(), 'status': 'running'}
        self.report['calls'].append(call)
        if source == 'open_targets':
            # Pinned per-release endpoint: the release and schema contract are part of the request. ot._graphql fails
            # the call when the response's meta names another release, so a success carries exactly this release.
            call.update(source_url=ot.ENDPOINT, data_release=ot.DATA_RELEASE, api_contract=ot.API_CONTRACT)
        elif source == 'chembl':
            call['source_url'] = requests.Request('GET', f'{chembl.CHEMBL_ENDPOINT}/{args["path"]}',
                                                  params=args['params']).prepare().url
        attempts = []
        try:
            with capture_http_attempts() as attempts:
                raw = fn(**args)
            call['raw_response'] = raw
            if isinstance(raw, dict) and raw.get('source_url'):
                call['source_url'] = raw['source_url']
            if isinstance(raw, dict) and raw.get('status') == 'error':
                raise RuntimeError(raw.get('error') or 'Source returned error')
            call['status'] = 'success'
            return raw, call['call_id']
        except Exception as exc:
            record_failure(attempts, exc)
            call.update(status='error', error=f'{type(exc).__name__}: {exc}')
            raise
        finally:
            if attempts:
                call['http_attempts'] = attempts
                call['http_request_attempt_count'] = len(attempts)
            call['finished_at'] = now()
            if getattr(self,'_save',None):self._save()

    def _graphql(self, step, query, variables):
        raw, ref = self._call(step, 'open_targets', 'graphql',
                              {'query': query, 'variables': variables}, ot._graphql)
        self.report['calls'][-1]['source_url'] = ot.ENDPOINT
        return raw, ref

    def _resolve(self, s, entities):
        result = []
        for e in entities:
            binding=next((b for b in self.report.get('uniprot_targets',[]) if b['entity_ref']==e.entity_ref),None)
            if binding and query_uniprot.search_lead(e.mention)!=e.mention.strip():
                if binding['binding']['status']!='verified' or binding['binding']['scope']!='gene_background_for_specified_isoform':
                    raise ValueError('Specified isoform parent is not source-verified; no parent substitution')
                e=e.model_copy(update=dict(mention=binding['binding']['parent_gene'],canonical_name=binding['binding']['parent_gene'],
                    entity_id=binding['binding']['parent_gene_id'],search_candidates=[]))
            kind = e.entity_type
            if kind not in {'disease', 'target'}:
                raise ValueError(f'No resolver for {kind}')
            if e.search_candidates and not e.entity_id:
                resolved=self._resolve_search_candidates(s, e)
                if binding:
                    parent=binding['binding'].get('parent_gene_id')
                    if parent and parent!=resolved['id']:raise ValueError('UniProt parent gene contradicts resolved target')
                    resolved['uniprot_identity']=deepcopy(binding)
                    resolved['evidence_scope']=binding['binding']['scope']
                result.append(resolved)
                continue
            entity_id = e.entity_id
            details = {}
            proof = None
            if not entity_id:
                # Literal parenthetical aliases only; do not infer synonyms or
                # fall back from a specified subtype to its broader disease.
                aliases = [v.strip() for part in re.findall(r'[（(]([^）)]+)[）)]', e.mention)
                           for v in re.split(r'[,，;；]', part) if v.strip()]
                queries = list(dict.fromkeys(sorted(aliases, key=len, reverse=True) + [e.canonical_name or e.mention]))
                candidates, exact = [], []
                names = {ot._normalized_entity_name(q) for q in queries}
                for query_name in queries:
                    raw, _ = self._graphql(s, ot.SEARCH_QUERY, {'queryString': query_name, 'entityNames': [kind]})
                    candidates = list({c['id']:c for c in [*candidates, *raw['search']['hits']]}.values())
                    exact = [c for c in candidates if ot._normalized_entity_name(c['name']) in names]
                    if exact:
                        break
                def fetch_identity(candidate_id):
                    query = ot.DISEASE_ALIAS_QUERY if kind == 'disease' else ot.TARGET_ALIAS_QUERY
                    key = 'efoId' if kind == 'disease' else 'ensemblId'
                    native, call_ref = self._graphql(s, query, {key: candidate_id})
                    details[candidate_id] = (native.get(kind), call_ref)
                    return native.get(kind)
                chosen, proof, _ = ot.choose_source_candidate(queries, kind, candidates, fetch_identity)
                entity_id = chosen['id']
            query = ot.DISEASE_IDENTITY_QUERY if kind == 'disease' else ot.TARGET_IDENTITY_QUERY
            key = 'efoId' if kind == 'disease' else 'ensemblId'
            if entity_id in details:
                row, ref = details[entity_id]
            else:
                raw, ref = self._graphql(s, query, {key: entity_id})
                row = raw.get(kind)
            if not row or row['id'] != entity_id:
                raise ValueError(f'Identity not returned: {entity_id}')
            confirmed = self.human_confirmed_context.binding_for(e) if self.human_confirmed_context else None
            if confirmed is not None:
                native_name = row.get('name') if kind == 'disease' else row.get('approvedSymbol')
                if entity_id != confirmed.entity_id or native_name != confirmed.source_name:
                    raise ValueError('Native source identity contradicts human-confirmed scope ID/name')
            result.append({'entity_ref': e.entity_ref, 'entity_type': kind, 'id': row['id'],
                           'name': row.get('name') or row.get('approvedSymbol'), 'source_ref': ref})
            if binding:
                parent=binding['binding'].get('parent_gene_id')
                if parent and parent!=row['id']:raise ValueError('UniProt parent gene contradicts resolved target')
                result[-1]['uniprot_identity']=deepcopy(binding)
                result[-1]['evidence_scope']=binding['binding']['scope']
            if proof:
                result[-1]['resolution_evidence'] = dict(**proof, source_ref=ref,
                    candidate_identity_refs=[call_ref for _, call_ref in details.values()])
            if confirmed is not None:
                result[-1]['resolution_evidence'] = dict(
                    human_scope=dict(approval_basis=self.human_confirmed_context.approval_basis,
                        run_id=self.report['run_id'], mention=e.mention, entity_id=confirmed.entity_id,
                        confirmed_mentions=confirmed.mentions,
                        confirmation_record='human_confirmed_context'),
                    source_identity=dict(basis='native_id_and_name', source_ref=ref,
                        id=row['id'], name=native_name),
                    limitation='Human confirms research scope; source confirms native identity, not Chinese synonymy.')
        return {'entities': result}

    def _resolve_search_candidates(self, step, entity):
        """Keep generated search leads separate from native identity and scope."""
        kind = entity.entity_type
        aliases = [v.strip() for part in re.findall(r'[（(]([^）)]+)[）)]', entity.mention)
                   for v in re.split(r'[,，;；]', part) if v.strip()]
        literal_names = [entity.mention, *aliases]
        queries = list(dict.fromkeys([*literal_names, *(c.text for c in entity.search_candidates)]))
        audit = dict(step_id=step.step_id, entity_ref=entity.entity_ref, mention=entity.mention,
                     search_candidates=[c.model_dump() for c in entity.search_candidates],
                     generation_source='planner_unverified_hypothesis', searches=[],
                     identity_status='unresolved', scope_status='unresolved', status='running')
        self.report.setdefault('entity_resolution_attempts', []).append(audit)
        candidates, details = [], {}
        def fetch_identity(candidate_id):
            if candidate_id not in details:
                query = ot.DISEASE_SCOPE_QUERY if kind == 'disease' else ot.TARGET_ALIAS_QUERY
                key = 'efoId' if kind == 'disease' else 'ensemblId'
                raw, ref = self._graphql(step, query, {key: candidate_id})
                details[candidate_id] = (raw.get(kind), ref)
                audit.setdefault('candidate_identity_refs', []).append(ref)
            return details[candidate_id][0]
        try:
            for name in queries:
                raw, ref = self._graphql(step, ot.SEARCH_QUERY, {'queryString': name, 'entityNames': [kind]})
                hits = (raw.get('search') or {}).get('hits') or []
                audit['searches'].append(dict(text=name, source_ref=ref, candidate_ids=[h['id'] for h in hits]))
                candidates = list({c['id']: c for c in [*candidates, *hits]}.values())
            audit['returned_candidates'] = candidates
            if not candidates:
                audit['status'] = 'zero_candidates'
                raise ot.OpenTargetsError('No source candidates for original mention or search leads')
            chosen, proof, _ = ot.choose_source_candidate(queries, kind, candidates, fetch_identity)
            row = fetch_identity(chosen['id'])
            if not row or row.get('id') != chosen['id']:
                raise ot.OpenTargetsError(f'Candidate identity mismatch or unavailable: {chosen["id"]}')
            ref = details[chosen['id']][1]
            query_names = {ot._normalized_entity_name(n) for n in queries}
            native_match = next(((term, pointer, source) for term, pointer, source in ot._identity_alias_terms(row, kind)
                                 if ot._normalized_entity_name(term) in query_names), None)
            if native_match is None:
                raise ot.OpenTargetsError('Candidate identity mismatch: native name/aliases do not match search leads')
            native_term, native_pointer, native_source = native_match
            audit.update(identity_status='verified', candidate_id=row['id'],
                         candidate_selection_proof=proof,
                         candidate_identity_proof=dict(basis='source_identity_name_or_alias',
                             matched_term=native_term, json_pointer=native_pointer, source=native_source, source_ref=ref),
                         source_scope=dict(source_ref=ref, name=row.get('name') or row.get('approvedName'),
                                           description=row.get('description'), parents=row.get('parents'),
                                           ancestors=row.get('ancestors')))
            normalized = {ot._normalized_entity_name(n) for n in literal_names}
            match = next(((term, pointer, source) for term, pointer, source in ot._identity_alias_terms(row, kind)
                          if ot._normalized_entity_name(term) in normalized), None)
            if match is None:
                audit.update(status='needs_review', scope_status='needs_review',
                             scope_limitation='Native English identity/definition/hierarchy does not establish '
                             'equivalence to the original mention; candidate may have a different scope. '
                             'No source-backed original-language exact name/alias was returned.')
                raise ot.OpenTargetsError('Original mention equivalence/scope not source-confirmed; needs_review')
            term, pointer, source = match
            audit.update(status='verified', scope_status='verified', scope_proof=dict(
                basis='source_literal_name_or_exact_alias', matched_term=term,
                json_pointer=pointer, source=source, source_ref=ref))
            return dict(entity_ref=entity.entity_ref, entity_type=kind, id=row['id'],
                        name=row.get('name') or row.get('approvedSymbol'), source_ref=ref,
                        resolution_evidence=dict(identity_proof=audit['candidate_identity_proof'],
                                                 scope_proof=audit['scope_proof']))
        except ot.EntityResolutionError as exc:
            audit.update(status='ambiguous', identity_status='ambiguous', error=f'{type(exc).__name__}: {exc}')
            raise
        except Exception as exc:
            if audit['status'] == 'running':
                audit['status'] = 'identity_mismatch' if 'identity mismatch' in str(exc).lower() else 'source_error'
            audit['error'] = f'{type(exc).__name__}: {exc}'
            raise

    def _execute_step(self, s, entities, upstream):
        """Dispatch by the registry's handler id; an operation without one is rejected before any call."""
        entry = OPERATION_TABLE.get(s.operation)
        handler = self.HANDLERS.get(entry.executor_handler) if entry is not None else None
        if handler is None:
            raise ValueError(f'operation has no executable binding: {s.operation}')
        return handler(self, s, entities, upstream)

    def _resolve_step(self, s, entities, upstream):
        return self._resolve(s, entities)

    def _bound_inputs(self, s, entities, upstream, *, require_verified=True):
        """Upstream-verified entities and candidate targets -> (resolved, diseases, targets)."""
        resolved = {e['entity_ref']: e for data in upstream for e in data.get('entities', [])}
        selected = [resolved[e.entity_ref] for e in entities if e.entity_ref in resolved]
        diseases = [e for e in selected if e['entity_type'] == 'disease']
        targets = [e['id'] for e in selected if e['entity_type'] == 'target']
        # Candidate collections belong to declared ancestors, not global execution state.
        if not targets and s.operation not in EXACT_PAIR_OPERATIONS | PAIR_EVIDENCE_OPERATIONS:
            for row in target_inventory(upstream):
                if not diseases or row['disease_id'] in {d['id'] for d in diseases}:
                    targets.append(row['target_id'])
        targets = list(dict.fromkeys(targets))
        if require_verified:
            unresolved = [e.entity_ref for e in entities
                          if e.entity_type in {'disease', 'target'} and e.entity_ref not in resolved]
            if unresolved:
                raise ValueError(f'No verified upstream binding for entities: {unresolved}')
        return resolved, diseases, targets

    def _disease_target_association(self, s, entities, upstream):
        _, diseases, targets = self._bound_inputs(s, entities, upstream)
        pair = s.operation in EXACT_PAIR_OPERATIONS
        if not diseases or (pair and not targets):
            raise ValueError('Missing verified upstream disease/target IDs')
        if pair and (len(diseases) != 1 or (s.operation == 'retrieve_exact_pair' and len(targets) != 1)):
            raise ValueError('Exact pair binding requires one disease and explicit target(s); no inferred Cartesian product')
        rows, collections = [], []
        try:
            for disease in diseases:
                if not pair:
                    self._discover_pages(s, disease, rows, collections)
                    continue
                for target in targets:
                    raw, ref = self._graphql(s, ot.DISEASE_TARGET_PAIR_QUERY, {'efoId': disease['id'], 'ensemblId': target})
                    record = raw.get('disease')
                    if not record or record['id'] != disease['id']:
                        raise ValueError('Disease identity mismatch')
                    assoc = record['associatedTargets']
                    for index, row in enumerate(assoc['rows']):
                        if row['target']['id'] != target:
                            raise ValueError('Exact target identity mismatch')
                        rows.append(self._association_row(disease, row, ref, index))
                    collections.append({'source_ref': ref, 'disease_id': disease['id'],
                                        'total_count': assoc['count'], 'returned_count': len(assoc['rows']),
                                        'truncated': assoc['count'] > len(assoc['rows'])})
        except Exception as exc:
            if not rows and not any(c.get('source_refs', [c.get('source_ref')]) for c in collections):
                raise  # nothing fetched: an ordinary step error
            raise PartialStepError(exc, {'targets': rows, 'collections': collections}) from exc
        return {'targets': rows, 'collections': collections}

    @staticmethod
    def _association_row(disease, row, ref, index):
        return {'disease_id': disease['id'], 'target_id': row['target']['id'],
                'target_symbol': row['target']['approvedSymbol'],
                'overall_association_score': row['score'],
                'datasource_scores': row['datasourceScores'],
                'source_ref': ref, 'pointer': f'/disease/associatedTargets/rows/{index}'}

    def _discover_pages(self, s, disease, rows, collections):
        """Page associatedTargets to the step's collection scope (bounded: first `limit` native rows)."""
        def native(raw):
            record = raw.get('disease')
            if not record or record.get('id') != disease['id']:
                raise PaginationError('Disease identity mismatch')
            return record.get('associatedTargets')
        self._paged_collection(
            s, collections, {'disease_id': disease['id']}, ot.DISEASE_TARGET_ASSOCIATION_QUERY, {'efoId': disease['id']},
            'associatedTargets', native, lambda row: row['target']['id'],
            lambda row, ref, offset: rows.append(self._association_row(disease, row, ref, offset)))

    @staticmethod
    def _new_collection(s, identity, state='running'):
        """Collection record of the step's Open Targets collection contract, before its first call."""
        contract = source_collection(s, 'open_targets')
        limit = contract['applied_limit'] if contract['applied_scope'] == 'bounded' else None
        size = min(contract['page_size'], limit) if limit is not None else contract['page_size']
        return {'source_ref': None, 'source_refs': [], 'pages': [], **identity, 'total_count': None,
                'returned_count': 0, 'truncated': None, 'requested_scope': contract['requested_scope'],
                'applied_scope': contract['applied_scope'], 'applied_limit': limit, 'page_size': size,
                'complete_native_collection': False, 'pagination_state': state, 'failed_call_id': None}

    def _paged_collection(self, s, collections, identity, query, variables, name, native, row_id, keep):
        """One native collection fetched by the shared pager to the step's collection contract; appended to
        `collections` before the first call, so a failure keeps it (state `failed`, never complete) beside its
        fetched pages in the partial result and the call ledger."""
        collection = self._new_collection(s, identity)
        collections.append(collection)
        return self._collect(s, collection, query, variables, name, native, row_id, keep)

    def _collect(self, s, collection, query, variables, name, native, row_id, keep, select=None):
        """Run the shared pager on a pre-created collection and set its final state (`_page_native`)."""
        collection['pagination_state'] = 'running'
        try:
            native_end, limit_hit = self._page_native(s, collection, query, variables, name, native, row_id, keep,
                                                      select)
        except Exception:
            # Any failure (network, source error, contradicting pages): fetched pages stay, never complete.
            collection.update(pagination_state='failed', complete_native_collection=False, truncated=True)
            raise
        complete = native_end and not limit_hit
        collection.update(truncated=not complete, complete_native_collection=complete,
                          pagination_state='complete' if complete else
                          collection['pagination_state'] if collection['pagination_state'] != 'running' else 'limit_reached')
        return collection

    def _page_native(self, s, collection, query, variables, name, native, row_id, keep, select=None):
        """Shared Open Targets page-number pager (26.12 `page: {index, size}`, index = page NUMBER, fixed size).

        `native(raw)` checks the requested entity and returns the page's `{count, rows}`; `row_id(row)` = native row
        identity; `keep(row, ref, offset)` indexes one collection row (rows past a bounded limit stay raw-only).
        `select(row)` (optional): False = the row is examined but not a collection row (pair evidence: relation
        filter), run on every fetched row, also past a bounded limit; the limit counts kept rows only and only a
        selected row past it is a limit hit (an excluded last row never truncates a fully fetched collection). With
        `select`, each page also records `row_offsets` = offsets of its kept rows (not a prefix once a row is excluded).
        Fail closed, never guess: invalid count/rows, page larger than the size, count changed between pages, rows
        past the count, repeated row identity, empty page or (complete) short page before the count ->
        PaginationError. bounded: a short page ends the collection as `source_short_page`, never complete.
        Every fetched page is checked whole, also past a bounded limit (identity + repeats of every row, short page vs
        the count): reaching the limit never turns a contradicting page into `limit_reached`.
        Each page records `rows_used` = its rows that belong to the collection (execution_coverage.paged_collections).
        A failing page call is recorded as `failed_call_id`. -> (native_end = every native row fetched,
        limit_hit = a row was left raw-only by the limit).
        """
        limit, size, seen, fetched, limit_hit = collection['applied_limit'], collection['page_size'], set(), 0, False
        while True:
            index = len(collection['pages'])
            try:
                raw, ref = self._graphql(s, query, {**variables, 'pageIndex': index, 'pageSize': size})
            except Exception:
                collection['failed_call_id'] = self.report['calls'][-1]['call_id']  # _call appended it, then raised
                raise
            collection['source_refs'].append(ref)
            collection['source_ref'] = collection['source_ref'] or ref
            page_record = {'call_id': ref, 'page_index': index, 'rows_used': 0, **({'row_offsets': []} if select else {})}
            collection['pages'].append(page_record)
            data = native(raw)
            count, page = (data or {}).get('count'), (data or {}).get('rows')
            if (isinstance(count, bool) or not isinstance(count, int) or count < 0 or not isinstance(page, list)
                    or len(page) > size or not all(isinstance(row, dict) for row in page)):
                raise PaginationError(f'Invalid {name} page')
            if collection['total_count'] is not None and collection['total_count'] != count:
                raise PaginationError(f'{name} count changed during pagination: {collection["total_count"]} -> {count}')
            collection['total_count'] = count
            if fetched + len(page) > count:
                raise PaginationError(f'{name} rows exceed the native count')
            if not page and fetched < count:
                raise PaginationError(f'{name} page returned no rows before the native count')
            for offset, row in enumerate(page):
                key = row_id(row)
                if key in seen:
                    raise PaginationError(f'Repeated row {key} across {name} pages')
                seen.add(key)
                if select is not None and not select(row):
                    continue  # excluded rows: counted by select on every fetched page, never a limit hit
                if limit is not None and collection['returned_count'] >= limit:
                    limit_hit = True  # bounded: a collection row past the limit stays only in the raw page
                else:
                    keep(row, ref, offset)
                    collection['returned_count'] += 1
                    page_record['rows_used'] += 1
                    if select:
                        page_record['row_offsets'].append(offset)
            fetched += len(page)
            if fetched == count:
                return True, limit_hit
            if len(page) < size:
                if limit is None:
                    raise PaginationError(f'{name} short page before the native count')
                collection['pagination_state'] = 'source_short_page'  # bounded: fewer rows than the count claims
                return False, limit_hit
            if limit is not None and collection['returned_count'] >= limit:
                return False, True

    def _pair_evidence(self, s, entities, upstream):
        """Open Targets disease.evidences of one verified pair: one collection per datasource (`_evidence_pages`).

        Only explicit, upstream-verified disease + target IDs; never discovered candidates. A failed collection stops
        the step: partial_result keeps fetched pages, the failed collection (`failed`; a failed call in
        `failed_call_id`; a source size failure in `failure_reason`) and unqueried datasources (`not_queried`).
        """
        disease, target = self._evidence_pair(s, entities, upstream)
        rows, collections = [], []
        result = {'pair_evidence': rows, 'evidence_collections': collections, 'molecular_level': 'gene',
                  'limitations': [
                      'Native disease.evidences rows only; scores are source-specific native values, not recomputed, '
                      'not probabilities and not efficacy.',
                      'Rows are in the server\'s order (score descending, then evidence id); bounded = the first rows '
                      'of the requested relation in that order.',
                      'The source scope is the queried disease plus its ontology descendants (count_scope); relation '
                      'direct keeps only rows annotated to the queried disease, filtered here by row disease. Rows of '
                      'another disease are labelled indirect by that source contract; the descendant set is not '
                      're-verified here and indirect rows are never counted as direct.',
                      'A datasource whose scope exceeds the source query size (about 24k evidence ids, descendants '
                      'included) fails on the source (failure_reason source_query_size_limit); no fallback.',
                      'Open Targets ' + ot.DATA_RELEASE + ' data at ' + ot.ENDPOINT + '; fixed field selection written '
                      'for ' + ot.API_CONTRACT + '; unselected native fields are absent from the raw response, not empty.',
                      'Target records are gene-level (Ensembl gene); they never satisfy an isoform or variant request.']}
        try:
            self._evidence_pages(s, disease, target, rows, collections)
        except Exception as exc:
            # Every failure here follows a source call (_call records it first): states stay with the step.
            raise PartialStepError(exc, result) from exc
        return result

    def _evidence_pair(self, s, entities, upstream):
        """(disease id, target id) of the step's one upstream-verified pair; execution_coverage binds its replay of a
        saved 26.12 step to this, never to the saved collection's ids."""
        _, diseases, targets = self._bound_inputs(s, entities, upstream)
        if len(diseases) != 1 or len(targets) != 1:
            raise ValueError('Pair evidence requires exactly one verified disease and one verified target; '
                             'no discovered candidates or Cartesian product')
        return diseases[0]['id'], targets[0]

    def _evidence_pages(self, s, disease, target, rows, collections):
        """Every evidence collection of one pair, one per datasource in request order (omitted = every
        ot.EVIDENCE_DATASOURCES value), each on the shared pager; the first failed collection stops the rest
        (`not_queried`). execution_coverage replays this method over saved calls to verify a saved copy."""
        spec = getattr(s, 'evidence_query', None)
        relation = spec.relation if spec else 'direct'
        for datasource in (spec.datasource_ids if spec else None) or ot.EVIDENCE_DATASOURCES:
            collections.append(self._new_collection(s, {
                'disease_id': disease, 'target_id': target, 'datasource_id': datasource, 'relation_request': relation,
                'count_scope': 'disease_and_descendants'}, state='not_queried') | {
                'failure_reason': None, 'relation_counts': {}, 'excluded_relation_counts': {}, 'datasource_counts': {}})

        def native(raw):
            record = raw.get('disease')
            if not record or record.get('id') != disease:
                raise PaginationError('Disease identity mismatch')
            return record.get('evidences')

        for collection in collections:
            def select(row, collection=collection):
                # direct request: rows of another or no disease are examined (counted) but never collection rows.
                label = self._evidence_relation(collection, row)[0]
                if relation == 'direct' and label != 'direct':
                    excluded = collection['excluded_relation_counts']
                    excluded[label] = excluded.get(label, 0) + 1
                    return False
                return True

            def keep(row, ref, offset, collection=collection):
                rows.append(self._evidence_entry(collection, row, ref, offset, *self._evidence_relation(collection, row)))
            try:
                self._collect(s, collection, ot.PAIR_EVIDENCE_QUERY,
                              {'efoId': disease, 'ensemblId': target, 'datasourceIds': [collection['datasource_id']]},
                              'evidences', native, lambda row, c=collection: self._evidence_identity(c, row), keep,
                              select)
            except ot.OpenTargetsQuerySizeError:
                collection['failure_reason'] = 'source_query_size_limit'  # D1: fail closed, no narrower fallback
                raise

    @staticmethod
    def _evidence_identity(collection, row):
        """Native id of one evidence row after its identity checks (object, requested target and datasource)."""
        if not isinstance(row, dict):
            raise PaginationError('Evidence row is not an object')
        target, datasource = collection['target_id'], collection['datasource_id']
        if (row.get('target') or {}).get('id') != target:
            raise PaginationError('Evidence row target identity mismatch')
        if datasource and row.get('datasourceId') != datasource:
            raise PaginationError(f'Evidence row datasource {row.get("datasourceId")!r} outside requested {datasource!r}')
        evidence_id = row.get('id')
        if not isinstance(evidence_id, str) or not evidence_id:
            raise PaginationError('Evidence row without native id')
        return evidence_id

    @staticmethod
    def _evidence_relation(collection, row):
        """(relation, basis) of one row on the 26.12 contract: the source scope always includes descendants, so a row
        of another disease is indirect by that contract (descendant set not re-verified); no row disease ->
        undetermined."""
        row_disease = (row.get('disease') or {}).get('id')
        if not isinstance(row_disease, str) or not row_disease:
            return 'undetermined', 'row_disease_missing'
        if row_disease == collection['disease_id']:
            return 'direct', 'row_disease_equals_queried_disease'
        return 'indirect', 'row_disease_differs_scope_includes_descendants'

    @staticmethod
    def _evidence_entry(collection, row, ref, offset, relation, basis):
        """Index entry of one kept evidence row + its counts; native values copied unchanged (the record itself stays
        in the call's raw_response at `pointer`)."""
        counts = collection['relation_counts']
        counts[relation] = counts.get(relation, 0) + 1
        by_source = collection['datasource_counts']
        by_source[row.get('datasourceId')] = by_source.get(row.get('datasourceId'), 0) + 1
        return {'disease_id': collection['disease_id'], 'target_id': collection['target_id'], 'evidence_id': row['id'],
                'datasource_id': row.get('datasourceId'), 'datatype_id': row.get('datatypeId'),
                'row_disease_id': (row.get('disease') or {}).get('id'), 'relation': relation, 'relation_basis': basis,
                'native_score': row.get('score'), 'native_resource_score': row.get('resourceScore'),
                'source_ref': ref, 'pointer': f'/disease/evidences/rows/{offset}'}

    @staticmethod
    def _evidence_row(collection, row, ref, offset, seen):
        """Index entry of one row of a saved 26.09 (cursor contract) page, for execution_coverage's legacy verifier
        only: identity checks + repeat + label by the recorded `enable_indirect` request."""
        evidence_id = PlanExecutor._evidence_identity(collection, row)
        if evidence_id in seen:
            raise PaginationError(f'Repeated evidence {evidence_id} across evidences pages')
        seen.add(evidence_id)
        row_disease = (row.get('disease') or {}).get('id')
        if not isinstance(row_disease, str) or not row_disease:
            relation, basis = 'undetermined', 'row_disease_missing'
        elif row_disease == collection['disease_id']:
            relation, basis = 'direct', 'row_disease_equals_queried_disease'
        elif collection['enable_indirect']:
            relation, basis = 'indirect', 'row_disease_differs_indirect_requested'
        else:
            relation, basis = 'undetermined', 'row_disease_differs_indirect_not_requested'
        return PlanExecutor._evidence_entry(collection, row, ref, offset, relation, basis)

    def _normal_tissue_expression(self, s, entities, upstream):
        _, _, targets = self._bound_inputs(s, entities, upstream)
        if not targets:
            raise ValueError('Missing verified upstream target IDs')
        collections, expression_material = [], []
        result = dict(expression_collections=collections, expression_ranking=None,
                      interpretation_status='native_baseline_expression_only',
                      limitations=['RNA/protein and different datasource/datatype/unit are separate; no cross-assay ranking.',
                                   'No high-abundance threshold or safety inference. Specificity is not abundance.'])
        try:
            for target in targets:
                def native(raw, target=target):
                    record = raw.get('target')
                    if not record or record.get('id') != target:
                        raise PaginationError('Baseline expression target identity mismatch')
                    data = record.get('baselineExpression')
                    if any(not isinstance(r, dict) or r.get('targetId') != target for r in (data or {}).get('rows') or []):
                        raise PaginationError('Baseline expression row target mismatch')
                    return data
                # No native row id: the whole native row is its identity (an identical repeat = a repeated page).
                self._paged_collection(
                    s, collections, {'target_id': target}, ot.BASELINE_EXPRESSION_QUERY, {'ensemblId': target},
                    'baselineExpression', native, lambda row: json.dumps(row, sort_keys=True),
                    lambda row, ref, offset: expression_material.append(dict(
                        record=deepcopy(row), source_ref=ref, pointer=f'/target/baselineExpression/rows/{offset}')))
        except Exception as exc:
            if not any(c['source_refs'] for c in collections):
                raise  # nothing fetched: an ordinary step error
            raise PartialStepError(exc, result) from exc  # no ranking over a partial collection
        result['expression_ranking'] = (rank_expression_material(expression_material, s.ranking.direction)
                                        if s.ranking else None)
        return result

    def _target_material(self, s, entities, upstream):
        _, _, targets = self._bound_inputs(s, entities, upstream)
        if not targets:
            selections=[d for d in upstream if d.get('method')=='source_numeric_filter_v1']
            if selections and not any(d['unknown_targets'] for d in selections):
                return dict(target_material=[],chembl_material=None,selection_empty=True,
                            limitations=['No candidates passed the explicit filter in the retrieved collection.'])
            raise ValueError('Missing verified upstream targets')
        results, drug_collections = [], []
        drugs = s.operation == 'retrieve_target_drugs'
        result = {'target_material': results, **({'drug_collections': drug_collections} if drugs else {}),
                  'chembl_material': None,
                  'limitations': ['Source attributes are not disease efficacy or approval.'] + (
                      ['Open Targets drugAndClinicalCandidates: every native page per target, sorted max clinical stage '
                       'desc, clinical report count desc, drug name asc; one target_material packet per page call. No '
                       'sort key is unique: row order at a tie is the server\'s (drug_collections sort_ties).']
                      if drugs else [])}
        try:
            for target in (targets if 'open_targets' in s.sources else []):
                if drugs:
                    self._drug_pages(s, target, results, drug_collections)
                    continue
                raw, ref = self._graphql(s, ot.TRACTABILITY_QUERY, {'ensemblId': target})
                record = raw.get('target')
                if not record or record['id'] != target:
                    raise ValueError('Target identity mismatch')
                results.append({'target_id': target, 'source_ref': ref,
                                'pointer': '/target/tractability', 'records': record['tractability']})
        except Exception as exc:
            if not any(c['source_refs'] for c in drug_collections):
                raise  # no drug page fetched: an ordinary step error
            raise PartialStepError(exc, result) from exc
        chembl_material = result['chembl_material'] = self._chembl_drugs(s, targets) if 'chembl' in s.sources else None
        if chembl_material is not None and getattr(s, 'chembl_query', None):
            try:
                self._chembl_on_demand(s, chembl_material)
            except Exception as exc:
                # Raised only after mechanisms were fetched: fetched material and per-kind states stay with the step.
                raise PartialStepError(exc, result) from exc
        return result

    def _drug_pages(self, s, target, packets, collections):
        """drugAndClinicalCandidates of one target to the native count (shared pager). One target_material packet per
        page call, the empty page included (records = that call's rows at `pointer/rows/i`); `truncated` is the
        collection's (not complete), never page count vs page rows. A failure still leaves the fetched pages' packets.
        `sort_ties` = adjacent kept rows with an equal server sort key (stage, report count, drug name; no key is
        unique, query_opentargets.KNOWN_DRUGS_QUERY): their relative order is the server's; None = not paged to the end."""
        kept, before = {}, len(collections)

        def native(raw):
            record = raw.get('target')
            if not record or record.get('id') != target:
                raise PaginationError('Target identity mismatch')
            return record.get('drugAndClinicalCandidates')

        def row_id(row):
            if not isinstance(row.get('id'), str) or not row['id']:
                raise PaginationError('drugAndClinicalCandidates row without native id')
            return row['id']
        try:
            collection = self._paged_collection(
                s, collections, {'target_id': target, 'sort_ties': None}, ot.KNOWN_DRUGS_QUERY, {'ensemblId': target},
                'drugAndClinicalCandidates', native, row_id, lambda row, ref, offset: kept.setdefault(ref, []).append(row))
            rows = [row for page in collection['pages'] for row in kept.get(page['call_id'], [])]
            key = lambda row: (row.get('maxClinicalStage'), row.get('clinicalReportCount'), row.get('drugName'))
            collection['sort_ties'] = sum(key(a) == key(b) for a, b in zip(rows, rows[1:]))
        finally:
            for collection in collections[before:]:
                packets.extend({'target_id': target, 'source_ref': page['call_id'],
                                'pointer': '/target/drugAndClinicalCandidates', 'records': kept.get(page['call_id'], []),
                                'total_count': collection['total_count'],
                                'truncated': not collection['complete_native_collection']}
                               for page in collection['pages'])

    def _chembl_on_demand(self, s, material):
        """First native page of each Plan-requested ChEMBL kind (chembl_query.records), IDs only from returned records.

        activities: mechanism molecule + parent molecule IDs AND mechanism target IDs; assays: assay IDs of returned
        activities; drug_indications: mechanism parent molecule IDs only (the resource aggregates on the parent) --
        a mechanism without a parent ID is listed in `parent_gaps`, never queried with a child ID, never read as
        no indication. No ID -> `no_source_ids` / `parent_unconfirmed` (not queried, not empty). First failure stops:
        that kind `failed`, later kinds `not_queried`.
        """
        mechanisms = material.get('records') or []
        kinds = [k for k in chembl.ON_DEMAND if k in s.chembl_query.records]
        entries = material['on_demand'] = {k: {
            'kind': k, 'tool': chembl.ON_DEMAND[k]['tool'], 'status': 'not_queried', 'request_ids': None,
            'id_basis': None, 'source_ref': None, 'pointer': '/' + chembl.ON_DEMAND[k]['key'], 'records': [],
            'total_count': None, 'returned_count': 0, 'truncated': None, 'next_offset': None,
            'failed_call_id': None, 'error': None} for k in kinds}
        material['limitations'] = material.get('limitations', []) + [
            'On-demand ChEMBL records: first page of up to 20 per kind, ordered by the native identity field (not a '
            'ranking); truncation and next_offset kept, no further page requested.',
            'Activity, assay and indication fields are native values: no score, threshold, unit conversion, efficacy '
            'reading or verdict. confidence_score and max_phase_for_ind are source fields.',
            'An indication query uses parent molecule IDs only; parent_gaps lists mechanisms whose parent is unconfirmed '
            '(their indications are not queried, not absent).']
        mech_basis = ('first mechanism page' + (' (truncated: IDs of unreturned mechanisms are not queried)'
                                               if material.get('truncated') else ''))
        if 'drug_indications' in entries:
            entries['drug_indications']['parent_gaps'] = [
                {'molecule_chembl_id': r.get('molecule_chembl_id'), 'source_ref': material.get('source_ref'),
                 'pointer': f'/mechanisms/{i}', 'reason': 'parent_molecule_chembl_id absent or not a ChEMBL ID'}
                for i, r in enumerate(mechanisms) if not chembl.native_ids([r], 'parent_molecule_chembl_id')]
        for kind in kinds:
            entry = entries[kind]
            if kind == 'activities':
                molecules = sorted(set(chembl.native_ids(mechanisms, 'molecule_chembl_id'))
                                   | set(chembl.native_ids(mechanisms, 'parent_molecule_chembl_id')))
                targets = chembl.native_ids(mechanisms, 'target_chembl_id')
                ids = {'molecule_chembl_id': molecules, 'target_chembl_id': targets} if molecules and targets else None
                entry['id_basis'] = 'molecule_chembl_id + parent_molecule_chembl_id AND target_chembl_id of the ' + mech_basis
            elif kind == 'assays':
                activities = entries['activities']
                assays = chembl.native_ids(activities['records'], 'assay_chembl_id')
                ids = {'assay_chembl_id': assays} if assays else None
                entry['id_basis'] = ('assay_chembl_id of the returned activity page' +
                                     (' (activities truncated: assays of unreturned activities are not queried)'
                                      if activities['truncated'] else ''))
            else:
                parents = chembl.native_ids(mechanisms, 'parent_molecule_chembl_id')
                ids = {'molecule_chembl_id': parents} if parents else None
                entry['id_basis'] = 'parent_molecule_chembl_id of the ' + mech_basis
            if ids is None:
                entry['status'] = ('parent_unconfirmed' if kind == 'drug_indications' and mechanisms
                                   else 'no_source_ids')
                continue
            args = chembl.page_request(kind, ids)
            entry['request_ids'] = ids
            entry['status'] = 'running'
            try:
                raw, ref = self._call(s, 'chembl', entry['tool'], args, chembl._get)
            except Exception as exc:
                entry.update(status='failed', failed_call_id=self.report['calls'][-1]['call_id'],
                             error=f'{type(exc).__name__}: {exc}')
                raise
            entry['source_ref'] = ref
            try:
                page = chembl.read_page(kind, args, raw)
            except ValueError as exc:
                entry.update(status='failed', error=f'{type(exc).__name__}: {exc}')
                raise
            entry.update(status=page['status'], records=page['records'], total_count=page['total_count'],
                         returned_count=page['returned'], truncated=page['truncated'], next_offset=page['next_offset'])

    def _target_inventory(self, s, entities, upstream):
        _, diseases, _ = self._bound_inputs(s, entities, upstream)
        rows = target_inventory(upstream)
        if diseases:
            rows = [r for r in rows if r['disease_id'] in {d['id'] for d in diseases}]
        population = self._input_population(upstream, {r['disease_id'] for r in rows} | {d['id'] for d in diseases})
        # selection_audit: per-row record of the decision filter_inventory / rank_inventory already made, over the same
        # rows; filter_assessment.selection_audits recomputes it from the saved file and requires equality.
        if s.operation == 'filter_targets':
            audit = filter_audit(rows, s.filters, step_id=s.step_id, input_population=population,
                                 requirement_findings=self.report.get('requirement_findings', []))
            return {**filter_inventory(rows, s.filters), 'input_population': population, 'selection_audit': audit}
        extra = {}
        if s.operation == 'rank_targets':
            rows = rank_inventory(rows, s.ranking)
            extra['selection_audit'] = ranking_audit(rows, s.ranking, step_id=s.step_id, input_population=population)
        return {'targets': rows, 'method': 'source_evidence_inventory_v1', 'input_population': population, **extra,
                'limitations':['Source dimensions are not evidence-strength tiers or clinical efficacy.',
                                'Ranking applies only to retrieved candidates; unknown values remain last.',
                                'known_drug_count counts observed distinct Open Targets drug IDs across reported indications; incomplete collections are lower bounds.']}

    @staticmethod
    def _input_population(upstream, disease_ids):
        """Whether an analysis ran over every native disease-associated target or only the retrieved subset.

        complete_native_collection: every upstream discovery collection of these diseases is complete (native count
        reached). retrieved_subset: any is bounded, truncated or failed. exact_pairs: only exact-pair rows (complete
        for the named pairs, says nothing about other targets). no_upstream_collection: nothing to judge.
        """
        collections = [c for data in upstream for c in data.get('collections', [])
                       if c.get('disease_id') in disease_ids]
        discovery = [c for c in collections if 'complete_native_collection' in c]
        state = ('no_upstream_collection' if not collections else
                 'retrieved_subset' if any(not c['complete_native_collection'] for c in discovery) else
                 'complete_native_collection' if discovery else 'exact_pairs')
        return dict(state=state, collections=[
            dict(disease_id=c['disease_id'], source_refs=c.get('source_refs', [c.get('source_ref')]),
                 total_count=c.get('total_count'), returned_count=c.get('returned_count'),
                 complete_native_collection=c.get('complete_native_collection', False),
                 pagination_state=c.get('pagination_state', 'exact_pair')) for c in collections])

    def _text_search(self, s, entities, upstream):
        resolved, _, _ = self._bound_inputs(s, entities, upstream, require_verified=False)
        # Text search uses explicit entity mentions or their verified canonical names.
        # Do not extract executable queries, IDs, dates or filters from prose descriptions.
        names = [(e.entity_type, resolved.get(e.entity_ref, {}).get('name') or e.mention)
                 for e in entities]
        if not names:
            raise ValueError('Search requires explicit entity_refs')
        if self.human_confirmed_context is not None:
            for e in entities:
                if self.human_confirmed_context.binding_for(e) is not None and e.entity_ref not in resolved:
                    raise ValueError('Human-confirmed scope still requires upstream native identity verification')
        subject_scope=[dict(entity_ref=e.entity_ref,entity_type=e.entity_type,literal_mention=e.mention,
                            search_term=name,canonical_identity_verified=e.entity_ref in resolved,
                            evidence_scope=resolved.get(e.entity_ref,{}).get('evidence_scope','original_scope'),
                            original_isoform_verified_as_gene_evidence=False)
                       for e,(_,name) in zip(entities,names)]
        packets = []
        phrases = [(kind, '"' + name.replace('"', ' ').replace('\\', ' ') + '"')
                   for kind, name in names]
        for source in s.sources:
            topic = None
            if source == 'clinicaltrials_gov':
                args = {
                    'condition': ' AND '.join(phrase for kind, phrase in phrases if kind == 'disease'),
                    'intervention': ' AND '.join(phrase for kind, phrase in phrases if kind == 'drug'),
                    'term': ' AND '.join(phrase for kind, phrase in phrases
                                         if kind in {'target', 'mechanism', 'tissue'}),
                }
                if s.operation == 'retrieve_trial_terminations':
                    args['overall_statuses'] = ['TERMINATED']
                raw, ref = self._call(s, source, 'search_clinical_trials', args, search_clinical_trials)
            else:
                query = ' AND '.join(phrase for _, phrase in phrases)
                topic = (None if s.operation == 'retrieve_publications' else
                         '(safety OR toxicity OR "adverse event" OR "adverse events")'
                         if s.operation == 'retrieve_safety_evidence' else
                         '(negative OR failure OR ineffective OR terminated)')
                if topic: query += ' AND ' + topic
                raw, ref = self._call(s, source, 'search_publications', {'query': query}, search_publications)
            packets.append({'source_ref': ref, 'source': source, 'material': raw,
                            'subject_scope': subject_scope,
                            'search_scope': {'entity_operator': 'AND', 'topic_expression': topic},
                            'interpretation_status': 'source_material_only'})
        return {'source_material': packets,
                'limitations': ['Keyword hits require evidence organization; do not establish target engagement, safety, negative findings or efficacy.']}

    def _comparison_request(self, s, entities, upstream):
        """Save the explicit comparison request + its input scope; no call, nothing classified or counted here.

        Scope comes from the Plan (comparison_scope, the same check preflight runs); the organizer computes the
        per-target inventory and comparability later. Result keys avoid `targets`/`entities` so no downstream
        inventory reads this step as target rows.
        """
        scope = comparison_scope(self.plan, s)
        if scope['problems']:
            raise ValueError('; '.join(scope['problems']))
        by_ref = {e.entity_ref: e for e in self.plan.entities}
        return {'comparison_request': dict(
            contract=COMPARISON_REQUEST_CONTRACT, operation=s.operation, status='requested_pending_organization',
            target_refs=scope['target_refs'], disease_refs=scope['disease_refs'],
            compared_targets=[dict(target_ref=t, mention=by_ref[t].mention,
                                   requested_level=by_ref[t].requested_level or 'gene',
                                   upstream_step_ids=scope['own_steps'][t]) for t in scope['target_refs']],
            joint_steps_not_attributed=scope['joint_steps'], shared_conditions=scope['shared_conditions']),
            'limitations': ['Request and input scope only: no classification, count, proportion or comparability '
                            'verdict is computed at execution.',
                            'Missing, failed or truncated upstream material stays a gap for the organizer to report.']}

    # Registry handler id -> step function; keys == ids operation_registry assigns (tested). Not one-to-one:
    # exact_pair + discover_targets share _disease_target_association, which branches on the operation.
    HANDLERS = {
        'pair_evidence': _pair_evidence,
        'resolve': _resolve_step,
        'exact_pair': _disease_target_association,
        'discover_targets': _disease_target_association,
        'target_material': _target_material,
        'normal_tissue_expression': _normal_tissue_expression,
        'target_inventory': _target_inventory,
        'text_search': _text_search,
        'comparison_request': _comparison_request,
    }

    def _chembl_drugs(self, s, targets):
        mappings, accessions = [], set()
        for target in targets:
            raw, ref = self._graphql(s, ot.PROTEIN_IDS_QUERY, {'id': target})
            record = raw.get('target')
            if not record or record['id'] != target:
                raise ValueError('Protein mapping identity mismatch')
            proteins = [p['id'] for p in record['proteinIds'] if p['source'].lower().startswith('uniprot')]
            accessions.update(proteins)
            mappings.append({'target_id': target, 'protein_accessions': proteins, 'source_ref': ref,
                             'pointer': '/target/proteinIds'})
        if not accessions:
            return {'mappings': mappings, 'status': 'mapping_unavailable',
                    'limitations': ['No native UniProt mapping; not evidence of no drugs.']}
        args = {'path': 'target.json', 'params': {'target_components__accession__in': ','.join(sorted(accessions)),
                                                'limit': 20, 'format': 'json'}}
        raw, ref = self._call(s, 'chembl', 'get_targets_by_accession', args, chembl._get)
        target_rows = raw['targets']
        if not isinstance(target_rows, list) or len(target_rows) > 20:
            raise ValueError('Invalid ChEMBL target mapping page')
        ids = []
        for row in target_rows:
            components = {c['accession'] for c in row['target_components'] if c.get('accession')}
            if not components & accessions:
                raise ValueError('ChEMBL returned a target without the requested protein component')
            ids.append(row['target_chembl_id'])
        result = {'mappings': mappings, 'target_mapping_ref': ref, 'target_records': target_rows,
                  'mapping_truncated': bool(raw['page_meta']['next']) or raw['page_meta']['total_count'] > len(target_rows),
                  'limitations': ['ChEMBL mappings may include complexes or protein families; preserve target_type and components.',
                                  'Mechanism records do not establish disease-specific approval or variant selectivity.']}
        if not ids:
            return dict(result, status='mapping_unavailable')
        args = {'path': 'mechanism.json', 'params': {'target_chembl_id__in': ','.join(sorted(set(ids))),
                                                   'limit': 20, 'format': 'json'}}
        raw, ref = self._call(s, 'chembl', 'get_target_mechanisms', args, chembl._get)
        rows = raw['mechanisms']
        if not isinstance(rows, list) or len(rows) > 20 or any(r['target_chembl_id'] not in ids for r in rows):
            raise ValueError('Invalid ChEMBL mechanism page or target ID')
        return dict(result, status='success', source_ref=ref, records=rows,
                    total_count=raw['page_meta']['total_count'],
                    truncated=bool(raw['page_meta']['next']) or raw['page_meta']['total_count'] > len(rows))

    def run(self, plan: QueryManifestV2, output_path: str | Path | None = None, *, run_id: str | None = None,
            human_confirmed_context: HumanConfirmedEntityContext | None = None,
            research_clarification: HumanResearchClarification | None = None):
        run_id = run_id or str(uuid4())
        self.plan = plan
        if research_clarification is not None:
            research_clarification=research_clarification.for_run(plan.original_question,run_id)
        self.human_confirmed_context = None
        if human_confirmed_context is not None:
            self.human_confirmed_context = human_confirmed_context.for_run(plan.original_question, run_id)
            self.human_confirmed_context.validate_plan(plan)
            if any(self.human_confirmed_context.binding_for(e) is not None and e.entity_id is None for e in plan.entities):
                raise ValueError('Human scope must be explicitly bound in Plan before execution')
        requirement_findings = evaluate_question_requirements(plan, research_clarification, self.human_confirmed_context)
        self.report = {'schema_version': '1.0', 'run_id': run_id, 'started_at': now(),
                       'manifest': plan.model_dump(mode='json'), 'status': 'running',
                       'preflight_issues': _execution_issues(plan, self.human_confirmed_context, requirement_findings),
                       'requirement_findings': [f.model_dump(mode='json') for f in requirement_findings],
                       'steps': [], 'calls': [],
                       'scope': 'Tool execution only; research completion and evidence interpretation not evaluated.'}
        if research_clarification is not None:
            self.report['research_clarification']=research_clarification.model_dump(mode='json')
        if self.human_confirmed_context is not None:
            self.report['human_confirmed_context'] = self.human_confirmed_context.model_dump(mode='json')
        def save():
            if output_path:
                path = Path(output_path)
                path.parent.mkdir(parents=True, exist_ok=True)
                save_execution(self.report, path)
        self._save=save
        if self.report['preflight_issues']:
            self.report.update(status='not_executable', finished_at=now())
            save()
            return self.report
        # Basic identity/isoform lists only for targets literally supplied by the
        # user. Discovery candidates never trigger this auxiliary source lookup.
        cache={};self.report['uniprot_targets']=[]
        for entity in query_uniprot.explicit_targets(plan):
            lookup_id=entity.entity_id if entity.entity_id and re.fullmatch(r'ENSG\d+(?:\.\d+)?',entity.entity_id) else None
            key=query_uniprot.normal(lookup_id or query_uniprot.search_lead(entity.mention))
            if key not in cache:
                ref=f"uniprot:{len(self.report.setdefault('uniprot_calls',[]))+1}"
                args={'mention':entity.mention,**({'gene_id':lookup_id} if lookup_id else {})}
                call=dict(call_id=ref,source='uniprot',tool='lookup_target',arguments=args,started_at=now())
                self.report['uniprot_calls'].append(call)
                try:
                    raw=query_uniprot.lookup_target(**args)
                    call.update(status=raw['status'],raw_response=raw,source_url=raw.get('source_url'))
                except Exception as exc:
                    raw={'status':'error','entries':[],'error':error_record(exc)}
                    call.update(status='error',raw_response=raw)
                call['finished_at']=now();save()
                cache[key]=(raw,ref)
                if raw.get('status')=='success':
                    for entry in raw['entries']:
                        names=[entry['accession'],*entry.get('ensembl_gene_ids',[]),*[n['value'] for g in entry['genes'] for field in ['geneName','synonyms']
                            for n in ([g[field]] if isinstance(g.get(field),dict) else g.get(field,[])) if n.get('value')]]
                        for name in names:cache.setdefault(query_uniprot.normal(name),(raw,ref))
            raw,ref=cache[key]
            self.report['uniprot_targets'].append(dict(entity_ref=entity.entity_ref,mention=entity.mention,source_ref=ref,
                source_status=raw['status'],binding=query_uniprot.bind_mention(entity.mention,raw),
                entries=deepcopy(raw.get('entries',[])),source_url=raw.get('source_url'),retrieved_at=raw.get('retrieved_at'),
                isoform_list_state=raw.get('isoform_list_state','not_obtained')))
            save()
        ancestors, results = {}, {}
        for s in plan.plan_steps:
            ancestors[s.step_id] = set(s.depends_on)
            for dep in s.depends_on:
                ancestors[s.step_id].update(ancestors[dep])
            record = {'step_id': s.step_id, 'operation': s.operation, 'status': 'running',
                      'depends_on': s.depends_on, 'output_names': s.outputs,
                      'collection_contract': effective_collection(s), 'started_at': now()}
            self.report['steps'].append(record)
            if any(results[d]['status'] != 'success' for d in s.depends_on):
                record.update(status='blocked', error='Upstream operation failed')
            else:
                try:
                    refs = set(s.entity_refs)
                    selected = [e for e in plan.entities if e.entity_ref in refs]
                    upstream = [r['result'] for key, r in results.items() if key in ancestors[s.step_id]]
                    record['result'] = self._execute_step(s, selected, upstream)
                    record['status'] = 'success'
                except PartialStepError as exc:
                    # Raised only after a source call (pair evidence) or fetched material (association discovery).
                    record.update(status='error', error=f'{type(exc.cause).__name__}: {exc.cause}',
                                  partial_result=exc.partial_result)
                except Exception as exc:
                    record.update(status='error', error=f'{type(exc).__name__}: {exc}')
            record['finished_at'] = now()
            results[s.step_id] = record
            save()
        self.report.update(status='completed' if all(r['status'] == 'success' for r in results.values()) else 'incomplete',
                           finished_at=now())
        save()
        return self.report

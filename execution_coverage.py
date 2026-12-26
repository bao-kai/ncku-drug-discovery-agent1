"""Native execution coverage and exact cached-material references, not science judgments."""
from collections import defaultdict
from uuid import NAMESPACE_URL, uuid5
from types import SimpleNamespace
import re

from evidence_models import field_value_state, resolve_json_pointer
from evidence_selection import build_catalog
from operation_registry import PAIR_EVIDENCE_OPERATIONS, effective_collection
from plan_execution import PlanExecutor
import query_chembl as chembl
import query_opentargets as ot
from schemas import QueryManifestV2


def _field_options(coverage_id, rows, run_id):
    # Reuse existing native evidence units; never infer paths from gap prose.
    group = SimpleNamespace(snapshot_ids=[r.snapshot_id for r in rows], context_snapshot_ids=[])
    units = build_catalog(group, {r.snapshot_id:r for r in rows}, [], run_id)
    paths = sorted({u['json_pointer'] for u in units.values() if u['reference_scope']=='raw_record'})
    return [dict(field_id=str(uuid5(NAMESPACE_URL, coverage_id + '/field/' + p)),
                 json_pointer=p, contract='native_record_inventory_for_this_material') for p in paths]


def collection_contract_recorded(execution):
    """False = written before the Plan collection contract: no manifest.plan_steps entry has the `collection` key.

    PlanExecutor saves manifest = plan.model_dump(), so every current step carries `collection` (null = registered
    default); execution 1.0 / preparation 0.1 versions do not separate the two writers. Empty plan -> True (nothing legacy).
    """
    steps = (execution.get('manifest') or {}).get('plan_steps') or []
    return not steps or any('collection' in s for s in steps)


def paged_collections(execution, pre_contract=False):
    """call_id -> (collection, rows_used) for calls that are pages of one multi-call native collection.

    Truncation of a page call is the collection's, never page count vs page rows: a complete collection fetched in
    N pages has `count > len(rows)` on every page. rows_used None = every row of the page belongs to the collection.
    pre_contract -> {}: the pre-contract writer took truncation and coverage per call (legacy recompute only).
    Saved 26.09 baseline collections have no `pages` (rows_used None: every row) and saved 26.09 drug calls no
    collection at all (one call = the whole native list): both stay per call, as written.
    """
    if pre_contract:
        return {}
    pages = {}
    for step in execution['steps']:
        for result in (step.get('result'), step.get('partial_result')):
            result = result or {}
            for collection in (result.get('collections', []) + result.get('expression_collections', [])
                               + result.get('drug_collections', []) + result.get('evidence_collections', [])):
                if 'complete_native_collection' not in collection:
                    continue
                used = {p['call_id']: p['rows_used'] for p in collection.get('pages', [])}
                for ref in collection.get('source_refs', []):
                    pages[ref] = (collection, used.get(ref))
    return pages


def _step_results(execution):
    for step in execution['steps']:
        for result in (step.get('result'), step.get('partial_result')):
            if result:
                yield step, result


def _evidence_calls(execution):
    """call_id -> evidence collection for every disease.evidences call, the failed one included.

    A pair-evidence page carries `disease {id name}` too; this map, never the response shape, keeps it out of the
    disease-identity path.
    """
    calls = {}
    for _, result in _step_results(execution):
        for collection in result.get('evidence_collections', []):
            for ref in collection.get('source_refs', []) + [collection.get('failed_call_id')]:
                if ref:
                    calls[ref] = collection
    return calls


def _chembl_on_demand_calls(execution):
    """call_id -> on-demand entry (plan_execution._chembl_on_demand) for every activity/assay/indication call."""
    calls = {}
    for _, result in _step_results(execution):
        for entry in ((result.get('chembl_material') or {}).get('on_demand') or {}).values():
            for ref in (entry.get('source_ref'), entry.get('failed_call_id')):
                if ref:
                    calls[ref] = entry
    return calls


class EditedCopyError(ValueError):
    """A step-result copy (index row, count, state, request IDs) differs from the saved raw call it claims to describe."""


def native_pages(execution):
    """call_id -> Organizer page of every pair-evidence and ChEMBL on-demand call, re-derived from the saved raw call.

    Value None = the call yields no Organizer records (failed call, page failing validation, past-end page). Otherwise
    dict: `native` = (pointer, rows, total) in the shape of execution_organization._native_rows, `truncated`,
    `material_kind`, `subject_ref` (coverage_index's), `records` = one identity dict per row (`json_pointer`,
    `record_id`, native identity fields; pair evidence also requested vs row disease + relation).
    Rows come only from the raw response, re-validated with plan_execution's own checks and request arguments
    re-derived from manifest + upstream raw pages: pair evidence = the page's kept rows only (rows past a limit, and on
    26.12 rows of another relation, stay raw-only; records name their own offsets); ChEMBL = success / empty first pages only. Step copies are never read as data, only compared:
    any difference -> EditedCopyError.
    """
    pages = {}
    calls = {c['call_id']: c for c in execution['calls']}
    manifest = plan = None
    for step, result in _step_results(execution):
        if result.get('evidence_collections') or (result.get('chembl_material') or {}).get('on_demand'):
            manifest = manifest or QueryManifestV2.model_validate(execution['manifest'])
            plan = plan or {s.step_id: s for s in manifest.plan_steps}
        found = {}
        if result.get('evidence_collections'):
            found.update(_pair_evidence_pages(step, result, calls, plan[step['step_id']], execution, manifest))
        material = result.get('chembl_material') or {}
        if material.get('on_demand'):
            found.update(_on_demand_pages(step, material, calls, plan[step['step_id']]))
        if set(found) & set(pages):
            raise EditedCopyError('One source call claimed by two step results')
        pages.update(found)
    # A raw pair-evidence call no verified collection accounts for (step copies cleared or cut) would leave the
    # replay and reach the Organizer as an ordinary disease call: refused, never dropped silently.
    pair_steps = {s.get('step_id') for s in (execution.get('manifest') or {}).get('plan_steps') or []
                  if s.get('operation') in PAIR_EVIDENCE_OPERATIONS}
    orphans = [c['call_id'] for c in execution['calls'] if c['call_id'] not in pages and (
        c['step_id'] in pair_steps and c['source'] == 'open_targets'
        or (c.get('arguments') or {}).get('query') == ot.PAIR_EVIDENCE_QUERY)]
    if orphans:
        raise EditedCopyError(f'Pair-evidence calls without a verified evidence collection: {orphans}')
    return pages


def _source_call(calls, ref, step, source, tool):
    call = calls.get(ref)
    if call is None or call['step_id'] != step['step_id'] or call['source'] != source or call['tool'] != tool:
        raise EditedCopyError(f'Step copy names a call outside its own step/source: {ref}')
    return call


# Address every saved 26.09 (cursor contract) Open Targets call recorded; it predates data_release / api_contract.
LEGACY_ENDPOINT = 'https://api.platform.opentargets.org/api/v4/graphql'
# Evidence page size of every 26.09 executor; not the registry's current one, which may change with a later release.
LEGACY_EVIDENCE_PAGE_SIZE = 500


def _same(a, b):
    """Equality that also requires equal JSON types at every level: Python's False == 0 and 1 == 1.0 never pass."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(map(_same, a, b))
    return a == b


def _pair_evidence_contract(call):
    """'2612' | 'legacy' | None: the contract one saved evidence call claims, by its recorded markers only.

    2612 = api_contract ot.API_CONTRACT (the replay rechecks every other marker of it). legacy = no marker of any later
    contract: no data_release / api_contract, the 26.09 endpoint, no response meta, not the 26.12 query text. Anything
    else (mixed, legacy with a 26.12 marker, unknown contract) -> None."""
    if _same(call.get('api_contract'), ot.API_CONTRACT):
        return '2612'
    raw = call.get('raw_response')
    if (call.get('api_contract') is None and call.get('data_release') is None
            and _same(call.get('source_url'), LEGACY_ENDPOINT) and not (isinstance(raw, dict) and 'meta' in raw)
            and (call.get('arguments') or {}).get('query') != ot.PAIR_EVIDENCE_QUERY):
        return 'legacy'
    return None


def _pair_evidence_pages(step, result, calls, spec, execution, manifest):
    """Pages of every evidence collection of one step, verified by the contract its calls recorded, never by response
    shape (_pair_evidence_contract): 26.12 -> replay of the executor (_replayed_pair_evidence_pages); saved 26.09
    cursor runs -> _legacy_pair_evidence_pages. Mixed or another contract -> EditedCopyError."""
    refs = [ref for collection in result['evidence_collections']
            for ref in collection.get('source_refs', []) + [collection.get('failed_call_id')] if ref]
    contracts = {_pair_evidence_contract(_source_call(calls, ref, step, 'open_targets', 'graphql')) for ref in refs}
    if contracts == {'legacy'}:
        return _legacy_pair_evidence_pages(step, result, calls, spec)
    if contracts == {'2612'}:
        return _replayed_pair_evidence_pages(step, result, calls, spec, _evidence_pair(execution, manifest, spec))
    raise EditedCopyError(f'Evidence calls claim no single verifiable contract: {sorted(map(str, contracts))}')


def _evidence_pair(execution, manifest, spec):
    """(disease id, target id) the executor binds for `spec`: PlanExecutor._evidence_pair over the step's Plan entities
    and its ancestors' saved results, in Plan order as PlanExecutor.run passes them."""
    ancestors, pending = set(), list(spec.depends_on)
    by_id = {s.step_id: s for s in manifest.plan_steps}
    while pending:
        step_id = pending.pop()
        if step_id not in ancestors and step_id in by_id:
            ancestors.add(step_id)
            pending.extend(by_id[step_id].depends_on)
    saved = {s['step_id']: s for s in execution['steps']}
    upstream = []
    for step_spec in manifest.plan_steps:
        if step_spec.step_id in ancestors:
            record = saved.get(step_spec.step_id) or {}
            if record.get('status') != 'success' or not isinstance(record.get('result'), dict):
                raise EditedCopyError(f'Evidence step ran although ancestor {step_spec.step_id} did not succeed')
            upstream.append(record['result'])
    entities = [e for e in manifest.entities if e.entity_ref in set(spec.entity_refs)]
    try:
        return PlanExecutor()._evidence_pair(spec, entities, upstream)
    except ValueError as exc:
        raise EditedCopyError(f'Evidence step has no upstream-verified pair: {exc}') from exc


class _SavedCallFailure(RuntimeError):
    """A saved failed source call, raised again during a replay."""


class _SavedEvidenceCalls(PlanExecutor):
    """PlanExecutor whose Open Targets calls are answered by one evidence step's saved calls, in the order the executor
    makes them: each request (query text + variables, strict JSON types) and the 26.12 markers (endpoint, data_release,
    api_contract; success: response meta = the pinned release, as ot._graphql checks live) compared with the saved
    call, raw responses served unchanged, a saved failed call raised again (as OpenTargetsQuerySizeError when it was
    one, so failure_reason replays too)."""

    def __init__(self, step, collections, calls):
        super().__init__()
        self.report = {'calls': []}
        self._step, self._calls = step, calls
        self._saved = {c.get('datasource_id'): c for c in collections}
        self.edited = None  # first mismatch: the executor's failure path must not turn it into a replayed failure

    def _graphql(self, s, query, variables):
        try:
            return self._saved_call(query, variables)
        except EditedCopyError as exc:
            self.edited = self.edited or exc
            raise

    def _saved_call(self, query, variables):
        saved = self._saved.get((variables.get('datasourceIds') or [None])[0])
        index = variables.get('pageIndex')
        refs = (saved or {}).get('source_refs', [])
        if saved is not None and index < len(refs):
            ref = refs[index]
        elif saved is not None and index == len(refs) and saved.get('failed_call_id'):
            ref = saved['failed_call_id']
        else:
            raise EditedCopyError(f'Saved evidence collections end where the executor requests {variables}')
        call = _source_call(self._calls, ref, self._step, 'open_targets', 'graphql')
        if not (_same(call['arguments'], {'query': query, 'variables': variables})
                and all(_same(call.get(k), v) for k, v in (('source_url', ot.ENDPOINT), ('data_release', ot.DATA_RELEASE),
                                                           ('api_contract', ot.API_CONTRACT)))):
            raise EditedCopyError(f'Evidence page differs from its saved call: {ref}')
        self.report['calls'].append({'call_id': ref})
        if index < len(refs):
            raw = call.get('raw_response')
            if call['status'] != 'success' or not isinstance(raw, dict):
                raise EditedCopyError(f'Evidence page names a failed call: {ref}')
            if ot.meta_release(raw.get('meta')) != (ot.DATA_VERSION, ot.DATA_NAMESPACE):
                raise EditedCopyError(f'Evidence page response meta names another release than its call: {ref}')
            return raw, ref
        if call['status'] == 'success':
            raise EditedCopyError(f'Collection names a successful call as failed: {ref}')
        error = call.get('error') or ''
        raise (ot.OpenTargetsQuerySizeError if error.startswith('OpenTargetsQuerySizeError:') else _SavedCallFailure)(error)


def _replayed_pair_evidence_pages(step, result, calls, spec, pair):
    """Pages of a 26.12 evidence step: PlanExecutor._evidence_pages re-run over the saved calls for `pair` (the
    step's upstream-verified (disease, target), _evidence_pair; relation and datasources from the Plan spec); the
    step's collections, pair_evidence index and failure must equal the replay exactly, JSON types included. Organizer
    records = the page's kept rows at their own offsets (row_offsets: rows of another relation stay raw-only); the
    page whose validation failed -> None when it kept no row; a failed call -> None."""
    saved = result['evidence_collections']
    disease, target = pair
    rows, collections = [], []
    replay = _SavedEvidenceCalls(step, saved, calls)
    try:
        replay._evidence_pages(spec, disease, target, rows, collections,
                               continue_on_size=result.get('size_limit_policy') == 'continue_other_datasources')
        failed = False
    except Exception:
        failed = True
    if replay.edited:
        raise replay.edited
    if (not _same(collections, saved) or not _same(rows, result.get('pair_evidence'))
            or failed != (result is step.get('partial_result'))):
        raise EditedCopyError('Evidence collections / pair_evidence index differ from the replay of their saved calls')
    entries = defaultdict(list)
    for row in rows:
        entries[row['source_ref']].append(row)
    pages = {}
    for collection in collections:
        # Validation failed on the last fetched page (a failed call instead leaves every fetched page valid).
        failing = collection['pagination_state'] == 'failed' and not collection['failed_call_id']
        for page in collection['pages']:
            ref, kept = page['call_id'], entries.get(page['call_id'], [])
            if failing and page is collection['pages'][-1] and not kept:
                pages[ref] = None
                continue
            data = calls[ref]['raw_response']['disease']['evidences']
            pages[ref] = dict(
                material_kind='pair_evidence', subject_ref=f'pair:{disease}:{target}',
                native=('/disease/evidences/rows', data['rows'], data['count']),
                truncated=not collection['complete_native_collection'],
                records=[dict(json_pointer=d['pointer'], record_id=d['evidence_id'], evidence_id=d['evidence_id'],
                              datasource_id=d['datasource_id'], datatype_id=d['datatype_id'], target_id=target,
                              requested_disease_id=disease, row_disease_id=d['row_disease_id'],
                              relation_request=collection['relation_request'], relation=d['relation'],
                              relation_basis=d['relation_basis']) for d in kept])
        if collection['failed_call_id']:
            pages[collection['failed_call_id']] = None
    return pages


def _legacy_pair_evidence_pages(step, result, calls, spec):
    """Pages of every evidence collection of a saved 26.09 step: same checks, in the same page order, as the 26.09
    cursor executor (its row checks: PlanExecutor._evidence_row); pair_evidence must equal the re-derived rows."""
    query = spec.evidence_query
    contract = effective_collection(spec)[0]
    limit = contract['applied_limit'] if contract['applied_scope'] == 'bounded' else None
    size = min(LEGACY_EVIDENCE_PAGE_SIZE, limit) if limit is not None else LEGACY_EVIDENCE_PAGE_SIZE
    indirect = bool(query) and query.relation == 'direct_and_indirect'
    datasources = (query.datasource_ids if query else None) or [None]
    collections = result['evidence_collections']
    if [c.get('datasource_id') for c in collections] != datasources:
        raise EditedCopyError('Evidence collections differ from the Plan datasource request')
    copies = defaultdict(list)
    for row in result.get('pair_evidence', []):
        copies[row.get('source_ref')].append(row)
    pages = {}
    for collection in collections:
        disease, target = collection['disease_id'], collection['target_id']
        if (collection.get('relation_request') != (query.relation if query else 'direct')
                or collection.get('enable_indirect') != indirect or collection.get('applied_limit') != limit
                or collection.get('page_size') != size):
            raise EditedCopyError('Evidence collection scope differs from the Plan request')
        refs = [p['call_id'] for p in collection.get('pages', [])]
        if refs != collection.get('source_refs', []):
            raise EditedCopyError('Evidence page list differs from collection source_refs')
        probe = dict(disease_id=disease, target_id=target, datasource_id=collection['datasource_id'],
                     enable_indirect=indirect, relation_counts={}, datasource_counts={})
        seen, used_total, cursor = set(), 0, None
        for index, page in enumerate(collection.get('pages', [])):
            ref, used = page['call_id'], page['rows_used']
            call = _source_call(calls, ref, step, 'open_targets', 'graphql')
            expected = {'efoId': disease, 'ensemblId': target, 'enableIndirect': indirect,
                        'datasourceIds': [probe['datasource_id']] if probe['datasource_id'] else None,
                        'size': size, 'cursor': cursor}
            if (call['status'] != 'success' or page.get('page_index') != index or page.get('cursor') != cursor
                    or call['arguments'].get('variables') != expected):
                raise EditedCopyError(f'Evidence page differs from its saved call: {ref}')
            record = (call.get('raw_response') or {}).get('disease') or {}
            data = record.get('evidences') or {}
            count, rows = data.get('count'), data.get('rows')
            valid = (record.get('id') == disease and isinstance(count, int) and not isinstance(count, bool)
                     and count == collection['total_count'] and isinstance(rows, list) and len(rows) <= size
                     and used_total + len(rows) <= count)
            if not isinstance(used, int) or isinstance(used, bool) or used < 0 or used and (
                    not valid or used > len(rows)):
                raise EditedCopyError(f'Evidence rows_used not supported by the raw page: {ref}')
            if not valid or used == 0 and count != 0:
                # Page failed validation (only an empty collection's page legitimately uses no row): no Organizer rows.
                pages[ref] = None
                cursor = data.get('cursor')
                continue
            try:
                derived = [PlanExecutor._evidence_row(probe, rows[i], ref, i, seen) for i in range(used)]
            except ValueError as exc:
                raise EditedCopyError(f'Evidence row counted as used fails validation: {ref}: {exc}') from exc
            if copies.pop(ref, []) != derived:
                raise EditedCopyError(f'pair_evidence index differs from the raw page: {ref}')
            used_total += used
            pages[ref] = dict(
                material_kind='pair_evidence', subject_ref=f'pair:{disease}:{target}',
                native=('/disease/evidences/rows', rows[:used], count),
                truncated=not collection['complete_native_collection'],
                records=[dict(json_pointer=d['pointer'], record_id=d['evidence_id'], evidence_id=d['evidence_id'],
                              datasource_id=d['datasource_id'], datatype_id=d['datatype_id'], target_id=target,
                              requested_disease_id=disease, row_disease_id=d['row_disease_id'],
                              relation_request=collection['relation_request'], relation=d['relation'],
                              relation_basis=d['relation_basis']) for d in derived])
            cursor = data.get('cursor')
        failed = collection.get('failed_call_id')
        if failed:
            if _source_call(calls, failed, step, 'open_targets', 'graphql')['status'] == 'success':
                raise EditedCopyError(f'Collection names a successful call as failed: {failed}')
            pages[failed] = None
        complete = used_total == collection['total_count']
        if (used_total != collection['returned_count'] or limit is not None and used_total > limit
                or probe['relation_counts'] != collection.get('relation_counts')
                or probe['datasource_counts'] != collection.get('datasource_counts')
                or bool(collection.get('complete_native_collection')) != complete):
            raise EditedCopyError('Evidence collection counts/state differ from its raw pages')
    if any(copies.values()):
        raise EditedCopyError('pair_evidence rows without a verified source page')
    return pages


def _request_ids(kind, mechanisms, activities):
    """IDs plan_execution._chembl_on_demand derives for `kind` from the returned mechanism / activity pages."""
    if kind == 'activities':
        molecules = sorted(set(chembl.native_ids(mechanisms, 'molecule_chembl_id'))
                           | set(chembl.native_ids(mechanisms, 'parent_molecule_chembl_id')))
        targets = chembl.native_ids(mechanisms, 'target_chembl_id')
        return {'molecule_chembl_id': molecules, 'target_chembl_id': targets} if molecules and targets else None
    if kind == 'assays':
        assays = chembl.native_ids(activities, 'assay_chembl_id')
        return {'assay_chembl_id': assays} if assays else None
    parents = chembl.native_ids(mechanisms, 'parent_molecule_chembl_id')
    return {'molecule_chembl_id': parents} if parents else None


def _on_demand_pages(step, material, calls, spec):
    """Pages of one step's on-demand ChEMBL kinds: request IDs re-derived from the raw mechanism page (and the
    re-validated activity page), every page re-read with query_chembl.read_page."""
    if material.get('status') == 'mapping_unavailable':
        if (material.get('source_ref') or material.get('records') or
                any(c['step_id'] == step['step_id'] and c['tool'] == 'get_target_mechanisms' for c in calls.values())):
            raise EditedCopyError('Missing mapping contradicts mechanism records')
        mechanisms = []
    else:
        mechanism_call = _source_call(calls, material.get('source_ref'), step, 'chembl', 'get_target_mechanisms')
        mechanisms = (mechanism_call.get('raw_response') or {}).get('mechanisms')
        if mechanism_call['status'] != 'success' or mechanisms != material.get('records'):
            raise EditedCopyError('Mechanism records differ from the saved mechanism call')
    kinds = [k for k in chembl.ON_DEMAND if k in (spec.chembl_query.records if spec.chembl_query else [])]
    entries = material['on_demand']
    if set(entries) != set(kinds):
        raise EditedCopyError('On-demand kinds differ from the Plan chembl_query')
    pages, activities = {}, []
    for kind in kinds:
        entry, tool = entries[kind], chembl.ON_DEMAND[kind]['tool']
        ref, failed = entry.get('source_ref'), entry.get('failed_call_id')
        if entry.get('kind') != kind or entry.get('tool') != tool or entry.get('pointer') != '/' + chembl.ON_DEMAND[kind]['key']:
            raise EditedCopyError(f'On-demand {kind} entry identity differs')
        if failed:
            if ref or _source_call(calls, failed, step, 'chembl', tool)['status'] == 'success':
                raise EditedCopyError(f'On-demand {kind} names a successful call as failed: {failed}')
            pages[failed] = None
            continue
        if not ref:
            continue  # not queried / no source IDs: no call, nothing to verify
        call = _source_call(calls, ref, step, 'chembl', tool)
        ids = _request_ids(kind, mechanisms, activities)
        if (call['status'] != 'success' or ids is None or entry.get('request_ids') != ids
                or call['arguments'] != chembl.page_request(kind, ids)):
            raise EditedCopyError(f'On-demand {kind} request differs from IDs of the returned upstream pages: {ref}')
        try:
            page = chembl.read_page(kind, call['arguments'], call.get('raw_response'))
        except ValueError:
            if entry.get('status') != 'failed':
                raise EditedCopyError(f'On-demand {kind} copy accepts a page that fails validation: {ref}')
            pages[ref] = None
            continue
        copied = (entry.get('status'), entry.get('records'), entry.get('total_count'), entry.get('returned_count'),
                  entry.get('truncated'), entry.get('next_offset'))
        if copied != (page['status'], page['records'], page['total_count'], page['returned'], page['truncated'],
                      page['next_offset']):
            raise EditedCopyError(f'On-demand {kind} copy differs from the raw page: {ref}')
        if kind == 'activities':
            activities = page['records']
        if page['status'] not in ('success', 'empty'):
            pages[ref] = None  # past_end: no rows and not an empty source result
            continue
        identity, filters = chembl.ON_DEMAND[kind]['identity'], chembl.ON_DEMAND[kind]['filters']
        pointer = entry['pointer']
        pages[ref] = dict(
            material_kind='chembl_' + kind, subject_ref='call:' + ref,
            native=(pointer, page['records'], page['total_count']), truncated=page['truncated'],
            records=[dict(json_pointer=f'{pointer}/{i}', record_id=str(row[identity]), identity_field=identity,
                          **{f: row[f] for f in (identity, *filters) if f in row})
                     for i, row in enumerate(page['records'])])
    return pages


def coverage_index(execution, records, groups, pre_contract=False):
    by_call = defaultdict(list)
    owners = defaultdict(list)
    for record in records:
        by_call[record.execution_origin['call_id']].append(record)
    for group in groups:
        for sid in group.snapshot_ids:
            owners[sid].append(group.group_id)
    index = []

    def add(call, subject, material, pointer, rows, total=None, partial=False, status=None, returned=None):
        ids = [r.snapshot_id for r in rows]
        state = status or ('partial' if partial else 'empty_result' if total == 0 else 'collected')
        index.append(dict(
            coverage_id=str(uuid5(NAMESPACE_URL, f'{execution["run_id"]}/{call["call_id"]}/{subject}/{material}/{pointer}')),
            subject_ref=subject, source=call['source'], material_kind=material,
            state=state, call_id=call['call_id'], json_pointer=pointer,
            source_url=call.get('source_url'), snapshot_ids=ids,
            group_ids=sorted({g for sid in ids for g in owners[sid]}),
            returned_count=len(rows) if returned is None else returned, total_count=total,
            record_pointers=[r.execution_origin['json_pointer'] for r in rows],
            scope='Native returned collection only; field completeness and scientific sufficiency are unverified.'))
        index[-1]['field_options'] = _field_options(index[-1]['coverage_id'], rows, execution['run_id'])

    steps = {s['step_id']: s for s in execution['manifest'].get('plan_steps', [])}
    paged = paged_collections(execution, pre_contract)
    evidence = _evidence_calls(execution)
    on_demand = _chembl_on_demand_calls(execution)
    for call in execution['calls']:
        raw = call.get('raw_response') or {}
        rows = by_call[call['call_id']]
        variables = call.get('arguments', {}).get('variables', {})
        disease, target = raw.get('disease') or {}, raw.get('target') or {}
        if call['call_id'] in evidence:
            # One page of one pair's evidence collection. Pages are not snapshotted as records yet, so rows come from
            # the page's native rows_used (bounded: rows past the limit stay raw-only and are not counted).
            collection = evidence[call['call_id']]
            subject = 'pair:' + collection['disease_id'] + ':' + collection['target_id']
            if call['status'] != 'success':
                add(call, subject, 'pair_evidence', '', [], status='source_error')
                continue
            used = paged[call['call_id']][1] if call['call_id'] in paged else None
            # Complete collection without a requested-relation row (26.12 direct: every row of a descendant disease)
            # = empty_result like an empty source; total_count stays native, the excluded rows are counted beside it.
            empty = collection['complete_native_collection'] and collection['returned_count'] == 0
            add(call, subject, 'pair_evidence', '/disease/evidences', rows, collection['total_count'],
                not collection['complete_native_collection'], status='empty_result' if empty else None,
                returned=used if not rows else None)
            if 'excluded_relation_counts' in collection:
                index[-1]['excluded_relation_counts'] = dict(collection['excluded_relation_counts'])
        elif call['call_id'] in on_demand:
            # Found by its step entry, never by response shape. Validation failure after a successful HTTP call
            # (malformed page, record outside the requested IDs) is a source error, not an empty result.
            entry = on_demand[call['call_id']]
            material = 'chembl_' + entry['kind']
            if call['status'] != 'success' or entry['status'] == 'failed':
                add(call, 'call:' + call['call_id'], material, '', [], status='source_error')
                continue
            add(call, 'call:' + call['call_id'], material, entry['pointer'], rows, entry['total_count'],
                bool(entry['truncated']), status='empty_result' if entry['status'] == 'empty' else None,
                returned=entry['returned_count'] if not rows else None)
        elif call['status'] != 'success':
            subject = ('target:' + variables['ensemblId'] if variables.get('ensemblId') else
                       'disease:' + variables['efoId'] if variables.get('efoId') else 'call:' + call['call_id'])
            add(call, subject, steps.get(call['step_id'], {}).get('operation', call['tool']), '', [],
                status='empty_result' if call['status'] == 'not_found' else 'source_error')
        elif 'associatedTargets' in disease:
            data = disease['associatedTargets']
            page = paged.get(call['call_id'])
            add(call, 'disease:' + disease['id'], 'association_collection', '/disease/associatedTargets',
                rows, data['count'], not page[0]['complete_native_collection'] if page else
                data['count'] > len(data['rows']))
            for row in rows:
                tid = row.raw_record['target']['id']
                add(call, 'pair:' + disease['id'] + ':' + tid, 'association',
                    row.execution_origin['json_pointer'], [row], 1)
        elif 'drugAndClinicalCandidates' in target:
            data = target['drugAndClinicalCandidates']
            page = paged.get(call['call_id'])
            add(call, 'target:' + target['id'], 'target_drugs', '/target/drugAndClinicalCandidates',
                rows, data['count'], not page[0]['complete_native_collection'] if page else
                data['count'] > len(data['rows']))
        elif 'tractability' in target:
            add(call, 'target:' + target['id'], 'tractability', '/target/tractability',
                rows, len(target['tractability']))
        elif 'baselineExpression' in target:
            data=target['baselineExpression']
            page=paged.get(call['call_id'])
            add(call,'target:'+target['id'],'normal_tissue_expression','/target/baselineExpression',
                rows,data['count'],not page[0]['complete_native_collection'] if page else len(data['rows'])<data['count'])
        elif call['source'] == 'chembl' and 'mechanisms' in raw:
            total = raw['page_meta']['total_count']
            add(call, 'call:' + call['call_id'], 'chembl_mechanisms', '/mechanisms', rows, total,
                total > len(raw['mechanisms']))
        elif rows or 'records' in raw:
            total = raw.get('total_count', len(rows))
            add(call, 'call:' + call['call_id'], call['tool'],
                '/raw_record' if raw.get('raw_record') else '/records', rows, total,
                bool(raw.get('truncated')) or total > len(rows))
    called = {c['step_id'] for c in execution['calls']}
    for step in execution['steps']:
        spec = steps.get(step['step_id'], {})
        if step['step_id'] in called or step['status'] == 'success':
            continue
        for source in spec.get('sources', []):
            call = dict(call_id='unexecuted:' + step['step_id'], source=source)
            add(call, 'step:' + step['step_id'], spec['operation'], '', [], status='not_collected')
    return index


def validate_coverage_selection(selection, index):
    by_id = {c['coverage_id']: c for c in index}
    for gap in selection.review_flags:
        for ref in gap.coverage_refs or []:
            entry = by_id.get(ref.coverage_id)
            if entry is None:
                raise ValueError('Unknown coverage_id')
            if any(getattr(ref, k) != entry[k] for k in ('subject_ref', 'source', 'material_kind')):
                raise ValueError('Coverage subject/source/material scope mismatch')
            if ref.required_pointer is not None and not ref.required_pointer.startswith('/'):
                raise ValueError('Coverage required_pointer must be relative to a native record and start with /')
            if ref.field_id is not None:
                field = next((f for f in entry.get('field_options', []) if f['field_id']==ref.field_id), None)
                if field is None:
                    raise ValueError('Unknown field_id for this coverage material')
                if ref.required_pointer is not None and ref.required_pointer != field['json_pointer']:
                    raise ValueError('field_id conflicts with required_pointer; no pointer rewriting is allowed')


def bind_coverage_selections(selected_ids, index):
    """One selected identifier carries its authoritative source/subject/field tuple."""
    if selected_ids is None:
        return None
    by_id = {}
    for entry in index:
        for identifier, field in [(entry['coverage_id'], None), *[
                (f['field_id'], f['field_id']) for f in entry.get('field_options', [])]]:
            ref = {k:entry[k] for k in ['coverage_id','subject_ref','source','material_kind']}
            ref.update(field_id=field, required_pointer=None)
            if identifier in by_id and by_id[identifier] != ref:
                raise ValueError('Ambiguous coverage selection ID')
            by_id[identifier] = ref
    result = []
    for identifier in selected_ids:
        if identifier not in by_id:
            raise ValueError(f'Unknown coverage selection ID: {identifier}')
        result.append(dict(by_id[identifier]))
    return result


def reconcile_gap(gap, index, group, records):
    """Preserve prose; classify only explicitly selected native scope and fields."""
    by_id = {c['coverage_id']: c for c in index}
    record_map = {r.snapshot_id: r for r in records}
    local = set(group.snapshot_ids + group.context_snapshot_ids)
    decisions = []
    for ref in gap.get('coverage_refs') or []:
        entry = by_id.get(ref['coverage_id'])
        if entry is None or any(ref[k] != entry[k] for k in ('subject_ref', 'source', 'material_kind')):
            raise ValueError('Invalid saved coverage reference')
        ids = entry['snapshot_ids']
        present, absent, unverified, observations = [], [], [], []
        pointer = ref.get('required_pointer')
        field_id = ref.get('field_id')
        if field_id:
            field = next((f for f in entry.get('field_options', []) if f['field_id']==field_id), None)
            if field is None or pointer is not None and pointer != field['json_pointer']:
                raise ValueError('Invalid saved field_id or conflicting pointer')
            pointer = field['json_pointer']
        known = pointer is not None and any(f['json_pointer']==pointer for f in entry.get('field_options', []))
        syntactically_valid = pointer is None or pointer.startswith('/') and not re.search(r'~(?![01])',pointer)
        field_reference_state = ('not_requested' if pointer is None else
                                 'inventory_field' if known else
                                 'unverified_field_reference' if syntactically_valid else 'invalid_field_reference')
        for sid in ids:
            if pointer is None:
                present.append(sid)
                continue
            if syntactically_valid:
                try:
                    value = resolve_json_pointer(record_map[sid].raw_record, pointer)
                    observed = field_value_state(value)
                except ValueError:
                    observed = 'absent' if known else 'unverified_position'
            else:
                observed = 'invalid_position'
            observations.append(dict(snapshot_id=sid, state=observed))
            if observed in {'value','false','zero'}:
                present.append(sid)
            if observed == 'absent':
                absent.append(sid)
            if observed in {'unverified_position','invalid_position'}:
                unverified.append(sid)
        if pointer is not None and not known and observations and not unverified:
            field_reference_state = 'observed_native_pointer'
        observed_states = {o['state'] for o in observations}
        detail_state = ('not_specified' if pointer is None else
                        'no_returned_records' if not ids else
                        field_reference_state if unverified and not present else
                        'all_returned_records_present' if len(present)==len(ids) else
                        'source_' + next(iter(observed_states)) if len(observed_states)==1 else
                        'mixed_field_states_requires_review')
        state = entry['state']
        if state == 'collected':
            state = (field_reference_state if unverified else
                     'known_field_absent' if absent and len(absent)==len(ids) else
                     'source_field_state_requires_review' if pointer is not None and len(present)!=len(ids) else
                     'collected_in_group' if set(present).issubset(local) else 'collected_elsewhere')
        decisions.append(dict(
            coverage_id=entry['coverage_id'], subject_ref=entry['subject_ref'], source=entry['source'],
            material_kind=entry['material_kind'], state=state, collection_state=entry['state'],
            call_id=entry['call_id'], json_pointer=entry['json_pointer'],
            requested_field_id=field_id, required_pointer=ref.get('required_pointer'), resolved_pointer=pointer,
            field_reference_state=field_reference_state, detail_state=detail_state,
            field_observations=observations, matched_snapshot_ids=present,
            absent_field_snapshot_ids=absent, unverified_field_snapshot_ids=unverified,
            reuse_snapshot_ids=[sid for sid in present if sid not in local],
            judgment='Collection/field availability only; requested conditions and scientific sufficiency require review.'))
    return dict(original_flag=gap, state='typed_coverage' if decisions else 'coverage_unmapped_requires_review',
                references=decisions)

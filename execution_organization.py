"""Bridge saved V2 tool responses to the existing source-material organizer."""
from __future__ import annotations

from copy import deepcopy
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from evidence_models import (
    EvidencePreparation, EvidenceGroup, PreparedSourceRecord,
    record_field_inventory, record_scalar_counts, resolve_json_pointer,
)
from evidence_organizer import run_prepared_group
from evidence_preparation import selection_input
from evidence_selection import group_selection_scope
from evidence_verification import verify_evidence_result
from automatic_followup import (
    followup_catalog, execute_followups, matching_records, planned_candidates, validate_organization_run,
)
from execution_coverage import coverage_index, collection_contract_recorded, native_pages, paged_collections, reconcile_gap
from filter_assessment import (already_assessed_filter_input, assessed_filters, filter_answer, group_assessed_result,
                               selection_audit_ledger)
from human_entity_context import HumanConfirmedEntityContext, HumanResearchClarification
from local_material import (
    basic_record_inventory, gap_availability_report, local_enabled, plan_followup_report, plan_gap_followup,
    plan_lookup_gaps, plan_status, python_expression_group, required_fields,
)
from research_comparison import plan_comparison_steps, plan_comparisons
from run_layout import RunDirectory
from run_records import error_record, same_json, write_text
from stage_artifacts import (LegacyOrganizationReport, OrganizationReport, check_execution, execution_text,
                             legacy_checkpoint, load_execution, load_organization_attempt, organization_text,
                             save_execution, save_organization, sealed_run_file, upgrade_organization)


def _native_rows(call):
    """Return native record pointers; never rewrite or summarize source values."""
    raw = call['raw_response']
    source = call['source']
    if isinstance(raw.get('raw_record'), dict):
        return '/raw_record', None, 1
    if raw.get('raw_xml'):
        return '', None, 1
    if source == 'open_targets':
        disease, target = raw.get('disease') or {}, raw.get('target') or {}
        if 'associatedTargets' in disease:
            collection = disease['associatedTargets']
            return '/disease/associatedTargets/rows', collection['rows'], collection['count']
        if 'drugAndClinicalCandidates' in target:
            collection = target['drugAndClinicalCandidates']
            return '/target/drugAndClinicalCandidates/rows', collection['rows'], collection['count']
        if 'tractability' in target:
            return '/target', None, 1
        if 'baselineExpression' in target:
            data=target['baselineExpression']
            return '/target/baselineExpression/rows',data['rows'],data['count']
        return None  # Resolution and protein mappings remain in the execution audit.
    if source in {'clinicaltrials_gov', 'europe_pmc'}:
        return '/records', raw['records'], raw['total_count']
    if source == 'chembl' and 'mechanisms' in raw:
        return '/mechanisms', raw['mechanisms'], raw['page_meta']['total_count']
    return None  # ChEMBL target mapping is an identity aid, not another drug fact.


def _native_identity(page, record):
    """Identity copy of one verified page row (execution_coverage.native_pages): native ID field, and for pair
    evidence requested vs row disease + relation. Source facts only; never an Organizer label."""
    return dict(material_kind=page['material_kind'], subject_ref=page['subject_ref'],
                **{k: v for k, v in record.items() if k != 'json_pointer'})


def _executed_filters(execution):
    """Successful filter_targets results; a stored selection_audit is left in the execution (ledger: selection_audits).

    Every model packet receives query_context: per-row audits copied here would repeat for each group.
    """
    return [dict(step_id=s['step_id'],result={k:v for k,v in s['result'].items() if k!='selection_audit'})
            for s in execution['steps'] if s['status']=='success' and s.get('operation')=='filter_targets']


def prepare_execution(execution: dict, *, pre_contract: bool = False, model_inputs=True) -> EvidencePreparation:
    """pre_contract: exact recompute of the writer before the Plan collection contract (per-call truncation and
    coverage, no unrecorded filter population); only for executions without it, so readers can verify old saved copies.
    """
    check_execution(execution)  # version gate + shape (ArtifactVersionError / ValueError)
    if pre_contract and collection_contract_recorded(execution):
        raise ValueError('Legacy pre-contract recompute requested for an execution with the Plan collection contract')
    run_id = execution['run_id']
    clarification=execution.get('research_clarification')
    if clarification is not None:
        HumanResearchClarification.model_validate(clarification).for_run(execution['manifest']['original_question'],run_id)
    confirmed_context = execution.get('human_confirmed_context')
    if confirmed_context is not None:
        HumanConfirmedEntityContext.model_validate(confirmed_context).for_run(
            execution['manifest']['original_question'], run_id)
    calls = execution['calls']
    if len({c['call_id'] for c in calls}) != len(calls):
        raise ValueError('Duplicate execution call IDs')
    records, groups, collections, flags = [], [], [], []
    target_scopes = {}
    expression_scopes = {}
    steps = {s['step_id']: s for s in execution['steps']}
    paged = paged_collections(execution, pre_contract)
    verified = native_pages(execution)  # EditedCopyError on any step copy contradicting its raw call
    identities = {}
    for call in calls:
        if call['status'] != 'success' or 'raw_response' not in call:
            continue
        verified_page = verified.get(call['call_id'])
        native = verified_page['native'] if verified_page else None if call['call_id'] in verified else _native_rows(call)
        if native is None:
            continue
        pointer, rows, total = native
        pointers = [pointer] if rows is None else [f'{pointer}/{i}' for i in range(len(rows))]
        page = paged.get(call['call_id'])
        if verified_page:
            # Pair evidence / ChEMBL on-demand: rows, truncation and native identity re-derived from the raw page.
            # Records name their rows: a 26.12 evidence page keeps only requested-relation rows (not a prefix).
            page_identities = {r['json_pointer']: _native_identity(verified_page, r) for r in verified_page['records']}
            offsets = [int(p[len(pointer) + 1:]) if re.fullmatch(re.escape(pointer) + r'/(0|[1-9][0-9]*)', p) else -1
                       for p in page_identities]
            if (len(offsets) != len(verified_page['records']) or any(not 0 <= o < len(rows) for o in offsets)
                    or offsets != sorted(set(offsets))):
                raise ValueError(f'Verified page records differ from its native rows: {call["call_id"]}')
            pointers = list(page_identities)
            truncated = verified_page['truncated']
        elif page:
            # One page of a multi-call collection: rows past a bounded limit are not collection records.
            pointers = pointers if page[1] is None else pointers[:page[1]]
            truncated = not page[0]['complete_native_collection']
        else:
            truncated = (total is not None and total > len(pointers)) or bool(call['raw_response'].get('truncated'))
        warnings = ['Collection is truncated; unreturned records remain unknown.'] if truncated else []
        if steps[call['step_id']]['status'] != 'success':
            warnings.append('Other calls in this operation failed; this material is partial.')
        collection = dict(datasource_id=call['call_id'], source=call['source'],
                          total_evidence_count=total, fetched_evidence_count=len(pointers),
                          truncated=truncated, collection_warnings=warnings)
        collections.append(collection)
        selected = []
        for p in pointers:
            raw = resolve_json_pointer(call['raw_response'], p)
            if not isinstance(raw, dict):
                raise ValueError(f'Native record must be an object: {call["call_id"]}{p}')
            sid = str(uuid5(NAMESPACE_URL, f'{run_id}/{call["call_id"]}{p}'))
            if verified_page:
                # Native identity field only (activity_id 0 stays '0'); never a molecule ID standing in for it.
                identities[sid] = page_identities[p]
                native_id = identities[sid]['record_id']
            else:
                native_id = (raw.get('id') or raw.get('molecule_chembl_id') or
                             raw.get('protocolSection', {}).get('identificationModule', {}).get('nctId'))
            row = PreparedSourceRecord(
                snapshot_id=sid, source=call['source'], record_id=str(native_id) if native_id else None,
                source_run_id=run_id, datasource_id=call['call_id'], source_url=call['source_url'],
                retrieved_at=call['finished_at'], raw_record=deepcopy(raw),
                execution_origin={'run_id': run_id, 'call_id': call['call_id'], 'json_pointer': p},
            )
            selected.append(row)
            records.append(row)
            if call['source'] == 'open_targets':
                # Only native returned target IDs establish grouping, never a
                # gene symbol, LLM assertion or a ChEMBL complex component.
                target_id = ((raw.get('target') or {}).get('id') if pointer.startswith('/disease/')
                             else (call['raw_response'].get('target') or {}).get('id'))
                if target_id:
                    target_scopes[sid] = target_id
                    if 'baselineExpression' in (call['raw_response'].get('target') or {}):
                        expression_scopes[sid]=(target_id,raw.get('datasourceId'),raw.get('datatypeId'),raw.get('unit'))
        if not selected:
            continue
        variables = call['arguments'].get('variables', {})
        group_id = str(uuid5(NAMESPACE_URL, f'{run_id}/{call["call_id"]}/organization'))
        groups.append(EvidenceGroup(
            group_id=group_id, source=call['source'], datasource_id=call['call_id'],
            disease_id=variables.get('efoId', ''), target_id=variables.get('ensemblId', ''),
            drug_name_key=None, drug_name_variants=[], snapshot_ids=[r.snapshot_id for r in selected],
            context_snapshot_ids=[], record_count=len(selected),
            field_inventory=record_field_inventory(selected, set()), scalar_value_counts=record_scalar_counts(selected),
        ))
        for warning in warnings:
            flags.append({'snapshot_id': selected[0].snapshot_id, 'description': warning})
    # A source call is not necessarily a coherent organization packet: association,
    # drug and tractability calls for the SAME target must be visible together.
    original_groups = groups
    groups = []
    grouped = defaultdict(list)
    record_map = {r.snapshot_id: r for r in records}
    for group in original_groups:
        for sid in group.snapshot_ids:
            key = (('expression',*expression_scopes[sid]) if sid in expression_scopes else
                   ('target', target_scopes[sid]) if sid in target_scopes else ('call', group.datasource_id))
            grouped[key].append((record_map[sid], group))
    for key, entries in grouped.items():
        rows = [row for row, _ in entries]
        diseases = {g.disease_id for _, g in entries if g.disease_id}
        groups.append(EvidenceGroup(
            group_id=str(uuid5(NAMESPACE_URL, f'{run_id}/organization/{key}')),
            source=rows[0].source, datasource_id=key[1] if key[0] == 'call' else None,
            disease_id=next(iter(diseases)) if len(diseases) == 1 else '',
            target_id=key[1] if key[0] in {'target','expression'} else '',
            drug_name_key=None, drug_name_variants=[], snapshot_ids=[r.snapshot_id for r in rows],
            context_snapshot_ids=[], record_count=len(rows), field_inventory=record_field_inventory(rows, set()),
            scalar_value_counts=record_scalar_counts(rows),
        ))
    # The complete collection ledger is available to every group. In particular,
    # successful empty searches and failed calls are not silently converted to facts.
    ledger = [{k: deepcopy(c[k]) for k in ('call_id', 'step_id', 'source', 'tool', 'arguments',
               'source_url', 'status', 'error', 'origin_locators', 'followup_round') if k in c} for c in calls]
    preparation = EvidencePreparation(
        model_input_contract='references_v1',
        source_run_id=run_id, research_question=execution['manifest']['original_question'],
        query_context={'manifest': execution['manifest'], 'execution_status': execution['status'],
                       'followup_candidates': followup_catalog(execution),
                       'execution_calls': ledger, 'execution_steps': [
                           {k: s[k] for k in ('step_id', 'status', 'error') if k in s}
                           for s in execution['steps']]},
        source_records=records, source_collections=collections, groups=groups, model_inputs=[],
        source_field_claims=[], collection_review_flags=flags, supplemental_requests=[],
        limitations=[
            'Open Targets records sharing a native target ID are grouped together; other sources retain their call scope. Gaps remain group-local candidates, not global retrieval instructions.',
            'The original execution retains identity/mapping calls and every raw response. Native records here retain call ID and JSON Pointer.',
            'Source material and collection status do not establish scientific sufficiency, safety, efficacy or negative findings.',
            'No evidence pruning. Only source-grounded selected requests can run in one supplemental round; other gaps remain unresolved.',
        ],
    )
    if confirmed_context is not None:
        preparation.query_context['human_confirmed_context'] = deepcopy(confirmed_context)
        preparation.query_context['human_confirmed_entity_resolutions'] = [deepcopy(e)
            for step in execution['steps'] if step['status'] == 'success'
            for e in step.get('result', {}).get('entities', [])
            if 'human_scope' in e.get('resolution_evidence', {})]
    preparation.query_context['retrieval_subject_scopes']=[dict(step_id=s['step_id'],source_ref=p['source_ref'],
        subject_scope=p['subject_scope'], **({'search_scope': p['search_scope']} if 'search_scope' in p else {}))
        for s in execution['steps'] if s['status']=='success'
        for p in s.get('result',{}).get('source_material',[]) if 'subject_scope' in p]
    preparation.query_context['executed_filters']=_executed_filters(execution)
    preparation.query_context['native_target_scopes']=deepcopy(target_scopes)
    preparation.query_context['native_record_identities']=deepcopy(identities)
    preparation.query_context['uniprot_targets']=deepcopy(execution.get('uniprot_targets',[]))
    preparation.query_context['assessed_filters']=assessed_filters(execution, pre_contract)
    audits=selection_audit_ledger(execution)
    if audits:  # opt-in: only steps that stored selection_audit; none -> key absent, legacy copy and model input unchanged
        preparation.query_context['selection_audits']=audits
    preparation.query_context['baseline_expression_collections']=[c for s in execution['steps']
        if s['status']=='success' for c in s.get('result',{}).get('expression_collections',[])]
    preparation.query_context['relative_expression_rankings']=[dict(step_id=s['step_id'],result=s['result']['expression_ranking'])
        for s in execution['steps'] if s['status']=='success' and s.get('result',{}).get('expression_ranking') is not None]
    if clarification is not None:
        preparation.query_context['research_clarification']=deepcopy(clarification)
    preparation.query_context['execution_coverage'] = coverage_index(execution, records, groups, pre_contract)
    preparation.query_context['local_material_contract']='plan_scoped_v1'
    preparation.query_context['followup_candidates']=planned_candidates(execution)
    if model_inputs:
        preparation.model_inputs = [selection_input(preparation, g, preparation.research_question)[0] for g in groups
                                    if not python_expression_group(preparation,g)]
    verify_execution_preparation(preparation, execution, pre_contract)
    return preparation


_CONTEXT_INPUTS = ('manifest', 'execution_calls', 'native_target_scopes', 'executed_filters', 'assessed_filters',
                   'execution_coverage', 'uniprot_targets', 'human_confirmed_context', 'research_clarification',
                   'native_record_identities', 'selection_audits')


def verify_saved_preparation(saved, recomputed):
    """Saved preparation (raw JSON, the cited copy) must equal the recompute on every field Agent 2 reads or cites.

    Raw, not the parsed model: Pydantic coercion (int -> datetime, "2" -> 2, true -> 1) and dropped extra keys
    would hide a saved-file difference that references then cite.
    Omitted context key accepted only where the recompute lacks it or is empty (legacy shape, nothing hidden).
    Group context_snapshot_ids excluded: never an Agent 2 input; legacy organizers stored follow-up context there.
    """
    fresh = json.loads(recomputed.model_dump_json())
    def groups(p):
        return [{k: v for k, v in g.items() if k != 'context_snapshot_ids'} for g in p['groups']]
    for field, view in [('source_run_id', None), ('research_question', None), ('source_records', None),
                        ('source_collections', None), ('groups', groups)]:
        if field not in saved or not same_json(*(view(p) if view else p[field] for p in (saved, fresh))):
            raise ValueError(f'Agent 2 preparation {field} differs from source execution')
    copied, expected = saved.get('query_context', {}), fresh['query_context']
    for key in _CONTEXT_INPUTS:
        same = (key in expected and same_json(copied[key], expected[key])) if key in copied else not expected.get(key)
        if not same:
            raise ValueError(f'Agent 2 preparation query_context {key} differs from source execution')


def verify_execution_preparation(preparation, execution, pre_contract=False):
    """Verify copied values and provenance against the saved execution, not the LLM.

    Missing identity/version = mismatch. Execution-derived context copies (target map, executed/assessed filters, selection audit ledger,
    coverage) always compared, missing = empty: omitting a nonempty copy would silently drop it. Human context keys
    must be absent iff the execution lacks them (prepare_execution rule). Manifest, call ledger, collections and groups
    are not checked here (supplement deltas regroup); Agent2MaterialReader compares those against prepare_execution.
    """
    if not same_json(execution.get('schema_version'), '1.0'):
        raise ValueError('Expected a saved PlanExecutor report')
    if not same_json(preparation.source_run_id, execution.get('run_id')) or not execution.get('run_id'):
        raise ValueError('Execution run identity mismatch')
    for key in ('research_clarification', 'human_confirmed_context'):
        expected = execution.get(key)
        copied = preparation.query_context.get(key)
        if (key in preparation.query_context) != (expected is not None) or not same_json(copied, expected):
            raise ValueError(f'Saved {key} differs from source execution')
    calls={c['call_id']:c for c in execution['calls']};expected={}
    for record in preparation.source_records:
        call=calls.get(record.execution_origin['call_id'])
        if call is None:raise ValueError('Unknown source call in native target map')
        if call['source']!='open_targets':continue
        target=((record.raw_record.get('target') or {}).get('id') if record.execution_origin['json_pointer'].startswith('/disease/')
                else (call['raw_response'].get('target') or {}).get('id'))
        if target:expected[record.snapshot_id]=target
    if not same_json(preparation.query_context.get('native_target_scopes',{}),expected):
        raise ValueError('Native target scope map differs from source execution')
    if not same_json(preparation.query_context.get('executed_filters',[]),_executed_filters(execution)):raise ValueError('Selection ledger differs from execution')
    if not same_json(preparation.query_context.get('assessed_filters',[]),assessed_filters(execution, pre_contract)):
        raise ValueError('Filter assessment differs from source evaluation')
    if not same_json(preparation.query_context.get('selection_audits',[]),selection_audit_ledger(execution)):
        raise ValueError('Selection audit ledger differs from source recomputation')
    verified = native_pages(execution)
    expected = {}
    by_call = defaultdict(list)
    for record in preparation.source_records:
        by_call[record.execution_origin['call_id']].append(record)
    for ref, page in verified.items():
        rows = by_call.get(ref, [])
        # Failed / invalid page -> no record; a verified page -> exactly its validated rows, in order.
        wanted = [] if page is None else [r['json_pointer'] for r in page['records']]
        if [r.execution_origin['json_pointer'] for r in rows] != wanted:
            raise ValueError(f'Prepared records differ from the verified native page: {ref}')
        for record, row in zip(rows, page['records'] if page else []):
            expected[record.snapshot_id] = _native_identity(page, row)
            if record.record_id != row['record_id']:
                raise ValueError(f'Prepared record ID differs from the native identity field: {ref}')
    if not same_json(preparation.query_context.get('native_record_identities', {}), expected):
        raise ValueError('Native record identities differ from source execution')
    if not same_json(preparation.query_context.get('execution_coverage',[]), coverage_index(
            execution, preparation.source_records, preparation.groups, pre_contract)):
        raise ValueError('Coverage index differs from original native execution scope')
    calls = {c['call_id']: c for c in execution['calls']}
    for record in preparation.source_records:
        origin = record.execution_origin or {}
        call = calls.get(origin.get('call_id'))
        if not call or call['status'] != 'success' or not same_json(origin.get('run_id'), execution['run_id']):
            raise ValueError('Record has no successful original source call')
        native = resolve_json_pointer(call['raw_response'], origin['json_pointer'])
        if (not same_json(native, record.raw_record) or call['source'] != record.source or call['source_url'] != record.source_url
                or not same_json(record.source_run_id, execution['run_id']) or record.datasource_id != call['call_id']
                or record.retrieved_at != datetime.fromisoformat(call['finished_at'])):
            raise ValueError('Prepared material differs from original source response or provenance')
    return {'status': 'passed', 'checked_records': len(preparation.source_records)}



def material_delivery_metadata(run_id, execution_path, preparation_path, record_count):
    """Delivery metadata of one (execution, preparation) pair: producer, pointers into the preparation, scope.
    Layout 1.1 keeps no delivery copy -> Agent2MaterialReader builds its view's delivery with this."""
    return dict(
        producer='python', source_run_id=run_id,
        preparation_file=str(Path(preparation_path).resolve()),
        source_records_pointer='/source_records',
        source_context_pointer='/query_context',
        source_collections_pointer='/source_collections',
        source_record_count=record_count,
        execution_file=str(Path(execution_path).resolve()) if execution_path else None,
        scope='All saved Plan execution and authorized follow-up material; Organizer selections do not filter this delivery. Native subject, filter, background and collection states retain their recorded scope; no scientific acceptance is implied.')


def native_material_delivery(preparation, prepared_path, execution_path=None):
    """Deliver the complete saved source ledger, independent of model choices."""
    metadata = material_delivery_metadata(preparation.source_run_id, execution_path, prepared_path,
                                          len(preparation.source_records))
    identity = {k: metadata.pop(k) for k in ('producer', 'source_run_id')}  # saved key order as before
    return dict(identity, basic_records=basic_record_inventory(preparation),
                basic_record_group_scopes={g.group_id:group_selection_scope(preparation,g) for g in preparation.groups},
                **metadata)


class _LegacyFiles:
    """Legacy in-place layout beside output_path: bare-file organize (organize-evidence --execution --output,
    execute-plan --output --organize; Q2 b) and retries of legacy runs (finish_followup). Absolute links; the report
    carries the material_delivery copy the legacy pair rule reads. Hard stops at each write pinned by
    tests/test_interrupt_matrix (seeded from legacy fixtures)."""
    schema_version = LegacyOrganizationReport.CURRENT
    directory = None  # links absolute (or as a legacy writer recorded them)

    def __init__(self, output_path, execution_path=None):
        self.output_path, self.base_execution = Path(output_path), execution_path

    def source_execution(self):
        return str(Path(self.base_execution).resolve()) if self.base_execution else None

    def write_preparation(self, suffix, preparation):
        path = self.output_path.with_suffix(suffix)
        write_text(path, preparation.model_dump_json(indent=2))
        return str(path.resolve())

    def write_execution(self, suffix, execution):
        path = self.output_path.with_suffix(suffix)
        save_execution(execution, path)
        return str(path.resolve())

    def pair(self, report, execution_link, preparation_link, preparation):
        report['material_delivery'] = native_material_delivery(preparation, preparation_link, execution_link)

    def followup_execution(self, report, link):
        if report.get('material_delivery'):  # delivery names the new execution before its preparation exists
            report['material_delivery']['execution_file'] = link

    def begin_followup(self, report):
        upgrade_organization(report)  # a retry on a pre-1.0 checkpoint: current if it validates, else stays legacy

    def save(self, report):
        save_organization(report, self.output_path)

    def final_preparation(self, report):
        return EvidencePreparation.model_validate_json(
            Path(report['material_delivery']['preparation_file']).read_text(encoding='utf-8'))

    def finish(self, execution, report):
        pass  # run_query writes summary and answer


class _RunAttempt:
    """Organizer attempt r of a layout 1.1 run: family `organization.<r>*`; preparations, follow-up execution and
    answer sealed; `organization.<r>.json` checkpointed (named working) until the final commit seals it. Links bare
    names. Pair switch (Q4 b): a run with no committed preparation commits each pair as written (initial run); else the
    pair switches at the attempt's end -- final commit, or a caught error -> a hard stop leaves the previous pair."""
    schema_version = OrganizationReport.CURRENT

    def __init__(self, run, execution, run_started=None):
        manifest = run.manifest
        self.run, self.base_execution, self.attempt = run, execution, run.next_attempt()
        self.run_started = run_started  # perf_counter at run start -> each commit sets the run's elapsed_seconds
        self.name = f'organization.{self.attempt}.json'
        self.per_phase = manifest.material is None or manifest.material.preparation is None
        self.pending = None  # (execution, preparation name, preparation or None = read from the run) of this attempt
        self.report, self.due, self.started = None, True, perf_counter()  # due: attempt start commit at first save

    @property
    def directory(self):
        return self.run.directory

    def source_execution(self):
        return self.base_execution

    def _family(self, suffix):
        return f'organization.{self.attempt}{suffix}'

    def write_preparation(self, suffix, preparation):
        name = self._family(suffix)
        self.run.seal(name, preparation.model_dump_json(indent=2))
        return name

    def write_execution(self, suffix, execution):
        name = self._family(suffix)
        self.run.seal(name, execution_text(execution))
        return name

    def pair(self, report, execution, preparation_name, preparation):
        self.pending, self.report = (execution, preparation_name, preparation), report
        self.due = self.due or self.per_phase

    def followup_execution(self, report, link):
        pass  # the pair switches only with its preparation

    def begin_followup(self, report):
        pass

    def save(self, report):
        self.report = report
        self.run.ckpt(self.name, organization_text(report))
        if self.due:
            self._commit(material=self.per_phase)

    def final_preparation(self, report):
        _, name, preparation = self.pending
        if preparation is not None:
            return preparation
        return EvidencePreparation.model_validate_json(self.run.path(name).read_text(encoding='utf-8'))

    def finish(self, execution, report):
        answer = None
        if report.get('assessed_filters'):
            answer = self._family('.answer.md')
            self.run.seal(answer, filter_answer(execution, report, self.base_execution))
        self._commit(material=True, final=True, answer=answer)

    def _commit(self, *, material, final=False, answer=None):
        document, report = self.run.manifest.document(), self.report
        stage = dict(status=report['status'], attempt=self.attempt, groups=len(report['groups']))
        if final:
            stage['elapsed_seconds'] = round(perf_counter() - self.started, 3)
        if self.run_started is not None:  # in this commit: a later bookkeeping commit could fail after the success
            document['elapsed_seconds'] = round(perf_counter() - self.run_started, 3)
        if report.get('followup', {}).get('status'):
            stage['followup_status'] = report['followup']['status']
        document['stages']['organization'] = stage
        if material and self.pending is not None:
            document['material'] = dict(execution=self.pending[0], preparation=self.pending[1])
        if final:
            document['working'].pop('organization', None)
            document['files'].pop('answer', None)
            document['files'].update(organization=self.name, **({'answer': answer} if answer else {}))
            document['status'] = report['status']
        else:
            document['working']['organization'] = self.name
            document['status'] = 'running'
        self.run.commit(document)
        self.due = False

    def run_attempt(self, step):
        """step(); a caught error first commits this attempt's latest complete pair (Q4 b), then propagates."""
        try:
            return step()
        except Exception as exc:
            committed = self.run.manifest.material
            pair = None if self.pending is None else dict(execution=self.pending[0], preparation=self.pending[1])
            if pair is not None and (committed is None or committed.model_dump() != pair):
                try:
                    self._commit(material=True)
                except Exception as commit_error:
                    exc.add_note(f'Committing the attempt pair after this error failed too: {commit_error!r}')
            raise


def _organize(execution, client, store, followup):
    """One organizer pass over every prepared group, then the bounded follow-up; persistence by `store`."""
    preparation = prepare_execution(execution)
    prepared = store.write_preparation('.preparation.json', preparation)
    report = _first_pass_report(execution, preparation, prepared, store)
    store.save(report)
    for group in preparation.groups:
        result = run_prepared_group(preparation, group.group_id, client)
        verification = verify_evidence_result(preparation, result)
        report['groups'].append({'group_id': group.group_id, 'result': result, 'verification': verification})
        store.save(report)
    report['status'] = _first_pass_status(execution, report['groups'])
    store.save(report)  # Persist the first accepted/failed pass before any supplemental work.
    return _complete(execution, followup(report), store, preparation)


def _first_pass_report(execution, preparation, prepared, store):
    """Attempt report before its organizer pass (no groups yet): source state of the base pair (base execution,
    `prepared` = its preparation's link), which `store` makes the attempt's pending pair."""
    report = {'schema_version': store.schema_version, 'source_run_id': execution['run_id'], 'status': 'running',
              'source_execution_file': store.source_execution(),
              'research_question': preparation.research_question,
              'prepared_input_file': prepared,
              'source_integrity': verify_execution_preparation(preparation, execution),
              'execution_status': execution['status'], 'groups': [],
              'source_collections': preparation.source_collections,
              'execution_calls': preparation.query_context['execution_calls'],
              'execution_coverage': preparation.query_context['execution_coverage'],
              'limitations': preparation.limitations}
    store.pair(report, store.base_execution, prepared, preparation)
    report['target_selection_results']=deepcopy(preparation.query_context.get('executed_filters',[]))
    report['target_identity_inventory']=deepcopy(execution.get('uniprot_targets',[]))
    report['assessed_filters']=deepcopy(preparation.query_context.get('assessed_filters',[]))
    report['plan_material_status']=plan_status(execution,preparation)
    report['material_requirements']={g.group_id:required_fields(preparation,g) for g in preparation.groups}
    return report


def _first_pass_status(execution, groups):
    """Report status after the organizer pass, before the follow-up (which only lowers it or lifts no_material)."""
    all_valid = all(g['result']['status'] == 'references_validated' and g['verification']['status'] != 'failed'
                    for g in groups)
    return ('no_material' if not groups else
            'references_validated' if all_valid and execution['status'] == 'completed' else 'incomplete')


def _complete(execution, report, store, first_pass):
    """first_pass: the base execution's preparation, i.e. the pair `report['groups']` were organized from."""
    report['gap_availability'] = gap_availability_report(store.final_preparation(report), report, store.directory)
    comparisons = plan_comparisons(execution, first_pass, report)
    if comparisons:  # only explicit Plan compare_evidence_types steps; key absent otherwise (unchanged reports)
        report['target_comparisons'] = comparisons
    store.save(report)
    store.finish(execution, report)
    return report


def deliver_material(run, execution, started):
    """Publish verified native records before dispatch. A failed second write leaves the base pair readable."""
    if execution['run_id'] != run.manifest.run_id:
        raise ValueError('Delivery execution belongs to a different run')
    base = prepare_execution(execution, model_inputs=False)
    ledger = plan_status(execution, base)
    groups = [dict(group_id=g.group_id) for g in base.groups]
    dispatch = plan_followup_report(execution, dict(groups=groups, source_run_id=execution['run_id']), base)
    pending = any(g['_planned_flags'] for g in dispatch['groups'])

    def publish(current, prepared, source, name, followup, final):
        run.seal(name, prepared.model_dump_json(indent=2))
        doc = run.manifest.document()
        doc['material'] = dict(execution=source, preparation=name)
        count = len(prepared.source_records)
        doc['delivery'].update(status='ready' if count else 'empty', record_count=count,
                               plan_material_status=plan_status(current, prepared), followup=followup)
        doc['status'] = 'running'
        if final:
            doc['status'] = ('incomplete' if current['status'] != 'completed' else
                             'completed' if count else 'no_material')
            filters = prepared.query_context['assessed_filters']
            if filters:
                run.seal('answer.md', filter_answer(current, dict(status=doc['status'], assessed_filters=filters), source))
                doc['files']['answer'] = 'answer.md'
        doc['elapsed_seconds'] = round(perf_counter() - started, 3)
        run.commit(doc)

    followup = dict(status='pending' if pending else 'not_needed', network_calls=0,
                    requests=[], plan_gaps=plan_gap_followup(ledger, []))
    publish(execution, base, run.manifest.files.execution, 'preparation.json', followup, not pending)
    if pending:
        augmented, requests = execute_followups(execution, dispatch)
        prepared = prepare_execution(augmented, model_inputs=False)
        followup.update(status='one_round_finished', requests=requests,
                        network_calls=len(augmented['calls']) - len(execution['calls']),
                        plan_gaps=plan_gap_followup(ledger, requests) + plan_lookup_gaps(augmented))
        run.seal('followup.execution.json', execution_text(augmented))
        publish(augmented, prepared, 'followup.execution.json', 'followup.preparation.json', followup, True)


def _appendix(run, execution, name, client, started):
    """Analyze the base Plan once without changing material, dispatching again or changing delivery status."""
    store = _RunAttempt(run, name, started)
    preparation = prepare_execution(execution, model_inputs=False)
    link = store.write_preparation('.preparation.json', preparation)
    report = _first_pass_report(execution, preparation, link, store)
    for group in preparation.groups:
        try:
            result = run_prepared_group(preparation, group.group_id, client)
            verification = verify_evidence_result(preparation, result)
        except Exception as exc:
            result = dict(source_run_id=execution['run_id'], group_id=group.group_id,
                          status='organizer_error', error=error_record(exc))
            verification = dict(status='failed', automated_checks=[])
        report['groups'].append(dict(group_id=group.group_id, result=result, verification=verification))
    report['status'] = _first_pass_status(execution, report['groups'])
    report['followup'] = run.manifest.delivery.followup
    try:
        comparisons = plan_comparisons(execution, preparation, report)
    except Exception as exc:
        comparisons = [dict(step_id=step['step_id'], status='not_run', error=error_record(exc))
                       for step in plan_comparison_steps(execution)]
    if comparisons:
        report['target_comparisons'] = comparisons
        if any(c['status'] != 'compared' for c in comparisons):
            report['status'] = 'incomplete'
    run.seal(store.name, organization_text(report))
    doc = run.manifest.document()
    doc['files']['organization'] = store.name
    doc['stages']['organization'] = dict(status=report['status'], attempt=store.attempt,
        groups=len(report['groups']), elapsed_seconds=round(perf_counter() - store.started, 3))
    if started is not None:
        doc['elapsed_seconds'] = round(perf_counter() - started, 3)
    run.commit(doc)
    return report


def organize_execution(execution, client, output_path=None, *, execution_path=None, run_started=None):
    """Prepare, organize all material groups once each, verify and save progress.

    organize_execution(run, client, run_started=t0): layout 1.1 run (run_layout.RunDirectory) -> new attempt on the
    manifest's base execution; run_started (perf_counter at run start) -> its commits also set the run's elapsed_seconds.
    organize_execution(execution, client, output_path, execution_path=...): legacy files beside output_path (bare-file
    commands, Q2 b). First parameter keeps its legacy name `execution` -> keyword callers still work."""
    if isinstance(execution, RunDirectory):
        if output_path is not None or execution_path is not None:
            raise TypeError('A layout 1.1 run names its own files: organize_execution(run, client)')
        run = execution
        execution, name = _base_execution(run)
        if run.manifest.delivery and run.manifest.delivery.status:
            return _appendix(run, execution, name, client, run_started)
        store = _RunAttempt(run, name, run_started)
        return store.run_attempt(lambda: _organize(
            execution, client, store, lambda report: _finish_followup(execution, report, client, store)))
    if output_path is None or run_started is not None:
        raise TypeError('organize_execution(execution, client, output_path): output path required, no run_started')
    output_path = Path(output_path)
    output_files = {output_path.resolve()} | {output_path.with_suffix(s).resolve() for s in
                    ('.preparation.json', '.followup.execution.json', '.followup.preparation.json')}
    if execution_path and Path(execution_path).resolve() in output_files:
        raise ValueError('Organization outputs must not overwrite the source execution')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return _organize(execution, client, _LegacyFiles(output_path, execution_path),
                     lambda report: finish_followup(execution, report, client, output_path))


def _base_execution(run):
    manifest = run.manifest
    if manifest is None or manifest.files.execution is None:
        raise ValueError(f'{run.directory}: run manifest names no base execution to organize')
    execution = load_execution(run.path(manifest.files.execution)).document()
    if execution['run_id'] != manifest.run_id:
        raise ValueError('Run base execution belongs to a different run')
    return execution, manifest.files.execution


# First-pass report keys: what a resumed attempt copies from the interrupted one (finish_followup rewrites the rest).
_FOLLOWUP_KEYS = frozenset({'initial_coverage_decisions', 'followup', 'supplements', 'planned_material_gaps',
                            'gap_availability', 'resumed_from', 'target_comparisons'})


def resume_organization(run, client):
    """Layout 1.1 follow-up retry: the committed working attempt p whose first pass completed is continued by a new
    attempt r = p's first-pass report + resumed_from p, then the follow-up part; p is never written again. The pair
    stays the committed one until r ends (Q4 b). An attempt whose first pass did not finish -> re-organize. A converted
    legacy run with no attempt yet continues its legacy checkpoint instead (_resume_legacy)."""
    manifest = run.manifest
    working = manifest.working.organization if manifest is not None else None
    if working is None and manifest is not None and manifest.files.converted_from \
            and manifest.stages.organization is None:
        return _resume_legacy(run, client)
    if working is None or not sealed_run_file(run.path(working)):
        raise ValueError(f'{run.directory}: no organizer attempt to resume; re-organize with organize_execution(run, '
                         'client)')
    previous = load_organization_attempt(run.path(working))
    if previous.status == 'running':
        raise ValueError(f'{working}: first pass incomplete, nothing to resume; re-organize with '
                         'organize_execution(run, client)')
    execution, name = _base_execution(run)
    report = {k: v for k, v in previous.document().items() if k not in _FOLLOWUP_KEYS}
    first_pass = _check_resumed_pair(run, working, report, execution, name)  # before anything of it can become material
    report['status'] = _first_pass_status(execution, report['groups'])  # p's copy may hold its follow-up status
    report['resumed_from'] = working
    store = _RunAttempt(run, name)
    store.pending = (name, report['prepared_input_file'], None)
    store.save(report)  # org.r + attempt start commit (working.organization = org.r)
    return store.run_attempt(lambda: _complete(
        execution, _finish_followup(execution, report, client, store), store, first_pass))


def _check_resumed_pair(run, working, report, execution, name):
    """The working attempt's base pair = (base execution, p's own first-pass preparation), the preparation byte-equal to
    its recompute bar generated_at, and its copied groups hold against it (reverify_first_pass). The checkpoint is a
    working file (ckpt) -> its links and groups are unchecked until here; a wrong link committed as material by a caught
    error would replace the committed pair Agent 2 reads."""
    validate_organization_run(execution, report)
    prepared = report.get('prepared_input_file')
    origin = _first_pass_attempt(run, working)
    expected = None if origin is None else origin.removesuffix('.json') + '.preparation.json'
    saved = None
    if (report.get('source_execution_file'), prepared) == (name, expected) and sealed_run_file(run.path(prepared)):
        saved = json.loads(run.path(prepared).read_text(encoding='utf-8'))
        saved.pop('generated_at', None)
    preparation = prepare_execution(execution)
    fresh = json.loads(preparation.model_dump_json())
    fresh.pop('generated_at', None)
    if saved is None or not same_json(saved, fresh):
        raise ValueError(f'{working}: its preparation link is not the base-execution pair it was organized from; '
                         're-organize with organize_execution(run, client)')
    try:  # byte-equal preparation != groups organized from it: the copied first pass must hold too (same rule as legacy)
        reverify_first_pass(preparation, report.get('groups') or [])
    except ValueError as error:
        raise ValueError(f'{working}: {error}; re-organize with organize_execution(run, client)') from error
    return preparation


def _first_pass_attempt(run, working):
    """Attempt that sealed the first-pass preparation `working` links: a resumed attempt copies its predecessor's first
    pass, link included, and names it in resumed_from -> follow resumed_from while it names an attempt; the attempt
    without one, or resumed from a legacy checkpoint (_resume_legacy: seals its own; told apart by content, not
    name), is it. Cycle or missing file -> None (refused)."""
    name, seen = working, set()
    while name not in seen and sealed_run_file(run.path(name)):
        seen.add(name)
        previous = load_organization_attempt(run.path(name)).resumed_from
        if previous is None:
            return name
        if not sealed_run_file(run.path(previous)):
            return None
        raw = json.loads(run.path(previous).read_bytes().decode('utf-8'))
        if not (isinstance(raw, dict) and raw.get('schema_version') == OrganizationReport.CURRENT):
            return name  # a legacy checkpoint by content, whatever its name (organization.9.json included)
        name = previous
    return None


def legacy_organization_first_pass(document):
    """Legacy organization checkpoint (unversioned / 1.0 `organization.json`) -> the first pass a layout 1.1 attempt
    continues: its organizer groups. Dropped: links and material_delivery (the attempt seals its own preparation and
    names its own pair), every other key (recomputed from the base execution) and the follow-up part (rerun). Refused
    -> re-organize: the `initial_*` generation (pre-1.0 re-organization report), a first pass not finished, no groups."""
    prior = sorted(LegacyOrganizationReport.PRIOR_ONLY & document.keys())
    if prior:
        raise ValueError(f'Legacy organization checkpoint of the {prior} generation cannot be resumed; re-organize with '
                         'organize_execution(run, client)')
    if document.get('status') in (None, 'running') or not isinstance(document.get('groups'), list):
        raise ValueError('Legacy organization checkpoint has no finished first pass to resume; re-organize with '
                         'organize_execution(run, client)')
    return {'groups': deepcopy(document['groups'])}


def reverify_first_pass(preparation, groups):
    """Copied first-pass groups must hold against `preparation` as a fresh organizer pass checks its own: one group per
    prepared group, in its order (as _organize appends them), result naming its group; each saved verification equal,
    bar generated_at, to verify_evidence_result over that result now (re-parses the saved response under its saved
    contract, rebuilds the references from `preparation`, compares them with structured_output). Anything else ->
    ValueError: a result is never dropped, rewritten or re-verified in place."""
    expected = [g.group_id for g in preparation.groups]
    if [g.get('group_id') if isinstance(g, dict) and isinstance(g.get('result'), dict)
            and g['result'].get('group_id') == g.get('group_id') else None for g in groups] != expected:
        raise ValueError(f'first-pass groups do not correspond to the prepared groups {expected}')
    for group in groups:
        fresh, saved = (dict(v, generated_at=None) for v in (verify_evidence_result(preparation, group['result']),
                                                             group.get('verification') or {}))
        if not same_json(fresh, saved):
            raise ValueError(f'group {group["group_id"]} does not hold against the recomputed preparation')


def _resume_legacy(run, client):
    """Converted legacy run, no attempt yet: new attempt r continues the legacy checkpoint the legacy pair rule reads
    (stage_artifacts.legacy_checkpoint) through legacy_organization_first_pass, after checking its groups were
    organized from the base execution's material: its source execution, if recorded, is the base; its preparation
    equals the recompute on every field Agent 2 reads (records, collections, groups, context; the organizer prompt in
    model_inputs is code of its day, not material), and every copied group holds against that recompute
    (reverify_first_pass). r seals the recompute as its own first-pass preparation and names the checkpoint in
    resumed_from; the checkpoint is never written. Pair switch as resume_organization. Any refusal: nothing written."""
    try:
        name, document, source, prepared = legacy_checkpoint(run.path(run.manifest.files.converted_from))
    except ValueError as exc:
        raise ValueError(f'{run.directory}: no legacy organization checkpoint to resume ({exc}); re-organize with '
                         'organize_execution(run, client)') from exc
    first_pass = legacy_organization_first_pass(document)
    execution, base = _base_execution(run)
    preparation = prepare_execution(execution)
    try:
        if not (prepared and sealed_run_file(run.path(prepared)) and source in (None, base)):
            raise ValueError('no first-pass preparation of the base execution recorded')
        verify_saved_preparation(json.loads(run.path(prepared).read_text(encoding='utf-8')), preparation)
        reverify_first_pass(preparation, first_pass['groups'])
        validate_organization_run(execution, dict(source_run_id=document.get('source_run_id'), **first_pass))
    except ValueError as exc:
        raise ValueError(f'{name}: its groups were not organized from the base execution\'s material ({exc}); '
                         're-organize with organize_execution(run, client)') from exc
    store = _RunAttempt(run, base)
    report = _first_pass_report(execution, preparation, store.write_preparation('.preparation.json', preparation),
                                store)
    report['groups'] = first_pass['groups']
    report['status'] = _first_pass_status(execution, report['groups'])
    report['resumed_from'] = name
    store.save(report)  # org.r + attempt start commit (working.organization = org.r)
    return store.run_attempt(lambda: _complete(
        execution, _finish_followup(execution, report, client, store), store, preparation))


def finish_followup(execution, report, client, output_path):
    """Legacy layout: one bounded follow-up pass on the report saved at output_path (also the retry API of legacy
    runs)."""
    return _finish_followup(execution, report, client, _LegacyFiles(output_path))


def _finish_followup(execution, report, client, store):
    """One bounded pass; append verified new-material packets, never replace groups."""
    validate_organization_run(execution, report)
    store.begin_followup(report)
    if report.get('followup', {}).get('status') == 'one_round_finished':
        return report
    original_preparation = prepare_execution(execution)
    coverage = original_preparation.query_context['execution_coverage']
    original_groups = {g.group_id: g for g in original_preparation.groups}
    planned=local_enabled(original_preparation)
    dispatch=plan_followup_report(execution,report,original_preparation) if planned else report
    if planned:
        report['planned_material_gaps']={g['group_id']:deepcopy(g.get('_planned_flags',[])) for g in dispatch['groups']}
        report['material_requirements']={g.group_id:required_fields(original_preparation,g) for g in original_preparation.groups}
    report['initial_coverage_decisions'] = []
    reuse_requests = []
    non_actionable={}
    for g in dispatch['groups']:
        if planned:continue  # Plan dispatch already has exact Python-grounded requests.
        if g['result']['status'] != 'references_validated' or g['verification']['status'] == 'failed':
            continue
        for i, flag in enumerate((g['result'].get('structured_output') or {}).get('review_flags', [])):
            decision = reconcile_gap(flag, coverage, original_groups[g['group_id']], original_preparation.source_records)
            if already_assessed_filter_input(group_assessed_result(original_preparation,original_groups[g['group_id']]),decision):
                decision['disposition']='filter_input_already_evaluated'
                non_actionable[g['group_id'],i]='Typed source field is present in the evaluated retrieved collection; zero matches or its truncation alone is not an executable missing-material request.'
            report['initial_coverage_decisions'].append(dict(group_id=g['group_id'], flag_index=i, **decision))
            if (g['group_id'],i) in non_actionable:continue
            ids = sorted({sid for ref in decision['references'] for sid in ref['reuse_snapshot_ids']})
            if ids:
                reuse_requests.append(dict(tool='reuse_coverage_material', status='already_collected',
                    source_run_id=execution['run_id'],
                    result_snapshot_ids=ids, coverage_decision=decision,
                    origin_flags=[dict(group_id=g['group_id'], flag_index=i)]))
    augmented, requests = execute_followups(execution, dispatch,non_actionable_flags=non_actionable)
    # A typed cache reuse replaces the unmapped dispatch for the SAME original flag.
    reused = {(o['group_id'], o['flag_index']) for r in reuse_requests for o in r['origin_flags']}
    requests = [r for r in requests if not (r['status'] == 'unmapped' and
                any((o['group_id'], o['flag_index']) in reused for o in r['origin_flags']))] + reuse_requests
    report['followup'] = {'round_limit': 1, 'requests': requests,
                          'mode': 'append_only', 'reorganized_groups': [],
                          'failed_supplements': [],
                          'network_calls': len(augmented['calls']) - len(execution['calls'])}
    if planned:
        report['followup']['plan_gaps'] = (plan_gap_followup(plan_status(execution, original_preparation), requests)
                                           + plan_lookup_gaps(augmented))
    report['supplements'] = []
    if not requests or all(r['status']=='not_required' for r in requests):
        report['followup']['status'] = 'not_needed' if report['status'] == 'references_validated' else 'not_determined'
        return report
    augmented_link = store.write_execution('.followup.execution.json', augmented)
    report['followup']['execution_file'] = augmented_link
    store.followup_execution(report, augmented_link)
    store.save(report)
    preparation = prepare_execution(augmented)
    report['followup']['source_integrity'] = verify_execution_preparation(preparation, augmented)
    # Each supplement has its own catalog and saved preparation. E1 in a new
    # packet must never change what E1 meant in a previously accepted packet.
    packets = {}
    for request in requests:
        if request['status'] not in {'success', 'already_collected'}:
            continue
        ids = (request['result_snapshot_ids'] if request['tool'] == 'reuse_coverage_material' else
               matching_records(request, preparation.source_records))
        request['result_snapshot_ids'] = ids
        for origin in request['origin_flags']:
            group = original_groups.get(origin['group_id'])
            additional = set(ids) - (set(group.snapshot_ids + group.context_snapshot_ids) if group else set())
            for native in preparation.groups:
                selected = sorted(additional.intersection(native.snapshot_ids))
                if not selected:
                    continue
                key = (native.group_id, tuple(selected))
                packet = packets.setdefault(key, dict(native=native, ids=selected, origin_flags=[]))
                if origin not in packet['origin_flags']:
                    packet['origin_flags'].append(deepcopy(origin))
    final_link = store.write_preparation('.followup.preparation.json', preparation)
    report['followup']['prepared_input_file'] = final_link
    store.pair(report, augmented_link, final_link, preparation)
    # The complete source ledger is deliverable even if supplemental organization fails.
    store.save(report)
    original_results = {g['group_id']: g for g in report['groups']}
    for number, packet in enumerate(packets.values(), 1):
        delta = _supplement_preparation(preparation, augmented, packet, original_results)
        delta_link = store.write_preparation(f'.supplement.{number}.preparation.json', delta)
        group_id = delta.groups[0].group_id
        try:
            result = run_prepared_group(delta, group_id, client)
            verification = verify_evidence_result(delta, result)
        except Exception as exc:
            result = dict(source_run_id=execution['run_id'], group_id=group_id,
                          status='supplement_error', error=error_record(exc))
            verification = dict(status='failed', automated_checks=[])
        supplement = dict(group_id=group_id, origin_flags=packet['origin_flags'],
                          prepared_input_file=delta_link, result=result,
                          material_requirements=required_fields(delta,delta.groups[0]),
                          verification=verification, gap_resolution='not_assessed',
                          comparison_with_original='not_assessed')
        accepted = result['status'] == 'references_validated' and verification['status'] != 'failed'
        if accepted:
            report['supplements'].append(supplement)
        else:
            report['followup']['failed_supplements'].append(supplement)
        store.save(report)
    report['followup']['status'] = 'one_round_finished'
    report['followup']['remaining_flags'] = [
        {'group_id': g['group_id'], 'flag_index': i, 'flag': flag,
         'disposition': 'not_assessed'} for g in report['groups'] + report['supplements']
        for i, flag in enumerate((g['result'].get('structured_output') or {}).get('review_flags', []))]
    if any(r['status'] == 'error' for r in requests) or any(
            g['result']['status'] != 'references_validated' or g['verification']['status'] == 'failed'
            for g in report['groups']) or report['followup']['failed_supplements']:
        report['status'] = 'incomplete'
    elif report['status']=='no_material' and report['supplements']:
        report['status']='references_validated'
    # Fetch success is never called scientific gap resolution. Preserve the new flags.
    return report


def _supplement_preparation(preparation, execution, packet, originals):
    """Isolate only material not already visible in each originating group."""
    delta = preparation.model_copy(deep=True)
    ids = set(packet['ids'])
    record_map = {r.snapshot_id: r for r in delta.source_records}
    rows = [record_map[sid] for sid in packet['ids']]
    native = packet['native']
    group = native.model_copy(update=dict(
        group_id=str(uuid5(NAMESPACE_URL, f'{native.group_id}/supplement/{sorted(ids)}')),
        snapshot_ids=packet['ids'], context_snapshot_ids=[], record_count=len(rows),
        field_inventory=record_field_inventory(rows, set()), scalar_value_counts=record_scalar_counts(rows)))
    # Retain the complete local source ledger for collection-count verification.
    # selection_input sends only this group's selected rows, never the old rows.
    delta.groups = [group]
    delta.query_context['execution_coverage'] = coverage_index(execution, delta.source_records, [group])
    delta.query_context['supplement_origins'] = [{**origin,'missing_material':origin.get('missing_material') or
        originals[origin['group_id']]['result']['structured_output']['review_flags'][origin['flag_index']]['missing_material']}
        for origin in packet['origin_flags']]
    delta.model_inputs = [selection_input(delta, group, delta.research_question)[0]]
    verify_execution_preparation(delta, execution)
    return delta

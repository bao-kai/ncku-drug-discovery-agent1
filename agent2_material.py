"""Read scoped, source-checked Agent 1 materials locally; never retrieve evidence."""
from copy import deepcopy
import json
from pathlib import Path

from evidence_models import EvidencePreparation, resolve_json_pointer
from evidence_selection import group_selection_scope
from execution_coverage import collection_contract_recorded, paged_collections
from execution_organization import material_delivery_metadata, prepare_execution, verify_saved_preparation
from run_records import same_json
from stage_artifacts import RunManifest, load_linked_run
from local_material import basic_record_inventory, plan_lookup_gaps, plan_status


# material_delivery_metadata keys, kept from a legacy saved delivery; other saved fields are unverified, never forwarded.
_DELIVERY_METADATA = ('producer', 'source_run_id', 'preparation_file', 'execution_file', 'source_records_pointer',
                      'source_context_pointer', 'source_collections_pointer', 'source_record_count', 'scope')
# query_context keys Agent 2 reads (directly or via inventory / group scope / Plan status / identities).
class Agent2MaterialReader:
    """The full ledger stays local. A selection is not a scientific qualification.

    Trust root = saved execution named by the delivery. Agent 2 reads only prepare_execution(execution);
    the saved preparation is the cited copy and must equal that recompute on every field Agent 2 reads.
    organization.json is unverified Organizer output: used only to locate the delivery, never as content.
    """

    def __init__(self, summary_path):
        # Entry point: versions, run ids, question, context and effective (execution, preparation) pair checked there.
        run = load_linked_run(summary_path)
        self.summary_path = run.summary_path
        self.summary = run.summary.document()
        self.run_id = run.summary.run_id
        self.organization_path = run.organization_path  # Located only; no organization value is read as content.
        self.delivery = deepcopy(run.material_delivery)
        saved_index = self.delivery.get('basic_records')  # Checked against the preparation below, then dropped.
        self.delivery = {k: deepcopy(v) for k, v in self.delivery.items() if k in _DELIVERY_METADATA}
        execution_path = run.execution_path
        self.execution = run.execution
        self.question = (self.execution.get('manifest') or {}).get('original_question', '')
        self.preparation = None
        self.records = {}
        self.index = []
        self.group_scopes = {}
        self.plan_material_status = []
        self.data_releases = {}
        prepared_path = run.preparation_path
        if prepared_path is None:
            return  # Only a missing link is a source-only partial: it retains its entry and is not analysis-ready.
        if not self.execution:
            raise ValueError('Native preparation requires its saved source execution')
        saved = run.preparation  # load_linked_run's one read of the cited copy; checked below against the recompute
        EvidencePreparation.model_validate(saved)  # Shape only; values are compared raw below.
        # Recomputed, not read: same function the Organizer writes with. A saved-copy edit cannot reach Agent 2.
        self.preparation = prepare_execution(self.execution, model_inputs=False)
        try:
            verify_saved_preparation(saved, self.preparation)
        except ValueError as strict:
            # Execution written before the Plan collection contract: its copy may be the then-writer's output. One exact
            # legacy recompute, verified and served as is; any other difference keeps the current error.
            if collection_contract_recorded(self.execution):
                raise
            try:
                legacy = prepare_execution(self.execution, pre_contract=True, model_inputs=False)
                verify_saved_preparation(saved, legacy)
            except ValueError:
                raise strict from None
            self.preparation = legacy
        self.question = self.preparation.research_question
        expected = basic_record_inventory(self.preparation)
        if saved_index is not None and not same_json(saved_index, expected):
            raise ValueError('Saved basic-record index differs from native preparation')
        if not same_json(self.delivery.get('source_record_count',len(expected)), len(expected)):
            raise ValueError('Saved material count differs from native preparation')
        for key, expected_pointer in [('source_records_pointer','/source_records'),
                                      ('source_context_pointer','/query_context'),
                                      ('source_collections_pointer','/source_collections')]:
            if not same_json(self.delivery.get(key,expected_pointer), expected_pointer):
                raise ValueError('Saved delivery pointer does not identify the declared preparation field')
        self.index = expected  # Older valid preparations use the existing inventory function.
        self.group_scopes = {g.group_id:group_selection_scope(self.preparation,g) for g in self.preparation.groups}
        # Not the Organizer's saved copy: same function the writer uses, on the recomputed preparation.
        self.plan_material_status = plan_status(self.execution, self.preparation)
        self.records = {r.snapshot_id: r.model_dump(mode='json') for r in self.preparation.source_records}
        # Release the call recorded (Open Targets since 26.12). Not recorded -> no key, never inferred: the key is absent
        # rather than null so views (and Agent 2 output-dir identity, agent2_workflow material_view) of saved runs stay
        # byte-identical. Evidence ids do not join across releases.
        self.data_releases = {c['call_id']: c['data_release'] for c in self.execution['calls']
                              if c.get('data_release') is not None}
        metadata = material_delivery_metadata(self.run_id, execution_path, prepared_path, len(self.records))
        if isinstance(run.summary, RunManifest):  # layout 1.1 saves no delivery copy: metadata of the manifest's pair
            self.delivery = metadata
        else:  # legacy: saved producer, pointers (checked above) and scope kept; identity, paths and count recomputed
            self.delivery.update({k: metadata[k] for k in
                                  ('source_run_id', 'preparation_file', 'execution_file', 'source_record_count')})

    def select(self, *, disease_id=None, target_id=None, drug_id=None, source=None,
               study_id=None, snapshot_ids=None):
        scope = {k: v for k, v in dict(disease_id=disease_id, target_id=target_id,
                 drug_id=drug_id, source=source, study_id=study_id,
                 snapshot_ids=list(snapshot_ids) if snapshot_ids is not None else None).items() if v is not None}
        state = dict(workflow_status=self.summary.get('status'),
                     scope_state='available' if self.preparation else 'material_unavailable',
                     scientific_acceptance='not_assessed')
        view = dict(source_run_id=self.run_id, original_question=self.question, scope=scope,
                    material_status=state, material_delivery=deepcopy(self.delivery),
                    materials={}, references={}, context={})
        if self.preparation is None:
            return view
        p = self.preparation
        known_diseases = {(c['raw_response'].get('disease') or {}).get('id')
                          for c in self.execution['calls'] if isinstance(c.get('raw_response'), dict)} - {None}
        if disease_id and disease_id not in known_diseases:
            state['scope_state'] = 'unknown_disease_scope'
            return view
        known_sources = {r['source'] for r in self.records.values()}
        known_targets = {b['native_target_id'] for b in self.index} - {None}
        known_drugs = {(r['raw_record'].get('drug') or {}).get('id') or r['raw_record'].get('molecule_chembl_id')
                       for r in self.records.values()} - {None}
        known_studies = {((r['raw_record'].get('protocolSection') or {}).get('identificationModule') or {}).get('nctId')
                         for r in self.records.values()} - {None}
        for requested, known, label in [(source,known_sources,'source'),(target_id,known_targets,'target'),
                                        (drug_id,known_drugs,'drug'),(study_id,known_studies,'study')]:
            if requested and requested not in known:
                state['scope_state'] = 'unknown_' + label + '_scope'
                return view
        allowed = set(snapshot_ids) if snapshot_ids is not None else None
        if allowed and not allowed <= self.records.keys():
            state['scope_state'] = 'unknown_snapshot_scope'
            return view
        selected = []
        unbound = 0
        for basic in self.index:
            record = self.records[basic['snapshot_id']]
            raw = record['raw_record']
            if allowed is not None and record['snapshot_id'] not in allowed:
                continue
            if source and record['source'] != source:
                continue
            if target_id and basic['native_target_id'] != target_id:
                unbound += basic['native_target_id'] is None
                continue
            native_drug = (raw.get('drug') or {}).get('id') or raw.get('molecule_chembl_id')
            if drug_id and native_drug != drug_id:
                unbound += native_drug is None
                continue
            native_study = ((raw.get('protocolSection') or {}).get('identificationModule') or {}).get('nctId')
            if study_id and native_study != study_id:
                unbound += native_study is None
                continue
            selected.append(basic)
        state.update(selected_record_count=len(selected), full_ledger_record_count=len(self.records),
                     unbound_records_in_requested_scope=unbound,
                     slice_is_full_ledger=len(selected) == len(self.records),
                     disease_scope_note='Disease is the verified run context, not a per-indication drug stage.')
        if not selected:
            state['scope_state'] = 'unknown_subject_scope' if unbound else 'no_matching_local_record'
        elif unbound:
            state['scope_state'] = 'partial_subject_binding'
        call_ids = {b['call_id'] for b in selected}
        step_ids = {s for b in selected for s in b['plan_step_ids']}
        context = p.query_context
        identities = [{k:v for k,v in u.items() if k in ('mention','entity_ref','binding','source_ref','source_status')}
                      for u in context.get('uniprot_targets', [])
                      if not target_id or u.get('binding', {}).get('parent_gene_id') == target_id]
        scopes = self.group_scopes
        for basic in selected:
            record = self.records[basic['snapshot_id']]
            sid = record['snapshot_id']
            record_scopes = {g: deepcopy(scopes[g]) for g in basic['group_ids'] if g in scopes}
            # Re-derived from the raw page (native ID field; pair evidence requested vs row disease + relation).
            identity = context.get('native_record_identities', {}).get(sid)
            view['materials'][sid] = dict(source=record['source'], native_target_id=basic['native_target_id'],
                raw_record=deepcopy(record['raw_record']), group_scopes=record_scopes)
            if identity is not None:
                view['materials'][sid]['native_identity'] = deepcopy(identity)
            view['references'][sid] = dict(source_run_id=self.run_id, snapshot_id=sid,
                source=record['source'], source_url=record['source_url'], retrieved_at=record['retrieved_at'],
                call_id=basic['call_id'], native_pointer=basic['native_pointer'],
                native_target_id=basic['native_target_id'], group_scopes=record_scopes,
                preparation_pointer=basic['record_pointer'], execution_file=self.delivery['execution_file'],
                preparation_file=self.delivery['preparation_file'])
            if basic['call_id'] in self.data_releases:
                view['references'][sid]['data_release'] = self.data_releases[basic['call_id']]
            if identity is not None:
                view['references'][sid]['native_identity'] = deepcopy(identity)
        view['context'] = dict(
            plan_steps=[{k: s[k] for k in ('step_id', 'operation', 'description') if k in s}
                        for s in context.get('manifest', {}).get('plan_steps', []) if s['step_id'] in step_ids],
            human_confirmed_context=context.get('human_confirmed_context'),
            research_clarification=context.get('research_clarification'),
            identities=deepcopy(identities),
            collections=[deepcopy(c) for c in p.source_collections if c['datasource_id'] in call_ids],
            plan_material_status=[deepcopy(s) for s in self.plan_material_status
                                  if call_ids.intersection(s.get('call_ids', []))],
            python_results=[])
        # Retain complete relevant comparison groups and their original positions,
        # not the entire expression step (which also contains all raw collections).
        origins={(b['call_id'],b['native_pointer']) for b in selected}
        for i,step in enumerate(self.execution.get('steps', [])):
            if step['step_id'] not in step_ids or step.get('operation')!='retrieve_normal_tissue_expression':
                continue
            for j,group in enumerate(step.get('result',{}).get('expression_ranking',{}).get('groups',[])):
                if not any((r.get('source_ref'),r.get('pointer')) in origins for r in group['rows']):
                    continue
                rid=f'python:{step["step_id"]}:ranking:{j}'
                pointer=f'/steps/{i}/result/expression_ranking/groups/{j}'
                view['context']['python_results'].append(dict(reference_id=rid,result=deepcopy(group),
                    scope='Complete saved comparison group; comparator rows may be outside this record slice. Positions unchanged.'))
                view['references'][rid]=dict(producer='python',source_run_id=self.run_id,
                    execution_file=self.delivery['execution_file'],pointer=pointer,
                    validation_scope='Saved derivation, not recomputed by Agent2')
        # Recomputed list; the cited saved copy equals it (empty when the saved file omits the key).
        for i,result in enumerate(p.query_context.get('assessed_filters',[])):
            if not call_ids.intersection(c['call_id'] for c in result.get('source_calls',[])):
                continue
            rid=f'python:assessed_filter:{i}'
            view['context']['python_results'].append(dict(reference_id=rid,result=deepcopy(result),
                scope='Original retrieved candidate collection; not whole-database absence.'))
            view['references'][rid]=dict(producer='python',source_run_id=self.run_id,
                preparation_file=self.delivery['preparation_file'],
                pointer=f'/query_context/assessed_filters/{i}',validation_scope='Saved filter outcome, not a new scientific judgment')
        self._selection_audit_results(view, call_ids, selected, disease_id)
        return view

    def _selection_audit_results(self, view, call_ids, selected, disease_id):
        """Per-row filter/rank audits bound to the slice's native targets; other targets' rows never leave the ledger.

        Ledger = recomputed preparation (prepare_execution verified stored audit == recomputation + raw re-read).
        Rows are served from that verified stored copy in the execution, cited by pointer, never duplicated in the
        preparation. A step whose audit failed or could not be reproduced -> status only, no rows.
        """
        targets = {b['native_target_id'] for b in selected} - {None}
        for i, entry in enumerate(self.preparation.query_context.get('selection_audits', [])):
            if not call_ids.intersection(entry['source_call_ids']):
                continue
            rid = f'python:selection_audit:{i}'
            ledger_ref = dict(producer='python', source_run_id=self.run_id,
                              preparation_file=self.delivery['preparation_file'], pointer=f'/query_context/selection_audits/{i}')
            if entry['state'] != 'audited':
                view['context']['python_results'].append(dict(reference_id=rid, result=deepcopy(entry),
                    scope='Selection audit not verified against saved sources; no row outcome is available.'))
                view['references'][rid] = dict(**ledger_ref, validation_scope='Audit status only; not a valid audit')
                continue
            audit = resolve_json_pointer(self.execution, entry['audit_pointer'])
            rows = [(k, row) for k, row in enumerate(audit['rows']) if row['target_id'] in targets
                    and (disease_id is None or row['disease_id'] == disease_id)]
            if not rows:
                continue
            result = {k: deepcopy(v) for k, v in audit.items() if k != 'rows'}
            result['rows'] = [deepcopy(row) for _, row in rows]
            view['context']['python_results'].append(dict(reference_id=rid, result=result,
                scope='Rows of this slice\'s native targets only; counts, positions and rules cover the full audited '
                      'candidate collection. Retrieved collection only; not whole-database absence.'))
            view['references'][rid] = dict(producer='python', source_run_id=self.run_id,
                execution_file=self.delivery['execution_file'], pointer=entry['audit_pointer'],
                row_pointers=[f"{entry['audit_pointer']}/rows/{k}" for k, _ in rows], ledger=ledger_ref,
                validation_scope='Stored audit equal to recomputation from saved upstream results; cited values re-read '
                                 'from raw responses. Outcomes reproduce the executed predicates, not a new judgment')

    def local_request_status(self, request, scope):
        """Locate candidate records; never infer whether free-text research needs are met."""
        selector = {k: v for k,v in scope.items() if k != 'snapshot_ids'}
        selector.update({k: getattr(request, k) for k in ('source','target_id','drug_id')
                         if getattr(request, k) is not None})
        if request.snapshot_ids:
            selector['snapshot_ids'] = request.snapshot_ids
        found = self.select(**selector)
        return dict(status='local_candidates_available' if found['materials'] else found['material_status']['scope_state'],
                    candidate_count=len(found['materials']), selector=selector,
                    material_delivery=deepcopy(self.delivery),
                    candidate_snapshot_ids=list(request.snapshot_ids),
                    requested_material_satisfied='unassessed; candidate presence is not scientific sufficiency')


def question_coverage(execution, statuses, gaps):
    """Link only recorded retrieval provenance. No status here assesses an answer."""
    from schemas import Subquestion, validate_subquestions
    manifest = execution['manifest']
    question = manifest['original_question']
    steps = [s['step_id'] for s in manifest.get('plan_steps',[])]
    entities = [e['entity_ref'] for e in manifest.get('entities',[]) if 'entity_ref' in e]
    raw = manifest.get('subquestions')
    if raw is None:
        items = [dict(question_id='Q1',quote=question,start=0,step_ids=steps,entity_refs=entities)]
    else:
        if not isinstance(raw,list) or not raw:
            raise ValueError('Invalid saved subquestion list')
        parsed = validate_subquestions([Subquestion.model_validate(x) for x in raw],
                                       question,set(steps),set(entities))
        items = [item.model_dump() for item in parsed]
    for item in items:
        ids = set(item['step_ids'])
        item['end'] = item['start'] + len(item['quote'])
        item['plan_status_indices'] = [i for i,s in enumerate(statuses) if s['step_id'] in ids]
        item['lookup_origin_indices'] = [i for i,g in enumerate(gaps)
                                         if ids.intersection(g['origin_step_ids'])]
        item.update(answer_status=None,evidence_consistency=None)
    mapped = {step for item in items for step in item['step_ids']}
    return dict(unmapped_step_ids=[s for s in steps if s not in mapped],
                original_question=question, basis='whole_question' if raw is None else 'planner',
                items=items,question_lookup_indices=[i for i,g in enumerate(gaps) if g['from_original_question']])


def material_inventory(view, collections, pages):
    """Count selected snapshots once. Combine only pages explicitly grouped by the execution."""
    def group(call):
        return tuple(pages[call][0]['source_refs']) if call in pages else (call,)

    by_source = {}
    for sid, record in view['materials'].items():
        calls = by_source.setdefault(record['source'], {})
        call = view['references'][sid]['call_id']
        calls[call] = calls.get(call, 0) + 1
    represented = {(s, group(c)) for s, calls in by_source.items() for c in calls}
    saved = {(c['source'], group(c['datasource_id'])) for c in collections}
    return dict(database_count=len(by_source), collection_count=len(represented),
                source_call_count=sum(map(len, by_source.values())), record_count=len(view['materials']),
                by_database={s: dict(collection_count=len({group(c) for c in calls}),
                                     source_call_count=len(calls), record_count=sum(calls.values()))
                             for s, calls in sorted(by_source.items())},
                collections_without_selected_records=len(saved - represented))


def analysis_context(reader, view, *, include_questions=False, include_inventory=False):
    scope=view['scope']
    context=deepcopy(view['context'])
    if not scope and reader.preparation is not None:
        # Zero-record/failed Plan steps also belong to a full-run analysis.
        context['plan_steps']=deepcopy(reader.preparation.query_context.get('manifest',{}).get('plan_steps',[]))
        context['collections']=deepcopy(reader.preparation.source_collections)
        context['plan_material_status']=deepcopy(reader.plan_material_status)
        # Reconstruct from the execution, never from editable summary metadata.
        gaps = plan_lookup_gaps(reader.execution)
        if gaps:
            context['plan_lookup_gaps'] = gaps
        if include_questions:
            context['question_coverage'] = question_coverage(reader.execution,reader.plan_material_status,gaps)
    if include_inventory:
        pages = paged_collections(reader.execution) if reader.preparation is not None else {}
        context['inventory'] = material_inventory(view, context.get('collections', []), pages)
    return context

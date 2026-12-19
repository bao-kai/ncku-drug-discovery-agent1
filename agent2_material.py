"""Read scoped, source-checked Agent 1 materials locally; never retrieve evidence."""
from copy import deepcopy
import json
from pathlib import Path

from evidence_models import EvidencePreparation
from evidence_selection import group_selection_scope
from execution_organization import prepare_execution
from run_records import same_json
from local_material import basic_record_inventory, plan_status


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


# native_material_delivery metadata; other saved delivery fields are unverified and never forwarded.
_DELIVERY_METADATA = ('producer', 'source_run_id', 'preparation_file', 'execution_file', 'source_records_pointer',
                      'source_context_pointer', 'source_collections_pointer', 'source_record_count', 'scope')
# query_context keys Agent 2 reads (directly or via inventory / group scope / Plan status / identities).
_CONTEXT_INPUTS = ('manifest', 'execution_calls', 'native_target_scopes', 'executed_filters', 'assessed_filters',
                   'execution_coverage', 'uniprot_targets', 'human_confirmed_context', 'research_clarification')


def _verify_saved_copy(saved, recomputed):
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


class Agent2MaterialReader:
    """The full ledger stays local. A selection is not a scientific qualification.

    Trust root = saved execution named by the delivery. Agent 2 reads only prepare_execution(execution);
    the saved preparation is the cited copy and must equal that recompute on every field Agent 2 reads.
    organization.json is unverified Organizer output: used only to locate the delivery, never as content.
    """

    def __init__(self, summary_path):
        self.summary_path = Path(summary_path).resolve()
        self.summary = _read(self.summary_path)
        self.run_id = self.summary['run_id']
        self.delivery = deepcopy(self.summary.get('delivery', {}).get('material_delivery', {}))
        self.organization_path = None
        organization = {}  # Local on purpose: no derived value may be read from it later.
        organization_path = self.summary.get('delivery', {}).get('organization_file')
        if not organization_path and self.summary_path.with_name('organization.json').is_file():
            organization_path = self.summary_path.with_name('organization.json')
        if organization_path and Path(organization_path).is_file():
            self.organization_path = str(Path(organization_path).resolve())
            organization = _read(organization_path)
            if not same_json(organization.get('source_run_id'), self.run_id):
                raise ValueError('Agent 2 organization belongs to a different run')
            self.delivery = self.delivery or deepcopy(organization.get('material_delivery', {}))
        if self.delivery and not same_json(self.delivery.get('source_run_id'), self.run_id):
            raise ValueError('Agent 2 material delivery belongs to a different run')
        saved_index = self.delivery.get('basic_records')  # Checked against the preparation below, then dropped.
        self.delivery = {k: deepcopy(v) for k, v in self.delivery.items() if k in _DELIVERY_METADATA}
        execution_path = self.delivery.get('execution_file') or self.summary.get('delivery', {}).get('execution_file')
        self.execution = _read(execution_path) if execution_path and Path(execution_path).is_file() else {}
        if self.execution and not same_json(self.execution.get('run_id'), self.run_id):
            raise ValueError('Agent 2 execution belongs to a different run')
        self.question = (self.execution.get('manifest') or {}).get('original_question', '')
        self.preparation = None
        self.records = {}
        self.index = []
        self.group_scopes = {}
        self.plan_material_status = []
        prepared_path = self.delivery.get('preparation_file') or organization.get('prepared_input_file')
        if not prepared_path or not Path(prepared_path).is_file():
            return  # A source-only partial retains its entry and is not analysis-ready.
        if not self.execution:
            raise ValueError('Native preparation requires its saved source execution')
        saved = _read(prepared_path)
        EvidencePreparation.model_validate(saved)  # Shape only; values are compared raw below.
        # Recomputed, not read: same function the Organizer writes with. A saved-copy edit cannot reach Agent 2.
        self.preparation = prepare_execution(self.execution)
        _verify_saved_copy(saved, self.preparation)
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
        self.delivery.update(source_run_id=self.run_id, preparation_file=str(Path(prepared_path).resolve()),
                             execution_file=str(Path(execution_path).resolve()),
                             source_record_count=len(self.records))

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
            view['materials'][sid] = dict(source=record['source'], native_target_id=basic['native_target_id'],
                raw_record=deepcopy(record['raw_record']), group_scopes=record_scopes)
            view['references'][sid] = dict(source_run_id=self.run_id, snapshot_id=sid,
                source=record['source'], source_url=record['source_url'], retrieved_at=record['retrieved_at'],
                call_id=basic['call_id'], native_pointer=basic['native_pointer'],
                native_target_id=basic['native_target_id'], group_scopes=record_scopes,
                preparation_pointer=basic['record_pointer'], execution_file=self.delivery['execution_file'],
                preparation_file=self.delivery['preparation_file'])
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
        return view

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

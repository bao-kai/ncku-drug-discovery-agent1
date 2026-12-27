"""Plan-scoped availability and model views; the full native ledger stays local."""
from copy import deepcopy
from collections import Counter
from pathlib import Path

from automatic_followup import planned_candidates
from evidence_models import EvidencePreparation, field_value_state, resolve_json_pointer
from operation_registry import COMPARISON_REQUEST_OPERATIONS, FIELD_EXACT_LOOKUPS, plan_required_fields

EXPRESSION_FIELDS = {'targetId','targetFromSourceId','datasourceId','datatypeId','unit',
    'median','qualityControls','tissueBiosample','tissueBiosampleFromSource',
    'celltypeBiosample','celltypeBiosampleFromSource'}
SAFETY_MODULES = {'/protocolSection/identificationModule','/protocolSection/statusModule',
    '/protocolSection/conditionsModule','/protocolSection/armsInterventionsModule',
    '/protocolSection/descriptionModule','/protocolSection/designModule',
    '/protocolSection/eligibilityModule','/resultsSection/adverseEventsModule','/hasResults'}



def basic_record_inventory(preparation):
    """Index every native record by actual Plan/source scope; never model choices."""
    calls={c['call_id']:c for c in preparation.query_context.get('execution_calls',[])}
    specs={s['step_id']:s for s in preparation.query_context.get('manifest',{}).get('plan_steps',[])}
    owners={}
    for group in preparation.groups:
        for sid in group.snapshot_ids:owners.setdefault(sid,[]).append(group.group_id)
    rows=[]
    for index,record in enumerate(preparation.source_records):
        origin=record.execution_origin;call=calls[origin['call_id']]
        steps=[call['step_id']] if call['step_id'] in specs and record.source in specs[call['step_id']].get('sources',[]) else []
        for locator in call.get('origin_locators',[]):
            parent=calls.get(locator.get('call_id'),{})
            if parent.get('step_id') in specs and record.source in specs[parent['step_id']].get('sources',[]) and parent['step_id'] not in steps:steps.append(parent['step_id'])
        explicit=any(o.get('reference_scope')=='manifest' for o in call.get('origin_locators',[]))
        rows.append(dict(snapshot_id=record.snapshot_id,source=record.source,
            record_pointer=f'/source_records/{index}',fields_pointer=f'/source_records/{index}/raw_record',
            call_id=origin['call_id'],native_pointer=origin['json_pointer'],
            plan_step_ids=steps,operations=[specs[s]['operation'] for s in steps],
            requirement_basis='plan_step' if steps else 'explicit_manifest_locator' if explicit else 'unknown',
            native_target_id=preparation.query_context.get('native_target_scopes',{}).get(record.snapshot_id),
            group_ids=owners.get(record.snapshot_id,[])))
    return rows

def local_enabled(preparation):
    return preparation.query_context.get('local_material_contract') == 'plan_scoped_v1'


def operations(preparation, group):
    return {spec['operation'] for spec in origin_specs(preparation, group)}


def origin_specs(preparation, group):
    """Saved Plan step dicts whose calls (or follow-up origins) produced this group's records."""
    records={r.snapshot_id:r for r in preparation.source_records}
    for sid in group.snapshot_ids+group.context_snapshot_ids:
        record=records[sid]
        if record.source_run_id!=preparation.source_run_id or (record.execution_origin or {}).get('run_id')!=preparation.source_run_id:
            raise ValueError('Cross-run or missing execution origin in local material')
    calls={records[sid].execution_origin['call_id'] for sid in group.snapshot_ids+group.context_snapshot_ids}
    ledger={c['call_id']:c for c in preparation.query_context.get('execution_calls',[])}
    specs={s['step_id']:s for s in preparation.query_context.get('manifest',{}).get('plan_steps',[])}
    result={}
    for cid in sorted(calls):
        call=ledger[cid]
        origins=[call]+[ledger[o['call_id']] for o in call.get('origin_locators',[]) if o.get('call_id') in ledger]
        for origin in origins:
            spec=specs.get(origin['step_id'],{})
            if spec and (origin is call or call['source'] in spec.get('sources',[])):
                result[spec['step_id']]=spec
    return list(result.values())


def selected_pointers(preparation, group, units):
    """Select requested measurements/modules, without altering saved source values."""
    ops=operations(preparation,group)
    if ops=={'retrieve_normal_tissue_expression'}:
        return {key:unit for key,unit in units.items() if unit['json_pointer'].lstrip('/') in EXPRESSION_FIELDS}
    if group.source=='clinicaltrials_gov' and ops=={'retrieve_safety_evidence'}:
        return {key:unit for key,unit in units.items() if unit['json_pointer'] in SAFETY_MODULES}
    return units


def model_records(records, units):
    """A declared native-field view. Missing from this view never means uncollected."""
    result=[]
    for record in records:
        item=deepcopy(record);native={}
        paths={unit['json_pointer'] for unit in units.values() if record['snapshot_id'] in unit['snapshot_ids']}
        for path in paths:
            try:value=resolve_json_pointer(record['raw_record'],path)
            except ValueError:continue
            keys=[k.replace('~1','/').replace('~0','~') for k in path.lstrip('/').split('/')]
            # Selected views use complete native top-level fields or trial modules;
            # per-outcome arrays remain intact in non-projected records.
            if any(k.isdigit() for k in keys):
                native[keys[0]]=deepcopy(record['raw_record'][keys[0]])
                continue
            parent=native
            for key in keys[:-1]:parent=parent.setdefault(key,{})
            parent[keys[-1]]=deepcopy(value)
        item['raw_record']=_source_order(native,record['raw_record']);result.append(item)
    return result


def _source_order(view, raw):
    """Keys of a projected view in the source record's order: `paths` is a set -> its iteration order follows
    PYTHONHASHSEED and would leak into organizer request bytes."""
    if not isinstance(view,dict) or not isinstance(raw,dict):return view
    return {k:_source_order(view[k],raw[k]) for k in raw if k in view}


def coverage_for_group(preparation,group):
    """Canonical selectors locally; external collection IDs remain locatable."""
    visible=set(group.snapshot_ids+group.context_snapshot_ids)
    result=[]
    for entry in preparation.query_context.get('execution_coverage',[]):
        row=deepcopy(entry)
        local=bool(visible.intersection(row['snapshot_ids']))
        if not local:row['field_options']=[]
        elif operations(preparation,group)=={'retrieve_normal_tissue_expression'}:
            row['field_options']=[f for f in row.get('field_options',[]) if f['json_pointer'].lstrip('/') in EXPRESSION_FIELDS]
        elif group.source=='clinicaltrials_gov' and operations(preparation,group)=={'retrieve_safety_evidence'}:
            row['field_options']=[f for f in row.get('field_options',[]) if f['json_pointer'] in SAFETY_MODULES]
        result.append(row)
    return result


def wire_coverage(preparation,group):
    visible=set(group.snapshot_ids+group.context_snapshot_ids)
    return [{**{k:v for k,v in row.items() if k not in {'snapshot_ids','record_pointers','group_ids','scope'}},
             'in_this_packet':bool(visible.intersection(row['snapshot_ids'])),
             'availability_scope':'full_run_ledger; outside_packet_does_not_mean_missing'}
            for row in coverage_for_group(preparation,group)]


def candidates_for_group(preparation,group):
    records={r.snapshot_id:r for r in preparation.source_records}
    calls={records[sid].execution_origin['call_id'] for sid in group.snapshot_ids+group.context_snapshot_ids}
    return [c for c in preparation.query_context.get('followup_candidates',[])
            if any(o.get('call_id') in calls or o.get('reference_scope')=='manifest' for o in c['origins'])]


def required_fields(preparation,group):
    """Availability only. Zero and false are source values, never empty fields.

    Pointers = Plan step collection.required_fields, else the binding's registered default
    (operation_registry.plan_required_fields); a non-executable (operation, source) states no requirement.
    """
    records={r.snapshot_id:r for r in preparation.source_records}
    bases={}
    for spec in origin_specs(preparation,group):
        fields,basis=plan_required_fields(spec,group.source)
        for pointer in fields:bases.setdefault(pointer,basis)
    requirements=[]
    for pointer,basis in bases.items():
        counts=Counter()
        for sid in group.snapshot_ids:
            raw=records[sid].raw_record
            if pointer=='/abstractText' and raw.get('hasAbstract')=='N' and raw.get('abstractText') in (None,''):
                state='not_available'
            else:
                try:state=field_value_state(resolve_json_pointer(raw,pointer))
                except ValueError:state='not_provided_by_source'
            counts[state]+=1
        requirements.append(dict(pointer=pointer,observed_states=dict(counts),scope='native_returned_records_only',
            requirement_basis=basis))
    return requirements


def python_expression_group(preparation,group):
    return local_enabled(preparation) and operations(preparation,group)=={'retrieve_normal_tissue_expression'}


def expression_inventory(preparation,group):
    """Native measurement inventory, not a model interpretation or a high threshold."""
    records={r.snapshot_id:r for r in preparation.source_records}
    ids=group.snapshot_ids+group.context_snapshot_ids
    rows=[]
    for sid in ids:
        record=records[sid]
        rows.append(dict(snapshot_id=sid,source_ref=record.execution_origin['call_id'],
            pointer=record.execution_origin['json_pointer'],
            fields={k:deepcopy(v) for k,v in record.raw_record.items() if k in EXPRESSION_FIELDS}))
    locators={(row['source_ref'],row['pointer']) for row in rows}
    rankings=[]
    for ranking in preparation.query_context.get('relative_expression_rankings',[]):
        item=deepcopy(ranking)
        for part in item['result']['groups']:
            part['rows']=[r for r in part['rows'] if (r['source_ref'],r['pointer']) in locators]
        item['result']['groups']=[g for g in item['result']['groups'] if g['rows']]
        if item['result']['groups']:rankings.append(item)
    return dict(claims=[],review_flags=[],native_expression_inventory=rows,
        expression_rankings=rankings,material_requirements=required_fields(preparation,group),
        isoform_background_bindings=[b for b in preparation.query_context.get('uniprot_targets',[])
            if b['binding']['scope']=='gene_background_for_specified_isoform' and b['binding'].get('parent_gene_id')==group.target_id],
        scope='Python native inventory and existing Plan ranking within source/method/unit; no toxicity, efficacy or high-abundance cutoff judgment')


def verify_expression_rows(preparation,group,output):
    """Independent locator/value and monotonic-order check, not a second model."""
    import math,json
    records={(r.execution_origin['call_id'],r.execution_origin['json_pointer']):r for r in preparation.source_records}
    allowed=set(group.snapshot_ids+group.context_snapshot_ids)
    seen=set()
    for row in output.get('native_expression_inventory',[]):
        record=records.get((row['source_ref'],row['pointer']))
        if record is None or record.snapshot_id not in allowed or record.snapshot_id in seen:return False
        seen.add(record.snapshot_id)
        if row['snapshot_id']!=record.snapshot_id:return False
        if row['fields']!={k:v for k,v in record.raw_record.items() if k in EXPRESSION_FIELDS}:return False
    if seen!=allowed:return False
    for ranking in output.get('expression_rankings',[]):
        for part in ranking['result']['groups']:
            previous=None;unknown=False
            for row in part['rows']:
                record=records.get((row['source_ref'],row['pointer']))
                if record is None or record.snapshot_id not in allowed:return False
                raw=record.raw_record;scope=part['scope']
                for key,native in [('target_id','targetId'),('datasource_id','datasourceId'),('datatype_id','datatypeId'),('unit','unit')]:
                    if scope.get(key)!=raw.get(native):return False
                if scope.get('celltype_biosample')!=json.dumps(raw.get('celltypeBiosample') or raw.get('celltypeBiosampleFromSource'),sort_keys=True):return False
                value=raw.get('median');known=part['comparable'] and not isinstance(value,bool) and isinstance(value,(int,float)) and math.isfinite(value)
                if row['source_median']!=(value if known else None):return False
                if row['tissue_biosample']!=raw.get('tissueBiosample') or row['tissue_from_source']!=raw.get('tissueBiosampleFromSource'):return False
                if not known:
                    if row['position'] is not None:return False
                    unknown=True;continue
                if unknown:return False
                if previous is not None and (value>previous if ranking['result']['direction']=='descending' else value<previous):return False
                previous=value
    return True


def plan_followup_report(execution,report,preparation):
    """Use Python's existing-source/Plan comparison, never model-authored new gaps."""
    proxy=deepcopy(report)
    lookup={g.group_id:g for g in preparation.groups}
    candidates=planned_candidates(execution)
    if not proxy['groups']:
        proxy['groups']=[dict(group_id='plan-material:'+execution['run_id'],
            result=dict(source_run_id=execution['run_id'],structured_output={}),verification={})]
    groups={g['group_id']:g for g in proxy['groups']}
    for group in proxy['groups']:
        flags=[]
        visible=lookup[group['group_id']].snapshot_ids if group['group_id'] in lookup else []
        calls={r.execution_origin['call_id'] for r in preparation.source_records if r.snapshot_id in visible}
        for candidate in candidates:
            if candidate['status'] not in {'ready','available'}:continue
            if not any(o.get('call_id') in calls or o.get('reference_scope')=='manifest' for o in candidate['origins']):continue
            if any(flag['followup_request_id']==candidate['request_id'] for g in groups.values()
                   if g is not group for flag in g.get('_planned_flags',[])):continue
            flags.append(dict(question_id='Q1',evidence_ids=[],missing_material=candidate['material'],
                              followup_request_id=candidate['request_id']))
        group['_planned_flags']=flags
        group['gap_source']='planned_material_gaps'
        group['result']=dict(source_run_id=execution['run_id'],status='references_validated',
            producer='python',validation_scope='Plan_gap_dispatch_only_not_Organizer_acceptance',structured_output={'review_flags':flags})
        group['verification']={'status':'passed'}
    return proxy


def plan_status(execution,preparation):
    """Saved independently of model success, including empty and unexecuted steps."""
    ledger=[]
    for spec in execution['manifest'].get('plan_steps',[]):
        for source in spec.get('sources',[]):
            calls=[c for c in execution['calls'] if c['step_id']==spec['step_id'] and c['source']==source]
            coverage=[c for c in preparation.query_context['execution_coverage'] if c['call_id'] in {r['call_id'] for r in calls}]
            state='not_queried' if not calls else 'source_failed' if any(c['status']=='error' for c in calls) else (
                'unavailable' if any(c['status']=='unavailable' for c in calls) else
                'empty_result' if all(c['status']=='not_found' for c in calls) or (coverage and all(c['state']=='empty_result' for c in coverage)) else
                'unknown' if any(c['status'] not in {'success','not_found'} for c in calls) else 'retrieved')
            row=dict(step_id=spec['step_id'],operation=spec['operation'],source=source,state=state,
                     call_ids=[c['call_id'] for c in calls],coverage_ids=[c['coverage_id'] for c in coverage])
            row.update(_plan_completion(execution,preparation,spec,source,state,calls,coverage))
            ledger.append(row)
        if not spec.get('sources'):
            step=next((s for s in execution['steps'] if s['step_id']==spec['step_id']),{})
            # A comparison step only saved its request: never `computed` (-> completion not_met until organized).
            done='comparison_requested' if spec['operation'] in COMPARISON_REQUEST_OPERATIONS else 'computed'
            state={'success':done,'error':'step_failed','blocked':'blocked'}.get(step.get('status'),'not_computed')
            row=dict(step_id=spec['step_id'],operation=spec['operation'],source=None,state=state,call_ids=[],coverage_ids=[])
            row.update(_plan_completion(execution,preparation,spec,None,state,[],[]))
            ledger.append(row)
    return ledger


def plan_lookup_gaps(execution):
    """One unresolved outcome per dispatched Plan lookup, even without a collection contract."""
    gaps = []
    base_steps = {c['call_id']: c['step_id'] for c in execution['calls'] if not c.get('followup_round')}
    for call in execution['calls']:
        if not call.get('followup_round') or call.get('status') not in {'error', 'not_found', 'unavailable'}:
            continue
        if not any(flag.get('flag_source') == 'planned_material_gaps' for flag in call.get('origin_flags', [])):
            continue
        # A deduplicated lookup may originate in several steps and the question at once.
        origins = call.get('origin_locators') or []
        steps = dict.fromkeys(base_steps[o['call_id']] for o in origins if o.get('call_id') in base_steps)
        question = any(o.get('reference_scope') == 'manifest' and o.get('json_pointer') == '/original_question'
                       for o in origins)
        gaps.append(dict(step_id=call['step_id'], source=call['source'], reason='followup_lookup',
                         origin_step_ids=list(steps), from_original_question=question,
                         state='unresolved_lookup', followup_route=call['tool'], status=call['status'],
                         call_id=call['call_id'], arguments=deepcopy(call['arguments'])))
    return gaps


def plan_gap_followup(ledger,requests):
    """Unmet Plan rows after the one follow-up round: which reason had an exact lookup, which stays unresolved.

    Only a missing required field with a registered exact lookup is re-queried; collection scope, unsupported
    requests and molecular level need another binding or Plan, so they stay `unresolved_no_followup_route`.
    The re-fetched record's field state is in the supplement's material_requirements, never assumed resolved here.
    """
    result=[]
    for row in ledger:
        if row.get('completion')!='not_met':continue
        for reason in row.get('completion_reasons',[]):
            entry=dict(step_id=row['step_id'],source=row['source'],reason=reason)
            parts=reason.split(':')
            tool=FIELD_EXACT_LOOKUPS.get((row['source'],parts[1])) if parts[0]=='field' else None
            if tool:
                matched=[r for r in requests if r.get('tool')==tool and
                         any(o.get('call_id') in row['call_ids'] for o in r.get('origins',[]))]
                entry.update(followup_route=tool,request_ids=[r['request_id'] for r in matched],
                             request_statuses=[r['status'] for r in matched],
                             state='lookup_dispatched' if matched else 'lookup_not_dispatched')
            else:
                entry.update(followup_route=None,state='unresolved_no_followup_route')
            result.append(entry)
    return result


def _contract(execution,spec,source):
    step=next((s for s in execution['steps'] if s['step_id']==spec['step_id']),{})
    saved=step.get('collection_contract')
    if saved is None:return step,None  # execution predates collection contracts: never assumed met
    return step,next((c for c in saved if c['source']==source),None)


def _collection_state(step,contract,coverage,state):
    """complete | limit_reached | truncated | partial_failed | exact | not_collected, from native counts only.

    Analysis steps: complete / retrieved_subset / exact from the saved input_population; not_recorded without one.
    """
    if state in {'not_queried','not_computed','blocked'}:return 'not_collected'
    collections=[c for key in ('result','partial_result') for kind in ('collections','evidence_collections')
                 for c in (step.get(key) or {}).get(kind,[]) if 'complete_native_collection' in c]
    if step.get('status')=='error' or state=='step_failed':return 'partial_failed'
    if collections:
        if all(c['complete_native_collection'] for c in collections):return 'complete'
        if any(c.get('pagination_state')=='failed' for c in collections):return 'partial_failed'
        if all(c.get('pagination_state') in {'complete','limit_reached'} for c in collections):return 'limit_reached'
        return 'truncated'
    if contract and contract['applied_scope']=='exact':return 'exact'
    if source_rows:=[c for c in coverage if c['state'] in {'collected','partial','empty_result'}]:
        if any(c['state']=='partial' for c in source_rows):
            return 'limit_reached' if contract and contract['applied_scope']=='bounded' else 'truncated'
        return 'complete'
    if state=='computed':
        population=((step.get('result') or {}).get('input_population') or {}).get('state')
        return {'complete_native_collection':'complete','retrieved_subset':'retrieved_subset',
                'exact_pairs':'exact'}.get(population,'not_recorded')
    return 'not_collected'


def _field_states(preparation,calls,fields):
    """Per required pointer: native value states over the step's returned records (absent/null/empty/false/zero apart)."""
    call_ids={c['call_id'] for c in calls}
    rows=[r for r in preparation.source_records if (r.execution_origin or {}).get('call_id') in call_ids]
    result=[]
    for pointer in fields:
        counts=Counter()
        for r in rows:
            try:counts[field_value_state(resolve_json_pointer(r.raw_record,pointer))]+=1
            except ValueError:counts['absent']+=1
        result.append(dict(pointer=pointer,observed_states=dict(counts),record_count=len(rows),
            state='observed' if rows and set(counts) <= {'value', 'false', 'zero'} else 'no_records' if not rows else 'not_observed_in_every_record'))
    return result


def _entity_scopes(execution,spec,source):
    """Requested molecular level vs the level of the records this step's source returns.

    Source records (Open Targets, ChEMBL, ClinicalTrials.gov, Europe PMC) are gene-level or unverified text; a UniProt
    isoform identity check proves the parent binding, never that another source's records reach isoform/variant level.
    """
    entities={e['entity_ref']:e for e in execution['manifest'].get('entities',[])}
    bindings={b['entity_ref']:b for b in execution.get('uniprot_targets',[])}
    result=[]
    for ref in spec.get('entity_refs',[]):
        entity=entities.get(ref,{})
        if entity.get('entity_type')!='target':continue
        requested=entity.get('requested_level') or 'gene'
        record_level=('gene' if source in {'open_targets','chembl'} else
                      'unverified_text_mention' if source in {'clinicaltrials_gov','europe_pmc'} else 'upstream_rows')
        binding=(bindings.get(ref) or {}).get('binding') or {}
        result.append(dict(entity_ref=ref,requested_level=requested,record_level=record_level,
            identity_check=binding.get('scope') if binding.get('status')=='verified' else None,
            level_state='met' if requested=='gene' and record_level in {'gene','upstream_rows'} else
                        'not_assessed' if requested=='gene' else 'not_met'))
    return result


def _chembl_query_reasons(spec,step):
    """Plan-requested ChEMBL kinds not collected (not queried, no source IDs, failed) or indications with unconfirmed parents."""
    wanted=(spec.get('chembl_query') or {}).get('records') or []
    material=next((r['chembl_material'] for r in (step.get('result'),step.get('partial_result')) if r and r.get('chembl_material')),{})
    entries=material.get('on_demand') or {}
    reasons=[f"chembl_query:{k}:{(entries.get(k) or {}).get('status','not_queried')}" for k in wanted
             if (entries.get(k) or {}).get('status') not in {'success','empty'}]
    gaps=(entries.get('drug_indications') or {}).get('parent_gaps') or []
    if gaps:reasons.append(f'chembl_query:drug_indications:parent_unconfirmed:{len(gaps)}')
    return reasons


def _plan_completion(execution,preparation,spec,source,state,calls,coverage):
    """Plan collection contract vs what this (step, source) executed; met only when every check holds."""
    step,contract=_contract(execution,spec,source)
    if contract is None:
        return dict(collection_contract=None,collection_state=_collection_state(step,None,coverage,state),
            field_states=[],entity_scopes=_entity_scopes(execution,spec,source),
            completion='not_met',completion_reasons=['collection_contract_not_recorded'])
    collection_state=_collection_state(step,contract,coverage,state)
    fields=_field_states(preparation,calls,contract['required_fields']) if source else []
    scopes=_entity_scopes(execution,spec,source)
    reasons=[]
    if state not in {'retrieved','computed','empty_result'}:reasons.append(f'state:{state}')
    if contract['requirement_state']!='supported':reasons.append(f"requirement:{contract['requirement_state']}")
    wanted={'complete':{'complete'},'bounded':{'complete','limit_reached','retrieved_subset','exact'},
            'exact':{'exact','complete'}}[contract['requested_scope']]
    if collection_state not in wanted:reasons.append(f'collection:{collection_state}')
    reasons += [f"field:{f['pointer']}:{f['state']}" for f in fields
                if f['state']=='not_observed_in_every_record' or (f['state']=='no_records' and state!='empty_result')]
    reasons += [f"entity_level:{e['entity_ref']}:{e['requested_level']}>{e['record_level']}" for e in scopes if e['level_state']=='not_met']
    if source=='chembl':reasons += _chembl_query_reasons(spec,step)
    return dict(collection_contract={k:contract[k] for k in ('required','requested_scope','requested_limit','applied_scope',
                                     'applied_limit','requirement_state','required_fields','declared_in_plan')},
        collection_state=collection_state,field_states=fields,entity_scopes=scopes,
        completion='met' if not reasons else 'not_met',completion_reasons=reasons)


def gap_availability_report(preparation, report, directory=None):
    """Label model gap prose; compare only explicit, identical Plan target scopes.

    This is delivery metadata, never a semantic verdict or dispatch input. directory: run directory the report's links
    are relative to (layout 1.1 bare names); None = links as the legacy writer recorded them.
    """
    at_run=lambda link:Path(link) if directory is None else Path(directory)/link
    specs={s['step_id']:s for s in preparation.query_context.get('manifest',{}).get('plan_steps',[])}
    targets={e['entity_ref']:e for e in preparation.query_context.get('manifest',{}).get('entities',[]) if e['entity_type']=='target'}
    calls={c['call_id']:c for c in preparation.query_context.get('execution_calls',[])}
    records={r.snapshot_id:r for r in preparation.source_records}
    groups={g.group_id:g for g in preparation.groups}
    def scopes(group):
        found=set()
        if group is None:return found
        for sid in group.snapshot_ids:
            call=calls.get((records[sid].execution_origin or {}).get('call_id'),{})
            origins=[call]+[calls.get(o.get('call_id'),{}) for o in call.get('origin_locators',[])]
            for origin in origins:
                spec=specs.get(origin.get('step_id'),{})
                refs=tuple(sorted(ref for ref in spec.get('entity_refs',[]) if ref in targets))
                if refs:found.add(refs)
        return found
    ledger=report.get('plan_material_status',[])
    result=[]
    entries=[('groups',i,g) for i,g in enumerate(report.get('groups',[]))]
    entries += [('supplements',i,g) for i,g in enumerate(report.get('supplements',[]))]
    for section,index,entry in entries:
        group=groups.get(entry['group_id'])
        if group is None and entry.get('prepared_input_file'):
            try:
                delta=EvidencePreparation.model_validate_json(at_run(entry['prepared_input_file']).read_text('utf-8'))
                group=next((g for g in delta.groups if g.group_id==entry['group_id']),None)
            except (OSError,ValueError):
                group=None
        scoped=[]
        for refs in sorted(scopes(group)):
            availability=[]
            for row in ledger:
                spec=specs.get(row['step_id'],{})
                row_refs=tuple(sorted(ref for ref in spec.get('entity_refs',[]) if ref in targets))
                if row_refs!=refs:continue
                availability.append({**deepcopy(row),'operation_filters':deepcopy(spec.get('filters',{})),
                    'coverage_states':[{'coverage_id':c['coverage_id'],'state':c['state'],
                        **{k:c[k] for k in ('source','material_kind','truncated','total_count','returned_count') if k in c}}
                        for c in preparation.query_context.get('execution_coverage',[]) if c['call_id'] in row['call_ids']]})
            scoped.append(dict(plan_target_refs=list(refs),scope_kind='joint' if len(refs)>1 else 'single',
                binding_scope='Plan target scope of source packet; not inferred from model prose or proof of molecular specificity',
                plan_availability=availability))
        flags=(entry.get('result',{}).get('structured_output') or {}).get('review_flags',[])
        for flag_index,flag in enumerate(flags):
            result.append(dict(group_id=entry['group_id'],
                statement_pointer=f'/{section}/{index}/result/structured_output/review_flags/{flag_index}',
                model_statement_validated=False,statement_scope='unverified packet commentary; not a run-wide missing-data finding',
                native_study_subject=flag.get('subject_ref'),scope_comparison=deepcopy(scoped),
                packet_field_availability=required_fields(preparation,group) if group else [],
                scope_status='Plan_scope_available' if scoped else 'unknown_no_exact_Plan_target_binding',
                scientific_sufficiency='not_assessed; available material does not establish that the question is answered',
                followup_authority='existing Python Plan/material ledger only; this text and annotation cannot trigger retrieval'))
    return result

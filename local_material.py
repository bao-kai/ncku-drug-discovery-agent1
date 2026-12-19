"""Plan-scoped availability and model views; the full native ledger stays local."""
from copy import deepcopy
from collections import Counter

from operation_registry import operations_with_source

EXPRESSION_FIELDS = {'targetId','targetFromSourceId','datasourceId','datatypeId','unit',
    'median','qualityControls','tissueBiosample','tissueBiosampleFromSource',
    'celltypeBiosample','celltypeBiosampleFromSource'}
SAFETY_MODULES = {'/protocolSection/identificationModule','/protocolSection/statusModule',
    '/protocolSection/conditionsModule','/protocolSection/armsInterventionsModule',
    '/protocolSection/descriptionModule','/protocolSection/designModule',
    '/protocolSection/eligibilityModule','/resultsSection/adverseEventsModule','/hasResults'}



# Existing user-approved Europe PMC first-round contract: bibliography, abstract,
# full-text links, 20 relevance-ordered records; full text is a separate lookup.
# Covers every operation the registry binds to europe_pmc (operations_with_source).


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
    records={r.snapshot_id:r for r in preparation.source_records}
    for sid in group.snapshot_ids+group.context_snapshot_ids:
        record=records[sid]
        if record.source_run_id!=preparation.source_run_id or (record.execution_origin or {}).get('run_id')!=preparation.source_run_id:
            raise ValueError('Cross-run or missing execution origin in local material')
    calls={records[sid].execution_origin['call_id'] for sid in group.snapshot_ids+group.context_snapshot_ids}
    ledger={c['call_id']:c for c in preparation.query_context.get('execution_calls',[])}
    specs={s['step_id']:s for s in preparation.query_context.get('manifest',{}).get('plan_steps',[])}
    result=set()
    for cid in calls:
        call=ledger[cid]
        origins=[call]+[ledger[o['call_id']] for o in call.get('origin_locators',[]) if o.get('call_id') in ledger]
        for origin in origins:
            spec=specs.get(origin['step_id'],{})
            if spec and (origin is call or call['source'] in spec.get('sources',[])):
                result.add(spec['operation'])
    return result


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
    from evidence_preparation import resolve_json_pointer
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
        item['raw_record']=native;result.append(item)
    return result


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


def planned_candidates(execution):
    """Only explicit question locators or missing abstracts already requested by Plan."""
    from automatic_followup import followup_catalog,signature
    candidates=followup_catalog(execution)
    calls={c['call_id']:c for c in execution['calls']}
    specs={s['step_id']:s for s in execution['manifest'].get('plan_steps',[])}
    attempted={signature(c['tool'],c['arguments']) for c in calls.values()}
    publication_operations=operations_with_source('europe_pmc')
    result=[]
    for candidate in candidates:
        explicit=any(o.get('reference_scope')=='manifest' for o in candidate['origins'])
        needed=False
        if candidate['tool']=='get_publication_by_pmid':
            for origin in candidate['origins']:
                call=calls.get(origin.get('call_id'),{})
                if call.get('source')!='europe_pmc' or specs.get(call.get('step_id'),{}).get('operation') not in publication_operations:
                    continue
                raw=call.get('raw_response') or {}
                rows=[raw['raw_record']] if isinstance(raw.get('raw_record'),dict) else raw.get('records',[])
                needed |= any(str(r.get('id'))==candidate['arguments']['pmid'] and r.get('source')=='MED'
                              and r.get('abstractText') in (None,'') and r.get('hasAbstract') != 'N' for r in rows)
        if explicit or needed:
            item=deepcopy(candidate)
            if needed:
                complete=[]
                for call in calls.values():
                    if call.get('source')!='europe_pmc' or call.get('status')!='success':continue
                    raw=call.get('raw_response') or {}
                    rows=[raw['raw_record']] if isinstance(raw.get('raw_record'),dict) else raw.get('records',[])
                    if any(str(r.get('id'))==item['arguments']['pmid'] and r.get('source')=='MED'
                           and isinstance(r.get('abstractText'),str) and r['abstractText'].strip() for r in rows):
                        complete.append(call['call_id'])
                if complete:item.update(status='available',existing_call_id=complete[0])
                elif signature(item['tool'],item['arguments']) in attempted:item['status']='attempted'
                else:item.update(status='ready',existing_call_id=None)
            item['requirement_basis']='explicit_question_locator' if explicit else 'Plan_requested_publication_abstract'
            result.append(item)
    return result


def candidates_for_group(preparation,group):
    records={r.snapshot_id:r for r in preparation.source_records}
    calls={records[sid].execution_origin['call_id'] for sid in group.snapshot_ids+group.context_snapshot_ids}
    return [c for c in preparation.query_context.get('followup_candidates',[])
            if any(o.get('call_id') in calls or o.get('reference_scope')=='manifest' for o in c['origins'])]


def required_fields(preparation,group):
    """Availability only. Zero and false are source values, never empty fields."""
    from execution_coverage import _field_value_state
    from evidence_preparation import resolve_json_pointer
    records={r.snapshot_id:r for r in preparation.source_records}
    ops=operations(preparation,group)
    pointers=(['/median','/datasourceId','/datatypeId','/unit','/tissueBiosample']
        if 'retrieve_normal_tissue_expression' in ops else
        ['/resultsSection/adverseEventsModule'] if group.source=='clinicaltrials_gov' and 'retrieve_safety_evidence' in ops else
        ['/abstractText'] if group.source=='europe_pmc' else [])
    requirements=[]
    for pointer in pointers:
        counts=Counter()
        for sid in group.snapshot_ids:
            raw=records[sid].raw_record
            if pointer=='/abstractText' and raw.get('hasAbstract')=='N' and raw.get('abstractText') in (None,''):
                state='not_available'
            else:
                try:state=_field_value_state(resolve_json_pointer(raw,pointer))
                except ValueError:state='not_provided_by_source'
            counts[state]+=1
        requirements.append(dict(pointer=pointer,observed_states=dict(counts),scope='native_returned_records_only',
            requirement_basis=('existing_europe_pmc_core_contract' if ops.intersection(operations_with_source('europe_pmc')) else 'unknown') if pointer=='/abstractText' else 'executed_Plan_operation'))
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
            ledger.append(dict(step_id=spec['step_id'],operation=spec['operation'],source=source,state=state,
                               call_ids=[c['call_id'] for c in calls],coverage_ids=[c['coverage_id'] for c in coverage]))
    return ledger


def gap_availability_report(preparation, report):
    """Label model gap prose; compare only explicit, identical Plan target scopes.

    This is delivery metadata, never a semantic verdict or dispatch input.
    """
    from pathlib import Path
    from evidence_preparation import EvidencePreparation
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
                delta=EvidencePreparation.model_validate_json(Path(entry['prepared_input_file']).read_text('utf-8'))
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

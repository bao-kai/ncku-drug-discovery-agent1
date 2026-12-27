"""Reproduce executed filters and expose bounded outcomes, including zero matches."""
from copy import deepcopy
import json
from types import SimpleNamespace
from evidence_selection import group_selection_scope
from selection_audit import filter_audit, ranking_audit, verify_audit, verify_value_sources
from target_evidence_inventory import target_inventory,filter_inventory,rank_inventory

# Step-result keys that are not filter_inventory output: excluded from the reproduction compare, checked on their own.
_RESULT_ANNEXES=('input_population','selection_audit')


def _ancestors(specs,sid):
    found=set();todo=list(specs[sid].get('depends_on',[]))
    while todo:
        dep=todo.pop()
        if dep not in found:
            found.add(dep);todo.extend(specs.get(dep,{}).get('depends_on',[]))
    return found


def _reproducible(execution,steps,step,parents,calls):
    return (execution['status']=='completed' and step.get('status')=='success' and calls and all(c['status']=='success' for c in calls)
            and all(steps.get(d,{}).get('status')=='success' for d in parents))


def _reproduced_rows(execution,spec,parents):
    """Upstream inventory rows of one analysis step, rebuilt from saved upstream results, scoped to its resolved diseases."""
    upstream=[s['result'] for s in execution['steps'] if s['step_id'] in parents]
    rows=target_inventory(upstream)
    resolved=[e for d in upstream for e in d.get('entities',[]) if e['entity_ref'] in spec.get('entity_refs',[]) and e['entity_type']=='disease']
    if resolved:rows=[r for r in rows if r['disease_id'] in {e['id'] for e in resolved}]
    return rows


def _filter_audit_for(execution,spec,step,rows):
    return filter_audit(rows,spec['filters'],step_id=spec['step_id'],requirement_findings=execution.get('requirement_findings',[]),
                        input_population=step['result'].get('input_population'))


def assessed_filters(execution, pre_contract=False):
    """pre_contract: legacy recompute of a pre-contract execution -> no input_population key when the step recorded none."""
    specs={s['step_id']:s for s in execution['manifest'].get('plan_steps',[])}
    steps={s['step_id']:s for s in execution['steps']};result=[]
    for sid,spec in specs.items():
        if spec.get('operation')!='filter_targets':continue
        step=steps.get(sid,{});parents=_ancestors(specs,sid)
        calls=[c for c in execution['calls'] if c['step_id'] in parents]
        assessment=dict(filter_step_id=sid,source_run_id=execution['run_id'],state='not_evaluated',
            predicate=deepcopy(spec.get('filters',{})),scope='Retrieved candidate collection only; no whole-database absence claim.',
            source_calls=[{k:c[k] for k in ['call_id','source','source_url','status'] if k in c} for c in calls])
        if _reproducible(execution,steps,step,parents,calls):
            rows=_reproduced_rows(execution,spec,parents)
            try:
                reproduced=filter_inventory(rows,spec['filters'])
                saved={k:v for k,v in step['result'].items() if k not in _RESULT_ANNEXES}
                if json.dumps(reproduced,sort_keys=True)!=json.dumps(saved,sort_keys=True):raise ValueError('Saved filter differs from upstream source evaluation')
                if 'selection_audit' in step['result']:verify_audit(step['result']['selection_audit'],_filter_audit_for(execution,spec,step,rows))
                population=step['result'].get('input_population') or {'state':'not_recorded'}
                if population['state']=='complete_native_collection':
                    # Every native disease-associated target was evaluated: an empty result covers the whole collection.
                    assessment['scope']='Complete native disease-associated target collection (native count reached); no claim beyond this source.'
                qualified=len(reproduced['targets']);unknown=len(reproduced['unknown_targets'])
                assessment.update(state='unresolved_inputs' if unknown else 'evaluated_matches' if qualified else 'evaluated_empty',
                    evaluated_count=len(rows),qualified_count=qualified,unknown_count=unknown,
                    excluded_count=len(rows)-qualified-unknown,result_ref=f'/steps/{execution["steps"].index(step)}/result',
                    qualified_targets=deepcopy(reproduced['targets']),unknown_targets=deepcopy(reproduced['unknown_targets']),
                    input_keys=deepcopy(reproduced['selection_input_keys']),input_population=deepcopy(population),reproduced_from_sources=True)
                if pre_contract and 'input_population' not in step['result']:del assessment['input_population']
            except (ValueError,KeyError,TypeError) as exc:assessment['evaluation_error']=str(exc)
        result.append(assessment)
    return result


def selection_audits(execution,stored_only=False):
    """Filter and rank audits of every filter_targets / rank_targets step, recomputed from saved upstream results.

    Works on runs that never stored an audit (pre-audit and pre-contract runs alike). A stored selection_audit must
    equal its recomputation; every cited value is re-read from the call raw_response. Failure -> evaluation_error,
    never a partial audit. Steps that cannot be reproduced (failed step/call/dependency) -> state not_evaluated.
    stored_only: only steps whose saved result carries selection_audit (the opt-in contract); others skipped unread.
    """
    specs={s['step_id']:s for s in execution['manifest'].get('plan_steps',[])}
    steps={s['step_id']:s for s in execution['steps']};result=[]
    for sid,spec in specs.items():
        if spec.get('operation') not in ('filter_targets','rank_targets'):continue
        step=steps.get(sid,{});parents=_ancestors(specs,sid)
        if stored_only and 'selection_audit' not in (step.get('result') or {}):continue
        calls=[c for c in execution['calls'] if c['step_id'] in parents]
        entry=dict(step_id=sid,operation=spec['operation'],source_run_id=execution['run_id'],state='not_evaluated',
                   source_call_ids=[c['call_id'] for c in calls])
        if _reproducible(execution,steps,step,parents,calls):
            try:
                rows=_reproduced_rows(execution,spec,parents)
                if spec['operation']=='filter_targets':
                    reproduced=filter_inventory(rows,spec['filters'])
                    if json.dumps(reproduced,sort_keys=True)!=json.dumps({k:v for k,v in step['result'].items() if k not in _RESULT_ANNEXES},sort_keys=True):
                        raise ValueError('Saved filter differs from upstream source evaluation')
                    audit=_filter_audit_for(execution,spec,step,rows)
                else:
                    if not spec.get('ranking'):raise ValueError('rank_targets step has no ranking spec')
                    saved=[(r['disease_id'],r['target_id']) for r in step['result']['targets']]
                    ranked=rank_inventory(rows,SimpleNamespace(**{**spec['ranking'],'secondary_metrics':spec['ranking'].get('secondary_metrics') or []}))
                    if saved!=[(r['disease_id'],r['target_id']) for r in ranked]:raise ValueError('Saved ranking differs from upstream source evaluation')
                    for original, expected in zip(step['result']['targets'], ranked):
                        if 'max_candidate_phase' in expected and original.get('max_candidate_phase') != expected['max_candidate_phase']:
                            raise ValueError('Saved candidate phase differs from upstream source evaluation')
                    audit=ranking_audit(ranked,spec['ranking'],step_id=sid,input_population=step['result'].get('input_population'))
                if 'selection_audit' in step['result']:verify_audit(step['result']['selection_audit'],audit)
                entry.update(state='audited',value_checks=verify_value_sources(audit,execution['calls']),
                             stored_audit='verified' if 'selection_audit' in step['result'] else 'absent_recomputed',
                             result_ref=f'/steps/{execution["steps"].index(step)}/result',audit=audit)
            except (ValueError,KeyError,TypeError) as exc:entry.update(state='evaluation_error',evaluation_error=str(exc))
        result.append(entry)
    return result


_LEDGER_COUNTS=('input_count','included_count','excluded_count','undetermined_count','row_count')


def selection_audit_ledger(execution):
    """Compact verified-audit ledger of opt-in steps (result carries selection_audit); [] when none -> legacy unchanged.

    Rows stay only in the execution (audit_pointer): this ledger is copied into query_context, which every model packet
    receives, so per-row data is never duplicated there. audited = stored audit equals the recomputation from saved
    upstream results and every cited value was re-read from raw_response; anything else carries no counts.
    """
    ledger=[]
    for entry in selection_audits(execution,stored_only=True):
        compact={k:deepcopy(v) for k,v in entry.items() if k not in ('audit','result_ref')}
        if entry['state']=='audited':
            audit=entry['audit']
            compact.update(method=audit['method'],audit_pointer=entry['result_ref']+'/selection_audit',
                           input_population=deepcopy(audit['input_population']),
                           **{k:audit[k] for k in _LEDGER_COUNTS if k in audit})
        ledger.append(compact)
    return ledger


def group_assessed_result(preparation,group):
    scope=group_selection_scope(preparation,group)
    if scope is None:return None
    wanted={r['filter_step_id'] for r in scope['candidate_memberships']}
    entries=[a for a in preparation.query_context.get('assessed_filters',[]) if a['filter_step_id'] in wanted]
    proven=len(entries)==len(wanted) and all(a['state'] in ['evaluated_empty','evaluated_matches'] and a.get('reproduced_from_sources') for a in entries)
    state='evaluated_empty' if proven and all(a['state']=='evaluated_empty' for a in entries) else 'background_only' if proven and scope['membership']=='excluded' else 'evaluation_requires_material'
    return dict(state=state,allow_empty_response=state in ['evaluated_empty','background_only'],assessments=deepcopy(entries))


def already_assessed_filter_input(assessed,decision):
    """Keep bounded scope flags without treating them as new material requests."""
    if (not assessed or assessed['state'] != 'evaluated_empty' or not decision['references']
            or decision['original_flag'].get('followup_request_id')):
        return False
    fields={p['field'] for a in assessed['assessments'] for p in a['predicate'].get('all',[])}
    pointers=set()
    if fields.intersection({'overall_association_score','association_score'}):pointers.add('/score')
    if fields.intersection({'small_molecule_pocket_evidence','predicted_small_molecule_pocket'}):pointers.add('/tractability')
    calls={c['call_id'] for a in assessed['assessments'] for c in a['source_calls']}
    return all(r['call_id'] in calls and (r.get('resolved_pointer') in pointers or
               r.get('collection_state')=='partial') and
               r.get('detail_state')=='all_returned_records_present' for r in decision['references'])


def filter_answer(execution,organization,execution_file):
    """Render evaluated result facts; never turn bounded absence into database-wide absence."""
    assessments=organization.get('assessed_filters',[])
    status = {'completed': '資料整理與交付完成', 'references_validated': '資料流程與引用檢查完成'}.get(
        organization['status'], '流程未完成')
    lines=[execution['manifest']['original_question'],'',f'流程狀態：{status}。']
    for a in assessments:
        names={'overall_association_score':'關聯分數','association_score':'關聯分數',
            'max_candidate_phase':'???????????????????Phase 1?4?',
            'known_drug_count':'已取回的原生藥物數','small_molecule_pocket_evidence':'來源小分子口袋證據（預測或共結晶）',
            'predicted_small_molecule_pocket':'來源預測小分子口袋'}
        stated={'gt':'嚴格大於 ','gte':'大於或等於 '}
        conditions=[names.get(p['field'],p['field'])+(stated[p['operator']]+str(p['value']) if p['operator'] in stated else '為 true') for p in a['predicate'].get('all',[])]
        lines+=['','篩選條件：'+'，且'.join(conditions)+'。']
        if not a.get('reproduced_from_sources'):
            lines.append('尚未完成可由來源重現的篩選判定；不宣稱零筆符合。');continue
        lines.append(f'本次取回並評估 {a["evaluated_count"]} 筆候選，符合 {a["qualified_count"]} 筆，因必要值未知而未能判定 {a["unknown_count"]} 筆，排除 {a["excluded_count"]} 筆。')
        for row in a['qualified_targets']:
            lines.append(f'- {row.get("target_symbol") or row["target_id"]} ({row["target_id"]})：association={row.get("overall_association_score")}；預測旗標={json.dumps(row.get("predicted_pocket_flags"),ensure_ascii=False)}；實驗共結晶旗標={row.get("experimental_structure_with_ligand")}。')
        if (a.get('input_population') or {}).get('state')=='complete_native_collection':
            lines.append('此判定涵蓋該來源疾病關聯標的完整原生集合（已達原生總數）；不延伸至其他來源。')
        else:
            lines.append('此判定只適用於已取回集合；不表示全資料庫不存在其他合格標的。')
        if any(p.get('field')=='small_molecule_pocket_evidence' for p in a['predicate'].get('all',[])):
            lines.append('口袋資格納入來源 SM High-/Med-Quality Pocket 預測或 Structure with Ligand 共結晶旗標；兩類證據分開保留，不把預測稱為實驗證實。')
    for step in execution['steps']:
        for collection in step.get('result',{}).get('collections',[]):
            lines.append(f'來源集合：取回 {collection["returned_count"]}/{collection["total_count"]} 筆，truncated={collection["truncated"]}。')
    flags=[f for g in organization.get('groups',[]) for f in (g['result'].get('structured_output') or {}).get('review_flags',[])]
    if flags:lines.append(f'整理仍保留 {len(flags)} 項待核對材料標記，詳見整理報告；不視為已解決。')
    lines+=['',f'[本次原始來源與逐值指標]({execution_file})']
    urls=list(dict.fromkeys(c.get('source_url') for c in execution['calls'] if c.get('source_url')))
    lines.extend(f'- [來源 API {i+1}]({url})' for i,url in enumerate(urls))
    return '\n'.join(lines)+'\n'

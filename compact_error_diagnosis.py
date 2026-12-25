"""Diagnose only recorded workflow failures; proposals never change execution."""
from __future__ import annotations

import ast
import importlib.metadata
import json
import re
from pathlib import Path
import platform

from diagnosis_stream import LIMIT, supervise
from evidence_models import EvidencePreparation
from evidence_preparation import selection_input
from evidence_selection import study_subjects
from model_roles import role as nim_role
from operation_registry import OPERATION_TABLE
from run_records import digest, error_record, make_directory, read, redact, save, write_text
from stage_artifacts import RunManifest
from strict_json import parse_json_object

ROOT = Path(__file__).resolve().parent
DIAGNOSER = nim_role('diagnoser')
PROMPT = """只診斷提供的既有 workflow 已偵測錯誤，不主動找錯、不探索檔案或網路、不全面審查專案。
判斷是否需要改 operation table、rules、兩者、都不改或資料不足。技術/服務/連線錯誤不等於研究規則缺陷；
沒有證據不要強改任一層。保留能力、容量與未驗證狀態，不因通過驗收而降低原需求。
只輸出精簡 JSON：decision（operation_table/rules/both/neither/insufficient_information）、
reasons（理由及 evidence_ids 引用）、optional_draft（必要草案或 null）、scope_and_counterexample
（適用範圍及不該受影響的合法反例）、uncertainties（限制）。引用只能來自輸入的 id。
未提供的資料不能推定不存在；候選與靜態風險不等於生醫證據或實際漏失。不提供完整實作/測試設計。
草案必須人工確認，本次不會採用、修改規則或重跑。只回正式結論與依據，不輸出推理過程。"""


def _pick(obj, keys):
    return {key: obj[key] for key in keys if key in obj}


def _source_entry(filename, table, key, id):
    """Exact, narrow source quotes, selected by an existing finding's identifier."""
    path = ROOT / filename
    text = path.read_text(encoding='utf-8')
    lines = text.splitlines()
    for node in ast.parse(text).body:
        name = node.target.id if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) else None
        if name != table or not isinstance(node.value, ast.Dict):
            continue
        for k, value in zip(node.value.keys, node.value.values):
            if isinstance(k, ast.Constant) and k.value == key:
                return dict(id=id, path=filename, sha256=digest(path),
                            lines=[k.lineno, value.end_lineno],
                            text='\n'.join(lines[k.lineno-1:value.end_lineno]))
    return dict(id=id, path=filename, sha256=digest(path), key=key,
                limitation=f'No literal {table} entry for this identifier; not proof of missing capability.')


def _gap_failure_context(preparation, group_id, result):
    """Only the recorded locator conflict, not the full response/source bodies."""
    model = EvidencePreparation.model_validate(preparation)
    group = next(g for g in model.groups if g.group_id == group_id)
    _, units = selection_input(model, group, model.research_question)
    records = {r.snapshot_id: r for r in model.source_records}
    subjects = study_subjects('', units, records)
    raw = result.get('selection_output') or parse_json_object(result.get('response_text', ''))
    for index, gap in enumerate(raw.get('review_flags', [])):
        subject = gap.get('subject_ref')
        locators = []
        for key in gap.get('evidence_ids', []):
            for native_subject, info in subjects.items():
                if key in info['source_evidence_ids']:
                    unit = units[key]
                    record = records[unit['snapshot_ids'][0]]
                    locators.append(dict(evidence_id=key, native_subject=native_subject,
                        json_pointer=unit['json_pointer'], execution_origin=record.execution_origin))
        if any(x['native_subject'] != subject for x in locators):
            return dict(response_pointer=f'/review_flags/{index}', gap=gap,
                selected_subject_locator_ids=subjects.get(subject, {}).get('source_evidence_ids', []),
                cited_locators=locators, validator=dict(path='evidence_selection.py',
                    sha256=digest(ROOT/'evidence_selection.py'),
                    condition='Gap source locator must not belong to a different study than subject_ref'))
    return dict(limitation='No conflicting native study locator could be resolved from this recorded response.')


# Stage files a legacy summary's writer kept under fixed names.
LEGACY_FILES = dict(planner_report='planner.report.json', plan='plan.json', execution='execution.json',
                    organization='organization.json', research_clarification='research_clarification.json',
                    human_confirmed_context='human_confirmed_context.json')


def run_files(summary):
    """Stage -> file name of the run. Layout 1.1: the manifest's working file of a stage (the attempt that failed),
    else its sealed one, None = not written yet; legacy summary: LEGACY_FILES. The organization's derived family
    (`.preparation.json`, `.followup.execution.json`, ...) follows its name by with_suffix in both layouts."""
    if summary.get('schema_version') != RunManifest.CURRENT:
        return dict(LEGACY_FILES)
    working, files = summary.get('working') or {}, summary.get('files') or {}
    return {stage: working.get(stage) or files.get(stage) for stage in LEGACY_FILES}


def build_materials(summary, output_dir, exception=None):
    """Read this run's error metadata, not evidence bodies or earlier runs."""
    output_dir = Path(output_dir)
    names = run_files(summary)
    errors, refs = [], []
    plan = None
    def artifact(name):
        if name is None:
            return {}
        path = output_dir / name
        if not path.exists():
            return {}
        refs.append(dict(path=name, sha256=digest(path)))
        return read(path)

    def observed(kind, origin, expected, actual, **context):
        errors.append(dict(id=f'F{len(errors)+1}', kind=kind, origin=origin,
                           expected=expected, actual=actual, **context))

    planner_name, execution_name, organization_name = names['planner_report'], names['execution'], names['organization']
    planner = artifact(planner_name)
    attempts = planner.get('attempts') or []
    attempt = attempts[-1] if attempts else {}
    plan = planner.get('final_plan') or attempt.get('candidate_plan') or artifact(names['plan']) or {}
    if summary['status'] == 'blocked_at_planner':
        for i, finding in enumerate((attempt.get('operation_rule_evaluation') or {}).get('findings', [])):
            if finding.get('severity') == 'warning':
                continue
            observed('research_validation', f'{planner_name}#/attempts/{len(attempts)-1}/operation_rule_evaluation/findings/{i}',
                     finding.get('required_correction'), finding.get('problem'),
                     **_pick(finding, ['step_id','operation','rule_id','missing','input_entity_refs','requirement_excerpt','requirement_status']))
        acceptance = attempt.get('semantic_acceptance') or {}
        if acceptance.get('passed') is False:
            differences = {k: v for k, v in acceptance.items()
                           if v and (k.startswith('missing_') or k in {'forbidden_findings','unrecognized_operations','proposed_operations'})}
            observed('research_validation', f'{planner_name}#/attempts/{len(attempts)-1}/semantic_acceptance',
                     'Satisfy the recorded acceptance differences without weakening the question.', differences)
        for message in attempt.get('errors', []):
            observed('unclassified', f'{planner_name}#/attempts/{len(attempts)-1}/errors',
                     'A valid executable Plan under the supplied question and contracts.', message)
        # Generation failures are technical; no prompts, reasoning or raw model answers.
        for path in sorted(output_dir.glob('planner_call_*.result.json')):
            result = read(path)
            if result.get('status') != 'response_received':
                refs.append(dict(path=path.name, sha256=digest(path)))
                observed('technical', path.name, 'A completed model response.',
                         _pick(result, ['status','finish_reason','error']))

    execution = artifact(execution_name)
    if execution.get('manifest'):
        plan = execution['manifest']
    for i, issue in enumerate(execution.get('preflight_issues', [])):
        step_id = issue.split(':', 1)[0]
        observed('research_validation', f'{execution_name}#/preflight_issues/{i}',
                 'Meet executable operation/source/requirement contracts.', issue, step_id=step_id)
    calls = execution.get('calls', [])
    for i, step in enumerate(execution.get('steps', [])):
        if step.get('status') not in {'error','blocked'}:
            continue
        failed_calls = [c for c in calls if c.get('step_id') == step['step_id'] and c.get('status') == 'error']
        observed('technical' if failed_calls else 'unclassified', f'{execution_name}#/steps/{i}',
                 'Step completes using the declared inputs; unresolved upstream failures remain unresolved.',
                 _pick(step, ['status','error']), **_pick(step, ['step_id','operation']))

    organization = artifact(organization_name)
    def family(suffix):  # organization.json -> organization.preparation.json; organization.2.json -> organization.2...
        return organization_name and Path(organization_name).with_suffix(suffix).name
    organization_entries = [(f'groups/{i}', g) for i,g in enumerate(organization.get('groups', []))]
    organization_entries += [(f'followup/failed_supplements/{i}', g) for i,g in enumerate(
        organization.get('followup', {}).get('failed_supplements', []))]
    failed_group_ids = {g.get('group_id') for _,g in organization_entries
                        if g.get('result', {}).get('status') != 'references_validated'
                        or g.get('verification', {}).get('status') == 'failed'}
    group_step_ids = {}
    group_call_ids = set()
    conflict_contexts = {}
    if failed_group_ids:
        # Use saved group provenance, never infer affected steps from biomedical prose.
        followup = artifact(family('.followup.execution.json'))
        calls = calls + [c for c in followup.get('calls', [])
                         if c.get('call_id') not in {x.get('call_id') for x in calls}]
        preparation_names = [family('.preparation.json'), family('.followup.preparation.json')]
        preparation_names += [Path(g['prepared_input_file']).name for _,g in organization_entries
                              if g.get('prepared_input_file')]
        for name in preparation_names:
            preparation = artifact(name)
            for _, failed in organization_entries:
                error = failed.get('result', {}).get('error') or {}
                if failed.get('group_id') not in conflict_contexts and error.get('message') in {
                    'Gap source locator conflicts with subject_ref',
                    'Gap study locator links must come from subject_ref, not evidence_ids'} and any(
                        g['group_id'] == failed.get('group_id') for g in preparation.get('groups', [])):
                    try:
                        conflict_contexts[failed['group_id']] = _gap_failure_context(preparation, failed['group_id'], failed['result'])
                    except (ValueError, KeyError, StopIteration) as exc:
                        conflict_contexts[failed['group_id']] = dict(limitation='Recorded locator context could not be resolved.', error=type(exc).__name__)
            record_calls = {r['snapshot_id']: (r.get('execution_origin') or {}).get('call_id')
                            for r in preparation.get('source_records', [])}
            call_steps = {c['call_id']: c['step_id'] for c in calls}
            for group in preparation.get('groups', []):
                if group['group_id'] in failed_group_ids:
                    group_call_ids.update(record_calls[sid] for sid in group.get('snapshot_ids', [])
                        + group.get('context_snapshot_ids', []) if record_calls.get(sid) in call_steps)
                    group_step_ids.setdefault(group['group_id'], set()).update(
                        call_steps[record_calls[sid]] for sid in group.get('snapshot_ids', [])
                        + group.get('context_snapshot_ids', []) if record_calls.get(sid) in call_steps)
    for location, group in organization_entries:
        result, verification = group.get('result', {}), group.get('verification', {})
        if result.get('status') != 'references_validated':
            observed('technical' if result.get('status') in {'api_error','incomplete_response','supplement_error'} else 'research_validation',
                     f'{organization_name}#/{location}/result', 'A complete response satisfying reference checks.',
                     _pick(result, ['status','finish_reason','error']), group_id=group.get('group_id'))
            if group.get('group_id') in conflict_contexts:
                errors[-1]['locator_context'] = conflict_contexts[group['group_id']]
        if verification.get('status') == 'failed':
            failed = [c for c in verification.get('automated_checks', []) if c.get('status') == 'failed']
            kind = 'technical' if result.get('status') in {'api_error','incomplete_response','supplement_error'} else 'research_validation'
            observed(kind, f'{organization_name}#/{location}/verification',
                     'Recorded source/reference verification checks pass.', failed, group_id=group.get('group_id'))
    for i, request in enumerate(organization.get('followup', {}).get('requests', [])):
        if request.get('status') == 'error':
            observed('technical', f'{organization_name}#/followup/requests/{i}', 'Follow-up request completes.',
                     _pick(request, ['status','error','tool','arguments','step_id']))
    if exception is not None:
        record = error_record(exception)
        technical = record['http_status'] is not None or any(
            part['type'] in {'APIConnectionError','APITimeoutError','TimeoutError','ConnectionError','OSError','PermissionError'}
            for part in record['causes'])
        observed('technical' if technical else 'unclassified', 'workflow exception',
                 'Workflow stage completes without the recorded exception.', record)
    if not errors:
        observed('unclassified', 'summary.json', 'Workflow reaches a successful terminal state.',
                 {'status': summary['status']})

    ids = {e['step_id'] for e in errors if e.get('step_id')}
    ids.update(step for values in group_step_ids.values() for step in values)
    operations = {e['operation'] for e in errors if e.get('operation')}
    operation_only = {e['operation'] for e in errors if e.get('operation') and not e.get('step_id')}
    steps = plan.get('plan_steps', [])
    selected = [s for s in steps if s['step_id'] in ids or s['operation'] in operation_only]
    dependencies = {d for s in selected for d in s.get('depends_on', [])}
    selected += [s for s in steps if s['step_id'] in dependencies and s not in selected]
    ids = {s['step_id'] for s in selected}
    entity_refs = {ref for s in selected for ref in s.get('entity_refs', [])}
    operations.update(s['operation'] for s in selected)
    relevant_calls = set(group_call_ids)
    for step_id in {e['step_id'] for e in errors if e.get('step_id')}:
        step_calls = [c for c in calls if c.get('step_id') == step_id]
        failed = [c for c in step_calls if c.get('status') == 'error']
        # The executor stops a step at its first exception. If the tool itself
        # succeeded, retain the last call before the local step failure.
        relevant_calls.update(c['call_id'] for c in (failed or step_calls[-1:]))
    # Missing canonical operations are relevant even if the failed Plan omitted them.
    for error in errors:
        actual = error['actual']
        if isinstance(actual, dict):
            operations.update(op for op in actual.get('missing_operations', []) if op in OPERATION_TABLE)
    excerpts = []
    for op in sorted(operations):
        excerpts.append(_source_entry('operation_registry.py','OPERATION_SEMANTICS',op,f'O:{op}'))
        excerpts.append(_source_entry('operation_registry.py','_OPERATION_CONTRACTS',op,f'C:{op}'))
    for rule in sorted({e['rule_id'] for e in errors if e.get('rule_id')}):
        excerpts.append(_source_entry('operation_rules.py','RULE_TABLE',rule,f'R:{rule}'))
    material = dict(question=dict(id='Q', original_question=summary['question'], run_id=summary['run_id']),
        status=summary['status'], known_errors=errors,
        related_plan=dict(id='P', steps=selected, entities=[e for e in plan.get('entities', []) if e['entity_ref'] in entity_refs],
                          recorded_group_step_ids={g: sorted(ids) for g, ids in group_step_ids.items()}),
        tool_parameters=[dict(id=f'T:{c["call_id"]}', **_pick(c,['call_id','step_id','source','tool','arguments','status','error']))
                         for c in calls if c.get('call_id') in relevant_calls],
        excerpts=excerpts,
        limitations=['Only recorded errors are included; no new error search or source retrieval was performed.',
            'Raw source bodies, model reasoning, entire prompts and full project files are excluded.',
            'No related step/contract is inferred when the existing error lacks an identifier.',
            'Tool parameters cover failed calls, or the last call before a local step failure, and calls linked to failed organization groups; the full call ledger remains local.',
            'Technical or unclassified failures do not prove operation/rule defects.'])
    for key in ('research_clarification', 'human_confirmed_context'):
        context = artifact(names[key])
        if context:
            material['question'][key] = context
    return redact(material, max_string_length=None), refs


def _extract(directory):
    reasoning, content = [], []
    events = directory/'events.jsonl'
    if events.exists():
        for line in events.read_text(encoding='utf-8').splitlines():
            try:
                event = json.loads(line)['event']
            except (ValueError, KeyError):
                continue  # A killed final write remains in the raw journal.
            for choice in event.get('choices', []):
                delta = choice.get('delta') or {}
                reasoning.append(delta.get('reasoning_content') or '')
                content.append(delta.get('content') or '')
    write_text(directory/'reasoning.txt',''.join(reasoning))
    text=''.join(content)
    write_text(directory/'content.txt',text)
    status=read(directory/'status.json')
    if status['status'] != 'response_complete':
        return dict(status='diagnosis_failed', transport_status=status['status'])
    try:
        proposal=parse_json_object(text)
        valid = isinstance(proposal,dict) and proposal.get('decision') in {
            'operation_table','rules','both','neither','insufficient_information'}
        valid = valid and all(k in proposal for k in ['reasons','optional_draft','scope_and_counterexample','uncertainties'])
        if not valid:
            raise ValueError('Missing required diagnostic fields or invalid decision')
    except ValueError as exc:
        return dict(status='invalid_proposal',error=error_record(exc))
    save(directory/'proposal.json',proposal)
    return dict(status='pending_human_review',proposal_file=f'{directory.name}/proposal.json',
                adopted=False, citation_review='pending_human_review')


def diagnose_failure(summary, output_dir, exception=None):
    """One attempt per failed run; a failed diagnosis never invokes this again. Writes the run's `diagnosis/`
    directory (created once, never reused); paths returned relative to the run directory -> the run can be moved.
    Every write goes through run_records (write_text / save; make_directory; journals in diagnosis_stream)."""
    directory=Path(output_dir)/'diagnosis'
    make_directory(directory)
    material, sources=build_materials(summary,output_dir,exception)
    save(directory/'input.json',material)
    request=dict(model=DIAGNOSER.model,messages=[dict(role='system',content=PROMPT),
                 dict(role='user',content=json.dumps(material,ensure_ascii=False))],**DIAGNOSER.parameters())
    save(directory/'request.json',request)
    worker=ROOT/'diagnosis_stream.py'
    write_text(directory/'runner.py.snapshot.txt',worker.read_bytes().decode('utf-8'),newline='')  # exact bytes (UTF-8 source)
    save(directory/'manifest.json',dict(input_sha256=digest(directory/'input.json'),
        request_sha256=digest(directory/'request.json'), runner_sha256=digest(worker), sources=sources,
        endpoint=DIAGNOSER.base_url, model=DIAGNOSER.model, max_calls=DIAGNOSER.max_attempts, sdk_retries=DIAGNOSER.sdk_retries,
        hard_total_seconds=LIMIT, network_timeout_seconds=DIAGNOSER.timeout, model_role=DIAGNOSER.record()))
    save(directory/'environment.json',dict(python=platform.python_version(),system=platform.system(),
        sdk_versions={p:importlib.metadata.version(p) for p in ['openai']},credential_source='existing NVIDIA_API_KEY; not logged'))
    write_text(directory/'started','')
    supervise(directory,LIMIT)
    result=_extract(directory)
    save(directory/'result.json',result)
    return dict(**result,output_dir=directory.name)

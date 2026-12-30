"""Agent 1 resolves Agent 2 proposals against the effective saved source catalog."""
from agent2_review import checked_view
from automatic_followup import followup_catalog
from schemas import EvidenceRequest
from stage_artifacts import load_agent2_report


def proposal_candidates(summary, report_path, number):
    """Return only native lookups traceable to the proposal's inputs or explicit question IDs."""
    report = load_agent2_report(report_path)
    reader, view = checked_view(summary, report_path, report)
    if not 1 <= number <= len(report.evidence_requests):
        raise ValueError('Unknown proposal number')
    proposal = report.evidence_requests[number - 1]
    need = EvidenceRequest.model_validate(proposal)
    origin = report.graph[proposal['origin_node']]
    refs = need.evidence_refs
    if not set(refs) <= set(origin['dependencies']) or not any(
        row['requested_material'] == need.requested_material and row['reason'] == need.reason
        and row.get('collection_direction') == proposal.get('collection_direction')
        and set(row['references']) == set(refs) for row in origin['result']['evidence_requests']
    ):
        raise ValueError('Proposal does not match synthesis')
    pointers = []
    for ref in refs:
        for rid in report.graph[ref]['record_ids']:
            if rid not in report.ledger:
                continue  # derived comparisons cannot supply new external identifiers
            saved = report.source_references[rid]
            native = view['references'].get(report.ledger[rid]['snapshot_id'])
            if not native or native != saved:
                raise ValueError('Proposal refers to different source material')
            pointers.append((native['call_id'], native['native_pointer']))

    def relevant(location):
        if location.get('reference_scope') == 'manifest':
            return True
        return any(location['call_id'] == call and
                   (location['json_pointer'].startswith(path + '/') or
                    location['json_pointer'] in ('/next_page_token', '/next_cursor_mark'))
                   for call, path in pointers)

    candidates = [item for item in followup_catalog(reader.execution) if any(map(relevant, item['origins']))]
    return reader, proposal, candidates


def run_feedback(summary, report_path, number, request_id, output_dir):
    """Execute one selected lookup in a separate snapshot of the same run."""
    reader, proposal, candidates = proposal_candidates(summary, report_path, number)
    request = next((item for item in candidates if item['request_id'] == request_id), None)
    if request is None or request['status'] != 'ready':
        raise ValueError('Lookup not linked to this proposal, already available or already attempted')
    request['origin_flags'] = [_origin(number, proposal)]
    _snapshot(reader, [request], output_dir)
    return request


def _origin(number, proposal):
    return dict(proposal_number=number, origin_node=proposal['origin_node'],
                requested_material=proposal['requested_material'], reason=proposal['reason'],
                evidence_refs=proposal['evidence_refs'])


def _snapshot(reader, requests, output_dir):
    import json
    from time import perf_counter
    from automatic_followup import append_followup
    from execution_organization import prepare_execution
    from run_layout import RunDirectory
    from stage_artifacts import RunManifest

    started = perf_counter()
    run = RunDirectory.create(output_dir)
    execution = reader.execution
    previous = max((c.get('followup_round') or 0 for c in execution['calls']), default=0)
    for request in requests:
        append_followup(execution, request, previous + 1)
    run.seal('execution.json', json.dumps(execution, ensure_ascii=False))
    preparation = prepare_execution(execution, model_inputs=False)
    run.seal('preparation.json', preparation.model_dump_json())
    elapsed = perf_counter() - started
    manifest = dict(schema_version=RunManifest.CURRENT, run_id=reader.run_id,
                    question=execution['manifest']['original_question'],
                    status='completed' if execution['status'] == 'completed' else 'incomplete',
                    elapsed_seconds=elapsed, working={}, files=dict(execution='execution.json'),
                    material=dict(execution='execution.json', preparation='preparation.json'),
                    stages=dict(execution=dict(status=execution['status'], calls=len(execution['calls']),
                                               uniprot_calls=len(execution.get('uniprot_calls', [])),
                                               elapsed_seconds=elapsed)))
    for field in ('research_clarification', 'scope_basis', 'requirement_findings'):
        if reader.summary.get(field) is not None:
            manifest[field] = reader.summary[field]
    run.commit(manifest)


def lookup_options(reader, record_map, view):
    """Bind each ready source lookup to saved records once, before batching."""
    from collections import defaultdict
    if any('proposal_number' in flag for call in reader.execution['calls']
           for flag in (call.get('origin_flags') or [])):
        return []
    by_call = defaultdict(list)
    for rid, sid in record_map.items():
        ref = view['references'][sid]
        by_call[ref['call_id']].append((ref['native_pointer'], rid))
    options = []
    for item in followup_catalog(reader.execution):
        if item['status'] != 'ready':
            continue
        records = set()
        question = False
        for loc in item['origins']:
            if loc.get('reference_scope') == 'manifest':
                question = True
                continue
            pointer = loc['json_pointer']
            for path, rid in by_call[loc['call_id']]:
                if pointer.startswith(path + '/') or pointer in ('/next_page_token', '/next_cursor_mark'):
                    records.add(rid)
        if records or question:
            options.append((item, records, question))
    return options


def batch_options(options, nodes):
    result = {}
    for item, records, question in options:
        refs = [n['id'] for n in nodes if records.intersection(n['record_ids'])]
        if refs or question:
            result[item['request_id']] = dict(nodes=refs, from_question=question,
                material=item['material'], source=item['source'],
                identifiers={k: v for k, v in item['arguments'].items() if k in ('pmid', 'pmcid', 'nct_id')})
    return result


def finish_feedback(workflow, reader, report):
    """One external pass for the whole analysis. Reanalysis never dispatches recursively."""
    from pathlib import Path
    from agent2_nim import save
    from agent2_material import Agent2MaterialReader

    directory = Path(report['artifacts']) / 'feedback'
    catalog = {item['request_id']: item for item, _, _ in workflow.lookups}
    selected = {}
    for number, proposal in enumerate(report['evidence_requests'], 1):
        key = proposal.get('request_id')
        if key is None:
            continue
        request = selected.setdefault(key, dict(catalog[key], origin_flags=[]))
        flag = _origin(number, proposal)
        root = report['root']
        links = root.get('question_review', {}).get('request_links', {})
        gaps = {row['question_id']: row['gap'] for row in root['result'].get('question_assessments', [])
                if key in links.get(row['question_id'], {}).get('linked', [])}
        if gaps:
            flag.update(request_id=key, question_gaps=gaps)
        request['origin_flags'].append(flag)
    if not selected:
        return report
    _snapshot(reader, selected.values(), directory)
    save(directory / 'requests.json', list(selected.values()))
    from stage_artifacts import save_agent2_report
    updated = Agent2MaterialReader(directory / 'summary.json')
    fresh = set(updated.records) - set(reader.records)
    final = workflow.analyze_feedback(updated, directory / 'analysis') if fresh else report
    final['material_status']['agent2_feedback'] = dict(
        requests_file=str(directory / 'requests.json'), initial_report=str(directory.parent / 'report.json'),
        snapshot=str(directory / 'summary.json'), reanalyzed=bool(fresh),
        outcomes={key: item['status'] for key, item in selected.items()})
    if 'question_report' in final['material_status']:
        final['material_status']['agent2_feedback']['call_ids'] = {
            key:item['result_call_id'] for key,item in selected.items()}
        if not fresh:
            from agent2_scope import question_report
            final['material_status']['question_report'] = question_report(
                workflow.context, final['root'], updated.execution['calls'], final['source_references'])
    save_agent2_report(final, Path(final['artifacts']) / 'report.json')
    return final

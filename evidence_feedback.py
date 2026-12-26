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
    import json
    from time import perf_counter
    from automatic_followup import append_followup
    from execution_organization import prepare_execution
    from run_layout import RunDirectory
    from stage_artifacts import RunManifest

    started = perf_counter()
    reader, proposal, candidates = proposal_candidates(summary, report_path, number)
    request = next((item for item in candidates if item['request_id'] == request_id), None)
    if request is None or request['status'] != 'ready':
        raise ValueError('Lookup not linked to this proposal, already available or already attempted')
    run = RunDirectory.create(output_dir)
    execution = reader.execution
    request['origin_flags'] = [dict(proposal_number=number, origin_node=proposal['origin_node'],
                                    requested_material=proposal['requested_material'], reason=proposal['reason'],
                                    evidence_refs=proposal['evidence_refs'])]
    previous = max((c.get('followup_round') or 0 for c in execution['calls']), default=0)
    append_followup(execution, request, previous + 1)
    run.seal('execution.json', json.dumps(execution, ensure_ascii=False))
    preparation = prepare_execution(execution)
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
    return request

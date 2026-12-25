from copy import deepcopy
import json
from pathlib import Path

import pytest

import automatic_followup as followup
import execution_organization as bridge
import evidence_organizer
from evidence_selection import ScopedMaterialHandoff
from test_execution_organization import execution


def trial_execution():
    e = execution()
    e['manifest']['original_question'] += ' Retrieve PMID 456.'
    e['calls'] = [e['calls'][3]]
    e['steps'] = [e['steps'][3]]
    e['calls'][0]['raw_response']['records'][0]['protocolSection']['referencesModule'] = {
        'references': [{'pmid': '456', 'citation': 'A citation without an abstract'}]}
    return e


def response(payload):
    return dict(status='response_received', finish_reason='stop', response_text=json.dumps(payload))


def organizer(client, role, messages, response_schema=None):
    assert role == 'organizer'
    from evidence_packet import unpack_input
    data = unpack_input(json.loads(messages[1]['content']))
    claims = [{'question_id': 'Q1', 'evidence_ids': [next(iter(data['catalog']))]}]
    if any(r['source'] == 'europe_pmc' and r['raw_record'].get('id') == '456' for r in data['records']):
        return response({'claims': claims, 'review_flags': []})
    request = next(c for c in data['followup_candidates'] if c['arguments'] == {'pmid': '456'})
    return response({'claims': claims, 'review_flags': [{'question_id': 'Q1', 'evidence_ids': [],
        'missing_material': 'Abstract for the cited PMID 456', 'followup_request_id': request['request_id']}]})


def publication(pmid):
    assert pmid == '456'
    return dict(source='europe_pmc', source_url='https://example.org/456', record_id=pmid,
                status='success', retrieved_at='2026-11-08T00:00:00+00:00',
                raw_record={'id': pmid, 'source': 'MED', 'title': 'Title', 'abstractText': 'Native abstract'})


def test_workflow_appends_new_material_without_reorganizing_original(monkeypatch, tmp_path):
    calls = []
    model_calls = []
    original_finish=bridge.finish_followup
    def finish(execution,report,client,path):
        before=deepcopy(report['groups'])
        assert json.loads(path.read_text(encoding='utf-8'))['groups']==before
        input_file=report['prepared_input_file']
        result=original_finish(execution,report,client,path)
        assert result['groups']==before  # Includes all old citations and verification.
        assert result['prepared_input_file']==input_file
        return result
    monkeypatch.setattr(bridge,'finish_followup',finish)
    def initial_only(client, role, messages, response_schema=None):
        from evidence_packet import unpack_input
        data=unpack_input(json.loads(messages[1]['content']))
        model_calls.append(data)
        if len(model_calls)>1:
            assert all(r['source']=='europe_pmc' for r in data['records'])
            assert data['group']['context_snapshot_ids']==[]
            assert data['query_context']['supplement_origins'][0]['missing_material']=='Publication metadata and abstract'
            assert 'append-only supplement' in messages[0]['content']
        return organizer(client, role, messages)
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', initial_only)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: calls.append(kw) or publication(**kw))
    e = trial_execution()
    before = deepcopy(e)
    report = bridge.organize_execution(e, object(), tmp_path / 'out.json')
    assert e == before
    assert calls == [{'pmid':'456'}] and len(model_calls)==2
    assert report['status'] == 'references_validated'
    assert report['followup']['mode']=='append_only'
    assert report['followup']['reorganized_groups']==[]
    assert len(report['groups'][0]['result']['structured_output']['review_flags']) == 1
    supplement=report['supplements'][0]
    assert supplement['origin_flags'][0]['group_id']==report['groups'][0]['group_id']
    assert supplement['origin_flags'][0]['flag_source']=='planned_material_gaps'
    assert supplement['gap_resolution']==supplement['comparison_with_original']=='not_assessed'
    assert supplement['result']['structured_output']['review_flags']==[]
    initial=json.loads((tmp_path/'out.preparation.json').read_text(encoding='utf-8'))
    delta=bridge.EvidencePreparation.model_validate_json(Path(supplement['prepared_input_file']).read_text(encoding='utf-8'))
    assert not set(initial['groups'][0]['snapshot_ids']).intersection(delta.groups[0].snapshot_ids)
    assert bridge.verify_evidence_result(delta,supplement['result'])['status']!='failed'
    # Appending changes nothing about the original packet's independently checked IDs.
    original=bridge.EvidencePreparation.model_validate(initial)
    assert bridge.verify_evidence_result(original,report['groups'][0]['result'])['status']!='failed'
    saved=deepcopy(report)
    assert bridge.finish_followup(e,report,object(),tmp_path/'out.json')==saved
    assert len(calls)==1 and len(model_calls)==2


def test_cached_material_reused_without_network(monkeypatch, tmp_path):
    e = trial_execution()
    cached = deepcopy(execution()['calls'][4])
    cached['raw_response']['records'] = [publication('456')['raw_record'], {'id': '999', 'source': 'MED'}]
    e['calls'].append(cached)
    e['steps'].append({'step_id': cached['step_id'], 'status': 'success'})
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: pytest.fail('Should reuse cached record'))
    report = bridge.organize_execution(e, object(), tmp_path / 'out.json')
    assert report['followup']['requests'][0]['status'] == 'already_collected'
    assert len(report['followup']['requests'][0]['result_snapshot_ids']) == 1
    assert report['groups'][0]['result']['structured_output']['review_flags']
    assert len(report['supplements'])==1
    assert report['followup']['remaining_flags']


@pytest.mark.parametrize('status', ['error', 'not_found', 'unavailable'])
def test_unsuccessful_lookup_remains_unresolved(monkeypatch, tmp_path, status):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: {
        'source_url': 'https://example.org/456', 'status': status, 'raw_record': None, 'error': status})
    e = trial_execution()
    report = bridge.organize_execution(e, object(), tmp_path / 'out.json')
    assert report['followup']['requests'][0]['status'] == status
    assert report['followup']['remaining_flags']
    assert report['followup']['reorganized_groups'] == []
    if status == 'error':
        assert report['status'] == 'incomplete'


@pytest.mark.parametrize('failure',['invalid_reference','exception','verification'])
def test_rejected_supplement_preserves_original_and_remains_diagnosable(monkeypatch,tmp_path,failure):
    initial=[]
    actual_verify=bridge.verify_evidence_result
    def model(client, role, messages, response_schema=None):
        from evidence_packet import unpack_input
        data=unpack_input(json.loads(messages[1]['content']))
        if not data['query_context'].get('supplement_origins'):
            result=organizer(client,role,messages);initial.append(result);return result
        if failure=='exception':raise RuntimeError('Supplement interrupted')
        if failure=='invalid_reference':return response({'claims':[dict(question_id='Q1',evidence_ids=['OLD_PACKET_ID'])],'review_flags':[]})
        return organizer(client,role,messages)
    def verify(p,result):
        if p.query_context.get('supplement_origins') and failure=='verification':
            return dict(status='failed',automated_checks=[dict(status='failed',message='Test source mismatch')])
        return actual_verify(p,result)
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',model)
    monkeypatch.setattr(bridge,'verify_evidence_result',verify)
    monkeypatch.setitem(followup.TOOLS,'get_publication_by_pmid',publication)
    e=trial_execution();report=bridge.organize_execution(e,object(),tmp_path/'organization.json')
    assert report['status']=='incomplete' and report['supplements']==[]
    assert report['groups'][0]['result']['response_text']==initial[0]['response_text']
    assert report['groups'][0]['result']['status']=='references_validated'
    assert report['groups'][0]['result']['structured_output']['review_flags']
    assert len(report['followup']['failed_supplements'])==1
    delivery=report['material_delivery']
    full=json.loads(Path(delivery['preparation_file']).read_text(encoding='utf-8'))
    initial_preparation=json.loads(Path(report['prepared_input_file']).read_text(encoding='utf-8'))
    assert len(full['source_records'])>len(initial_preparation['source_records'])
    assert {r['snapshot_id'] for r in initial_preparation['source_records']}<={r['snapshot_id'] for r in full['source_records']}
    assert delivery['source_record_count']==len(full['source_records'])
    # The existing Diagnoser must see supplement failures instead of an empty error list.
    from compact_error_diagnosis import build_materials
    (tmp_path/'execution.json').write_text(json.dumps(e),encoding='utf-8')
    material,_=build_materials(dict(question=e['manifest']['original_question'],run_id=e['run_id'],status='incomplete'),tmp_path)
    assert any('failed_supplements' in str(error) for error in material['known_errors'])


def report_request(e, request_id, groups=1):
    return {'source_run_id':e['run_id'], 'groups': [dict(group_id=f'g{i}', result={'source_run_id':e['run_id'], 'status': 'references_validated', 'structured_output': {
        'review_flags': [{'followup_request_id': request_id}]}}, verification={'status': 'needs_review'}) for i in range(groups)]}


def test_repeated_flags_execute_only_one_lookup(monkeypatch):
    e = trial_execution()
    candidate = next(c for c in followup.followup_catalog(e) if c['tool'] == 'get_publication_by_pmid')
    calls = []
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: calls.append(kw) or publication(**kw))
    augmented, requests = followup.execute_followups(e, report_request(e, candidate['request_id'], 3))
    assert len(calls) == 1
    assert len(requests[0]['origin_flags']) == 3


def test_unmapped_gap_does_not_guess_parameters():
    e = trial_execution()
    augmented, requests = followup.execute_followups(e, report_request(e, None))
    assert augmented['calls'] == e['calls']
    assert requests[0]['status'] == 'unmapped'


def test_model_cannot_invent_a_request_or_conflict_with_study_subject():
    gap = {'question_id': 'Q1', 'evidence_ids': [], 'missing_material': 'Status', 'followup_request_id': 'fake'}
    selected = ScopedMaterialHandoff.model_validate({'claims': [], 'review_flags': [gap]})
    with pytest.raises(ValueError, match='Unknown'):
        followup.validate_followup_selection(selected, [])
    candidate = next(c for c in followup.followup_catalog(trial_execution()) if c['tool'] == 'get_clinical_trial')
    gap.update(followup_request_id=candidate['request_id'], subject_ref='NCT99999999')
    with pytest.raises(ValueError, match='conflicts'):
        followup.validate_followup_selection(ScopedMaterialHandoff.model_validate({'claims': [], 'review_flags': [gap]}), [candidate])


def test_next_page_uses_exact_original_search_and_stops_after_one_round(monkeypatch):
    e = execution()
    e['calls'] = [e['calls'][4]]
    c = e['calls'][0]
    c.update(tool='search_publications', arguments={'query': '"PDAC" AND KRAS'})
    c['raw_response'].update(next_cursor_mark='native-next', truncated=True)
    e['steps'] = [e['steps'][4]]
    candidate = next(c for c in followup.followup_catalog(e) if c['tool'] == 'search_publications')
    assert candidate['arguments'] == {'query': '"PDAC" AND KRAS', 'cursor_mark': 'native-next'}
    def page(**kw):
        assert kw == candidate['arguments']
        return {'source_url': 'https://example.org/page2', 'status': 'success', 'records': [],
                'total_count': 50, 'truncated': True, 'next_cursor_mark': 'third'}
    monkeypatch.setitem(followup.TOOLS, 'search_publications', page)
    augmented, _ = followup.execute_followups(e, report_request(e, candidate['request_id']))
    third = next(c for c in followup.followup_catalog(augmented) if c['arguments'].get('cursor_mark') == 'third')
    _, decisions = followup.execute_followups(augmented, report_request(augmented, third['request_id']))
    assert decisions[0]['status'] == 'round_limit_reached'


def test_native_pmcid_produces_fulltext_binding_without_guessing_url():
    e = execution()
    e['calls'][4]['raw_response']['records'][0]['pmcid'] = 'PMC123456'
    candidate = next(c for c in followup.followup_catalog(e) if c['tool'] == 'get_open_access_full_text')
    assert candidate['arguments'] == {'pmcid': 'PMC123456'}
    assert candidate['origins'][0]['json_pointer'] == '/records/0/pmcid'


def test_fulltext_native_xml_is_preserved_in_preparation():
    e = execution()
    c = deepcopy(e['calls'][4])
    c.update(call_id='xml', step_id='xml', tool='get_open_access_full_text', arguments={'pmcid': 'PMC123456'},
             raw_response={'status': 'success', 'record_id': 'PMC123456', 'raw_xml': '<article>native</article>'})
    e['calls'].append(c)
    e['steps'].append({'step_id': 'xml', 'status': 'success'})
    p = bridge.prepare_execution(e)
    record = next(r for r in p.source_records if r.execution_origin['call_id'] == 'xml')
    assert record.raw_record['raw_xml'] == '<article>native</article>'


@pytest.mark.parametrize('identifier,tool,args', [
    ('NCT12345678', 'get_clinical_trial', {'nct_id': 'NCT12345678'}),
    ('PMC123456', 'get_open_access_full_text', {'pmcid': 'PMC123456'}),
])
def test_explicit_question_locator_dispatches_correct_tool(monkeypatch, identifier, tool, args):
    e = trial_execution()
    e['manifest']['original_question'] = f'Please retrieve {identifier}'
    candidate = next(c for c in followup.followup_catalog(e) if c['tool'] == tool and c['arguments'] == args)
    assert candidate['origins'] == [{'reference_scope': 'manifest', 'json_pointer': '/original_question'}]
    called = []
    monkeypatch.setitem(followup.TOOLS, tool, lambda **kw: called.append(kw) or {
        'source_url': 'https://example.org', 'status': 'not_found'})
    _, decisions = followup.execute_followups(e, report_request(e, candidate['request_id']))
    assert called == [args]
    assert decisions[0]['status'] == 'not_found'


# --- Layout 1.1 attempts (organize_execution(run, client), resume_organization) ---

class HardStop(BaseException):
    """Process killed at a write: no except clause of the writer runs."""


def _stop_at(monkeypatch, stop=None, after=False):
    """Every run file write of the 1.1 writer (RunDirectory seal / ckpt, manifest commit) -> names list; HardStop at
    write number `stop`, before its replace or after it."""
    import run_layout
    import stage_artifacts
    from run_records import write_text as real
    names = []
    def write(path, text, encoding='utf-8', newline=None):
        names.append(Path(path).name)
        if len(names) == stop and not after:
            raise HardStop
        real(path, text, encoding, newline)
        if len(names) == stop and after:
            raise HardStop
    monkeypatch.setattr(run_layout, 'write_text', write)
    monkeypatch.setattr(stage_artifacts, 'write_text', write)
    return names


def _manifest(run):
    """Committed manifest on disk, attempt timing removed (differs per run)."""
    document = json.loads((run.directory / 'summary.json').read_text(encoding='utf-8'))
    document['stages'].get('organization', {}).pop('elapsed_seconds', None)
    return document


def _records(run):
    from agent2_material import Agent2MaterialReader
    return len(Agent2MaterialReader(run.directory / 'summary.json').records)


def _followup_mocks(monkeypatch, lookup=publication):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: lookup(**kw))


def _untimed(value):
    """Without `generated_at` timestamps (organizer results, preparations): they differ per call."""
    if isinstance(value, dict):
        return {k: _untimed(v) for k, v in value.items() if k != 'generated_at'}
    return [_untimed(v) for v in value] if isinstance(value, list) else value


def _links_removed(report):
    """Organizer report without layout-owned keys (version, delivery copy, file links) and timestamps."""
    report = _untimed(report)
    for key in ('schema_version', 'material_delivery', 'prepared_input_file', 'source_execution_file'):
        report.pop(key, None)
    for key in ('execution_file', 'prepared_input_file'):
        report['followup'].pop(key, None)
    for entry in report['supplements'] + report['followup']['failed_supplements']:
        entry.pop('prepared_input_file')
    return report


def _content(path):
    return _untimed(json.loads(Path(path).read_text(encoding='utf-8')))


def test_layout_1_1_attempt_has_the_legacy_research_output(monkeypatch, tmp_path):
    """Same organizer, follow-up and supplement results in both layouts; only links and the delivery copy differ."""
    from test_execution_organization import layout_run
    from interrupt_flows import _clock
    _followup_mocks(monkeypatch)
    monkeypatch.setattr(followup, 'datetime', _clock('fixed'))  # follow-up fetch time, else per-run
    e = trial_execution()
    legacy = bridge.organize_execution(e, object(), tmp_path / 'legacy' / 'organization.json')
    run = layout_run(e, tmp_path / 'run')
    report = bridge.organize_execution(run, object())
    assert report['supplements'] and _links_removed(report) == _links_removed(legacy)
    at_run = lambda name: run.directory / name
    pairs = [(legacy['prepared_input_file'], at_run(report['prepared_input_file'])),
             (legacy['followup']['execution_file'], at_run(report['followup']['execution_file'])),
             (legacy['followup']['prepared_input_file'], at_run(report['followup']['prepared_input_file']))]
    pairs += [(a['prepared_input_file'], at_run(b['prepared_input_file']))
              for a, b in zip(legacy['supplements'], report['supplements'])]
    assert all(_content(a) == _content(b) for a, b in pairs)
    assert report['followup']['execution_file'] == 'organization.1.followup.execution.json'
    assert report['supplements'][0]['prepared_input_file'] == 'organization.1.supplement.1.preparation.json'
    manifest = run.manifest
    assert manifest.material.model_dump() == dict(execution='organization.1.followup.execution.json',
                                                  preparation='organization.1.followup.preparation.json')
    assert manifest.stages.organization.followup_status == 'one_round_finished'
    assert _records(run) == 2  # base call record + PMID 456


@pytest.mark.parametrize('flow', ['initial', 'reorganize'])
def test_layout_1_1_hard_stop_at_any_write_leaves_a_committed_manifest(monkeypatch, tmp_path, flow):
    """Unit-level hard-stop check (S3 runs the full property): at every write, before or after its replace, summary.json
    is the last commit that completed and Agent 2 loads it. initial: pair P -> B -> F in order; reorganize (Q4 b):
    attempt 1's pair until attempt 2's final commit."""
    from run_layout import RunDirectory
    from test_execution_organization import layout_run
    _followup_mocks(monkeypatch)
    e = trial_execution()
    def start(directory):
        run = layout_run(e, directory)
        if flow == 'reorganize':
            bridge.organize_execution(run, object())
        return RunDirectory.open(directory)
    reference = start(tmp_path / 'reference')
    committed = [_manifest(reference)]
    names = _stop_at(monkeypatch)
    real_commit = RunDirectory.commit
    def commit(self, document):
        result = real_commit(self, document)
        committed.append((len(names), _manifest(self)))
        return result
    monkeypatch.setattr(RunDirectory, 'commit', commit)
    bridge.organize_execution(reference, object())
    monkeypatch.setattr(RunDirectory, 'commit', real_commit)
    initial, commits = committed[0], committed[1:]
    assert len(commits) == (3 if flow == 'initial' else 2)  # per-phase pairs only without a committed preparation
    classes = []
    for stop in range(1, len(names) + 1):
        for after in (False, True):
            _stop_at(monkeypatch)  # count-only while the run is set up
            run = start(tmp_path / f'{stop}-{after}')
            _stop_at(monkeypatch, stop, after)
            with pytest.raises(HardStop):
                bridge.organize_execution(run, object())
            done = [m for at, m in commits if at < stop or (after and at == stop)]
            assert _manifest(run) == (done[-1] if done else initial), (stop, after, names[stop - 1])
            classes.append(_records(run) if run.manifest.material.preparation else 0)
    if flow == 'initial':
        assert classes == sorted(classes) and set(classes) == {0, 1, 2}
    else:
        assert set(classes) == {2}
        assert _manifest(RunDirectory.open(tmp_path / f'{len(names)}-False'))['material']['preparation'] == \
            'organization.1.followup.preparation.json'


def test_layout_1_1_caught_error_commits_the_attempt_pair_and_resume_continues_it(monkeypatch, tmp_path):
    """Q4 b caught error: attempt 2 of an organized run raises in the follow-up -> its base pair is committed and it
    stays working; resume_organization continues it as attempt 3, never writing attempt 2 again."""
    from run_layout import RunDirectory
    from test_execution_organization import layout_run
    _followup_mocks(monkeypatch)
    run = layout_run(trial_execution(), tmp_path / 'run')
    bridge.organize_execution(run, object())
    real = bridge.execute_followups
    def failing(*args, **kwargs):
        raise RuntimeError('follow-up execution failed')
    monkeypatch.setattr(bridge, 'execute_followups', failing)
    with pytest.raises(RuntimeError, match='follow-up execution failed'):
        bridge.organize_execution(run, object())
    manifest = RunDirectory.open(run.directory).manifest
    assert manifest.material.model_dump() == dict(execution='execution.json',
                                                  preparation='organization.2.preparation.json')
    assert manifest.working.organization == 'organization.2.json' and manifest.status == 'running'
    assert manifest.files.organization == 'organization.1.json'  # last finished attempt
    assert _records(run) == 1
    interrupted = (run.directory / 'organization.2.json').read_bytes()
    monkeypatch.setattr(bridge, 'execute_followups', real)
    report = bridge.resume_organization(RunDirectory.open(run.directory), object())
    assert report['resumed_from'] == 'organization.2.json'
    assert report['prepared_input_file'] == 'organization.2.preparation.json'
    assert report['followup']['status'] == 'one_round_finished' and report['supplements']
    manifest = RunDirectory.open(run.directory).manifest
    assert manifest.material.model_dump() == dict(execution='organization.3.followup.execution.json',
                                                  preparation='organization.3.followup.preparation.json')
    assert (manifest.files.organization, manifest.working.organization) == ('organization.3.json', None)
    assert (run.directory / 'organization.2.json').read_bytes() == interrupted
    assert _records(run) == 2
    with pytest.raises(ValueError, match='no organizer attempt to resume'):
        bridge.resume_organization(RunDirectory.open(run.directory), object())


def test_layout_1_1_a_second_interrupted_resume_resumes(monkeypatch, tmp_path):
    """Attempt 3 resumes attempt 2 and fails in its follow-up too: it carries attempt 2's first-pass preparation link,
    so resuming attempt 3 (attempt 4) accepts that link via resumed_from, not attempt 3's own family name."""
    from run_layout import RunDirectory
    from test_execution_organization import layout_run
    _followup_mocks(monkeypatch)
    run = layout_run(trial_execution(), tmp_path / 'run')
    bridge.organize_execution(run, object())
    real = bridge.execute_followups
    def failing(*args, **kwargs):
        raise RuntimeError('follow-up execution failed')
    monkeypatch.setattr(bridge, 'execute_followups', failing)
    with pytest.raises(RuntimeError):
        bridge.organize_execution(run, object())
    with pytest.raises(RuntimeError):
        bridge.resume_organization(RunDirectory.open(run.directory), object())
    assert RunDirectory.open(run.directory).manifest.working.organization == 'organization.3.json'
    monkeypatch.setattr(bridge, 'execute_followups', real)
    report = bridge.resume_organization(RunDirectory.open(run.directory), object())
    assert (report['resumed_from'], report['prepared_input_file']) == ('organization.3.json',
                                                                       'organization.2.preparation.json')
    assert report['followup']['status'] == 'one_round_finished'
    assert RunDirectory.open(run.directory).manifest.files.organization == 'organization.4.json'
    assert _records(run) == 2


def test_layout_1_1_resume_refuses_an_unfinished_first_pass(monkeypatch, tmp_path):
    from run_layout import RunDirectory
    from test_execution_organization import layout_run
    _followup_mocks(monkeypatch)
    probe = layout_run(trial_execution(), tmp_path / 'probe')
    names = _stop_at(monkeypatch)
    bridge.organize_execution(probe, object())
    run = layout_run(trial_execution(), tmp_path / 'run')
    _stop_at(monkeypatch, names.index('summary.json') + 2)  # first write after the attempt start commit
    with pytest.raises(HardStop):
        bridge.organize_execution(run, object())
    run = RunDirectory.open(run.directory)
    assert run.manifest.working.organization == 'organization.1.json'
    with pytest.raises(ValueError, match='first pass incomplete'):
        bridge.resume_organization(run, object())


def test_layout_1_1_resume_restarts_from_the_first_pass_status(monkeypatch, tmp_path):
    """Stop at the final commit of an attempt whose PMID lookup errored (follow-up lowered it to incomplete): the
    resumed attempt starts from the first-pass status, so a successful retry ends as a fresh run does."""
    from run_layout import RunDirectory
    from test_execution_organization import layout_run
    failed = lambda **kw: {'source_url': 'https://example.org/456', 'status': 'error', 'raw_record': None,
                           'error': 'lookup failed'}
    _followup_mocks(monkeypatch, failed)
    probe = layout_run(trial_execution(), tmp_path / 'probe')
    names = _stop_at(monkeypatch)
    assert bridge.organize_execution(probe, object())['status'] == 'incomplete'
    final_commit = len(names) - names[::-1].index('summary.json')
    run = layout_run(trial_execution(), tmp_path / 'run')
    _stop_at(monkeypatch, final_commit)  # before its replace
    with pytest.raises(HardStop):
        bridge.organize_execution(run, object())
    run = RunDirectory.open(run.directory)
    assert run.manifest.working.organization == 'organization.1.json'
    _stop_at(monkeypatch)
    _followup_mocks(monkeypatch)
    report = bridge.resume_organization(run, object())
    assert report['followup']['requests'][0]['status'] == 'success' and report['supplements']
    assert report['status'] == run.manifest.status == 'references_validated'


def test_layout_1_1_resume_refuses_a_checkpoint_linking_another_preparation(monkeypatch, tmp_path):
    """The working checkpoint's preparation link must be its own first-pass preparation of the base execution: a link
    to attempt 1's follow-up preparation is refused before any commit, so a caught error cannot commit it as material
    and the committed pair Agent 2 reads stays."""
    from run_layout import RunDirectory
    from test_execution_organization import layout_run
    _followup_mocks(monkeypatch)
    run = layout_run(trial_execution(), tmp_path / 'run')
    bridge.organize_execution(run, object())
    def failing(*args, **kwargs):
        raise RuntimeError('follow-up execution failed')
    monkeypatch.setattr(bridge, 'execute_followups', failing)
    with pytest.raises(RuntimeError):
        bridge.organize_execution(run, object())
    attempt = run.directory / 'organization.2.json'
    document = json.loads(attempt.read_text(encoding='utf-8'))
    document['prepared_input_file'] = 'organization.1.followup.preparation.json'
    attempt.write_text(json.dumps(document), encoding='utf-8')
    committed = (run.directory / 'summary.json').read_bytes()
    with pytest.raises(ValueError, match='not the base-execution pair'):
        bridge.resume_organization(RunDirectory.open(run.directory), object())
    assert (run.directory / 'summary.json').read_bytes() == committed


def _wrong_group_id(groups):
    groups[0]['group_id'] = groups[0]['result']['group_id'] = 'not-a-prepared-group'


def _altered_verification(groups):
    groups[0]['verification'] = dict(groups[0].get('verification') or {}, status='altered')


@pytest.mark.parametrize('change,message', [
    (list.clear, 'do not correspond to the prepared groups'),
    (_wrong_group_id, 'do not correspond to the prepared groups'),
    (_altered_verification, 'does not hold against the recomputed preparation'),
], ids=['no-groups', 'wrong-group-id', 'altered-verification'])
def test_layout_1_1_resume_refuses_copied_groups_that_do_not_hold(monkeypatch, tmp_path, change, message):
    """The working checkpoint's preparation is byte-equal, but its copied first-pass groups must hold against it too
    (reverify_first_pass, the legacy resume's rule): refused before any commit, the committed pair stays."""
    from run_layout import RunDirectory
    from test_execution_organization import layout_run
    _followup_mocks(monkeypatch)
    run = layout_run(trial_execution(), tmp_path / 'run')
    bridge.organize_execution(run, object())
    def failing(*args, **kwargs):
        raise RuntimeError('follow-up execution failed')
    monkeypatch.setattr(bridge, 'execute_followups', failing)
    with pytest.raises(RuntimeError):
        bridge.organize_execution(run, object())
    attempt = run.directory / 'organization.2.json'
    document = json.loads(attempt.read_text(encoding='utf-8'))
    change(document['groups'])
    attempt.write_text(json.dumps(document), encoding='utf-8')
    committed = (run.directory / 'summary.json').read_bytes()
    with pytest.raises(ValueError, match=message):
        bridge.resume_organization(RunDirectory.open(run.directory), object())
    assert (run.directory / 'summary.json').read_bytes() == committed
    assert not (run.directory / 'organization.3.json').exists()
    assert not any(p.name.startswith('organization.3') for p in run.directory.iterdir())
    assert _records(run) == 1

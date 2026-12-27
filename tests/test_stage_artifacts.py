"""Typed stage artifacts: real writers round-trip through the gate; prior versions load or fail by version; no APIs."""
import json
import os
import subprocess
from pathlib import Path

import pytest

import agent1_workflow as workflow
import automatic_followup as followup
import evidence_organizer
import execution_organization as bridge
import plan_execution
from agent2_material import Agent2MaterialReader
from run_records import TEMP_PREFIX, same_json
from stage_artifacts import (
    ArtifactVersionError, OrganizationReport, RunManifest, check_execution, check_manifest,
    load_agent2_report, load_execution, load_linked_run, load_manifest, load_organization, load_organization_attempt,
    load_summary, save_execution,
    save_organization,
)
from legacy_summary import write_legacy_summary
from test_automatic_followup import organizer, publication, trial_execution
from run_layout import RunDirectory
from test_legacy_runs import materialize
from test_run_layout import manifest_run, organization_document
from test_executable_inventory import runtime_payload
from test_execution_organization import execution as base_execution, fake_stream
from test_plan_execution import fake_graphql


def _raw(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _round_trip(loader, path):
    model = loader(path)
    assert model.source_version == '1.0'
    assert same_json(model.document(), _raw(path))
    return model


class _HardStop(BaseException):
    """Process killed: no `except Exception` error path runs."""


def _workflow(monkeypatch, tmp_path, case, path=None):
    payload = runtime_payload()
    payload['plan_steps'][2]['sources'] = ['open_targets']
    path = tmp_path / 'run' if path is None else path
    seen = []

    def planner(*args):
        seen.append((path / 'summary.json').read_text(encoding='utf-8'))  # summary while the planner runs
        return {'status': 'response_received', 'finish_reason': 'stop', 'response_text': json.dumps(payload)}
    monkeypatch.setattr(workflow, 'stream_nim_completion', planner)

    def source(query, variables):
        if 'queryString' in variables:
            return {'search': {'hits': [{'id': 'D', 'name': payload['entities'][0]['mention']}]}}
        if case == 'source_only':
            raise RuntimeError('source failed')
        return fake_graphql(query, variables)
    monkeypatch.setattr(plan_execution.ot, '_graphql', source)

    def interrupted(*args, **kwargs):
        raise RuntimeError('Organizer interrupted')
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', interrupted if case == 'failed' else fake_stream)
    monkeypatch.setattr(workflow, 'diagnose_failure', lambda *args: {'status': 'not_called_external', 'adopted': False})
    if case == 'hard_stop':  # killed right after the first organization checkpoint (and its attempt-start commit)
        real = bridge._RunAttempt.save

        def stop(self, report):
            real(self, report)
            raise _HardStop
        monkeypatch.setattr(bridge._RunAttempt, 'save', stop)
        with pytest.raises(_HardStop):
            workflow.run_query(payload['original_question'], object(), path, legacy_organizer=True)
        monkeypatch.setattr(bridge._RunAttempt, 'save', real)
    elif case == 'failed':
        with pytest.raises(RuntimeError, match='Organizer interrupted'):
            workflow.run_query(payload['original_question'], object(), path, legacy_organizer=True)
    else:
        workflow.run_query(payload['original_question'], object(), path, legacy_organizer=True)
    return path, seen


def _manifest(path):
    manifest = load_manifest(path)
    assert manifest.source_version == '1.1' and same_json(manifest.document(), _raw(path))
    return manifest


def test_running_manifest_is_layout_1_1(monkeypatch, tmp_path):
    path, seen = _workflow(monkeypatch, tmp_path, 'complete')
    running = check_manifest(json.loads(seen[0]))
    assert running.status == 'running' and running.stages.planner is None and running.material is None


def test_complete_run_links_manifest_execution_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'complete')
    manifest = _manifest(path / 'summary.json')
    assert manifest.status == 'references_validated' and manifest.stages.organization is not None
    _round_trip(load_execution, path / manifest.material.execution)
    organization = load_organization_attempt(path / manifest.files.organization)
    run = load_linked_run(path / 'summary.json')
    assert run.organization.status == organization.status and run.execution['run_id'] == manifest.run_id
    assert Path(run.preparation_path) == (path / 'organization.1.preparation.json').resolve()
    assert Agent2MaterialReader(path / 'summary.json').preparation is not None


def test_source_only_run_keeps_execution_without_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'source_only')
    manifest = _manifest(path / 'summary.json')
    assert manifest.status == 'blocked_at_execution' and not list(path.glob('organization*'))
    run = load_linked_run(path / 'summary.json')
    assert run.organization is None and run.preparation_path is None and run.execution['calls']
    assert Agent2MaterialReader(path / 'summary.json').preparation is None


def test_failed_run_keeps_original_error_and_interrupted_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'failed')
    organization = load_organization_attempt(path / 'organization.1.json')
    assert organization.status == 'running' and organization.groups == []  # interrupted before the first group
    manifest = _manifest(path / 'summary.json')
    assert manifest.status == 'workflow_error'
    assert manifest.original_error['type'] == 'RuntimeError'
    assert manifest.original_error['causes'][0]['message'] == 'Organizer interrupted'
    # Initial run: the attempt's first complete pair is committed as written (Q4 b).
    assert (manifest.material.execution, manifest.material.preparation) == \
        ('execution.json', 'organization.1.preparation.json')
    assert load_linked_run(path / 'summary.json').preparation_path is not None


@pytest.fixture
def followup_run(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    e = trial_execution()
    save_execution(e, tmp_path / 'execution.json')
    report = bridge.organize_execution(e, object(), tmp_path / 'organization.json',
                                       execution_path=tmp_path / 'execution.json')
    assert report['followup'].get('execution_file')
    write_legacy_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                      status=report['status'], output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test',
                                    organization_file=str((tmp_path / 'organization.json').resolve()),
                                    material_delivery=report['material_delivery'])), tmp_path / 'summary.json')
    return tmp_path, report


def test_followup_run_uses_effective_pair_and_preserves_original_values(followup_run):
    path, report = followup_run
    _round_trip(load_organization, path / 'organization.json')
    augmented = _round_trip(load_execution, report['followup']['execution_file'])
    run = load_linked_run(path / 'summary.json')
    assert Path(run.execution_path) == Path(report['followup']['execution_file']).resolve()
    assert Path(run.preparation_path) == Path(report['followup']['prepared_input_file']).resolve()
    assert len(augmented.calls) > len(load_execution(path / 'execution.json').calls)
    Agent2MaterialReader(path / 'summary.json')


@pytest.mark.parametrize('damage', ['original_value', 'question', 'clarification', 'run'])
def test_linked_run_rejects_inconsistent_files(followup_run, damage):
    path, report = followup_run
    target = {'original_value': report['followup']['execution_file'], 'question': path / 'summary.json',
              'clarification': path / 'summary.json',
              'run': path / 'organization.json'}[damage]
    data = _raw(target)
    if damage == 'original_value':
        data['calls'][0]['arguments']['edited'] = True
    elif damage == 'question':
        data['question'] += ' (edited)'
    elif damage == 'clarification':
        data['research_clarification'] = {'edited': True}
    else:
        data['source_run_id'] = 'other'
    Path(target).write_text(json.dumps(data), encoding='utf-8')
    if damage == 'original_value':  # same run, question and context: the consumer's recompute is the check
        with pytest.raises(ValueError, match='differs from source execution'):
            Agent2MaterialReader(path / 'summary.json')
    else:
        with pytest.raises(ValueError, match='Linked run'):
            load_linked_run(path / 'summary.json')


def _edit(path, change):
    data = _raw(path)
    change(data)
    Path(path).write_text(json.dumps(data), encoding='utf-8')


@pytest.mark.parametrize('layout', ['1.1', 'legacy'])
def test_a_summary_opened_through_a_link_in_another_directory_finds_its_siblings(monkeypatch, tmp_path, layout):
    # The summary path is resolved before its names are anchored. 1.1: hard_stop after the first organization
    # checkpoint; legacy (as 6206aad): no summary organization link -> sibling organization.json lookup. Native file
    # symlinks need a privilege on Windows -> simulated alias.
    if layout == '1.1':
        path, _ = _workflow(monkeypatch, tmp_path, 'hard_stop')
        organization, preparation, records = None, 'organization.1.preparation.json', 3
    else:
        path = materialize('organization-base', tmp_path)
        organization, preparation, records = 'organization.json', 'organization.preparation.json', 1
    alias = tmp_path / 'elsewhere' / 'summary.json'
    alias.parent.mkdir()
    try:
        alias.symlink_to(path / 'summary.json')
    except OSError:  # WinError 1314: resolve() maps the alias as the OS would
        real = Path.resolve
        monkeypatch.setattr(Path, 'resolve', lambda self, strict=False: (
            real(path / 'summary.json') if self == alias else real(self, strict)))
    run = load_linked_run(alias)
    assert run.summary_path == (path / 'summary.json').resolve()
    assert run.organization_path == (organization and str((path / organization).resolve()))
    assert Path(run.preparation_path) == (path / preparation).resolve()
    assert len(Agent2MaterialReader(alias).records) == records  # the full pair, not a source-only partial


def _relative_run(monkeypatch, tmp_path, case, via='runs'):
    """A run written with the relative output path `<via>/r1` from cwd `tmp_path/writer`; returns its run directory as
    the writer named it (absolute, `via` unresolved). `followup`: legacy bare-file organize + legacy summary; else
    run_query (layout 1.1)."""
    monkeypatch.chdir(tmp_path / 'writer')
    run = Path(via, 'r1')
    if case == 'followup':
        monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
        monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
        e = trial_execution()
        run.mkdir(parents=True)
        save_execution(e, run / 'execution.json')
        report = bridge.organize_execution(e, object(), run / 'organization.json', execution_path=run / 'execution.json')
        write_legacy_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                          status=report['status'], output_dir=str(run.resolve()), elapsed_seconds=0.0, stages={},
                          delivery=dict(execution_file=str((run / 'execution.json').resolve()),
                                        analysis_step_ids=[], scope='test',
                                        organization_file=str((run / 'organization.json').resolve()),
                                        material_delivery=report['material_delivery'])), run / 'summary.json')
    else:
        _workflow(monkeypatch, tmp_path, case, path=run)
    return tmp_path / 'writer' / run


def _main_shaped(run, via='runs'):
    """As main (6206aad) saved it: unversioned, organization prepared_input_file relative to the writer."""
    _edit(run / 'summary.json', lambda d: d.pop('schema_version'))
    _edit(run / 'organization.json', lambda d: (d.pop('schema_version'),
                                                d.update(prepared_input_file=f'{via}/r1/organization.preparation.json')))


# shape: '1.1' = run_query's manifest; 'current' = legacy 1.0 writer; 'main' = legacy as main (6206aad) saved it.
LAYOUT_CASES = [
    ('complete', 'organization.1.preparation.json', '1.1'),
    ('failed', 'organization.1.preparation.json', '1.1'),  # Organizer interrupted after its first checkpoint
    ('followup', 'organization.followup.preparation.json', 'current'),
    ('followup', 'organization.followup.preparation.json', 'main'),
]


@pytest.mark.parametrize('reader_cwd', ['other', 'run'])
@pytest.mark.parametrize('case,preparation,shape', LAYOUT_CASES)
def test_a_run_written_with_a_relative_output_path_loads_from_any_cwd(monkeypatch, tmp_path, case, preparation,
                                                                     reader_cwd, shape):
    (tmp_path / 'writer').mkdir()
    run = _relative_run(monkeypatch, tmp_path, case)
    if shape == 'main':
        _main_shaped(run)
    (tmp_path / 'other').mkdir()
    monkeypatch.chdir(tmp_path / 'other' if reader_cwd == 'other' else run)  # 'run': runs/r1/... would nest
    linked = load_linked_run(run / 'summary.json')
    assert Path(linked.preparation_path) == run / preparation
    assert Agent2MaterialReader(run / 'summary.json').preparation is not None


@pytest.mark.parametrize('reader_cwd', ['writer', 'other'])
@pytest.mark.parametrize('case,preparation,shape', LAYOUT_CASES + [
    ('hard_stop', 'organization.1.preparation.json', '1.1')])  # no organization in the manifest's files yet
def test_a_run_written_through_a_junction_loads_as_the_writer_recorded_it(monkeypatch, tmp_path, case, preparation,
                                                                         reader_cwd, shape):
    # Writer cwd `writer`, output path `junction6/r1`, junction6 -> runs. 1.1: names anchored on the resolved summary
    # path; legacy: writers record links resolved (runs/r1/...) and main a relative prepared_input_file
    # (junction6/r1/...); linked paths are never realpath-resolved on load.
    (tmp_path / 'writer' / 'runs').mkdir(parents=True)
    made = subprocess.run(['cmd', '/c', 'mklink', '/J', 'junction6', 'runs'], cwd=tmp_path / 'writer',
                          capture_output=True, text=True) if os.name == 'nt' else None
    if made is None or made.returncode:
        pytest.skip(f'junction creation refused: {made.stdout + made.stderr if made else "not Windows"}')
    run = _relative_run(monkeypatch, tmp_path, case, via='junction6')
    if shape == 'main':
        _main_shaped(run, via='junction6')
    (tmp_path / 'other').mkdir()
    if reader_cwd == 'other':
        monkeypatch.chdir(tmp_path / 'other')
        summary = run / 'summary.json'
    else:
        summary = Path('junction6', 'r1', 'summary.json')
    linked = load_linked_run(summary)
    physical = (tmp_path / 'writer' / 'runs' / 'r1').resolve()
    # Legacy: selected through a delivery's preparation_file, which every writer records resolved.
    assert os.path.normcase(linked.preparation_path) == os.path.normcase(physical / preparation)
    assert Agent2MaterialReader(summary).preparation is not None


def _stopped_after_save(monkeypatch, tmp_path, stop):
    """organize_execution hard-stopped right after its `stop`-th organization save; summary names the execution."""
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    e = trial_execution()
    save_execution(e, tmp_path / 'execution.json')
    write_legacy_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                      status='running', output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test')), tmp_path / 'summary.json')
    real, saves = bridge.save_organization, []

    def counted(report, path):
        real(report, path)
        saves.append(path)
        if len(saves) == stop:
            raise RuntimeError('hard stop')
    monkeypatch.setattr(bridge, 'save_organization', counted)
    with pytest.raises(RuntimeError, match='hard stop'):
        bridge.organize_execution(e, object(), tmp_path / 'organization.json', execution_path=tmp_path / 'execution.json')
    monkeypatch.setattr(bridge, 'save_organization', real)
    return e


@pytest.mark.parametrize('shape', ['current', 'main'])
def test_finish_followup_retry_after_the_followup_preparation_checkpoint(monkeypatch, tmp_path, shape):
    e = _stopped_after_save(monkeypatch, tmp_path, 5)  # save 5: follow-up preparation written
    if shape == 'main':
        _edit(tmp_path / 'organization.json', lambda d: d.pop('schema_version'))
    report = bridge.finish_followup(e, _raw(tmp_path / 'organization.json'), object(), tmp_path / 'organization.json')
    assert report['schema_version'] == '1.0' and report['followup']['status'] == 'one_round_finished'
    assert _raw(tmp_path / 'organization.json')['schema_version'] == '1.0'  # a main checkpoint is upgraded
    reader = Agent2MaterialReader(tmp_path / 'summary.json')
    assert (Path(reader.delivery['execution_file']).name, Path(reader.delivery['preparation_file']).name) == \
        ('organization.followup.execution.json', 'organization.followup.preparation.json')


@pytest.mark.parametrize('older', [
    lambda d: d.update(initial_groups=[]),  # prior-generation key
    lambda d: d.pop('material_delivery'),  # organizer before native material delivery
])
def test_a_retry_on_an_older_organization_stays_legacy(monkeypatch, tmp_path, older):
    e = _stopped_after_save(monkeypatch, tmp_path, 5)
    _edit(tmp_path / 'summary.json', lambda d: d.pop('schema_version'))
    _edit(tmp_path / 'organization.json', lambda d: (d.pop('schema_version'), older(d)))
    report = bridge.finish_followup(e, _raw(tmp_path / 'organization.json'), object(), tmp_path / 'organization.json')
    assert report['followup']['status'] == 'one_round_finished'
    saved = _raw(tmp_path / 'organization.json')
    assert 'schema_version' not in saved  # written as main did
    assert load_organization(tmp_path / 'organization.json').source_version == '0'
    run = load_linked_run(tmp_path / 'summary.json')  # legacy best-effort chain
    assert Path(run.execution_path).name == 'organization.followup.execution.json'
    assert Agent2MaterialReader(tmp_path / 'summary.json').preparation is not None


def test_a_second_run_organized_into_the_same_output_path_loads_the_second_run(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    for run_id in ('first-run', 'second-run'):
        e = dict(trial_execution(), run_id=run_id)
        save_execution(e, tmp_path / 'execution.json')
        report = bridge.organize_execution(e, object(), tmp_path / 'organization.json',
                                           execution_path=tmp_path / 'execution.json')
    assert _raw(tmp_path / 'organization.json')['source_run_id'] == 'second-run'
    (tmp_path / 'summary.json').unlink(missing_ok=True)
    write_legacy_summary(dict(schema_version='1.0', run_id='second-run', question=e['manifest']['original_question'],
                      status=report['status'], output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test',
                                    organization_file=str((tmp_path / 'organization.json').resolve()),
                                    material_delivery=report['material_delivery'])), tmp_path / 'summary.json')
    assert Agent2MaterialReader(tmp_path / 'summary.json').run_id == 'second-run'


def _organized(monkeypatch, tmp_path, kind):
    """Real organize_execution follow-up writer + legacy summary fixture; kind 'cached' (zero network calls) or 'error'."""
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    e = trial_execution()
    if kind == 'cached':  # test_automatic_followup.test_cached_material_reused_without_network: zero network calls
        cached = json.loads(json.dumps(base_execution()['calls'][4]))
        cached['raw_response']['records'] = [publication('456')['raw_record'], {'id': '999', 'source': 'MED'}]
        e['calls'].append(cached)
        e['steps'].append({'step_id': cached['step_id'], 'status': 'success'})
        monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: pytest.fail('cached'))
    else:
        monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: {
            'source_url': 'https://example.org/456', 'status': 'error', 'raw_record': None, 'error': 'error'})
    save_execution(e, tmp_path / 'execution.json')
    report = bridge.organize_execution(e, object(), tmp_path / 'organization.json',
                                       execution_path=tmp_path / 'execution.json')
    write_legacy_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                      status=report['status'], output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test',
                                    organization_file=str((tmp_path / 'organization.json').resolve()),
                                    material_delivery=report['material_delivery'])), tmp_path / 'summary.json')
    return report


@pytest.mark.parametrize('kind,status', [('cached', 'completed'), ('error', 'incomplete')])
def test_writer_followups_round_trip(monkeypatch, tmp_path, kind, status):
    _organized(monkeypatch, tmp_path, kind)
    run = load_linked_run(tmp_path / 'summary.json')
    assert Path(run.execution_path) == (tmp_path / 'organization.followup.execution.json').resolve()
    assert run.execution['status'] == status
    assert Agent2MaterialReader(tmp_path / 'summary.json').preparation is not None

def test_unversioned_summary_without_question_uses_the_execution_question(followup_run):
    path, _ = followup_run
    _edit(path / 'summary.json', lambda d: (d.pop('schema_version'), d.pop('question')))
    _edit(path / 'organization.json', lambda d: d.update(research_question='Another question?'))
    with pytest.raises(ValueError, match='organization question differs from the run question'):
        load_linked_run(path / 'summary.json')


@pytest.mark.parametrize('stage,key', [
    (dict(planner=dict(status='plan_ready', execution_checked=True, calls=1, elapsed_seconds=None)), 'elapsed_seconds'),
    (dict(execution=dict(status='completed', calls=1, uniprot_calls=None, elapsed_seconds=0.5)), 'uniprot_calls'),
])
def test_current_summary_stage_values_are_not_null(followup_run, tmp_path, stage, key):
    path, _ = followup_run
    _edit(path / 'summary.json', lambda d: d.update(stages=stage))
    with pytest.raises(ValueError, match=rf"null \['{key}'\]"):
        load_summary(path / 'summary.json')
    _edit(path / 'summary.json', lambda d: d.pop('schema_version'))  # prior summaries keep their nulls
    assert load_summary(path / 'summary.json').source_version == '0'

@pytest.mark.parametrize('target,key', [
    ('summary.json', 'stages'), ('summary.json', 'delivery'), ('summary.json', 'question'),
    ('organization.json', 'groups'), ('organization.json', 'research_question'),
])
def test_current_version_keys_are_not_null(followup_run, target, key):
    path, _ = followup_run
    _edit(path / target, lambda d: d.update({key: None}))
    with pytest.raises(ValueError, match=rf"null \['{key}'\]"):
        load_linked_run(path / 'summary.json')


def test_prior_summary_with_null_delivery_is_an_empty_link(tmp_path):
    summary = tmp_path / 'summary.json'
    summary.write_text(json.dumps(dict(question='Q', run_id='r', status='blocked_at_planner', delivery=None)), 'utf-8')
    run = load_linked_run(summary)
    assert (run.execution_path, run.execution, run.material_delivery, run.preparation_path) == (None, {}, {}, None)


def test_every_saved_delivery_is_bound_to_the_run(followup_run):
    path, _ = followup_run
    _edit(path / 'organization.json', lambda d: d['material_delivery'].update(source_run_id='other'))
    with pytest.raises(ValueError, match='material delivery belongs to a different run'):
        load_linked_run(path / 'summary.json')

@pytest.mark.parametrize('copy,error', [
    ('clarification_run', 'research clarification is bound to a different run'),
    ('clarification_question', 'research clarification is bound to a different question'),
    ('confirmation_run', 'human-confirmed scope is bound to a different run'),
])
def test_source_only_read_checks_embedded_run_bindings(monkeypatch, tmp_path, copy, error):
    path, _ = _workflow(monkeypatch, tmp_path, 'source_only')
    question = _raw(path / 'summary.json')['question']
    context = dict(original_question=question, confirmation_question='Which scope?', user_response='This one.',
                   run_id='other-run' if copy.endswith('_run') else _raw(path / 'summary.json')['run_id'])
    if copy == 'clarification_question':
        context['original_question'] = 'Another question?'
    if copy == 'confirmation_run':
        confirmed = dict(context, approval_basis='explicit_user_scope_confirmation', entities=[])
        _edit(path / 'summary.json', lambda d: d.update(scope_basis='explicit_user_scope_confirmation'))
        _edit(path / 'execution.json', lambda d: d.update(human_confirmed_context=confirmed))
    else:  # identical copies in summary and execution: equal to each other, foreign to this run
        for name in ('summary.json', 'execution.json'):
            _edit(path / name, lambda d: d.update(research_clarification=context))
    with pytest.raises(ValueError, match=error):
        load_linked_run(path / 'summary.json')


def test_prior_unversioned_artifacts_load_through_adapters(tmp_path):
    summary = tmp_path / 'summary.json'
    summary.write_text(json.dumps(dict(question='Q', run_id='r', status='blocked_at_planner', stages={})), 'utf-8')
    assert load_summary(summary).source_version == '0' and 'schema_version' not in load_summary(summary).document()
    organization = tmp_path / 'organization.json'
    organization.write_text(json.dumps(dict(source_run_id='r', status='incomplete', groups=[],
                                            initial_groups=[], initial_prepared_input_file='p')), 'utf-8')
    assert load_organization(organization).source_version == '0'
    with pytest.raises(ValueError, match='prior-generation'):  # never written by the current writer
        save_organization(dict(_raw(organization), schema_version='1.0'), tmp_path / 'new.json')


@pytest.mark.parametrize('loader,document', [
    (load_summary, dict(question='Q', status='incomplete')),  # predates run_id
    (load_summary, dict(schema_version='2.0', question='Q', run_id='r', status='incomplete')),
    # Only an absent key means unversioned: an explicit null takes no prior adapter.
    (load_summary, dict(schema_version=None, question='Q', run_id='r', status='blocked_at_planner', stages={})),
    (load_organization, dict(schema_version=None, source_run_id='r', status='incomplete')),
    (load_agent2_report, dict(schema_version=None)),
    # A prior shape its adapter does not accept is explained by version, not as a bare shape error.
    (load_summary, dict(question='Q', run_id='r', status='not_a_status')),
    (load_organization, dict(schema_version=1.0, source_run_id='r', status='incomplete')),
    (load_execution, dict(run_id='r', manifest={'original_question': 'Q'}, status='completed', calls=[], steps=[])),
    (load_agent2_report, dict(schema_version='0.9')),
])
def test_unsupported_versions_fail_with_version_error(tmp_path, loader, document):
    path = tmp_path / 'artifact.json'
    path.write_text(json.dumps(document), encoding='utf-8')
    with pytest.raises(ArtifactVersionError, match='artifact.json'):
        loader(path)


def test_writers_cannot_save_unversioned_or_coerced_documents(tmp_path):
    e = trial_execution()
    e['calls'][0]['http_request_attempt_count'] = '1'  # strict: no str -> int coercion
    with pytest.raises(ValueError):
        check_execution(e)


def _torn_write(monkeypatch, name):
    """The first write to `name` stops the process after half the text: a plain write is torn in place; an atomic write
    (anonymous temp, see run_records.write_text) is torn in its temp, which stops before replacing `name`."""
    real, real_replace = Path.open, Path.replace

    def replace(self, target):
        if self.name.startswith(TEMP_PREFIX) and Path(target).name == name:
            monkeypatch.setattr(Path, 'replace', real_replace)
            data = self.read_bytes()
            self.write_bytes(data[:len(data) // 2])
            raise _HardStop
        return real_replace(self, target)
    monkeypatch.setattr(Path, 'replace', replace)

    class Torn:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

        def write(self, text):
            self.f.write(text[:len(text) // 2])
            self.f.flush()
            raise _HardStop

    def opened(self, mode='r', *args, **kwargs):
        if 'w' in mode and self.name == name:
            monkeypatch.setattr(Path, 'open', real)
            return Torn(real(self, mode, *args, **kwargs))
        return real(self, mode, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', opened)


@pytest.mark.parametrize('name', ['organization.preparation.json', 'organization.json',
                                  'organization.followup.execution.json', 'organization.followup.preparation.json',
                                  'organization.supplement.1.preparation.json'])
def test_a_stop_mid_write_leaves_the_previous_artifact_whole(monkeypatch, followup_run, name):
    path, _ = followup_run
    before = (path / name).read_bytes()
    _torn_write(monkeypatch, name)
    with pytest.raises(_HardStop):
        bridge.organize_execution(_raw(path / 'execution.json'), object(), path / 'organization.json',
                                  execution_path=path / 'execution.json')
    assert (path / name).read_bytes() == before
    json.loads(before.decode('utf-8'))
    assert load_linked_run(path / 'summary.json').execution  # the run stays readable


def test_an_atomic_write_never_touches_a_sibling_named_like_a_temp(tmp_path):
    from run_records import write_text
    source = tmp_path / 'org.json.pending'  # e.g. an execution saved under that name, organized into org.json
    source.write_text('{"source": true}', encoding='utf-8')
    write_text(tmp_path / 'org.json', '{"organized": true}')
    assert source.read_text(encoding='utf-8') == '{"source": true}'
    assert sorted(p.name for p in tmp_path.iterdir()) == ['org.json', 'org.json.pending']


def test_a_failed_close_of_the_temp_descriptor_leaves_no_temp(monkeypatch, tmp_path):
    import os
    import run_records
    real_close = os.close

    def close(descriptor):  # closed for real, then reported failed: the temp exists, nothing else holds it
        real_close(descriptor)
        raise OSError('close failed')
    monkeypatch.setattr(run_records.os, 'close', close)
    (tmp_path / 'org.json').write_text('{"previous": true}', encoding='utf-8')
    with pytest.raises(OSError, match='close failed'):
        run_records.write_text(tmp_path / 'org.json', '{"organized": true}')
    assert sorted(p.name for p in tmp_path.iterdir()) == ['org.json']
    assert (tmp_path / 'org.json').read_text(encoding='utf-8') == '{"previous": true}'


def test_interleaved_atomic_writes_of_one_path_each_publish_whole_json(monkeypatch, tmp_path):
    from run_records import write_text
    target, real, nested = tmp_path / 'org.json', Path.open, []

    class Interleaved:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

        def write(self, text):
            self.f.write(text[:len(text) // 2])
            if not nested:  # a second writer of the same path runs between the first writer's partial writes
                nested.append(1)
                write_text(target, json.dumps({'writer': 2}))
            self.f.write(text[len(text) // 2:])

        def flush(self):
            self.f.flush()

    def opened(self, mode='r', *args, **kwargs):
        f = real(self, mode, *args, **kwargs)
        return Interleaved(f) if 'w' in mode and not nested else f
    monkeypatch.setattr(Path, 'open', opened)
    write_text(target, json.dumps({'writer': 1}))
    assert json.loads(target.read_text(encoding='utf-8')) == {'writer': 1}  # last replace wins, never mixed
    assert [p.name for p in tmp_path.iterdir()] == ['org.json']


@pytest.mark.parametrize('name', ['report.json', 'a.json'])  # a.json: shorter than the 9-char temp name
def test_an_atomic_write_reaches_every_path_the_plain_write_reaches(tmp_path, name):
    """A target at the plain write's length limit (Windows MAX_PATH) stays writable, whatever the name's length."""
    import os
    from run_records import write_text
    longest = None
    for length in range(len(str(tmp_path)) + 2 + len(name), 1024):  # longest target the plain write can create here
        target = tmp_path / ('d' * (length - len(str(tmp_path)) - 2 - len(name))) / name
        try:  # directory made by extended-length path: an existing dir past mkdir's own limit (248 chars) is reachable
            os.makedirs(('\\\\?\\' if os.name == 'nt' else '') + str(target.parent), exist_ok=True)
            target.write_text('{}', encoding='utf-8')
        except OSError:
            break
        longest = target
    assert longest is not None
    write_text(longest, '{"atomic": true}')
    assert json.loads(longest.read_text(encoding='utf-8')) == {'atomic': True}


# --- Layout 1.1: load_linked_run dispatches a '1.1' summary to the manifest reader ---

def test_manifest_run_reads_the_named_pair(tmp_path):
    e = base_execution()
    run = load_linked_run(manifest_run(e, tmp_path, working=dict(organization='organization.2.json')))
    assert isinstance(run.summary, RunManifest) and isinstance(run.organization, OrganizationReport)
    assert (Path(run.execution_path).name, Path(run.preparation_path).name) == (
        'execution.json', 'organization.1.preparation.json')
    assert run.execution['run_id'] == e['run_id'] and run.preparation['source_run_id'] == e['run_id']
    assert run.material_delivery == {}  # 1.1 keeps no delivery copy
    # working names a file that does not exist (attempt 2 stopped before its first write): never read


def test_manifest_partial_and_empty_pairs(tmp_path):
    partial = load_linked_run(manifest_run(base_execution(), tmp_path / 'p', preparation=False, organization=False))
    assert partial.execution and partial.preparation is None and partial.preparation_path is None
    assert partial.organization is None
    run = tmp_path / 'e'
    run.mkdir()
    directory = RunDirectory.create(run)
    directory.commit(dict(schema_version='1.1', run_id='r', question='Q', status='running', elapsed_seconds=0.0,
                          stages={}, files={}, material=None, working={'planner_report': 'planner.report.json'}))
    empty = load_linked_run(run / 'summary.json')
    assert (empty.execution_path, empty.execution, empty.preparation) == (None, {}, None)


def test_manifest_run_refuses_a_missing_named_file(tmp_path):
    summary = manifest_run(base_execution(), tmp_path)
    (tmp_path / 'organization.1.preparation.json').unlink()
    with pytest.raises(ValueError, match=r"missing: \['organization.1.preparation.json'\]"):
        load_linked_run(summary)


def test_manifest_run_binds_execution_and_organization_to_the_run(tmp_path):
    e = base_execution()
    summary = manifest_run(e, tmp_path / 'foreign')
    (tmp_path / 'foreign' / 'execution.json').write_text(json.dumps(dict(e, run_id='other')), encoding='utf-8')
    with pytest.raises(ValueError, match='execution belongs to a different run'):
        load_linked_run(summary)
    with pytest.raises(ValueError, match='execution question differs'):
        load_linked_run(manifest_run(e, tmp_path / 'question', question='Another question', organization=False))
    summary = manifest_run(e, tmp_path / 'org')
    organization = tmp_path / 'org' / 'organization.1.json'
    organization.write_text(json.dumps(dict(_raw(organization), source_run_id='other')), encoding='utf-8')
    with pytest.raises(ValueError, match='organization belongs to a different run'):
        load_linked_run(summary)


def test_organization_1_1_has_bare_links_and_no_delivery_copy():
    e = base_execution()
    document = organization_document(e, bridge.prepare_execution(e))
    assert OrganizationReport.model_validate(document).source_execution_file == 'execution.json'
    for change in (dict(prepared_input_file='/abs/organization.1.preparation.json'),
                   dict(followup=dict(execution_file='sub/organization.1.followup.execution.json')),
                   dict(supplements=[dict(prepared_input_file='..')]), dict(source_execution_file=None),
                   dict(material_delivery={}), dict(initial_groups=[]), dict(resumed_from=''),
                   dict(followup=dict(failed_supplements={})), dict(followup=dict(failed_supplements=[1])),
                   dict(followup=dict(failed_supplements=None))):
        with pytest.raises(ValueError):  # a model validation error, never a TypeError from inside the validator
            OrganizationReport.model_validate(dict(document, **change))
    resumed = OrganizationReport.model_validate(dict(document, resumed_from='organization.1.json', followup=dict(
        failed_supplements=[dict(prepared_input_file='organization.2.supplement.1.preparation.json')])))
    assert resumed.resumed_from == 'organization.1.json'


def _divergent_run(directory, e, *, organization_question=None):
    """1.1 run whose three candidate pairs differ: files.execution = base, organization.prepared_input_file =
    attempt-1 preparation, material = the follow-up pair. Only `material` is Agent 2's pair."""
    run = RunDirectory.create(directory)
    start = dict(schema_version='1.1', run_id=e['run_id'], question=e['manifest']['original_question'],
                 status='running', elapsed_seconds=0.0, stages={}, files={}, material=None, working={})
    run.commit(start)
    prepared = bridge.prepare_execution(e)
    run.seal('execution.json', json.dumps(e))
    run.seal('organization.1.preparation.json', prepared.model_dump_json())
    run.seal('organization.1.followup.execution.json', json.dumps(e))
    run.seal('organization.1.followup.preparation.json', prepared.model_dump_json())
    organization = organization_document(e, prepared)  # prepared_input_file: organization.1.preparation.json
    if organization_question is not None:
        organization['research_question'] = organization_question
    run.seal('organization.1.json', json.dumps(organization))
    run.commit(dict(start, status='incomplete',
                    files=dict(execution='execution.json', organization='organization.1.json'),
                    material=dict(execution='organization.1.followup.execution.json',
                                  preparation='organization.1.followup.preparation.json')))
    return directory / 'summary.json'


def test_manifest_pair_is_material_never_files_or_organization_links(tmp_path):
    e = base_execution()
    summary = _divergent_run(tmp_path, e)
    run = load_linked_run(summary)
    assert (Path(run.execution_path).name, Path(run.preparation_path).name) == (
        'organization.1.followup.execution.json', 'organization.1.followup.preparation.json')
    assert run.organization.prepared_input_file == 'organization.1.preparation.json'  # provenance, not followed
    reader = Agent2MaterialReader(summary)
    assert (Path(reader.delivery['execution_file']).name, Path(reader.delivery['preparation_file']).name) == (
        'organization.1.followup.execution.json', 'organization.1.followup.preparation.json')
    # A broken file outside the pair is never read: base execution and attempt-1 preparation are not the pair.
    for name in ('execution.json', 'organization.1.preparation.json'):
        (tmp_path / name).write_text('null', encoding='utf-8')
    assert Path(load_linked_run(summary).execution_path).name == 'organization.1.followup.execution.json'
    Agent2MaterialReader(summary)


def test_manifest_run_refuses_a_foreign_organization_question(tmp_path):
    e = base_execution()
    with pytest.raises(ValueError, match='organization question differs'):
        load_linked_run(_divergent_run(tmp_path, e, organization_question='A different question'))


def test_a_malformed_manifest_is_refused_not_read_as_legacy(tmp_path):
    (tmp_path / 'summary.json').write_text(json.dumps(dict(schema_version='1.1', run_id='r', status='running')),
                                           encoding='utf-8')
    with pytest.raises(ValueError, match='validation errors for RunManifest'):
        load_linked_run(tmp_path / 'summary.json')

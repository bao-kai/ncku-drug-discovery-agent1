"""Typed stage artifacts: real writers round-trip through the gate; prior versions load or fail by version; no APIs."""
import contextlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

import agent
import agent1_workflow as workflow
import automatic_followup as followup
import evidence_organizer
import execution_organization as bridge
import model_roles
import plan_execution
from agent2_material import Agent2MaterialReader
from run_records import same_json
from stage_artifacts import (
    ArtifactVersionError, check_execution, load_agent2_report, load_execution, load_linked_run, load_organization,
    load_summary, save_execution, save_organization, save_summary,
)
from test_automatic_followup import organizer, publication, trial_execution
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
    if case == 'hard_stop':  # killed right after the first organization save: summary binds the execution alone
        real = bridge.save_organization

        def stop(report, output_path):
            real(report, output_path)
            raise _HardStop
        monkeypatch.setattr(bridge, 'save_organization', stop)
        with pytest.raises(_HardStop):
            workflow.run_query(payload['original_question'], object(), path)
        monkeypatch.setattr(bridge, 'save_organization', real)
    elif case == 'failed':
        with pytest.raises(RuntimeError, match='Organizer interrupted'):
            workflow.run_query(payload['original_question'], object(), path)
    else:
        workflow.run_query(payload['original_question'], object(), path)
    return path, seen


def test_running_summary_is_current_version(monkeypatch, tmp_path):
    path, seen = _workflow(monkeypatch, tmp_path, 'complete')
    running = tmp_path / 'running_summary.json'
    running.write_text(seen[0], encoding='utf-8')
    summary = _round_trip(load_summary, running)
    assert summary.status == 'running' and summary.stages.planner is None and summary.delivery is None


def test_complete_run_links_summary_execution_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'complete')
    summary = _round_trip(load_summary, path / 'summary.json')
    assert summary.status == 'references_validated' and summary.stages.organization is not None
    _round_trip(load_execution, path / 'execution.json')
    organization = _round_trip(load_organization, path / 'organization.json')
    run = load_linked_run(path / 'summary.json')
    assert run.organization.status == organization.status and run.execution['run_id'] == summary.run_id
    assert sorted(summary.document()['delivery']['content_sha256']) == ['execution']
    assert Path(run.preparation_path) == (path / 'organization.preparation.json').resolve()
    assert Agent2MaterialReader(path / 'summary.json').preparation is not None


def test_source_only_run_keeps_execution_without_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'source_only')
    summary = _round_trip(load_summary, path / 'summary.json')
    assert summary.status == 'blocked_at_execution' and not (path / 'organization.json').exists()
    run = load_linked_run(path / 'summary.json')
    assert run.organization is None and run.preparation_path is None and run.execution['calls']
    assert Agent2MaterialReader(path / 'summary.json').preparation is None


def test_failed_run_keeps_original_error_and_interrupted_organization(monkeypatch, tmp_path):
    path, _ = _workflow(monkeypatch, tmp_path, 'failed')
    organization = _round_trip(load_organization, path / 'organization.json')
    assert organization.status == 'running' and organization.groups == []  # interrupted before the first group
    summary = _round_trip(load_summary, path / 'summary.json')
    assert summary.status == 'workflow_error'
    assert summary.original_error['type'] == 'RuntimeError'
    assert summary.original_error['causes'][0]['message'] == 'Organizer interrupted'
    # The error path copies the saved delivery verbatim.
    assert same_json(summary.document()['delivery']['material_delivery'],
                     _raw(path / 'organization.json')['material_delivery'])
    assert load_linked_run(path / 'summary.json').organization.status == 'running'


@pytest.fixture
def followup_run(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    e = trial_execution()
    save_execution(e, tmp_path / 'execution.json')
    report = bridge.organize_execution(e, object(), tmp_path / 'organization.json',
                                       execution_path=tmp_path / 'execution.json')
    assert report['followup'].get('execution_file')
    save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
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


@pytest.mark.parametrize('damage', ['original_value', 'delivery_pair', 'question', 'clarification', 'run'])
def test_linked_run_rejects_inconsistent_files(followup_run, damage):
    path, report = followup_run
    target = {'original_value': report['followup']['execution_file'], 'question': path / 'summary.json',
              'delivery_pair': path / 'organization.json', 'clarification': path / 'summary.json',
              'run': path / 'organization.json'}[damage]
    data = _raw(target)
    if damage == 'original_value':
        data['calls'][0]['arguments']['edited'] = True
    elif damage == 'delivery_pair':
        data['material_delivery']['execution_file'] = str(path / 'execution.json')  # the pair's owner
    elif damage == 'question':
        data['question'] += ' (edited)'
    elif damage == 'clarification':
        data['research_clarification'] = {'edited': True}
    else:
        data['source_run_id'] = 'other'
    Path(target).write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Linked run'):
        load_linked_run(path / 'summary.json')


def _edit(path, change):
    data = _raw(path)
    change(data)
    Path(path).write_text(json.dumps(data), encoding='utf-8')


def _edit_first_call(data):
    data['calls'][0]['arguments']['edited'] = True


@pytest.mark.parametrize('hide,error', [
    ('base', 'no distinct base execution is saved'),
    ('organization', 'does not preserve the original'),
    ('summary_delivery', 'organization names a different source execution'),
])
def test_followup_needs_a_verifiable_base_whatever_is_hidden(followup_run, hide, error):
    path, report = followup_run
    _edit(report['followup']['execution_file'], _edit_first_call)
    if hide == 'base':
        (path / 'execution.json').unlink()
    elif hide == 'organization':
        (path / 'organization.json').unlink()
    else:
        _edit(path / 'summary.json', lambda d: d.pop('delivery'))
    with pytest.raises(ValueError, match=error):
        load_linked_run(path / 'summary.json')


def test_followup_base_alone_hidden_is_rejected(followup_run):
    path, _ = followup_run
    (path / 'execution.json').unlink()
    with pytest.raises(ValueError, match='no distinct base execution is saved'):
        load_linked_run(path / 'summary.json')


def _legacy_self_sourced(path, initial):
    """Prior organizer shape (6 saved runs): source_execution_file = the follow-up, original kept as initial_*;
    with its unversioned summary (best-effort chain checks)."""
    _edit(path / 'summary.json', lambda d: d.pop('schema_version'))

    def change(d):
        d.pop('schema_version')
        d['source_execution_file'] = d['followup']['execution_file']
        if initial:
            d['initial_source_execution_file'] = str((path / 'execution.json').resolve())
    _edit(path / 'organization.json', change)


@pytest.mark.parametrize('initial,error', [
    (True, 'does not preserve the original'),  # the distinct base the prior organizer declared
    (False, 'no distinct base execution is saved'),  # only follow-up declarations left
])
def test_a_followup_is_never_its_own_base(followup_run, initial, error):
    path, report = followup_run
    _legacy_self_sourced(path, initial)
    assert Path(load_linked_run(path / 'summary.json').execution_path) == \
        (path / 'organization.followup.execution.json').resolve()  # the intact legacy shape still loads
    _edit(report['followup']['execution_file'], _edit_first_call)
    _edit(path / 'summary.json', lambda d: d['delivery'].update(execution_file=report['followup']['execution_file']))
    with pytest.raises(ValueError, match=error):
        load_linked_run(path / 'summary.json')


@pytest.mark.parametrize('version,error', [
    ('1.0', 'Linked run execution file differs from the content the summary recorded'),  # current: content-bound
    (None, 'no distinct base execution is saved'),  # unversioned: writer name by normalized identity
])
def test_upper_cased_followup_pointer_is_never_a_base_without_organization(monkeypatch, tmp_path, version, error):
    # Codex case (a): cached (zero-call) follow-up carries no followup_round mark; only its file name declares it.
    path, report = tmp_path, _organized(monkeypatch, tmp_path, 'cached')
    (path / 'organization.json').unlink()
    _edit(report['followup']['execution_file'], lambda d: d.update(status='not_executable'))
    upper = Path(report['followup']['execution_file']).with_name('ORGANIZATION.FOLLOWUP.EXECUTION.JSON')
    _edit(path / 'summary.json', lambda d: (d['delivery'].update(execution_file=str(upper)),
                                            d.pop('schema_version') if version is None else None))
    with pytest.raises(ValueError, match=error):
        load_linked_run(path / 'summary.json')


@pytest.mark.parametrize('role,artifact', [
    ('execution', 'summary'), ('followup_execution', 'organization'), ('followup_preparation', 'organization')])
def test_each_effective_file_is_bound_by_content(followup_run, role, artifact):
    path, report = followup_run
    target = {'execution': path / 'execution.json', 'followup_execution': report['followup']['execution_file'],
              'followup_preparation': report['followup']['prepared_input_file']}[role]
    Path(target).write_text(json.dumps(_raw(target)), encoding='utf-8')  # same values, other bytes
    with pytest.raises(ValueError, match=f'Linked run {role} file differs from the content the {artifact} recorded'):
        load_linked_run(path / 'summary.json')


def test_current_summary_without_content_hashes_is_rejected(followup_run):
    path, _ = followup_run
    _edit(path / 'summary.json', lambda d: d['delivery']['content_sha256'].pop('execution'))
    with pytest.raises(ValueError, match=r"summary content hashes \[\] do not bind its linked files \['execution'\]"):
        load_linked_run(path / 'summary.json')
    _edit(path / 'summary.json', lambda d: d['delivery'].pop('content_sha256'))
    with pytest.raises(ValueError, match=r"missing \['content_sha256'\]"):
        load_linked_run(path / 'summary.json')


def test_every_organizer_checkpoint_loads_while_the_summary_binds_the_execution_alone(monkeypatch, tmp_path):
    # agent1_workflow saves delivery.execution_file before organize_execution and the organization's files only
    # after it: each organization checkpoint in between (read while running, or left by a hard stop) stands alone.
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    e = trial_execution()
    save_execution(e, tmp_path / 'execution.json')
    save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                      status='running', output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test')), tmp_path / 'summary.json')
    real, seen = bridge.save_organization, []

    def checkpoint(report, path):
        saved = real(report, path)
        try:
            reader = Agent2MaterialReader(tmp_path / 'summary.json')
            seen.append((report['status'], Path(reader.delivery['execution_file']).name,
                         Path(reader.delivery['preparation_file']).name if reader.preparation else None))
        except ValueError as exc:
            seen.append((report['status'], 'rejected', str(exc)))
        return saved
    monkeypatch.setattr(bridge, 'save_organization', checkpoint)
    bridge.organize_execution(e, object(), tmp_path / 'organization.json', execution_path=tmp_path / 'execution.json')
    original = ('execution.json', 'organization.preparation.json')
    followed = ('organization.followup.execution.json', 'organization.followup.preparation.json')
    assert seen == [
        ('running', *original),  # before the first group
        ('running', *original),  # after the only group
        ('references_validated', *original),  # first pass persisted
        # Follow-up execution saved, its preparation not yet: the organization delivery still names the original
        # preparation (rejected on ebf90e7 as well).
        ('references_validated', 'rejected',
         'Linked run material delivery preparation file is not the effective preparation'),
        ('references_validated', *followed),  # follow-up preparation saved
        ('references_validated', *followed),  # supplement 1
        ('references_validated', *followed),  # final, with gap availability
    ]


@pytest.mark.parametrize('damage,error', [
    ('edited', 'Linked run preparation file differs from the content the organization recorded'),
    ('prior_organization', 'Linked run preparation file is bound by no content hash'),
])
def test_a_checkpoint_preparation_is_bound_by_the_organization(monkeypatch, tmp_path, damage, error):
    path, e = tmp_path, trial_execution()
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    save_execution(e, path / 'execution.json')
    save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                      status='running', output_dir=str(path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test')), path / 'summary.json')
    real = bridge.save_organization

    def hard_stop(report, output_path):
        real(report, output_path)
        raise RuntimeError('hard stop after the first checkpoint')
    monkeypatch.setattr(bridge, 'save_organization', hard_stop)
    with pytest.raises(RuntimeError, match='hard stop'):
        bridge.organize_execution(e, object(), path / 'organization.json', execution_path=path / 'execution.json')
    assert sorted(_raw(path / 'summary.json')['delivery']['content_sha256']) == ['execution']
    assert sorted(_raw(path / 'organization.json')['content_sha256']) == ['execution', 'preparation']
    assert Path(load_linked_run(path / 'summary.json').preparation_path).name == 'organization.preparation.json'
    if damage == 'edited':
        prep = path / 'organization.preparation.json'
        prep.write_text(json.dumps(_raw(prep)), encoding='utf-8')  # same values, other bytes
    else:
        _edit(path / 'organization.json', lambda d: d.pop('schema_version'))  # its hashes no longer count
    with pytest.raises(ValueError, match=error):
        load_linked_run(path / 'summary.json')


def test_a_linked_file_is_hashed_from_the_bytes_it_is_parsed_from(followup_run, monkeypatch):
    path, report = followup_run
    target = Path(report['followup']['execution_file']).resolve()
    original = target.read_bytes()
    _edit(target, lambda d: d['calls'][-1].update(edited=True))  # appended call: the extension check allows it
    restored = []
    for name in ('read_bytes', 'read_text'):
        def once(self, *args, _real=getattr(Path, name), **kwargs):
            data = _real(self, *args, **kwargs)
            if not restored and self.resolve() == target:
                restored.append(True)
                target.write_bytes(original)  # the original bytes are back right after the first read
            return data
        monkeypatch.setattr(Path, name, once)
    with pytest.raises(ValueError, match='Linked run followup_execution file differs from the content the '
                                         'organization recorded'):
        load_linked_run(path / 'summary.json')
    assert restored == [True]


def test_a_marked_followup_copied_over_a_legacy_base_is_not_its_own_original(followup_run):
    path, report = followup_run
    for name in ('summary.json', 'organization.json'):
        _edit(path / name, lambda d: d.pop('schema_version'))  # legacy: best-effort chain, no content hashes
    assert Path(load_linked_run(path / 'summary.json').execution_path) == Path(report['followup']['execution_file'])
    (path / 'execution.json').write_bytes(Path(report['followup']['execution_file']).read_bytes())
    with pytest.raises(ValueError, match='no distinct base execution is saved'):
        load_linked_run(path / 'summary.json')


def _relative_run(monkeypatch, tmp_path, case, via='runs'):
    """A run written with the relative output path `<via>/r1` from cwd `tmp_path/writer`; returns its run directory as
    the writer named it (absolute, `via` unresolved)."""
    monkeypatch.chdir(tmp_path / 'writer')
    run = Path(via, 'r1')
    if case == 'followup':
        monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
        monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
        e = trial_execution()
        run.mkdir(parents=True)
        save_execution(e, run / 'execution.json')
        report = bridge.organize_execution(e, object(), run / 'organization.json', execution_path=run / 'execution.json')
        save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                          status=report['status'], output_dir=str(run.resolve()), elapsed_seconds=0.0, stages={},
                          delivery=dict(execution_file=str((run / 'execution.json').resolve()),
                                        analysis_step_ids=[], scope='test',
                                        organization_file=str((run / 'organization.json').resolve()),
                                        material_delivery=report['material_delivery'])), run / 'summary.json')
    else:
        _workflow(monkeypatch, tmp_path, case, path=run)
    return tmp_path / 'writer' / run


def _main_shaped(run, via='runs'):
    """As main (6206aad) saved it: unversioned, no hashes, organization prepared_input_file relative to the writer."""
    _edit(run / 'summary.json', lambda d: (d.pop('schema_version'), d['delivery'].pop('content_sha256')))
    _edit(run / 'organization.json', lambda d: (d.pop('schema_version'), d.pop('content_sha256'),
                                                d.update(prepared_input_file=f'{via}/r1/organization.preparation.json')))


@pytest.mark.parametrize('shape', ['current', 'main'])
@pytest.mark.parametrize('reader_cwd', ['other', 'run'])
@pytest.mark.parametrize('case,preparation', [
    ('complete', 'organization.preparation.json'),
    ('failed', 'organization.preparation.json'),  # Organizer interrupted after its first checkpoint
    ('followup', 'organization.followup.preparation.json'),
])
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


@pytest.mark.parametrize('shape', ['current', 'main'])
@pytest.mark.parametrize('reader_cwd', ['writer', 'other'])
@pytest.mark.parametrize('case', ['complete', 'failed', 'hard_stop'])
def test_a_run_written_through_a_junction_loads_as_the_writer_recorded_it(monkeypatch, tmp_path, case, reader_cwd,
                                                                         shape):
    # Writer cwd `writer`, output path `junction6/r1`, junction6 -> runs: writers record links resolved (runs/r1/...)
    # and main a relative prepared_input_file (junction6/r1/...); linked paths are never realpath-resolved on load,
    # one file named both ways matches by os.path.samefile. hard_stop: no summary organization link yet.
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
    # Only the hard-stop main run reaches its preparation through the sibling organization's relative link.
    expected = (run if (case, shape) == ('hard_stop', 'main') else physical) / 'organization.preparation.json'
    assert os.path.normcase(linked.preparation_path) == os.path.normcase(expected)
    assert Agent2MaterialReader(summary).preparation is not None


class _LaterClock(datetime):
    """automatic_followup clock of a second organization revision: other follow-up timestamps."""
    @classmethod
    def now(cls, tz=None):
        return datetime(2027, 1, 1, tzinfo=timezone.utc)


def _organize_evidence_in_place(monkeypatch, run):
    """`agent.py organize-evidence --execution R/execution.json --output R/organization.json` (NIM client mocked)."""
    monkeypatch.setenv('NVIDIA_API_KEY', 'test-key')
    monkeypatch.setattr(model_roles, 'nim_client', lambda roles, key: contextlib.nullcontext(object()))
    monkeypatch.setattr(sys, 'argv', ['agent.py', 'organize-evidence', '--execution', str(run / 'execution.json'),
                                      '--output', str(run / 'organization.json')])
    agent.main()


def test_organize_evidence_in_place_after_a_followup_run_keeps_the_run_loadable(followup_run, monkeypatch):
    # The Organizer rewrites the follow-up files without re-saving the summary: only the organization binds them.
    path, report = followup_run
    followup_execution = Path(report['followup']['execution_file'])
    first = followup_execution.read_bytes()
    monkeypatch.setattr(followup, 'datetime', _LaterClock)
    _organize_evidence_in_place(monkeypatch, path)
    data = followup_execution.read_bytes()
    assert data != first and b'2027-01-01T00:00:00+00:00' in data
    reader = Agent2MaterialReader(path / 'summary.json')
    assert reader.preparation is not None and Path(reader.delivery['execution_file']) == followup_execution


def _workflow_error_run(monkeypatch, tmp_path, error, install):
    """run_query from the execution save on (trial_execution; organizer, PMID and diagnosis mocked) with the
    Organizer broken by `install(patcher)` -> `error`; returns (execution, run dir) after the caught error saved the
    workflow_error summary. The breakage is undone before returning."""
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    monkeypatch.setattr(workflow, 'diagnose_failure', lambda *args: {'status': 'not_called_external', 'adopted': False})
    e, run = trial_execution(), tmp_path / 'run'

    def body(question, client, output_dir, **kwargs):  # _run_query from the execution save on
        output_dir.mkdir(parents=True)
        save_execution(e, output_dir / 'execution.json')
        save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=question, status='running',
                          output_dir=str(output_dir.resolve()), elapsed_seconds=0.0, stages={},
                          delivery=dict(execution_file=str((output_dir / 'execution.json').resolve()),
                                        analysis_step_ids=[], scope='test')), output_dir / 'summary.json')
        workflow.organize_execution(e, client, output_dir / 'organization.json',
                                    execution_path=output_dir / 'execution.json')
    monkeypatch.setattr(workflow, '_run_query', body)
    with monkeypatch.context() as broken:
        install(broken)
        with pytest.raises(RuntimeError, match=error):
            workflow.run_query(e['manifest']['original_question'], object(), run)
    assert _raw(run / 'summary.json')['status'] == 'workflow_error'
    return e, run


def _raise_after_save(n):
    real, saves = bridge.save_organization, []

    def failing(report, output_path):
        real(report, output_path)
        saves.append(output_path)
        if len(saves) == n:
            raise RuntimeError(f'Organizer failed after save {n}')
    return lambda patcher: patcher.setattr(bridge, 'save_organization', failing)


def _raising(message):
    def fail(*args, **kwargs):
        raise RuntimeError(message)
    return fail


def _delivered(run):
    """(summary delivery execution, organization delivery execution, Agent 2 execution, preparation, record count)."""
    reader = Agent2MaterialReader(run / 'summary.json')
    return (Path(_raw(run / 'summary.json')['delivery']['material_delivery']['execution_file']).name,
            Path(_raw(run / 'organization.json')['material_delivery']['execution_file']).name,
            Path(reader.delivery['execution_file']).name, Path(reader.delivery['preparation_file']).name,
            len(reader.records))


BASE = ('execution.json', 'organization.preparation.json')
FOLLOWED = ('organization.followup.execution.json', 'organization.followup.preparation.json')


def test_finish_followup_retry_after_a_caught_error_keeps_the_workflow_error_run_loadable(monkeypatch, tmp_path):
    e, run = _workflow_error_run(monkeypatch, tmp_path, 'Organizer failed after save 5', _raise_after_save(5))
    monkeypatch.setattr(followup, 'datetime', _LaterClock)
    followup_execution = run / 'organization.followup.execution.json'
    first = followup_execution.read_bytes()
    report = bridge.finish_followup(e, _raw(run / 'organization.json'), object(), run / 'organization.json')
    assert report['followup']['status'] == 'one_round_finished' and followup_execution.read_bytes() != first
    assert _delivered(run) == (FOLLOWED[0], FOLLOWED[0], *FOLLOWED, 2)


def test_organize_evidence_after_a_first_organizer_call_error_delivers_the_new_followup_pair(monkeypatch, tmp_path):
    # Finding 22 (a): the workflow_error summary keeps the base pair; organize-evidence in place adds a follow-up.
    e, run = _workflow_error_run(monkeypatch, tmp_path, 'first Organizer call failed', lambda patcher: patcher.setattr(
        evidence_organizer, 'stream_nim_completion', _raising('first Organizer call failed')))
    _organize_evidence_in_place(monkeypatch, run)
    assert _delivered(run) == (BASE[0], FOLLOWED[0], *FOLLOWED, 2)


def test_finish_followup_after_a_followup_execution_error_delivers_the_new_followup_pair(monkeypatch, tmp_path):
    # Finding 22 (b): execute_followups raised after save 3 (first pass persisted); the retry adds the follow-up.
    e, run = _workflow_error_run(monkeypatch, tmp_path, 'follow-up execution failed', lambda patcher: patcher.setattr(
        bridge, 'execute_followups', _raising('follow-up execution failed')))
    report = bridge.finish_followup(e, _raw(run / 'organization.json'), object(), run / 'organization.json')
    assert report['followup']['status'] == 'one_round_finished'
    assert _delivered(run) == (BASE[0], FOLLOWED[0], *FOLLOWED, 2)


def test_an_interrupted_reorganization_delivers_the_checkpoint_on_disk(followup_run, monkeypatch):
    # Finding 22 (c): the summary names the completed follow-up; the re-organization stopped on its first Organizer
    # call, after its first checkpoint, which names the base pair and binds no follow-up file.
    path, _ = followup_run
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', _raising('Organizer interrupted'))
    with pytest.raises(RuntimeError, match='Organizer interrupted'):
        _organize_evidence_in_place(monkeypatch, path)
    assert _raw(path / 'organization.json')['status'] == 'running'
    assert _delivered(path) == (FOLLOWED[0], BASE[0], *BASE, 1)


def _stopped_after_save(monkeypatch, tmp_path, stop):
    """organize_execution hard-stopped right after its `stop`-th organization save; summary binds the execution."""
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    e = trial_execution()
    save_execution(e, tmp_path / 'execution.json')
    save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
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
        _edit(tmp_path / 'organization.json', lambda d: (d.pop('schema_version'), d.pop('content_sha256')))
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
    _edit(tmp_path / 'summary.json', lambda d: (d.pop('schema_version'), d['delivery'].pop('content_sha256')))
    _edit(tmp_path / 'organization.json', lambda d: (d.pop('schema_version'), d.pop('content_sha256'), older(d)))
    report = bridge.finish_followup(e, _raw(tmp_path / 'organization.json'), object(), tmp_path / 'organization.json')
    assert report['followup']['status'] == 'one_round_finished'
    saved = _raw(tmp_path / 'organization.json')
    assert 'schema_version' not in saved and 'content_sha256' not in saved  # written as main did
    assert load_organization(tmp_path / 'organization.json').source_version == '0'
    run = load_linked_run(tmp_path / 'summary.json')  # legacy best-effort chain
    assert Path(run.execution_path).name == 'organization.followup.execution.json'
    assert Agent2MaterialReader(tmp_path / 'summary.json').preparation is not None


def test_a_second_run_organized_into_the_same_output_path_binds_afresh(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setitem(followup.TOOLS, 'get_publication_by_pmid', lambda **kw: publication(**kw))
    for run_id in ('first-run', 'second-run'):
        e = dict(trial_execution(), run_id=run_id)
        save_execution(e, tmp_path / 'execution.json')
        report = bridge.organize_execution(e, object(), tmp_path / 'organization.json',
                                           execution_path=tmp_path / 'execution.json')
    assert _raw(tmp_path / 'organization.json')['source_run_id'] == 'second-run'
    (tmp_path / 'summary.json').unlink(missing_ok=True)
    save_summary(dict(schema_version='1.0', run_id='second-run', question=e['manifest']['original_question'],
                      status=report['status'], output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test',
                                    organization_file=str((tmp_path / 'organization.json').resolve()),
                                    material_delivery=report['material_delivery'])), tmp_path / 'summary.json')
    assert Agent2MaterialReader(tmp_path / 'summary.json').run_id == 'second-run'


def _organized(monkeypatch, tmp_path, kind):
    """Real organize_execution follow-up writer + save_summary; kind 'cached' (zero network calls) or 'error'."""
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
    save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                      status=report['status'], output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test',
                                    organization_file=str((tmp_path / 'organization.json').resolve()),
                                    material_delivery=report['material_delivery'])), tmp_path / 'summary.json')
    return report


@pytest.mark.parametrize('kind,status', [('cached', 'completed'), ('error', 'incomplete')])
def test_writer_followups_round_trip_content_bound(monkeypatch, tmp_path, kind, status):
    _organized(monkeypatch, tmp_path, kind)
    assert sorted(_raw(tmp_path / 'summary.json')['delivery']['content_sha256']) == ['execution']
    assert sorted(_raw(tmp_path / 'organization.json')['content_sha256']) == \
        ['execution', 'followup_execution', 'followup_preparation', 'preparation']
    run = load_linked_run(tmp_path / 'summary.json')
    assert Path(run.execution_path) == (tmp_path / 'organization.followup.execution.json').resolve()
    assert run.execution['status'] == status
    assert Agent2MaterialReader(tmp_path / 'summary.json').preparation is not None


def test_a_saved_followup_cannot_be_unlinked_by_a_null_delivery_execution(followup_run):
    path, report = followup_run
    _edit(path / 'summary.json', lambda d: d['delivery']['material_delivery'].update(execution_file=None))
    # The summary's copy is a run-query-time record: the organization's delivery owns the pair.
    assert Path(load_linked_run(path / 'summary.json').execution_path) == Path(report['followup']['execution_file'])
    _edit(path / 'organization.json', lambda d: d['material_delivery'].update(execution_file=None))
    with pytest.raises(ValueError, match='not the effective execution'):
        load_linked_run(path / 'summary.json')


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
    with pytest.raises(ValueError, match=rf"null \['{key}'\]"):
        save_summary(_raw(path / 'summary.json'), tmp_path / 'new_summary.json')
    _edit(path / 'summary.json', lambda d: d.pop('schema_version'))  # prior summaries keep their nulls
    assert load_summary(path / 'summary.json').source_version == '0'


def test_interrupted_zero_call_followup_keeps_the_original_pair(monkeypatch, tmp_path):
    # Interrupted after the zero-call follow-up execution and organization checkpoint, before the follow-up preparation.
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    e = trial_execution()
    save_execution(e, tmp_path / 'execution.json')
    copies = []

    def zero_call(execution, dispatch, **kw):
        copies.append(json.loads(json.dumps(execution)))
        return copies[-1], [dict(status='unmapped', tool='get_publication_by_pmid', origin_flags=[])]
    real = bridge.prepare_execution

    def interrupted(execution):
        if copies and execution is copies[-1]:
            raise RuntimeError('interrupted before the follow-up preparation write')
        return real(execution)
    monkeypatch.setattr(bridge, 'execute_followups', zero_call)
    monkeypatch.setattr(bridge, 'prepare_execution', interrupted)
    with pytest.raises(RuntimeError, match='interrupted'):
        bridge.organize_execution(e, object(), tmp_path / 'organization.json', execution_path=tmp_path / 'execution.json')
    monkeypatch.setattr(bridge, 'prepare_execution', real)
    organization = _raw(tmp_path / 'organization.json')
    assert organization['followup']['network_calls'] == 0 and 'prepared_input_file' not in organization['followup']
    save_summary(dict(schema_version='1.0', run_id=e['run_id'], question=e['manifest']['original_question'],
                      status='workflow_error', output_dir=str(tmp_path), elapsed_seconds=0.0, stages={},
                      delivery=dict(execution_file=str((tmp_path / 'execution.json').resolve()),
                                    analysis_step_ids=[], scope='test',
                                    organization_file=str((tmp_path / 'organization.json').resolve()),
                                    material_delivery=organization['material_delivery'])), tmp_path / 'summary.json')
    run = load_linked_run(tmp_path / 'summary.json')
    assert Path(run.execution_path) == (tmp_path / 'organization.followup.execution.json').resolve()
    assert Path(run.preparation_path) == (tmp_path / 'organization.preparation.json').resolve()
    assert Agent2MaterialReader(tmp_path / 'summary.json').preparation is not None
    # An appended call makes the original preparation stale: no fallback then.
    _edit(tmp_path / 'organization.followup.execution.json',
          lambda d: (d['calls'].append(dict(d['calls'][0], call_id='appended')), d['steps'].append(d['steps'][0])))
    with pytest.raises(ValueError, match='not the effective preparation'):
        load_linked_run(tmp_path / 'summary.json')


@pytest.mark.parametrize('status,appended_error,accepted', [
    ('not_executable', False, False),
    ('incomplete', False, False),
    ('incomplete', True, True),  # automatic_followup.execute_followups: an appended error call downgrades
    ('completed', True, False),
])
def test_followup_status_changes_only_by_the_writer_downgrade(followup_run, status, appended_error, accepted):
    path, report = followup_run
    for name in ('summary.json', 'organization.json'):  # unversioned: the extension check alone decides
        _edit(path / name, lambda d: d.pop('schema_version'))
    assert load_execution(path / 'execution.json').status == 'completed'

    def change(data):
        data['status'] = status
        if appended_error:
            data['calls'][-1]['status'] = 'error'
    _edit(report['followup']['execution_file'], change)
    if accepted:
        assert load_linked_run(path / 'summary.json').execution['status'] == 'incomplete'
    else:
        with pytest.raises(ValueError, match='does not preserve the original'):
            load_linked_run(path / 'summary.json')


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


def test_without_deliveries_the_organization_followup_is_the_effective_pair(followup_run):
    path, report = followup_run
    # Prior summary and organization: a current summary edited this way no longer binds what it links.
    _edit(path / 'summary.json', lambda d: (d.pop('schema_version'), d['delivery'].pop('material_delivery')))
    _edit(path / 'organization.json', lambda d: (d.pop('schema_version'), d.pop('material_delivery')))  # prior
    run = load_linked_run(path / 'summary.json')
    assert Path(run.execution_path) == (path / 'organization.followup.execution.json').resolve()
    assert Path(run.preparation_path) == (path / 'organization.followup.preparation.json').resolve()
    assert len(run.execution['calls']) == 2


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
    with pytest.raises(ArtifactVersionError):
        save_summary(dict(question='Q', run_id='r', status='running'), tmp_path / 'summary.json')
    e = trial_execution()
    e['calls'][0]['http_request_attempt_count'] = '1'  # strict: no str -> int coercion
    with pytest.raises(ValueError):
        check_execution(e)
    assert not (tmp_path / 'summary.json').exists()

"""Run layout 1.1: RunManifest model rules and RunDirectory write rules (seal, ckpt, commit, attempt numbers)."""
import ctypes
import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from execution_organization import prepare_execution
from run_layout import MANIFEST, RunDirectory
from stage_artifacts import ArtifactVersionError, RunManifest, check_manifest, run_file_name
from legacy_summary import write_legacy_summary
from test_execution_organization import execution


def manifest(**changes):
    document = dict(schema_version='1.1', run_id='r', question='Q', status='running', elapsed_seconds=0.0, stages={},
                    files={}, material=None, working={})
    document.update(changes)
    return document


def organization_document(e, preparation, *, prepared='organization.1.preparation.json', source='execution.json'):
    """OrganizationReport 1.1 of attempt 1 with no groups: the first-pass shape organize_execution starts from."""
    p = json.loads(preparation.model_dump_json())
    return dict(schema_version='1.1', source_run_id=e['run_id'], status='incomplete',
                research_question=preparation.research_question, prepared_input_file=prepared,
                source_execution_file=source, source_integrity=dict(status='passed'), execution_status=e['status'],
                groups=[], source_collections=p['source_collections'],
                execution_calls=p['query_context']['execution_calls'],
                execution_coverage=p['query_context']['execution_coverage'], limitations=p['limitations'],
                target_selection_results=[], target_identity_inventory=[], assessed_filters=[],
                plan_material_status=[], material_requirements={})


def manifest_run(e, directory, *, question=None, preparation=True, organization=True, working=None):
    """Layout 1.1 run written through RunDirectory: start commit, sealed base execution, attempt-1 preparation and
    organization, final commit naming them. Returns the summary path."""
    run = RunDirectory.create(directory)
    start = manifest(run_id=e['run_id'], question=question or e['manifest']['original_question'],
                     working={'planner_report': 'planner.report.json'})
    run.commit(start)
    run.seal('execution.json', json.dumps(e))
    prepared = prepare_execution(e)
    files = dict(execution='execution.json')
    material = dict(execution='execution.json', preparation=None)
    if preparation:
        run.seal('organization.1.preparation.json', prepared.model_dump_json())
        material['preparation'] = 'organization.1.preparation.json'
    if organization:
        run.seal('organization.1.json', json.dumps(organization_document(e, prepared)))
        files['organization'] = 'organization.1.json'
    run.commit(dict(start, status='incomplete', files=files, material=material, working=working or {}))
    return directory / MANIFEST


# Not run file names: directory parts, then spellings Windows resolves to another entry (trailing dot / space, 8.3 short
# name, stream, case variant, device stem), then names outside the grammar's start / charset / suffix.
ALIASES = ['../execution.json', 'sub/execution.json', 'sub\\execution.json', 'C:execution.json', '/execution.json', '',
           '.', '..', 'execution.json.', 'execution.json ', 'summary.json.', 'EXECUT~1.JSO', 'execut~1.jso',
           'execution.json:x', 'Execution.json', 'EXECUTION.JSON', 'nul.json', 'com1.json', 'lpt9.x.json', '~tmp.json',
           '.json', '-x.json', 'plan.txt', 'plan', 'plan.json.bak', 'pl an.json', 'plän.json']


@pytest.mark.parametrize('name', ALIASES)
def test_manifest_links_are_run_file_names(name):
    assert not run_file_name(name)
    for document in (manifest(files=dict(execution=name)), manifest(working=dict(organization=name)),
                     manifest(material=dict(execution=name, preparation=None))):
        with pytest.raises(ValidationError, match='run file names'):
            check_manifest(document)


def test_run_file_grammar_admits_every_layout_name():
    for name in ('summary.json', 'summary.legacy.json', 'research_clarification.json', 'human_confirmed_context.json',
                 'planner_call_3.input.json', 'planner_call_3.result.json', 'planner.report.json', 'plan.json',
                 'execution.json', 'organization.12.json', 'organization.2.preparation.json',
                 'organization.2.followup.execution.json', 'organization.2.followup.preparation.json',
                 'organization.2.supplement.4.preparation.json', 'organization.2.answer.md', 'console.json',
                 'nullable.json'):
        assert run_file_name(name), name


def test_manifest_working_names_are_not_effective():
    with pytest.raises(ValidationError, match='also named as effective'):
        check_manifest(manifest(files=dict(organization='organization.1.json'),
                                working=dict(organization='organization.1.json')))
    with pytest.raises(ValidationError, match='also named as effective'):
        check_manifest(manifest(material=dict(execution='execution.json', preparation=None),
                                working=dict(execution='execution.json')))


def test_manifest_material_pair_shapes():
    assert check_manifest(manifest()).material is None  # nothing deliverable yet
    partial = check_manifest(manifest(material=dict(execution='execution.json', preparation=None)))
    assert partial.material.preparation is None and partial.effective_names() == {'execution.json'}
    for material in (dict(preparation='p.json'), dict(execution='execution.json'), dict(execution=None, preparation=None)):
        with pytest.raises(ValidationError):  # preparation without execution; preparation key required; null execution
            check_manifest(manifest(material=material))
    document = manifest()
    del document['material']
    with pytest.raises(ValidationError):  # one representation of "no pair": explicit null
        check_manifest(document)


def test_manifest_has_no_prior_version():
    for version in ('1.0', None):
        with pytest.raises(ArtifactVersionError):
            check_manifest(manifest(schema_version=version))
    with pytest.raises(ValidationError):  # legacy-only fields are not part of 1.1
        check_manifest(manifest(output_dir='/abs'))


def test_create_refuses_a_used_directory(tmp_path):
    (tmp_path / 'old.json').write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='empty output directory'):
        RunDirectory.create(tmp_path)
    assert RunDirectory.create(tmp_path / 'new' / 'run').manifest is None


def test_open_converts_a_legacy_run_only_with_a_base_execution(tmp_path):
    write_legacy_summary(dict(schema_version='1.0', run_id='r', question='Q', status='running', output_dir=str(tmp_path),
                      elapsed_seconds=0.0, stages={}), tmp_path / MANIFEST)
    before = (tmp_path / MANIFEST).read_bytes()
    with pytest.raises(ValueError, match='no base execution'):
        RunDirectory.open(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == [MANIFEST] and (tmp_path / MANIFEST).read_bytes() == before
    run = RunDirectory.create(tmp_path / 'run')
    run.commit(manifest())
    assert RunDirectory.open(tmp_path / 'run').manifest.run_id == 'r'


def test_seal_refuses_an_existing_target(tmp_path):
    run = RunDirectory.create(tmp_path)
    run.seal('plan.json', '{"a": 1}')
    with pytest.raises(FileExistsError):
        run.seal('plan.json', '{"a": 2}')
    assert (tmp_path / 'plan.json').read_text(encoding='utf-8') == '{"a": 1}'
    with pytest.raises(ValueError, match='Not a run file name'):
        run.seal('../plan.json', '{}')


def test_manifest_never_links_itself():
    for links in (dict(files=dict(answer='summary.json')), dict(working=dict(organization='summary.json'))):
        with pytest.raises(ValidationError, match='the manifest summary.json itself'):
            check_manifest(manifest(**links))
    same = check_manifest(manifest(files=dict(execution='execution.json'),  # one spelling in two slots: one file
                                   material=dict(execution='execution.json', preparation=None)))
    assert same.effective_names() == {'execution.json'}


def test_ckpt_replaces_working_files_never_effective_ones(tmp_path):
    run = RunDirectory.create(tmp_path)
    run.ckpt('execution.json', '{"calls": 1}')
    run.ckpt('execution.json', '{"calls": 2}')
    run.commit(manifest(files=dict(execution='execution.json')))
    with pytest.raises(ValueError, match='not a working file'):
        run.ckpt('execution.json', '{"calls": 3}')
    assert (tmp_path / 'execution.json').read_text(encoding='utf-8') == '{"calls": 2}'


def _supersede_preparation(directory):
    """manifest_run, then a follow-up pair replaces the attempt-1 pair: organization.1.preparation.json is superseded
    (no longer linked) but stays cited by its organization file."""
    run = RunDirectory.open(directory)
    run.seal('organization.1.followup.execution.json', (directory / 'execution.json').read_text(encoding='utf-8'))
    run.seal('organization.1.followup.preparation.json',
             (directory / 'organization.1.preparation.json').read_text(encoding='utf-8'))
    run.commit(dict(run.manifest.document(), material=dict(execution='organization.1.followup.execution.json',
                                                           preparation='organization.1.followup.preparation.json')))


def test_ckpt_writes_only_working_files_after_reopen(tmp_path):
    manifest_run(execution(), tmp_path, working=dict(organization='organization.2.json'))
    _supersede_preparation(tmp_path)
    (tmp_path / 'organization.3.json').write_text('{"orphan": true}', encoding='utf-8')  # crashed attempt 3
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    run = RunDirectory.open(tmp_path)  # history is not in memory: the rule is derived from disk + manifest
    for name in ('summary.json', 'organization.1.preparation.json', 'execution.json',
                 'organization.1.followup.preparation.json', 'organization.3.json'):
        with pytest.raises(ValueError, match='not a working file'):
            run.ckpt(name, '{}')
        with pytest.raises(FileExistsError):
            run.seal(name, '{}')
    for name in ('SUMMARY.JSON', 'EXECUTION.JSON', 'Organization.2.json'):  # case variants: never a run file name
        for write in (run.ckpt, run.seal):
            with pytest.raises(ValueError, match='Not a run file name'):
                write(name, '{}')
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
    run.ckpt('organization.2.json', '{"groups": 1}')  # the manifest's working file
    run.ckpt('organization.4.json', '{"groups": 0}')  # a new name nothing claims: writable until the next commit
    run.ckpt('organization.4.json', '{"groups": 1}')
    run.commit(run.manifest.document())  # organization.4.json not named working: dead from here on
    with pytest.raises(ValueError, match='not a working file'):
        run.ckpt('organization.4.json', '{}')
    assert (tmp_path / 'organization.4.json').read_text(encoding='utf-8') == '{"groups": 1}'


def test_commit_never_makes_a_taken_file_working(tmp_path):
    manifest_run(execution(), tmp_path)
    _supersede_preparation(tmp_path)
    run = RunDirectory.open(tmp_path)
    (tmp_path / 'organization.7.json').write_text('{}', encoding='utf-8')  # orphan: not written by this writer
    for name in ('organization.1.preparation.json', 'organization.7.json'):
        with pytest.raises(ValueError, match='taken files as working'):
            run.commit(dict(run.manifest.document(), working=dict(organization=name)))
    run.ckpt('organization.8.json', '{}')  # protocol: ckpt the new attempt's file, then COMMIT{working}
    run.commit(dict(run.manifest.document(), working=dict(organization='organization.8.json')))
    run.ckpt('organization.8.json', '{"groups": 1}')


def test_commit_keeps_its_baseline_apart_from_callers(tmp_path):
    run = RunDirectory.create(tmp_path)
    document = manifest(research_clarification=dict(run_id='r'))
    committed = run.commit(document)
    committed.run_id = 'foreign'
    document['research_clarification']['run_id'] = 'foreign'
    with pytest.raises(ValueError, match='keep the run id'):
        run.commit(committed.document())
    shown = run.manifest
    shown.run_id = 'foreign'
    assert run.manifest.run_id == 'r' and run.manifest.research_clarification == dict(run_id='r')
    assert json.loads((tmp_path / MANIFEST).read_text(encoding='utf-8'))['run_id'] == 'r'


def test_effective_files_are_never_links(tmp_path, monkeypatch):
    # Native symlinks need a privilege on Windows (WinError 1314) -> the link is simulated: execution.json reads as a
    # regular file whose entry is a link (e.g. to a working progress file ckpt may replace).
    e = execution()
    summary = manifest_run(e, tmp_path / 'run', preparation=False, organization=False)
    from stage_artifacts import load_linked_run
    load_linked_run(summary)
    real = Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink', lambda p: p.name == 'execution.json' or real(p))
    with pytest.raises(ValueError, match='missing'):
        load_linked_run(summary)
    run = RunDirectory.open(tmp_path / 'run')
    with pytest.raises(ValueError, match='not sealed yet'):
        run.commit(json.loads(summary.read_text(encoding='utf-8')))


def test_commit_needs_sealed_files_and_keeps_run_identity(tmp_path):
    run = RunDirectory.create(tmp_path)
    with pytest.raises(ValueError, match='not sealed yet'):
        run.commit(manifest(files=dict(plan='plan.json')))
    assert not (tmp_path / MANIFEST).exists()
    run.commit(manifest(working=dict(planner_report='planner.report.json')))  # a working file may not exist yet
    for changed in (dict(run_id='other'), dict(question='Other')):
        with pytest.raises(ValueError, match='keep the run id and question'):
            run.commit(manifest(**changed))
    with pytest.raises(ValidationError):  # gate runs before the replace: the committed manifest stays
        run.commit(manifest(status='unknown'))
    assert RunManifest.model_validate_json((tmp_path / MANIFEST).read_text(encoding='utf-8')).working.planner_report


def test_next_attempt_never_reuses_a_number(tmp_path):
    run = RunDirectory.create(tmp_path)
    assert run.next_attempt() == 1
    for name in ('organization.json', 'organization.preparation.json', 'organization.1.json',
                 'organization.3.followup.preparation.json', 'organization.x.json'):  # legacy names carry no number
        (tmp_path / name).write_text('{}', encoding='utf-8')
    assert run.next_attempt() == 4  # orphan of a crashed attempt 3 counts
    run.commit(manifest(working=dict(organization='organization.5.json')))  # committed before its first write
    assert run.next_attempt() == 6


def test_clearing_an_unwritten_attempt_keeps_its_number(tmp_path):
    run = RunDirectory.create(tmp_path)
    run.commit(manifest(working=dict(organization='organization.1.json')))  # attempt 1 named, never written
    assert run.next_attempt() == 2
    with pytest.raises(ValueError, match='keep organizer attempt 1'):  # the only record of attempt 1 would vanish
        run.commit(manifest())
    stage = dict(organization=dict(status='workflow_error', attempt=1, groups=0))
    run.commit(manifest(stages=stage))
    assert RunDirectory.open(tmp_path).next_attempt() == 2


def test_manifest_run_helper_round_trips(tmp_path):
    summary = manifest_run(execution(), tmp_path)
    run = RunDirectory.open(tmp_path)
    assert run.manifest.effective_names() == {'execution.json', 'organization.1.json',
                                              'organization.1.preparation.json'}
    assert json.loads(summary.read_text(encoding='utf-8')) == run.manifest.document()


def _short_name(path):
    """8.3 short name of an existing file, None when the volume does not generate one (or not on Windows)."""
    if os.name != 'nt':
        return None
    buffer = ctypes.create_unicode_buffer(1024)
    if not ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer)):
        return None
    name = os.path.basename(buffer.value)
    return None if name == path.name else name


def test_aliases_of_sealed_files_are_never_written(tmp_path):
    # On Windows `execution.json.`, `execution.json ` and EXECUT~1.JSO open execution.json: refused by name, before any
    # file system lookup, by seal, ckpt and commit alike.
    manifest_run(execution(), tmp_path)
    run = RunDirectory.open(tmp_path)
    aliases = ['execution.json.', 'execution.json ', 'summary.json.', 'summary.json ', 'organization.1.json.']
    short = _short_name(tmp_path / 'execution.json')
    aliases += [short, short.lower()] if short else []
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    for name in aliases:
        for write in (run.ckpt, run.seal):
            with pytest.raises(ValueError, match='Not a run file name'):
                write(name, '{"overwritten": true}')
        with pytest.raises(ValidationError, match='run file names'):
            run.commit(dict(run.manifest.document(), working=dict(organization=name)))
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
    if not short:
        pytest.skip('volume generates no 8.3 short names: trailing dot / space aliases checked, short name not')


def test_a_name_the_file_system_finds_is_taken_in_any_spelling(tmp_path):
    # Taken = the file system's own lookup: on a case-insensitive volume a foreign Organization.9.json is the file
    # organization.9.json names, so ckpt and seal refuse it as an orphan.
    run = RunDirectory.create(tmp_path)
    (tmp_path / 'Organization.9.json').write_text('{"foreign": true}', encoding='utf-8')
    if not (tmp_path / 'organization.9.json').exists():
        pytest.skip('case-sensitive volume: organization.9.json is another file')
    with pytest.raises(ValueError, match='not a working file'):
        run.ckpt('organization.9.json', '{}')
    with pytest.raises(FileExistsError):
        run.seal('organization.9.json', '{}')
    with pytest.raises(ValueError, match='taken files as working'):
        run.commit(manifest(working=dict(organization='organization.9.json')))
    assert (tmp_path / 'Organization.9.json').read_text(encoding='utf-8') == '{"foreign": true}'


def test_the_directory_is_bound_at_open_and_create(tmp_path, monkeypatch):
    # A relative directory names the run where it was opened: a later chdir to a parent holding another run/ never
    # retargets commits or checkpoints to that other run.
    for parent in ('a', 'b'):
        manifest_run(dict(execution(), run_id=f'run-{parent}'), tmp_path / parent / 'run',
                     working=dict(organization='organization.2.json'))
    monkeypatch.chdir(tmp_path / 'a')
    opened, created = RunDirectory.open('run'), RunDirectory.create('new')
    other = {p.name: p.read_bytes() for p in (tmp_path / 'b' / 'run').iterdir()}
    monkeypatch.chdir(tmp_path / 'b')
    opened.ckpt('organization.2.json', '{"groups": 1}')
    opened.commit(opened.manifest.document())
    assert {p.name: p.read_bytes() for p in (tmp_path / 'b' / 'run').iterdir()} == other
    created.commit(manifest())
    assert not (tmp_path / 'b' / 'new').exists() and (tmp_path / 'a' / 'new' / MANIFEST).is_file()
    assert (tmp_path / 'a' / 'run' / 'organization.2.json').read_text(encoding='utf-8') == '{"groups": 1}'
    assert RunDirectory.open(tmp_path / 'a' / 'run').manifest.run_id == 'run-a'
    assert opened.directory == (tmp_path / 'a' / 'run').resolve() and opened.directory.is_absolute()


def test_a_run_directory_is_built_only_from_disk(tmp_path):
    # No caller-supplied baseline: RunDirectory(existing, None).commit(foreign) would skip the run identity gate.
    manifest_run(execution(), tmp_path)
    for args in ((tmp_path, None), (tmp_path, RunDirectory.open(tmp_path).manifest), ()):
        with pytest.raises(TypeError, match='RunDirectory.create or RunDirectory.open'):
            RunDirectory(*args)
    with pytest.raises(ValueError, match='keep the run id'):
        RunDirectory.open(tmp_path).commit(manifest(run_id='foreign'))

"""Plan `compare_evidence_types` -> Organizer post-processing: real PlanExecutor + prepare/organize_execution, mock model.

Run the actual comparison step except for malformed-ledger tests.
"""
from copy import deepcopy
import json

import pytest

import evidence_organizer
import execution_organization as bridge
import plan_execution
import research_comparison
from evidence_packet import unpack_input
from stage_artifacts import load_organization, load_organization_attempt
from test_agent1_new_bindings import entity, payload, step
from test_automatic_followup import HardStop, _stop_at
from test_execution_organization import layout_run

SYMBOL = {'ENSG_K': 'KRAS', 'ENSG_T': 'TP53'}
PAPERS = {
    'KRAS': [dict(id='1', source='MED', pmid='1', title='Paper one', abstractText='We sequenced tumours from 40 patients.'),
             dict(id='2', source='MED', pmid='2', title='Paper two', abstractText='This narrative review summarises prior work.')],
    'TP53': [dict(id='3', source='MED', pmid='3', title='Paper three', abstractText='Cell lines were edited and assayed.')],
}
# pmid -> (model study type, model evidence types); quote = the record's whole abstract.
LABELS = {'1': ('original_research', ['mutation', 'clinical']), '2': ('review', []), '3': ('original_research', ['functional'])}


def _graphql(query, variables):
    if 'DiseaseIdentity' in query:
        return {'disease': {'id': variables['efoId'], 'name': 'PDAC'}}
    if 'TargetIdentity' in query:
        name = SYMBOL[variables['ensemblId']]
        return {'target': {'id': variables['ensemblId'], 'approvedSymbol': name, 'approvedName': name}}
    raise AssertionError(query)


def _search(**kwargs):
    rows = deepcopy(PAPERS['KRAS' if '"KRAS"' in kwargs['query'] else 'TP53'])
    return dict(source_url='https://example.org/search', status='success', records=rows, total_count=len(rows),
                truncated=False)


def base_execution(monkeypatch, *, compare=False, uneven=False):
    monkeypatch.setattr(plan_execution.ot, '_graphql', _graphql)
    monkeypatch.setattr(plan_execution, 'search_publications', _search)
    monkeypatch.setattr(plan_execution.query_uniprot, 'lookup_target', lambda **kw: {'status': 'not_found', 'entries': []})
    entities = [entity('d', 'PDAC', 'disease', 'EFO_P'), entity('a', 'KRAS', id='ENSG_K'), entity('b', 'TP53', id='ENSG_T')]
    for e in entities[1:]:
        e['requested_level'] = 'gene'
    plan = payload(entities, [
        step('rd', 'resolve_disease', ['d'], ['open_targets']), step('ra', 'resolve_target', ['a'], ['open_targets']),
        step('rb', 'resolve_target', ['b'], ['open_targets']),
        step('pa', 'retrieve_publications', ['d', 'a'], ['europe_pmc'], ['rd', 'ra']),
        step('pb', 'retrieve_publications', ['d', 'b'], ['europe_pmc'], ['rd', 'rb'])])
    if compare:
        raw = plan.model_dump()
        raw['original_question'] = 'Compare research evidence for KRAS and TP53 in PDAC'
        if uneven:
            raw['plan_steps'][-1]['collection'] = {'scope': 'bounded', 'limit': 5}
        raw['plan_steps'].append(step('cmp', 'compare_evidence_types', ['d','a','b'], [], ['pa','pb']))
        plan = type(plan).model_validate(raw)
    report = plan_execution.PlanExecutor().run(plan, run_id='cmp-run')
    assert report['status'] == 'completed', report
    return report


def with_compare_step(execution, refs=('d', 'a', 'b'), status='success'):
    """Append the Plan step and its executor ledger record (status as the binding batch would record it)."""
    execution = deepcopy(execution)
    execution['manifest']['plan_steps'].append(dict(
        step_id='cmp', operation='compare_evidence_types', description='compare', entity_refs=list(refs),
        sources=[], depends_on=['pa', 'pb'], outputs=['cmp_output']))
    execution['steps'].append(dict(step_id='cmp', operation='compare_evidence_types', status=status,
                                   depends_on=['pa', 'pb'], output_names=['cmp_output'], result={}))
    return execution


def organizer(client, role, messages, response_schema=None):
    data = unpack_input(json.loads(messages[1]['content']))
    abstracts = {i: k for k, u in data['catalog'].items() if u['json_pointer'] == '/abstractText'
                 for i in u['record_indices']}
    items = []
    for i, row in enumerate(data['records']):
        study, types = LABELS[row['raw_record']['pmid']]
        quote = [dict(evidence_id=abstracts[i], quote=row['raw_record']['abstractText'])]
        items.append(dict(record_index=i, study_type=study, study_type_support=quote,
                          evidence_types=[dict(evidence_type=t, support=quote) for t in types]))
    return dict(status='response_received', finish_reason='stop', reasoning_text='', response_text=json.dumps(dict(
        claims=[dict(question_id='Q1', evidence_ids=[abstracts[0]])], review_flags=[], research_classifications=items)))


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)


def target(entry, ref):
    return next(t for t in entry['comparison']['targets'] if t['target_ref'] == ref)


def test_plan_step_compares_verified_labels_and_saved_report_reads_back(monkeypatch, tmp_path, model):
    execution = base_execution(monkeypatch, compare=True)
    path = tmp_path / 'organization.json'
    report = bridge.organize_execution(execution, object(), path)
    [entry] = report['target_comparisons']
    assert (entry['step_id'], entry['status'], entry['target_refs']) == ('cmp', 'compared', ['a', 'b'])
    assert entry['followup_material_not_compared']['accepted_supplements'] == 0
    comparison = entry['comparison']
    assert comparison['status'] == 'comparable', comparison['not_comparable_axes']
    kras, tp53 = target(entry, 'a'), target(entry, 'b')
    assert kras['study_type_counts']['review'] == 1 and kras['original_research_studies'] == 1
    assert kras['evidence_types']['mutation'] == dict(numerator=1, denominator=1, proportion=1.0)
    assert kras['evidence_types']['functional'] == dict(numerator=0, denominator=1, proportion=0.0)
    assert tp53['evidence_types']['functional']['numerator'] == 1 and tp53['records_without_usable_classification'] == {}
    assert comparison['axes']['query']['per_target']['a'] == comparison['axes']['query']['per_target']['b']
    assert load_organization(path).document()['target_comparisons'] == report['target_comparisons']


def test_different_limits_keep_counts_but_are_not_comparable(monkeypatch, tmp_path, model):
    execution = base_execution(monkeypatch, compare=True, uneven=True)
    report = bridge.organize_execution(execution, object(), tmp_path / 'organization.json')
    comparison = report['target_comparisons'][0]['comparison']
    assert comparison['status'] == 'not_comparable'
    assert comparison['axes']['inclusion']['status'] == 'different'
    assert [t['original_research_studies'] for t in comparison['targets']] == [1, 1]


def test_no_compare_step_leaves_the_report_without_comparison(monkeypatch, tmp_path, model):
    report = bridge.organize_execution(base_execution(monkeypatch), object(), tmp_path / 'organization.json')
    assert 'target_comparisons' not in report
    assert 'target_comparisons' not in json.loads((tmp_path / 'organization.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('refs,status,reason', [
    (('d', 'a', 'b'), 'error', 'not recorded as successful'),
    (('d', 'a'), 'success', 'at least two distinct target refs'),
])
def test_unrun_comparison_states_why_and_holds_no_counts(monkeypatch, tmp_path, model, refs, status, reason):
    execution = with_compare_step(base_execution(monkeypatch), refs, status)
    if status != 'success':
        execution['status'] = 'incomplete'
    [entry] = bridge.organize_execution(execution, object(), tmp_path / 'organization.json')['target_comparisons']
    assert entry['status'] == 'not_run' and reason in entry['reason'] and 'comparison' not in entry


def test_unverified_group_and_followup_material_are_reported_not_counted(monkeypatch, tmp_path, model):
    execution = base_execution(monkeypatch, compare=True)
    report = bridge.organize_execution(execution, object(), tmp_path / 'organization.json')
    preparation = bridge.prepare_execution(execution)
    tp53_group = next(g.group_id for g in preparation.groups if g.datasource_id == 'pb:call_5')
    altered = deepcopy(report)
    next(g for g in altered['groups'] if g['group_id'] == tp53_group)['verification']['status'] = 'failed'
    altered['supplements'] = [dict(group_id='supplement')]
    altered['followup'] = dict(status='one_round_finished', failed_supplements=[{}], network_calls=1)
    [entry] = research_comparison.plan_comparisons(execution, preparation, altered)
    tp53 = target(entry, 'b')
    assert tp53['records_without_usable_classification'] == {'group_not_verified': 1}
    assert tp53['original_research_studies'] == 0 and tp53['evidence_types']['mutation']['proportion'] == 'NA'
    assert dict(kind='supplement_material_not_compared', records=None) in tp53['gaps']
    assert entry['followup_material_not_compared'] == dict(followup_status='one_round_finished', accepted_supplements=1,
                                                           failed_supplements=1, followup_network_calls=1)
    assert entry['comparison']['status'] == 'not_comparable'


def test_layout_resume_recomputes_comparison_instead_of_copying_the_interrupted_one(monkeypatch, tmp_path, model):
    """Hard stop right after the attempt checkpoint holding its comparison: resume drops it and computes a new one."""
    from run_layout import RunDirectory
    execution = base_execution(monkeypatch, compare=True)
    real, attempt = research_comparison.compare_targets, {'n': 1}
    monkeypatch.setattr(research_comparison, 'compare_targets',
                        lambda *a, **kw: dict(real(*a, **kw), probe_attempt=attempt['n']))
    probe = layout_run(execution, tmp_path / 'probe')
    names = _stop_at(monkeypatch)
    bridge.organize_execution(probe, object())
    last_checkpoint = max(i for i, n in enumerate(names) if n == 'organization.1.json') + 1
    run = layout_run(execution, tmp_path / 'run')
    _stop_at(monkeypatch, last_checkpoint, after=True)
    with pytest.raises(HardStop):
        bridge.organize_execution(run, object())
    interrupted = load_organization_attempt(run.directory / 'organization.1.json').document()
    assert interrupted['target_comparisons'][0]['comparison']['probe_attempt'] == 1
    assert RunDirectory.open(run.directory).manifest.working.organization == 'organization.1.json'
    monkeypatch.undo()
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', organizer)
    monkeypatch.setattr(research_comparison, 'compare_targets', lambda *a, **kw: dict(real(*a, **kw), probe_attempt=2))
    report = bridge.resume_organization(RunDirectory.open(run.directory), object())
    assert report['resumed_from'] == 'organization.1.json'
    [entry] = report['target_comparisons']
    assert entry['comparison']['probe_attempt'] == 2
    saved = load_organization_attempt(run.directory / 'organization.2.json').document()
    assert saved['target_comparisons'] == report['target_comparisons']
    fresh = {k: v for k, v in entry['comparison'].items() if k != 'probe_attempt'}
    assert fresh == {k: v for k, v in interrupted['target_comparisons'][0]['comparison'].items() if k != 'probe_attempt'}

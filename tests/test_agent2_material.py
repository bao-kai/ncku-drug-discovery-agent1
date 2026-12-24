import json
from datetime import datetime
from pathlib import Path
import pytest
from agent2_material import _DELIVERY_METADATA, Agent2MaterialReader
from evidence_models import EvidencePreparation, resolve_json_pointer
from execution_organization import material_delivery_metadata, prepare_execution, native_material_delivery
from legacy_summary import write_legacy_summary
from stage_artifacts import save_organization
from test_execution_organization import execution
from test_run_layout import manifest_run


@pytest.fixture
def material_run(tmp_path):
    e=execution()
    e['calls'][0]['raw_response']['disease']['associatedTargets']['rows'][0]['score']=0
    e['calls'][1]['raw_response']['target']['tractability'][0]['value']=False
    return persist_material_run(e,tmp_path)


def persist_material_run(e,tmp_path,saved=None):
    """saved: a frozen preparation (raw JSON) written as is; None -> the current writer's prepare_execution(e)."""
    p=prepare_execution(e) if saved is None else EvidencePreparation.model_validate(saved)
    raw=tmp_path/'execution.json';prep=tmp_path/'organization.preparation.json'
    raw.write_text(json.dumps(e),encoding='utf8')
    prep.write_text(p.model_dump_json() if saved is None else json.dumps(saved),encoding='utf8')
    delivery=native_material_delivery(p,prep,raw);pj=json.loads(p.model_dump_json())
    organization=dict(schema_version='1.0',source_run_id=e['run_id'],status='incomplete',
                      research_question=p.research_question,prepared_input_file=str(prep),source_execution_file=str(raw),
                      source_integrity=dict(status='passed'),execution_status=e['status'],groups=[],
                      source_collections=pj['source_collections'],execution_calls=pj['query_context']['execution_calls'],
                      execution_coverage=pj['query_context']['execution_coverage'],limitations=pj['limitations'],
                      material_delivery=delivery,target_selection_results=[],target_identity_inventory=[],
                      assessed_filters=[],plan_material_status=[],material_requirements={})
    org=tmp_path/'organization.json';save_organization(organization,org)
    summary=tmp_path/'summary.json';write_legacy_summary(dict(schema_version='1.0',run_id=e['run_id'],
        question=e['manifest']['original_question'],status='incomplete',output_dir=str(tmp_path),elapsed_seconds=0.0,
        stages={},delivery=dict(execution_file=str(raw),analysis_step_ids=[],scope='Source inventory and references',
                                organization_file=str(org),material_delivery=delivery)),summary)
    return summary


def test_unversioned_sparse_run_written_before_typed_artifacts_still_loads(tmp_path):
    # The exact shape main's fixture saved: no schema_version, summary question or delivery step ids/scope.
    e=execution();p=prepare_execution(e)
    raw=tmp_path/'execution.json';prep=tmp_path/'organization.preparation.json'
    raw.write_text(json.dumps(e),encoding='utf8');prep.write_text(p.model_dump_json(),encoding='utf8')
    delivery=native_material_delivery(p,prep,raw)
    org=tmp_path/'organization.json';org.write_text(json.dumps(dict(source_run_id=e['run_id'],status='incomplete',
        material_delivery=delivery,prepared_input_file=str(prep),plan_material_status=[],assessed_filters=[])),encoding='utf8')
    summary=tmp_path/'summary.json';summary.write_text(json.dumps(dict(run_id=e['run_id'],status='incomplete',
        delivery=dict(execution_file=str(raw),organization_file=str(org),material_delivery=delivery))),encoding='utf8')
    reader=Agent2MaterialReader(summary)
    assert reader.preparation is not None and len(reader.index)==5
    assert reader.question==e['manifest']['original_question']


def test_local_slice_is_source_checked_keeps_zero_false_and_other_material_local(material_run):
    reader=Agent2MaterialReader(material_run)
    view=reader.select(disease_id='D',target_id='T',source='open_targets')
    assert len(view['materials'])==2
    native=[m['raw_record'] for m in view['materials'].values()]
    assert any(m.get('score')==0 for m in native)
    assert any(m.get('tractability',[{}])[0].get('value') is False for m in native)
    assert view['material_status']['workflow_status']=='incomplete'
    assert view['material_status']['full_ledger_record_count']==5
    assert view['material_status']['slice_is_full_ledger'] is False
    assert view['context']['collections'][0]['truncated'] is True
    assert 'basic_records' not in view['material_delivery']
    e=json.loads(Path(view['material_delivery']['execution_file']).read_text(encoding='utf8'))
    calls={c['call_id']:c for c in e['calls']}
    # Independently follow raw source shape rather than the reader's lookup helper.
    association=next(m for m in view['materials'].values() if 'score' in m['raw_record'])
    assert association['raw_record']==calls['association']['raw_response']['disease']['associatedTargets']['rows'][0]


def test_unknown_unbound_and_exact_study_drug_scopes(material_run):
    reader=Agent2MaterialReader(material_run)
    assert len(reader.select(study_id='NCT00000001')['materials'])==1
    assert len(reader.select(drug_id='CHEMBL1')['materials'])==1
    assert reader.select(source='chembl',target_id='T')['material_status']['scope_state']=='unknown_subject_scope'
    assert reader.select(target_id='KRAS')['material_status']['scope_state']=='unknown_target_scope'
    assert reader.select(source='new_source')['material_status']['scope_state']=='unknown_source_scope'
    assert not reader.select(snapshot_ids=[])['materials']


def test_older_valid_preparation_reuses_inventory_and_partial_stays_unanalyzed(material_run):
    payload=json.loads(material_run.read_text(encoding='utf8'))
    del payload['delivery']['material_delivery']['basic_records']
    material_run.write_text(json.dumps(payload),encoding='utf8')
    assert len(Agent2MaterialReader(material_run).index)==5
    prep=Path(payload['delivery']['material_delivery']['preparation_file']);prep.unlink()
    reader=Agent2MaterialReader(material_run)  # no preparation: a source-only partial, as on 6206aad
    view=reader.select()
    assert view['material_status']['scope_state']=='material_unavailable'
    assert view['material_delivery']['execution_file']


def _edit(path,change):
    path=Path(path);data=json.loads(path.read_text(encoding='utf8'));change(data)
    path.write_text(json.dumps(data),encoding='utf8')


def _record(data,field):
    return next(r['raw_record'] for r in data['source_records'] if field in r['raw_record'])


# Fixture natives: association score 0 (int), tractability value False (bool). Python `==` equates
# 0, False, 0.0 and -0.0, so each swap below must be rejected as a different native value.
PREPARATION_DAMAGE={
    'raw_value':lambda d:_record(d,'score').update(score=1),
    'plan':lambda d:d['query_context']['manifest'].update(original_question='different question'),
    'score_0_to_false':lambda d:_record(d,'score').update(score=False),
    'score_0_to_float':lambda d:_record(d,'score').update(score=0.0),
    'score_0_to_negative_float':lambda d:_record(d,'score').update(score=-0.0),
    'tractability_false_to_0':lambda d:_record(d,'tractability')['tractability'][0].update(value=0),
    'forged_clarification':lambda d:d['query_context'].update(research_clarification='FORGED'),
    'forged_human_context':lambda d:d['query_context'].update(human_confirmed_context={'forged':True}),
}
EXECUTION_DAMAGE={
    'execution_version':lambda d:d.update(schema_version='999'),
    'execution_version_missing':lambda d:d.pop('schema_version'),
    # Clarification only in the execution: the preparation omitted a value Agent 2 would need.
    'execution_only_clarification':lambda d:d.update(research_clarification={'note':'not copied'}),
}
ORGANIZATION_DAMAGE={
    'organization_run':lambda d:d.update(source_run_id='other'),
    'organization_run_missing':lambda d:d.pop('source_run_id'),
}


@pytest.mark.parametrize('damage',['run','delivery_run','delivery_run_missing','index','pointer',
                                   *EXECUTION_DAMAGE,*ORGANIZATION_DAMAGE])
def test_mismatched_run_values_and_delivery_index_cannot_be_analyzed(material_run,damage):
    payload=json.loads(material_run.read_text(encoding='utf8'));delivery=payload['delivery']['material_delivery']
    if damage=='run':payload['run_id']='other'
    elif damage=='delivery_run':delivery['source_run_id']='other'
    elif damage=='delivery_run_missing':delivery.pop('source_run_id')
    elif damage=='index':delivery['basic_records'][0]['native_target_id']='wrong'
    elif damage=='pointer':delivery['source_records_pointer']='/other_records'
    elif damage in EXECUTION_DAMAGE:_edit(delivery['execution_file'],EXECUTION_DAMAGE[damage])
    else:_edit(payload['delivery']['organization_file'],ORGANIZATION_DAMAGE[damage])
    material_run.write_text(json.dumps(payload),encoding='utf8')
    with pytest.raises(ValueError):Agent2MaterialReader(material_run)


# Recompute layer: the field verify_saved_preparation names.
PREPARATION_RECOMPUTE={'raw_value':'source_records','plan':'query_context manifest','score_0_to_false':'source_records',
    'score_0_to_float':'source_records','score_0_to_negative_float':'source_records',
    'tractability_false_to_0':'source_records','forged_clarification':'query_context research_clarification',
    'forged_human_context':'query_context human_confirmed_context'}


@pytest.mark.parametrize('damage',PREPARATION_DAMAGE)
def test_an_edited_preparation_value_is_rejected_by_the_recompute(material_run,damage):
    _edit(_prep_path(material_run),PREPARATION_DAMAGE[damage])
    with pytest.raises(ValueError,match=f'Agent 2 preparation {PREPARATION_RECOMPUTE[damage]} differs from source execution'):
        Agent2MaterialReader(material_run)


@pytest.fixture
def filter_run(monkeypatch,tmp_path):
    from test_evaluated_empty_result import source_execution
    return persist_material_run(source_execution(monkeypatch),tmp_path)


def test_derived_context_comes_from_verified_preparation_and_execution(filter_run):
    view=Agent2MaterialReader(filter_run).select()
    # Fixture: association 0.6 fails the > 0.7 predicate on the only retrieved target -> evaluated_empty.
    result,audit=view['context']['python_results']
    assert audit['reference_id']=='python:selection_audit:0'
    audit_ref=view['references'][audit['reference_id']]
    execution=json.loads(Path(audit_ref['execution_file']).read_text(encoding='utf8'))
    row,=audit['result']['rows']
    assert row['selection']=='excluded' and resolve_json_pointer(execution,audit_ref['row_pointers'][0])==row
    assert result['reference_id']=='python:assessed_filter:0' and result['result']['state']=='evaluated_empty'
    ref=view['references']['python:assessed_filter:0']
    assert 'organization_file' not in ref and ref['pointer']=='/query_context/assessed_filters/0'
    saved=json.loads(Path(ref['preparation_file']).read_text(encoding='utf8'))
    assert saved['query_context']['assessed_filters'][0]==result['result']
    # Plan steps discover/tract each made one successful Open Targets call that returned records.
    assert [(s['step_id'],s['state']) for s in view['context']['plan_material_status']]==[
        ('discover','retrieved'),('tract','retrieved')]
    assert 'organization_status' not in view['material_status']


@pytest.mark.parametrize('forgery',['evaluated_filter','plan_material_status','status'])
def test_organization_only_copies_do_not_reach_agent2(filter_run,forgery):
    baseline=Agent2MaterialReader(filter_run).select()
    organization=json.loads(filter_run.read_text(encoding='utf8'))['delivery']['organization_file']
    forged=dict(step_id='forged',state='evaluated_empty',source_calls=[dict(call_id='discover:call_2')])
    _edit(organization,{'evaluated_filter':lambda d:d['assessed_filters'].append(forged),
        'plan_material_status':lambda d:d['plan_material_status'].append(dict(step_id='forged',state='source_failed',
                                                                            call_ids=['discover:call_2'])),
        'status':lambda d:d.update(status='references_validated')}[forgery])
    reader=Agent2MaterialReader(filter_run)
    assert reader.select()==baseline
    assert not hasattr(reader,'organization')


def _prep_path(summary):
    return json.loads(summary.read_text(encoding='utf8'))['delivery']['material_delivery']['preparation_file']


def test_omitted_nonempty_filter_assessment_is_rejected(filter_run):
    # The execution reproduces one evaluated_empty assessment; dropping the copy would hide it.
    _edit(_prep_path(filter_run),lambda d:d['query_context'].pop('assessed_filters'))
    with pytest.raises(ValueError,match='assessed_filters'):Agent2MaterialReader(filter_run)


def _scoped_group(d):
    return next(g for g in d['groups'] if g['target_id']=='T')


# filter_run: one Open Targets association call (count 100, 1 row -> truncated), target T excluded by the filter.
# Each edit forges or hides an Agent 2 input that only the saved preparation used to supply.
SAVED_INPUT_DAMAGE={
    'collection_warning':('source_collections',lambda d:d['source_collections'][0]['collection_warnings'].append('FORGED')),
    'collection_count':('source_collections',lambda d:d['source_collections'][0].update(total_evidence_count=1)),
    'collection_truncation':('source_collections',lambda d:d['source_collections'][0].update(truncated=False,collection_warnings=[])),
    'group_target':('groups',lambda d:_scoped_group(d).update(target_id='OTHER')),
    'group_disease':('groups',lambda d:_scoped_group(d).update(disease_id='OTHER')),
    'executed_filters_omitted':('executed_filters',lambda d:d['query_context'].pop('executed_filters')),
    'native_target_scopes_omitted':('native_target_scopes',lambda d:d['query_context'].pop('native_target_scopes')),
    # Parsing would coerce or drop these; references cite the saved JSON, so it is compared raw.
    'record_time_as_same_instant_number':('source_records',lambda d:d['source_records'][0].update(
        retrieved_at=datetime.fromisoformat(d['source_records'][0]['retrieved_at']).timestamp())),
    'record_extra_key':('source_records',lambda d:d['source_records'][0].update(forged='x')),
    'group_count_as_string':('groups',lambda d:_scoped_group(d).update(record_count=str(_scoped_group(d)['record_count']))),
    'group_inventory_one_as_true':('groups',lambda d:next(v for v in _scoped_group(d)['field_inventory'].values()
                                                         if v['populated']==1).update(populated=True)),
}


def test_filter_run_inputs_carry_truncation_and_exclusion(filter_run):
    # Control for SAVED_INPUT_DAMAGE: the values each edit would erase are present in a legitimate run.
    view=Agent2MaterialReader(filter_run).select()
    collection=next(c for c in view['context']['collections'] if c['truncated'])
    assert collection['collection_warnings'][0].startswith('Collection is truncated')
    scopes=[s for m in view['materials'].values() for s in m['group_scopes'].values() if s]
    assert scopes and {s['membership'] for s in scopes}=={'excluded'}


@pytest.mark.parametrize('damage',SAVED_INPUT_DAMAGE)
def test_saved_inputs_must_equal_execution_recompute(filter_run,damage):
    field,change=SAVED_INPUT_DAMAGE[damage]
    # No delivery index: its own check would otherwise reject some edits (e.g. the target map) first.
    payload=json.loads(filter_run.read_text(encoding='utf8'))
    del payload['delivery']['material_delivery']['basic_records']
    filter_run.write_text(json.dumps(payload),encoding='utf8')
    _edit(_prep_path(filter_run),change)
    with pytest.raises(ValueError,match=field):Agent2MaterialReader(filter_run)


def test_call_ledger_is_verified_without_delivery_index(filter_run):
    # No basic-record index in the delivery: the inventory used to trust the saved call ledger alone.
    payload=json.loads(filter_run.read_text(encoding='utf8'))
    del payload['delivery']['material_delivery']['basic_records']
    filter_run.write_text(json.dumps(payload),encoding='utf8')
    call=next(b['call_id'] for b in Agent2MaterialReader(filter_run).index if b['plan_step_ids'])
    # Moving that call off its Plan step would hide the step from every record it returned.
    _edit(_prep_path(filter_run),lambda d:next(c for c in d['query_context']['execution_calls']
                                                if c['call_id']==call).update(step_id='hidden'))
    with pytest.raises(ValueError,match='execution_calls'):Agent2MaterialReader(filter_run)


# Differences measured in saved legacy runs; none reaches Agent 2, so each stays readable.
LEGACY_SHAPES={
    'context_snapshot_ids':lambda d:d['groups'][0].update(context_snapshot_ids=[d['source_records'][-1]['snapshot_id']]),
    'uniprot_targets_omitted':lambda d:d['query_context'].pop('uniprot_targets'),
    'executed_filters_omitted':lambda d:d['query_context'].pop('executed_filters'),
    'local_material_contract_omitted':lambda d:d['query_context'].pop('local_material_contract'),
    'model_inputs':lambda d:d.update(model_inputs=[]),
}


@pytest.mark.parametrize('shape',LEGACY_SHAPES)
def test_legacy_shapes_outside_agent2_inputs_stay_readable(material_run,shape):
    # Fixture has no filter step and no UniProt targets: omitted keys recompute to empty.
    baseline=Agent2MaterialReader(material_run).select()
    _edit(_prep_path(material_run),LEGACY_SHAPES[shape])
    assert Agent2MaterialReader(material_run).select()==baseline


@pytest.mark.parametrize('key',['native_target_scopes','executed_filters','execution_coverage'])
def test_verifier_compares_omitted_execution_derived_context(monkeypatch,key):
    from test_evaluated_empty_result import source_execution
    from execution_organization import verify_execution_preparation
    e=source_execution(monkeypatch);p=prepare_execution(e)
    assert p.query_context[key]
    p.query_context.pop(key)
    with pytest.raises(ValueError):verify_execution_preparation(p,e)


def test_verifier_accepts_omitted_context_that_recomputes_empty():
    from execution_organization import verify_execution_preparation
    e=execution();p=prepare_execution(e)
    assert p.query_context['executed_filters']==[]
    p.query_context.pop('executed_filters')
    assert verify_execution_preparation(p,e)['status']=='passed'


def test_omitted_empty_filter_assessment_stays_readable(material_run):
    # Fixture has no filter_targets step: the execution-derived assessment is empty (legacy shape).
    _edit(_prep_path(material_run),lambda d:d['query_context'].pop('assessed_filters'))
    assert Agent2MaterialReader(material_run).select()['context']['python_results']==[]


def test_missing_coverage_index_is_a_clear_rejection(filter_run):
    _edit(_prep_path(filter_run),lambda d:d['query_context'].pop('execution_coverage'))
    with pytest.raises(ValueError,match='coverage'):Agent2MaterialReader(filter_run)


def test_organization_delivery_fallback_forwards_metadata_only(filter_run):
    payload=json.loads(filter_run.read_text(encoding='utf8'));delivery=payload['delivery'].pop('material_delivery')
    filter_run.write_text(json.dumps(payload),encoding='utf8')
    view=Agent2MaterialReader(filter_run).select()
    assert set(view['material_delivery'])==set(delivery)-{'basic_records','basic_record_group_scopes'}
    assert [r['reference_id'] for r in view['context']['python_results']]==['python:assessed_filter:0','python:selection_audit:0']
    # Forged delivery keys are rejected by the organization schema, never forwarded or silently dropped.
    _edit(payload['delivery']['organization_file'],lambda d:d['material_delivery'].update(
        assessed_filters=[dict(state='evaluated_empty')],forged={'nested':True}))
    with pytest.raises(ValueError,match='material_delivery'):Agent2MaterialReader(filter_run)


def test_python_expression_comparison_is_copied_with_original_position_and_scope(tmp_path):
    from test_plan_local_material import expression_execution
    e=expression_execution();summary=persist_material_run(e,tmp_path)
    reader=Agent2MaterialReader(summary)
    zero=next(s for s,r in reader.records.items() if r['raw_record']['median']==0)
    view=reader.select(target_id='T',snapshot_ids=[zero])
    assert len(view['materials'])==1
    results=view['context']['python_results'];assert results
    for result in results:
        ref=view['references'][result['reference_id']]
        index=int(ref['pointer'].split('/')[-1])
        assert ref['producer']=='python'
        assert result['result']==e['steps'][0]['result']['expression_ranking']['groups'][index]


@pytest.mark.parametrize('a,b,same',[(0,False,False),(0,0.0,False),(0.0,-0.0,False),(1,True,False),
    (float('nan'),float('nan'),True),({'a':[1,None],'b':'x'},{'b':'x','a':[1,None]},True),([0],[0,0],False)])
def test_source_comparison_is_type_strict(a,b,same):
    from execution_organization import same_json
    assert same_json(a,b) is same and same_json(b,a) is same


def test_manifest_run_delivery_is_the_metadata_of_its_pair(material_run,tmp_path):
    # Layout 1.1 saves no delivery copy: the view's delivery = material_delivery_metadata of the manifest's pair,
    # with the same keys a legacy run's view carries.
    e=execution()
    summary=manifest_run(e,tmp_path/'run11')
    reader=Agent2MaterialReader(summary)
    legacy=Agent2MaterialReader(material_run)
    assert list(reader.delivery)==list(legacy.delivery) and set(reader.delivery)==set(_DELIVERY_METADATA)
    assert reader.delivery==material_delivery_metadata(e['run_id'],tmp_path/'run11'/'execution.json',
                                                       tmp_path/'run11'/'organization.1.preparation.json',5)
    view=reader.select(source='open_targets')
    assert view['material_delivery']==reader.delivery and view['materials']
    assert {Path(r['preparation_file']).name for r in view['references'].values() if 'snapshot_id' in r}=={
        'organization.1.preparation.json'}


def test_manifest_partial_run_is_not_analysis_ready(tmp_path):
    reader=Agent2MaterialReader(manifest_run(execution(),tmp_path,preparation=False,organization=False))
    assert reader.preparation is None and reader.delivery=={} and reader.execution
    assert reader.select()['material_status']['scope_state']=='material_unavailable'


@pytest.mark.parametrize('layout',['1.1','legacy'])
def test_a_linked_null_preparation_is_refused_not_partial(tmp_path,layout):
    # Only a missing link is a partial; a linked file holding JSON null must not read as "no preparation".
    if layout=='1.1':
        summary=manifest_run(execution(),tmp_path);prep=tmp_path/'organization.1.preparation.json'
    else:
        summary=persist_material_run(execution(),tmp_path);prep=tmp_path/'organization.preparation.json'
    prep.write_text('null',encoding='utf8')
    with pytest.raises(ValueError,match='must be a JSON object'):
        Agent2MaterialReader(summary)


def test_manifest_preparation_is_checked_against_its_execution(tmp_path):
    summary=manifest_run(execution(),tmp_path)
    prep=tmp_path/'organization.1.preparation.json'
    saved=json.loads(prep.read_text(encoding='utf8'));saved['source_records']=saved['source_records'][1:]
    prep.write_text(json.dumps(saved),encoding='utf8')
    with pytest.raises(ValueError,match='source_records differs'):
        Agent2MaterialReader(summary)


# Frozen pre-contract pairs: executor + prepare_execution of commit 98d0dc0 (parent of the Plan collection contract,
# a31bbc3), mocked sources. q4_filter = filter_targets run (no input_population); q6_expression = one complete
# baselineExpression collection (count 3) fetched in two pages of 2 + 1 rows.
PRE_CONTRACT=Path(__file__).parent/'fixtures/pre_contract_runs'


def pre_contract_pair(name):
    return tuple(json.loads((PRE_CONTRACT/name/f).read_text(encoding='utf8'))
                 for f in ('execution.json','organization.preparation.json'))


def test_pre_contract_filter_copy_loads_without_unrecorded_population(tmp_path):
    e,saved=pre_contract_pair('q4_filter')
    assert not any('collection' in s for s in e['manifest']['plan_steps'])
    # Current writer adds input_population {"state": "not_recorded"} -> strict verification alone rejected this copy.
    assert prepare_execution(e).query_context['assessed_filters'][0]['input_population']=={'state':'not_recorded'}
    reader=Agent2MaterialReader(persist_material_run(e,tmp_path,saved))
    (served,)=reader.preparation.query_context['assessed_filters']
    assert served==saved['query_context']['assessed_filters'][0]
    assert 'input_population' not in served and (served['state'],served['evaluated_count'])==('evaluated_empty',1)


def test_pre_contract_expression_pages_keep_per_call_truncation_and_coverage(tmp_path):
    e,saved=pre_contract_pair('q6_expression')
    reader=Agent2MaterialReader(persist_material_run(e,tmp_path,saved))
    warning=['Collection is truncated; unreturned records remain unknown.']
    assert [(c['truncated'],c['collection_warnings']) for c in reader.preparation.source_collections]==[(True,warning)]*2
    coverage=reader.preparation.query_context['execution_coverage']
    assert [(c['material_kind'],c['state'],c['returned_count'],c['total_count']) for c in coverage]==[
        ('normal_tissue_expression','partial',2,3),('normal_tissue_expression','partial',1,3)]
    assert len(reader.index)==3 and [r['step_id'] for r in reader.plan_material_status]==['resolve','expr']


@pytest.mark.parametrize('name,damage,error',[
    ('q4_filter',lambda d:d['query_context']['assessed_filters'][0].update(state='evaluated_matches'),'assessed_filters'),
    ('q4_filter',lambda d:d['query_context']['assessed_filters'][0].update(input_population={'state':'not_recorded'},
        scope='forged'),'assessed_filters'),
    ('q6_expression',lambda d:d['source_collections'][0].update(truncated=False,collection_warnings=[]),'source_collections'),
    ('q6_expression',lambda d:d['query_context']['execution_coverage'][1].update(state='collected'),'source_collections'),
])
def test_pre_contract_copy_is_still_verified_exactly(tmp_path,name,damage,error):
    # Legacy recompute rejects it too -> the strict (current) error is raised.
    e,saved=pre_contract_pair(name);damage(saved)
    with pytest.raises(ValueError,match=error):
        Agent2MaterialReader(persist_material_run(e,tmp_path,saved))


def test_mixed_current_and_legacy_copy_is_rejected(tmp_path):
    # Current source_collections + legacy coverage: neither writer produced it; the legacy recompute is all or nothing.
    e,saved=pre_contract_pair('q6_expression')
    saved['source_collections']=json.loads(prepare_execution(e).model_dump_json())['source_collections']
    with pytest.raises(ValueError,match='execution_coverage'):
        Agent2MaterialReader(persist_material_run(e,tmp_path,saved))


def test_legacy_recompute_is_refused_for_executions_with_the_collection_contract(tmp_path):
    e,saved=pre_contract_pair('q4_filter')
    for copy in (e['manifest'],saved['query_context']['manifest']):
        for s in copy['plan_steps']:s['collection']=None  # current writers save every step's collection, null included
    with pytest.raises(ValueError,match='Legacy pre-contract recompute'):
        prepare_execution(e,pre_contract=True)
    with pytest.raises(ValueError,match='assessed_filters'):
        Agent2MaterialReader(persist_material_run(e,tmp_path,saved))


def test_current_re_preparation_of_a_pre_contract_execution_is_served_unchanged(tmp_path):
    e,_=pre_contract_pair('q4_filter')
    reader=Agent2MaterialReader(persist_material_run(e,tmp_path))
    assert reader.preparation.query_context['assessed_filters'][0]['input_population']=={'state':'not_recorded'}
    e,_=pre_contract_pair('q6_expression')
    reader=Agent2MaterialReader(persist_material_run(e,tmp_path))
    assert not any(c['truncated'] for c in reader.preparation.source_collections)
    assert {c['state'] for c in reader.preparation.query_context['execution_coverage']}=={'collected'}

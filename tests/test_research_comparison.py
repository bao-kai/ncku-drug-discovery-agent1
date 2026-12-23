"""Cross-target research classification inventory: attribution, study dedup, NA, comparability axes."""
from copy import deepcopy

import pytest

import research_classification as rc
from research_comparison import NA, compare_targets

RUN = 'run-1'
TIME = '2026-12-01T00:00:00Z'


def entity(ref, kind, mention, level='gene'):
    return dict(entity_ref=ref, entity_type=kind, mention=mention, resolution_status='verified',
                **({'requested_level': level} if kind == 'target' else {}))


def scope(ref, kind, term):
    return dict(entity_ref=ref, entity_type=kind, literal_mention=term, search_term=term,
                canonical_identity_verified=True, evidence_scope='original_scope',
                original_isoform_verified_as_gene_evidence=False)


def record(sid, call, raw, source='europe_pmc'):
    return dict(snapshot_id=sid, source=source, record_id=sid, source_run_id=RUN, datasource_id=call,
                source_url='https://example.org', retrieved_at=TIME, raw_record=raw,
                execution_origin=dict(run_id=RUN, call_id=call, json_pointer=f'/rows/{sid}'))


def entry(sid, study, types=()):
    support = [dict(evidence_id='e1', quote='q', field_pointer='/title', quote_pointers=['/title'])]
    return dict(data_source=dict(record_index=0, snapshot_id=sid, record_id=sid, adapter='europe_pmc'),
                study_type=dict(label=study, support=support if study != 'undetermined' else [], undetermined_reason=None),
                evidence_types=dict(labels=[dict(evidence_type=t, support=support) for t in types],
                                    undetermined_reason=None, unlabeled_meaning=rc.UNLABELED_MEANING),
                rejected_model_labels=[], classification_basis='organizer_model_interpretation')


def search_call(call, step, query, source='europe_pmc', tool='search_publications', status='success'):
    return dict(call_id=call, step_id=step, source=source, tool=tool, arguments={'query': query},
                source_url='https://example.org', status=status)


class Run:
    """Two targets, one disease, one literature search per target; tests mutate before build()."""

    def __init__(self):
        self.entities = [entity('d1', 'disease', 'PDAC'), entity('t1', 'target', 'KRAS'), entity('t2', 'target', 'TP53')]
        self.resolved = [dict(entity_ref='d1', entity_type='disease', id='EFO_1', name='PDAC'),
                         dict(entity_ref='t1', entity_type='target', id='ENSG1', name='KRAS'),
                         dict(entity_ref='t2', entity_type='target', id='ENSG2', name='TP53')]
        self.steps = [dict(step_id='s1', operation='retrieve_publications', entity_refs=['d1', 't1'],
                           sources=['europe_pmc'], filters={}),
                      dict(step_id='s2', operation='retrieve_publications', entity_refs=['d1', 't2'],
                           sources=['europe_pmc'], filters={})]
        self.calls = [search_call('c1', 's1', '"PDAC" AND "KRAS"'), search_call('c2', 's2', '"PDAC" AND "TP53"')]
        self.scopes = [dict(step_id='s1', source_ref='c1', subject_scope=[scope('d1', 'disease', 'PDAC'), scope('t1', 'target', 'KRAS')]),
                       dict(step_id='s2', source_ref='c2', subject_scope=[scope('d1', 'disease', 'PDAC'), scope('t2', 'target', 'TP53')])]
        self.records = {'c1': [], 'c2': []}
        self.entries = {}
        self.native_scopes = {}
        self.truncated = set()
        self.contracts = {}
        self.verification = {}
        self.step_status = {}

    def add(self, call, sid, raw, study, types=(), source='europe_pmc'):
        self.records.setdefault(call, []).append(record(sid, call, raw, source))
        self.entries[sid] = entry(sid, study, types)

    def build(self):
        groups, org_groups, records = [], [], []
        for call, rows in self.records.items():
            if not rows:
                continue
            records += rows
            gid = f'g-{call}'
            groups.append(dict(group_id=gid, source=rows[0]['source'], datasource_id=call, disease_id='', target_id='',
                               drug_name_key=None, drug_name_variants=[], snapshot_ids=[r['snapshot_id'] for r in rows],
                               context_snapshot_ids=[], record_count=len(rows), field_inventory={}))
            result = dict(status='references_validated',
                          structured_output=dict(research_classifications=[self.entries[r['snapshot_id']] for r in rows]))
            contract = self.contracts.get(call, rc.CONTRACT)
            if contract:
                result['research_classification_contract'] = contract
            org_groups.append(dict(group_id=gid, result=result,
                                   verification=dict(status=self.verification.get(call, 'needs_review'))))
        manifest = dict(original_question='q', entities=self.entities, plan_steps=self.steps)
        preparation = dict(
            model_input_contract='references_v1', source_run_id=RUN, research_question='q',
            query_context=dict(manifest=manifest, execution_calls=self.calls, retrieval_subject_scopes=self.scopes,
                               native_target_scopes=self.native_scopes),
            source_collections=[dict(datasource_id=c['call_id'], source=c['source'], truncated=c['call_id'] in self.truncated)
                                for c in self.calls],
            source_records=records, source_field_claims=[], collection_review_flags=[], supplemental_requests=[],
            groups=groups, model_inputs=[], limitations=[])
        execution = dict(run_id=RUN, steps=[dict(step_id='s0', status='success', result=dict(entities=self.resolved))] +
                         [dict(step_id=s['step_id'], status=self.step_status.get(s['step_id'], 'success')) for s in self.steps])
        return execution, preparation, dict(source_run_id=RUN, groups=org_groups)

    def compare(self, refs=('t1', 't2')):
        return compare_targets(*self.build(), list(refs))


def target(report, ref):
    return next(t for t in report['targets'] if t['target_ref'] == ref)


def symmetric():
    run = Run()
    run.add('c1', 'a1', {'pmid': '1', 'title': 'x'}, 'original_research', ['mutation', 'clinical'])
    run.add('c1', 'a2', {'pmid': '2', 'title': 'x'}, 'original_research', ['rna'])
    run.add('c2', 'b1', {'pmid': '3', 'title': 'x'}, 'original_research', ['mutation'])
    return run


def test_missing_verification_and_cross_group_labels_are_not_counted():
    execution, prep, org = symmetric().build()
    first, second = org['groups']
    first.pop('verification')
    wrong = deepcopy(first['result']['structured_output']['research_classifications'][0])
    wrong['data_source']['snapshot_id'] = 'b1'
    first['result']['structured_output']['research_classifications'].append(wrong)
    org['groups'].reverse()
    report = compare_targets(execution, prep, org, ['t1', 't2'])
    assert target(report, 't1')['original_research_studies'] == 0
    assert target(report, 't2')['evidence_types']['clinical']['numerator'] == 0


def test_unknown_search_period_and_embedded_names_are_not_equal_by_default():
    run = symmetric()
    for c in run.calls:
        c['tool'] = 'unknown_search'
    assert run.compare()['axes']['search_period']['status'] == 'not_established'
    run = symmetric()
    run.calls[0]['arguments']['query'] = 'KRAS2'
    run.calls[1]['arguments']['query'] = 'TP532'
    assert run.compare()['axes']['query']['status'] == 'different'


def test_plan_comparison_excludes_unrelated_search_for_same_target():
    from research_comparison import plan_comparisons
    run = symmetric()
    run.steps.append(dict(run.steps[0], step_id='other'))
    run.calls.append(search_call('c3', 'other', 'other query'))
    run.scopes.append(dict(run.scopes[0], step_id='other', source_ref='c3'))
    run.add('c3', 'extra', {'pmid': '900'}, 'original_research', ['rna'])
    execution, prep, org = run.build()
    steps = prep['query_context']['manifest']['plan_steps']
    for step in steps:
        step['depends_on'] = ['s0']
    steps.extend([dict(step_id='s0', entity_refs=['d1','t1','t2'], operation='resolve_disease_targets'),
                  dict(step_id='cmp', entity_refs=['t1','t2'], operation='compare_evidence_types',
                       depends_on=['s1','s2'])])
    execution['manifest'] = prep['query_context']['manifest']
    execution['steps'].append(dict(step_id='cmp', status='success'))
    entry, = plan_comparisons(execution, prep, org)
    assert set(entry['input_step_ids']) == {'s0', 's1', 's2'}
    result = target(entry['comparison'], 't1')
    assert result['attributed_calls'] == ['c1']
    assert result['original_research_studies'] == 2


def test_same_definition_targets_are_comparable_with_numerator_denominator():
    report = symmetric().compare()
    assert report['status'] == 'comparable' and report['not_comparable_axes'] == []
    kras, tp53 = target(report, 't1'), target(report, 't2')
    assert kras['original_research_studies'] == 2 and tp53['original_research_studies'] == 1
    assert kras['evidence_types']['mutation'] == dict(numerator=1, denominator=2, proportion=0.5)
    assert kras['evidence_types']['clinical']['numerator'] == 1 and kras['evidence_types']['rna']['numerator'] == 1
    assert tp53['evidence_types']['protein'] == dict(numerator=0, denominator=1, proportion=0.0)
    assert kras['original_studies'][0]['sources'][0]['study_type_support']


def test_non_original_and_undetermined_stay_out_of_denominator_and_zero_denominator_is_na():
    run = symmetric()
    run.records['c2'] = []
    run.add('c2', 'b1', {'pmid': '3'}, 'review', ['mutation'])
    run.add('c2', 'b2', {'nctId': 'NCT1'}, 'trial_registration')
    run.add('c2', 'b3', {'pmid': '4'}, 'database_record')
    run.add('c2', 'b4', {'pmid': '5'}, 'undetermined')
    tp53 = target(run.compare(), 't2')
    assert tp53['original_research_studies'] == 0
    assert all(v == dict(numerator=0, denominator=0, proportion=NA) for v in tp53['evidence_types'].values())
    assert tp53['study_type_counts']['review'] == 1 and tp53['study_type_counts']['undetermined'] == 1
    assert tp53['records_excluded_before_study_dedup'] == {'no_stable_citation_id': 1}
    assert tp53['study_type_coverage'] == dict(numerator=2, denominator=3, proportion=0.6667)


def test_duplicates_and_cross_source_records_merge_into_one_study_keeping_sources():
    run = symmetric()
    run.add('c1', 'a3', {'pmid': '1', 'doi': '10.1/X'}, 'original_research', ['protein'])
    run.calls.append(dict(call_id='c3', step_id='s1', source='open_targets', tool='graphql',
                          arguments={'variables': {'ensemblId': 'ENSG1'}}, source_url='u', status='success'))
    run.add('c3', 'a4', {'literature': ['1'], 'datasourceId': 'x'}, 'original_research', ['mutation'], source='open_targets')
    run.native_scopes['a4'] = 'ENSG1'
    kras = target(run.compare(), 't1')
    assert kras['original_research_studies'] == 2
    study = next(s for s in kras['original_studies'] if 'pmid:1' in s['study_key'])
    assert sorted(s['snapshot_id'] for s in study['sources']) == ['a1', 'a3', 'a4']
    assert study['evidence_types'] == ['clinical', 'mutation', 'protein']
    assert kras['evidence_types']['mutation'] == dict(numerator=1, denominator=2, proportion=0.5)


def test_conflicting_labels_or_ambiguous_citations_are_not_counted():
    run = symmetric()
    run.add('c1', 'a3', {'pmid': '2'}, 'review')
    run.add('c1', 'a4', {'literature': ['7', '8']}, 'original_research')
    kras = target(run.compare(), 't1')
    assert kras['study_type_counts']['conflicting_study_type'] == 1 and kras['original_research_studies'] == 1
    assert kras['records_excluded_before_study_dedup'] == {'record_cites_multiple_publications': 1}


def test_different_source_or_query_is_not_comparable_and_period_not_established():
    run = symmetric()
    run.calls[1] = search_call('c2', 's2', '"PDAC" AND "TP53" AND (safety)')
    report = run.compare()
    assert report['status'] == 'not_comparable'
    assert report['axes']['query']['status'] == 'different'
    assert report['axes']['search_period']['status'] == 'not_established'
    run.calls[1] = search_call('c2', 's2', '"PDAC" AND "TP53"', source='clinicaltrials_gov', tool='search_clinical_trials')
    assert run.compare()['axes']['query']['status'] == 'different'


def test_missing_disease_or_level_is_never_assumed_equal():
    run = symmetric()
    run.steps[1]['entity_refs'] = ['t2']
    assert run.compare()['axes']['disease']['status'] == 'not_established'
    run = symmetric()
    run.entities[1].pop('requested_level')
    run.entities[2].pop('requested_level')
    assert run.compare()['axes']['molecular_level']['status'] == 'not_established'
    run = symmetric()
    run.entities[2]['requested_level'] = 'isoform'
    assert run.compare()['axes']['molecular_level']['status'] == 'different'


def test_material_naming_both_targets_is_never_attributed():
    run = symmetric()
    run.steps.append(dict(step_id='s3', operation='retrieve_publications', entity_refs=['d1', 't1', 't2'],
                          sources=['europe_pmc'], filters={}))
    run.calls.append(search_call('c3', 's3', '"PDAC" AND "KRAS" AND "TP53"'))
    run.scopes.append(dict(step_id='s3', source_ref='c3', subject_scope=[
        scope('d1', 'disease', 'PDAC'), scope('t1', 'target', 'KRAS'), scope('t2', 'target', 'TP53')]))
    run.add('c3', 'm1', {'pmid': '9'}, 'original_research', ['mutation'])
    report = run.compare()
    assert [s['snapshot_id'] for s in report['shared_records_not_attributed']] == ['m1']
    assert target(report, 't1')['original_research_studies'] == 2
    assert target(report, 't1')['shared_steps_not_attributed'] == ['s3']
    assert report['status'] == 'comparable'


def test_shared_study_matches_even_when_only_one_source_supplies_doi():
    run = symmetric()
    run.add('c2', 'b2', {'pmid': '1', 'doi': '10.1/X'}, 'original_research', ['mutation'])
    assert run.compare()['studies_attributed_to_several_targets'] == [
        dict(study_key='doi:10.1/x|pmid:1', target_refs=['t1', 't2'])]


def test_native_target_scope_binds_only_its_own_target_and_shared_study_is_listed():
    run = symmetric()
    run.add('c2', 'b2', {'pmid': '1'}, 'original_research', ['mutation'])
    run.calls.append(dict(call_id='c3', step_id='s1', source='open_targets', tool='graphql', arguments={},
                          source_url='u', status='success'))
    run.add('c3', 'o1', {'literature': ['50']}, 'original_research', source='open_targets')
    run.native_scopes['o1'] = 'ENSG_OTHER'
    report = run.compare()
    assert all('pmid:50' not in s['study_key'] for t in report['targets'] for s in t['original_studies'])
    assert report['studies_attributed_to_several_targets'] == [dict(study_key='pmid:1', target_refs=['t1', 't2'])]


def test_truncation_failed_calls_and_unverified_groups_block_comparability():
    run = symmetric()
    run.truncated.add('c1')
    report = run.compare()
    assert report['axes']['truncation']['status'] == 'not_established'
    assert report['axes']['truncation']['per_target'] == {'t1': ['c1'], 't2': []}
    run = symmetric()
    run.calls.append(search_call('c9', 's2', 'x', status='failed'))
    run.verification['c1'] = 'failed'
    report = run.compare()
    assert report['axes']['gaps']['status'] == 'not_established'
    assert dict(kind='call_not_successful', call_id='c9', status='failed') in target(report, 't2')['gaps']
    assert target(report, 't1')['records_without_usable_classification'] == {'group_not_verified': 2}
    assert target(report, 't1')['original_research_studies'] == 0


def test_legacy_classification_output_is_not_used():
    run = symmetric()
    run.contracts['c2'] = None
    report = run.compare()
    tp53 = target(report, 't2')
    assert tp53['records_without_usable_classification'] == {'no_current_classification_contract': 1}
    assert tp53['evidence_types']['mutation']['proportion'] == NA
    assert report['axes']['classification']['status'] == 'not_established'
    assert report['status'] == 'not_comparable'


def test_mismatched_inputs_are_refused():
    execution, preparation, organization = symmetric().build()
    with pytest.raises(ValueError, match='one run'):
        compare_targets(execution, preparation, dict(organization, source_run_id='other'), ['t1', 't2'])
    with pytest.raises(ValueError, match='Plan target'):
        compare_targets(execution, preparation, organization, ['t1', 'd1'])
    with pytest.raises(ValueError, match='two distinct'):
        compare_targets(execution, preparation, organization, ['t1', 't1'])
    clash = deepcopy(execution)
    clash['steps'][0]['result']['entities'][2]['id'] = 'ENSG1'
    with pytest.raises(ValueError, match='one native target'):
        compare_targets(clash, preparation, organization, ['t1', 't2'])

"""Expert acceptance at saved artifact boundaries. All source and model calls are mocked."""
import pytest

import evidence_organizer
from agent2_material import Agent2MaterialReader
from evidence_models import resolve_json_pointer
from execution_organization import organize_execution
from stage_artifacts import load_organization
from test_agent2_material import persist_material_run
from test_evaluated_empty_result import source_execution
import test_pair_evidence as pair
import test_plan_collection_coverage as discovery
import test_plan_execution as drugs
import test_research_comparison_organizer as comparison


def read_saved(execution, directory):
    return Agent2MaterialReader(persist_material_run(execution, directory))


@pytest.mark.parametrize('total, failure, expected, state', [
    (0, None, 0, 'complete'), (5, None, 5, 'complete'), (5, 1, 2, 'partial_failed'),
])
def test_q1_discovery_inventory_survives_reload(monkeypatch, tmp_path, total, failure, expected, state):
    plan = discovery.discovery_plan({'scope': 'complete'})
    plan['entities'][0].update(mention='Condition B', entity_id='MONDO_B')
    plan['original_question'] = 'List associated targets for Condition B'
    page = discovery.pager(total, fail_on=failure)

    def source(query, variables):
        data = page(query, variables)
        data['disease']['name'] = 'Condition B'
        return data

    reader = read_saved(discovery.run(monkeypatch, plan, source), tmp_path)
    row, = [s for s in reader.plan_material_status if s['step_id'] == 'step_2']
    assert row['collection_state'] == state
    if failure:
        assert row['completion'] == 'not_met'
    records = reader.select()['materials'].values()
    assert [r['raw_record']['target']['id'] for r in records] == discovery.TARGETS[:expected]
    assert all(r['raw_record'].get('drug') is None for r in records)
    assert reader.execution['calls'][0]['arguments']['variables']['efoId'] == 'MONDO_B'


def test_q2_drug_slice_keeps_other_indication(monkeypatch, tmp_path):
    reader = read_saved(drugs.run(drugs.plan(), monkeypatch), tmp_path)
    view = reader.select(drug_id='CHEMBL1')
    material, = view['materials'].values()
    record = material['raw_record']
    assert record['drug']['id'] == 'CHEMBL1'
    assert [d['disease']['id'] for d in record['diseases']] == ['OTHER']
    assert reader.execution['manifest']['entities'][0]['entity_id'] == 'MONDO_PD'
    assert any(c['truncated'] for c in reader.select()['context']['collections'])


@pytest.mark.parametrize('level', ['isoform', 'variant'])
def test_q3_direct_gene_evidence_does_not_satisfy_finer_level(monkeypatch, tmp_path, level):
    plan = pair.pair_plan()
    plan['entities'][1]['requested_level'] = level
    execution = pair.run(monkeypatch, plan, pair.server(pair.evidence(1), calls=[]))
    reader = read_saved(execution, tmp_path)
    material, = reader.select(target_id=pair.TARGET)['materials'].values()
    assert material['native_identity']['relation'] == 'direct'
    row, = [s for s in reader.plan_material_status if s['step_id'] == 'ev']
    assert row['completion'] == 'not_met'
    assert f'entity_level:t1:{level}>gene' in row['completion_reasons']


@pytest.mark.parametrize('score, pocket, outcome', [
    (.7, True, 'excluded'), (.71, False, 'excluded'), (.71, True, 'included'),
])
def test_q4_original_strict_bound_and_pocket_survive_delivery(monkeypatch, tmp_path, score, pocket, outcome):
    reader = read_saved(source_execution(monkeypatch, score, pocket), tmp_path)
    view = reader.select(target_id='T')
    audit, = [r for r in view['context']['python_results'] if r['reference_id'].startswith('python:selection_audit:')]
    row, = audit['result']['rows']
    assert row['selection'] == outcome
    assert audit['result']['input_population']['state'] == 'retrieved_subset'
    pointer, = view['references'][audit['reference_id']]['row_pointers']
    assert resolve_json_pointer(reader.execution, pointer) == row
    assert [p['actual_value'] for p in row['predicates']] == [score, pocket]


@pytest.mark.parametrize('uneven', [False, True])
def test_q5_saved_counts_trace_to_native_quotes_even_when_not_comparable(monkeypatch, tmp_path, uneven):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', comparison.organizer)
    execution = comparison.base_execution(monkeypatch, compare=True, uneven=uneven)
    path = tmp_path / 'organization.json'
    organize_execution(execution, object(), path)
    entry, = load_organization(path).document()['target_comparisons']
    result = entry['comparison']
    assert result['status'] == ('not_comparable' if uneven else 'comparable')
    raw = {c['call_id']: c['raw_response'] for c in execution['calls']}
    for target in result['targets']:
        study, = target['original_studies']
        assert {v['denominator'] for v in target['evidence_types'].values()} == {1}
        source, = study['sources']
        assert source['evidence_type_labels'] and source['study_type_support']
        for label in source['evidence_type_labels']:
            assert target['evidence_types'][label['evidence_type']]['numerator'] == 1
            assert label['support']
            for support in label['support'] + source['study_type_support']:
                pointer, = support['origin_quote_pointers']
                assert support['quote'] == resolve_json_pointer(raw[source['call_id']], pointer)


@pytest.mark.parametrize('phrase, operator, bound, expected', [
    ('at least 0.8', 'gte', .8, 'included'),
    ('>= 0.8', 'gte', .8, 'included'),
    ('greater than 0.8', 'gt', .8, 'excluded'),
    ('greater than 0.75', 'gt', .75, 'included'),
])
def test_changed_wording_and_threshold_reach_scoped_audit(monkeypatch, tmp_path, phrase, operator, bound, expected):
    plan = discovery.discovery_plan({'scope': 'complete'}, {'scope': 'complete'})
    plan['original_question'] = f'List PDAC targets with association score {phrase}'
    plan['plan_steps'][-1]['filters']['all'][0].update(operator=operator, value=bound)
    execution = discovery.run(monkeypatch, plan, discovery.pager())
    reader = read_saved(execution, tmp_path)
    view = reader.select(target_id='ENSG_B')
    audit, = [r['result'] for r in view['context']['python_results'] if r['reference_id'].startswith('python:selection_audit:')]
    row, = audit['rows']
    assert row['selection'] == expected
    origin, = audit['predicates'][0]['condition_origin']['findings']
    finding = resolve_json_pointer(reader.execution, origin['finding_pointer'])
    assert finding['requirement_origin'] == 'original_question'
    assert finding['requirement_predicate'] == dict(field='overall_association_score', operator=operator, value=bound)


def test_q5_conflicting_citations_leave_no_denominator(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence_organizer, 'stream_nim_completion', comparison.organizer)
    for record in comparison.PAPERS['KRAS']:
        monkeypatch.setitem(record, 'doi', '10.1234/same')
    execution = comparison.base_execution(monkeypatch, compare=True)
    path = tmp_path / 'organization.json'
    organize_execution(execution, object(), path)
    entry, = load_organization(path).document()['target_comparisons']
    target = comparison.target(entry, 'a')
    assert target['study_type_counts']['conflicting_study_type'] == 1
    assert target['original_studies'] == []
    assert all(v['denominator'] == 0 and v['proportion'] == 'NA' for v in target['evidence_types'].values())


def test_threshold_mention_alone_is_not_a_confirmed_filter(monkeypatch, tmp_path):
    plan = discovery.discovery_plan({'scope': 'complete'}, {'scope': 'complete'})
    plan['original_question'] = 'PDAC targets with association score > 0.5'
    reader = read_saved(discovery.run(monkeypatch, plan, discovery.pager()), tmp_path)
    assert any(f['requirement_status'] == 'uncertain' and '0.5' in f['requirement_excerpt']
               for f in reader.execution['requirement_findings'])
    view = reader.select(target_id='ENSG_B')
    audit, = [r['result'] for r in view['context']['python_results'] if r['reference_id'].startswith('python:selection_audit:')]
    origin = audit['predicates'][0]['condition_origin']
    assert origin['state'] == 'not_recorded' and not origin['findings']


def test_q6_expression_scope_and_missing_safety_survive_delivery(tmp_path):
    from test_plan_local_material import expression_execution
    from target_evidence_inventory import rank_expression_material

    execution = expression_execution()
    execution['manifest']['original_question'] = 'Compare normal tissue expression and safety evidence for target T.'
    call, = execution['calls']
    expression = call['raw_response']['target']['baselineExpression']
    rows = expression['rows']
    rows.append(dict(rows[0], unit='FPKM', median=90))
    expression['count'] = len(rows)
    material = [dict(record=row, source_ref=call['call_id'], pointer=f'/target/baselineExpression/rows/{i}')
                for i, row in enumerate(rows)]
    execution['steps'][0]['result']['expression_ranking'] = rank_expression_material(material, 'descending')
    execution['manifest']['plan_steps'].append(dict(step_id='safety', operation='retrieve_safety_evidence',
                                                   sources=['clinicaltrials_gov', 'europe_pmc']))
    reader = read_saved(execution, tmp_path)
    view = reader.select()
    assert len(view['materials']) == 4
    groups = [entry['result'] for entry in view['context']['python_results']]
    assert len(groups) == 2
    assert {g['scope']['unit']: [(r['source_median'], r['position']) for r in g['rows']]
            for g in groups} == {'TPM': [(4, 1), (0, 2), (None, None)], 'FPKM': [(90, 1)]}
    for group in groups:
        for row in group['rows']:
            original = resolve_json_pointer(call['raw_response'], row['pointer'])
            assert (original['unit'], original['median']) == (group['scope']['unit'], row['source_median'])
    safety = [s for s in reader.plan_material_status if s['step_id'] == 'safety']
    assert {s['source'] for s in safety} == {'clinicaltrials_gov', 'europe_pmc'}
    assert all(s['state'] == 'not_queried' and s['completion'] == 'not_met' for s in safety)

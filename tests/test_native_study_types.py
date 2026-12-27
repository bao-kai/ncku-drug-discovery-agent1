"""Agent 2 native study classification is local metadata, independent of model calls."""
import json
from pathlib import Path

import pytest

from agent2_evidence import EVIDENCE_TYPES, RESEARCH_SETTINGS, native_card
from agent2_material import Agent2MaterialReader
from agent2_nim import digest
from agent2_review import checked_view
from agent2_workflow import Agent2EvidenceWorkflow
from evidence_models import resolve_json_pointer
from stage_artifacts import load_agent2_report
from test_agent2_complete_evidence import NIM, runner
from test_agent2_material import material_run


def classify(source, raw):
    material = dict(source=source, raw_record=raw)
    plain, texts = native_card('R1', material, {})
    card, enabled_texts = native_card('R1', material, {}, research_classification=True)
    info = card.pop('study_classification')
    assert (plain, texts) == (card, enabled_texts)
    for origin in info['native_values']:
        assert resolve_json_pointer(material, origin['pointer']) == origin['value']
    return info


@pytest.mark.parametrize('tags,expected', [
    (['research-article', 'Journal Article'], ['original_research']),
    (['Clinical Trial, Phase II'], ['original_research']),
    (['systematic-review', 'research-article'], ['systematic_review']),
    (['research-article', 'review-article', 'Review'], ['review']),
    (['Meta-Analysis', 'Systematic Review', 'Review'], ['review', 'systematic_review', 'meta_analysis']),
    (['Journal Article', 'other', 'preprint'], ['undetermined']),
    (['research-article', 'Network Meta-Analysis'], ['meta_analysis']),
    (['research-article', 'Clinical Trial Protocol'], ['undetermined']),
    (['research-article', 'Editorial'], ['undetermined']),
    (['Clinical Trial', 'Meta-Analysis', 'research-article'], ['original_research', 'meta_analysis']),
    (['Journal Article'], ['undetermined']),
    ([None, 1], ['undetermined']),
    ([], ['undetermined']),
])
def test_publication_types(tags, expected):
    info = classify('europe_pmc', dict(title='Clinical Trial', pubTypeList={'pubType': tags}))
    assert info['study_types'] == expected
    assert [v['value'] for v in info['native_values']] == tags
    assert bool(info['undetermined_reason']) == (expected == ['undetermined'])


def test_malformed_publication_type_retains_original_value():
    info = classify('europe_pmc', {'pubTypeList': {'pubType': 'Review'}})
    assert info['study_types'] == ['undetermined']
    assert info['undetermined_reason'] == 'invalid_publication_type_shape'
    assert info['native_values'][0]['value'] == 'Review'


def test_registration_and_database_records():
    raw = dict(protocolSection=dict(identificationModule=dict(nctId='NCT00000001'),
                                    designModule=dict(studyType='OBSERVATIONAL')))
    assert classify('clinicaltrials_gov', raw)['study_types'] == ['trial_registration']
    assert classify('clinicaltrials_gov', {})['study_types'] == ['undetermined']
    for source in ('open_targets', 'chembl'):
        assert classify(source, {'pmid': '1', 'nctId': 'NCT00000001'})['study_types'] == ['database_record']
    assert EVIDENCE_TYPES == ('mutation', 'rna', 'protein', 'functional', 'clinical')
    assert RESEARCH_SETTINGS == ('human', 'animal_in_vivo', 'ex_vivo', 'in_vitro', 'in_silico')


def test_local_only_switch_resume_review_and_cache(material_run, tmp_path):
    off, on = NIM(), NIM()
    plain = runner(off).run_saved(material_run, tmp_path/'plain')
    flow = Agent2EvidenceWorkflow(runner(on).adapter, research_classification=True)
    assert 'research_classification' not in json.loads((tmp_path/'plain'/'manifest.json').read_bytes())
    with pytest.raises(ValueError, match='incompatible'):
        flow.run_saved(material_run, tmp_path/'plain')
    assert not on.requests
    out = tmp_path/'classified'
    report = flow.run_saved(material_run, out)
    assert off.requests and len(off.requests) == len(on.requests)
    for old, new in zip(off.requests, on.requests):
        if 'text_units' in json.loads(old['messages'][1]['content']):
            assert 'evidence_types' in new['messages'][0]['content']
            assert old['messages'][1] == new['messages'][1]
        else:
            assert 'Compare study design' in new['messages'][0]['content']
            assert 'Compare study design' not in old['messages'][0]['content']
    assert report['input_hash'] != plain['input_hash']
    path = Path(report['artifacts'])/'report.json'
    checked_view(material_run, path, load_agent2_report(path))
    cards = list((path.parent/'cards').glob('R*.json'))
    assert len(cards) == len(Agent2MaterialReader(material_run).records) > 0
    assert all('study_classification' in json.loads(c.read_bytes()) for c in cards)
    with pytest.raises(ValueError, match='incompatible'):
        runner(NIM()).run_saved(material_run, out)
    assert flow.run_saved(material_run, out)['reused_cards']
    file = next((out/'completed_cards').glob('*.json'))
    cached = json.loads(file.read_bytes())
    cached['card']['study_classification']['study_types'] = ['forged']
    cached['card_hash'] = digest(cached['card'])
    file.write_text(json.dumps(cached), encoding='utf8')
    with pytest.raises(ValueError, match='Cached study classification'):
        flow.run_saved(material_run, out)

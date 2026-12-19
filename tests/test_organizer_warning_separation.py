"""Truncation is collection status, not selectable biological evidence."""
from pathlib import Path
import json

import pytest
from evidence_selection import build_catalog, content_catalog
from evidence_organizer import assemble_organizer_selection
from evidence_packet import unpack_input
from evidence_models import resolve_json_pointer
from evidence_verification import verify_evidence_result
from test_organizer_record_binding import prepared
import evidence_organizer


@pytest.mark.parametrize('case_index',[0,1,2])
def test_three_saved_warning_cases_cannot_be_content_choices(case_index):
    fixture=json.loads((Path(__file__).parent/'fixtures/organizer_warning_cases.json').read_text(encoding='utf-8'))
    case=fixture['cases'][case_index]
    assert case['offending_references']
    units={x['evidence_id']:x['warning_unit'] for x in case['offending_references']}
    assert all(u['json_pointer']=='/collection_warnings' for u in units.values())
    before=json.dumps(units,sort_keys=True)
    assert content_catalog(units)=={}
    assert json.dumps(units,sort_keys=True)==before


def test_native_ids_values_and_records_survive_warning_separation_unchanged():
    _,p,g,model,units=prepared()
    full=build_catalog(g,{r.snapshot_id:r for r in p.source_records},p.source_collections,p.source_run_id)
    native={k:u for k,u in full.items() if u['reference_scope']=='raw_record'}
    warnings={k:u for k,u in full.items() if u['reference_scope']=='collection_metadata'}
    assert warnings and units==native
    assert not set(warnings).intersection(model.response_schema['$defs']['EvidenceId']['enum'])
    data=unpack_input(json.loads(model.messages[1]['content']))
    assert list(data['catalog'])==list(native)
    assert data['source_collections']==p.source_collections
    assert data['records']==[r.model_dump(mode='json') for r in p.source_records]
    for k,u in native.items():
        if 'value' in u:
            entry=data['catalog'][k]
            value=entry['value'] if 'value' in entry else resolve_json_pointer(
                data['records'][entry['record_indices'][0]]['raw_record'],u['json_pointer'])
            assert value==u['value']
        else:
            assert 'value' not in data['catalog'][k]
    # Existing IDs are sparse, not renumbered to mean different fields.
    assert json.loads(model.messages[1]['content'])['data']['catalog']['evidence_keys']==list(native)


@pytest.mark.parametrize('part',['claims','content_annotations'])
def test_warning_id_rejected_even_if_model_invents_it_despite_filtered_enum(part):
    _,p,g,_,units=prepared()
    full=build_catalog(g,{r.snapshot_id:r for r in p.source_records},p.source_collections,p.source_run_id)
    warning=next(k for k,u in full.items() if u['reference_scope']=='collection_metadata')
    raw=dict(claims=[],review_flags=[],content_annotations=[])
    if part=='claims':raw['claims']=[dict(question_id='Q1',evidence_ids=[warning])]
    else:
        key=next(iter(units));raw['claims']=[dict(question_id='Q1',evidence_ids=[key])]
        raw['content_annotations']=[dict(evidence_ids=[warning],content_types=['other'],subject_scope='unconfirmed',interpretation='Truncation warning')]
    with pytest.raises(ValueError,match='Unknown evidence ID'):
        assemble_organizer_selection(raw,p,g,units)


def test_python_still_reports_truncation_without_model_selecting_warning(monkeypatch):
    _,p,g,_,units=prepared();key=next(iter(units))
    raw=dict(claims=[dict(question_id='Q1',evidence_ids=[key])],review_flags=[])
    monkeypatch.setattr(evidence_organizer,'stream_nim_completion',lambda *a,**k:dict(status='response_received',finish_reason='stop',response_text=json.dumps(raw)))
    result=evidence_organizer.run_prepared_group(p,g.group_id,object())
    assert result['output_contract']=='source_material_v6'
    assert result['status']=='references_validated'
    assert all(u['reference_scope']=='raw_record' for u in result['structured_output']['source_facts'].values())
    verification=verify_evidence_result(p,result)
    assert verification['status']=='needs_review'
    assert any(c['truncated'] and c['collection_warnings'] for c in verification['collection_checks'])


def test_historical_v5_metadata_claim_is_read_under_its_original_contract():
    _,p,g,_,_=prepared()
    full=build_catalog(g,{r.snapshot_id:r for r in p.source_records},p.source_collections,p.source_run_id)
    warning=next(k for k,u in full.items() if u['reference_scope']=='collection_metadata')
    raw=dict(claims=[dict(question_id='Q1',evidence_ids=[warning])],review_flags=[])
    historical=dict(status='references_validated',finish_reason='stop',source_run_id=p.source_run_id,group_id=g.group_id,
        output_contract='source_material_v5',input_contract='references_v1',research_question=p.research_question,
        response_text=json.dumps(raw),structured_output=assemble_organizer_selection(raw,p,g,full))
    assert verify_evidence_result(p,historical)['status']!='failed'
    assert verify_evidence_result(p,{**historical,'output_contract':'source_material_v6'})['status']=='failed'

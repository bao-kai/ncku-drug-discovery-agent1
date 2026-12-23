"""One organizer request per prepared evidence group, then Python assembly of the selection.

Library home of the organizer call used by `execution_organization` and the `run_nim_evidence` script.
The model selects and interprets; source identities, coverage, follow-up and filter bindings come from
the saved records. Verification replays `assemble_organizer_selection` on the saved response text.
"""

from __future__ import annotations

from typing import Any

from automatic_followup import validate_followup_selection
from evidence_models import EvidencePreparation, parse_organized_group_json
from evidence_preparation import selection_input
from evidence_selection import (
    OrganizerSelection, ScopedMaterialHandoff, assemble_question_selection, attach_packet_scope,
    group_selection_scope, group_source_subjects, validate_content_annotation_scopes,
)
from execution_coverage import bind_coverage_selections, validate_coverage_selection
from filter_assessment import group_assessed_result
from local_material import candidates_for_group, coverage_for_group, expression_inventory, local_enabled, python_expression_group
from nim_inference import stream_nim_completion
import research_classification as classification_module



def assemble_organizer_selection(raw, preparation, group, units, *, research_question=None, research_classification=None):
    """Model selects/interprets; source identities and field tuples come from records.

    research_classification: saved contract (`research_classification.CONTRACT`) or None = legacy selection.
    """

    chosen = (classification_module.ResearchOrganizerSelection if research_classification
              else OrganizerSelection).model_validate(raw)
    data = chosen.model_dump(exclude={'research_classifications'})
    coverage = preparation.query_context.get('execution_coverage', [])
    local=local_enabled(preparation)
    if local:coverage=coverage_for_group(preparation,group)
    for gap in data['review_flags']:
        gap['coverage_refs'] = bind_coverage_selections(gap['coverage_refs'], coverage)
    selection = ScopedMaterialHandoff.model_validate(data)
    validate_followup_selection(selection, candidates_for_group(preparation,group) if local else preparation.query_context.get('followup_candidates', []))
    validate_coverage_selection(selection, coverage)
    subjects = group_source_subjects(preparation, group)
    bindings = []
    for annotation in chosen.content_annotations:
        snapshots = set()
        for key in annotation.evidence_ids:
            if key not in units:
                raise ValueError(f'Unknown evidence ID in group: {key}')
            if units[key]['reference_scope'] != 'raw_record':
                raise ValueError('Content annotation must cite native source fields')
            snapshots.update(units[key]['snapshot_ids'])
        linked = []
        for ref, subject in subjects.items():
            members = sorted(snapshots.intersection(subject['snapshot_ids']))
            if members:
                linked.append(dict(source_subject_ref=ref,
                    **{k:subject[k] for k in ['source_run_id','native_target_id','native_scope']},
                    snapshot_ids=members))
        if linked and annotation.subject_scope == 'source_explicit_isoform':
            raise ValueError('Native gene target does not establish isoform identity')
        bindings.append(linked)
    assembled = assemble_question_selection(selection, group.group_id, research_question or preparation.research_question,
        units, {r.snapshot_id:r for r in preparation.source_records},
        assessed_result=group_assessed_result(preparation,group))
    attach_packet_scope(assembled, subjects, group_selection_scope(preparation,group))
    background=[b for b in preparation.query_context.get('uniprot_targets',[])
                if b['binding']['scope']=='gene_background_for_specified_isoform' and
                (b['binding'].get('parent_gene_id')==group.target_id or any(
                    r.get('source_ref')==record.execution_origin['call_id'] and any(
                        s.get('entity_ref')==b['entity_ref'] for s in r.get('subject_scope',[]))
                    for record in preparation.source_records if record.snapshot_id in group.snapshot_ids
                    for r in preparation.query_context.get('retrieval_subject_scopes',[])))]
    if background:assembled['isoform_background_bindings']=background
    for annotation, linked in zip(assembled.get('content_annotations', []), bindings):
        annotation['source_subject_bindings'] = linked
        if len(linked) == 1:
            annotation['source_subject_ref'] = linked[0]['source_subject_ref']
            annotation['source_subject_binding'] = {k:linked[0][k]
                for k in ['source_run_id','native_target_id','native_scope']}
        # Native IDs establish source identity, not synonymy with a Planner mention.
        annotation['entity_ref'] = None
    if research_classification:
        assembled['research_classifications'] = classification_module.assemble_research_classifications(
            chosen.research_classifications, preparation, group, units)
    return assembled


def run_prepared_group(
    preparation: EvidencePreparation, group_id: str, client: Any, *, research_question: str | None = None,
) -> dict[str, Any]:
    """One API request; preserve reasoning separately from the final JSON answer."""
    groups = [g for g in preparation.groups if g.group_id == group_id]
    if len(groups) != 1:
        raise ValueError("Select exactly one prepared evidence group")
    question = preparation.research_question if research_question is None else research_question
    if python_expression_group(preparation,groups[0]):
        return dict(status='references_validated',model=None,model_invoked=False,producer='python',
                    source_run_id=preparation.source_run_id,group_id=group_id,
                    output_contract='python_expression_inventory_v1',research_question=question,
                    structured_output=expression_inventory(preparation,groups[0]),
                    validation_scope='native_measurements_and_existing_Python_ranking_only')
    contract = classification_module.configured_contract(preparation)
    prepared, units = selection_input(preparation, groups[0], question, research_classification=contract)
    result: dict[str, Any] = {
        **stream_nim_completion(client, 'organizer', prepared.messages, prepared.response_schema),
        "source_run_id": preparation.source_run_id,
        "group_id": group_id,
        "output_contract": ("source_material_v7" if preparation.query_context.get('local_material_contract') else "source_material_v6") if prepared.input_contract=='references_v1' else "source_material_v2",
        "input_contract": prepared.input_contract,
        "research_question": question,
        "validation_scope": "source_assembly_and_references_only",
        "structured_output": None,
    }
    if contract:
        result['research_classification_contract'] = contract
    if result["status"] != "response_received":
        return result
    try:
        raw = (result["selection_output"] if "selection_output" in result
               else parse_organized_group_json(result["response_text"]))
        if prepared.input_contract=='references_v1':
            result['structured_output'] = assemble_organizer_selection(raw,preparation,groups[0],units,research_question=question,
                                                                       research_classification=contract)
            result['status'] = 'references_validated'
            return result
        selection = ScopedMaterialHandoff.model_validate(raw)
        subjects=group_source_subjects(preparation,groups[0]) if prepared.input_contract=='references_v1' else None
        validate_content_annotation_scopes(selection,preparation.query_context,source_subjects=subjects,units=units)
        validate_followup_selection(selection, preparation.query_context.get('followup_candidates', []))
        validate_coverage_selection(selection, preparation.query_context.get('execution_coverage', []))
        result["structured_output"] = assemble_question_selection(
            selection, group_id, question, units, {r.snapshot_id: r for r in preparation.source_records},
            assessed_result=group_assessed_result(preparation,groups[0]) if prepared.input_contract=='references_v1' else None,
        )
        if prepared.input_contract=='references_v1':
            attach_packet_scope(result['structured_output'],subjects,group_selection_scope(preparation,groups[0]))
    except ValueError as exc:
        result["status"] = "invalid_response"
        result["error"] = {"type": type(exc).__name__, "message": str(exc)}
        return result
    result["status"] = "references_validated"
    return result

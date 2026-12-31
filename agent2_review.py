"""Resolve a delivered claim to its cited source material without using sibling claims."""
import json
from pathlib import Path

from agent2_material import Agent2MaterialReader
from agent2_nim import digest
from agent2_scope import LINK_CONTRACT, record_links, withheld_reason, collection_directions, SUBJECT_CONTRACT, subject_basis, QUESTION_CONTRACT, question_report, request_links, citation_links, scope_catalog, validate_claims, validate_assessments
from agent2_evidence import (CLASSIFICATION_CONTRACT, LABEL_VOCABULARIES, Synthesis, AssessedSynthesis, FeedbackSynthesis,
                             compact_labels, native_kind, native_study_types)
from agent2_material import analysis_context
from evidence_models import resolve_json_pointer


def checked_view(summary, report_path, report):
    """Reconstruct the same input fingerprint used before the original synthesis."""
    reader = Agent2MaterialReader(summary)
    view = reader.select(**report.scope)
    manifest = json.loads((Path(report_path).parent.parent / 'manifest.json').read_text(encoding='utf8'))
    identity = {k: manifest[k] for k in ('model_contract', 'extraction_contract', 'synthesis_contract')}
    grounded = 'subject_grounding' in manifest
    if grounded:
        identity['subject_grounding'] = SUBJECT_CONTRACT
        if manifest['subject_grounding'] != SUBJECT_CONTRACT:
            raise ValueError('Unknown subject grounding contract')
    if 'research_classification' in manifest:
        identity['research_classification'] = manifest['research_classification']
    if 'question_coverage' in manifest:
        identity['question_coverage'] = manifest['question_coverage']
    for key, version in [('synthesis_context','synthesis_context_v1'),
                         ('link_checks',LINK_CONTRACT), ('material_inventory','selected_inventory_v1'), ('batch_scope','text_batch_v1'),
                         ('field_checks','native_fields_v1'), ('direction_checks','collection_direction_v1')]:
        if key in manifest:
            if manifest[key] != version:
                raise ValueError('Unknown material scope contract')
            identity[key] = version
    context = analysis_context(reader,view,include_questions='question_coverage' in identity,
                               include_inventory='material_inventory' in identity)
    if 'inventory' in context and report.material_status.get('inventory') != context['inventory']:
        raise ValueError('Material inventory mismatch')
    identity.update(source_run_id=reader.run_id, question=reader.question, scope=view['scope'],
                    material_view=digest(dict(view=view, context=context)))
    if (not reader.preparation or reader.run_id != report.source_run_id or reader.question != report.original_question
            or digest(identity) != report.input_hash or manifest['input_hash'] != report.input_hash):
        raise ValueError('Agent 2 report does not match this saved run')
    classified = manifest.get('research_classification') in ('claim_labels_v1', CLASSIFICATION_CONTRACT)
    contract = manifest.get('question_coverage')
    assessed = contract in ('question_assessments_v1', QUESTION_CONTRACT)
    if classified or assessed or grounded or 'field_checks' in identity or 'direction_checks' in identity:
        _check_synthesis(report, view, Path(report_path).parent, classified,
                         context.get('question_coverage') if assessed else None, contract == QUESTION_CONTRACT, grounded,
                         'field_checks' in identity, 'direction_checks' in identity, 'link_checks' in identity)
    if contract == QUESTION_CONTRACT:
        feedback = report.material_status.get('agent2_feedback')
        execution = reader.execution
        if feedback and not feedback['reanalyzed']:
            # The original material remains authoritative when no records were added.
            snapshot = Agent2MaterialReader(Path(report_path).parent / 'feedback' / 'summary.json')
            if snapshot.run_id != reader.run_id or snapshot.execution['calls'][:len(execution['calls'])] != execution['calls']:
                raise ValueError('Feedback snapshot does not extend the reviewed execution')
            execution = snapshot.execution
        if feedback:
            outcomes = {call['call_id']:call['status'] for call in execution['calls']}
            if ({key:outcomes.get(call_id) for key,call_id in feedback['call_ids'].items()} != feedback['outcomes']
                    or any(call_id != 'followup_' + key + ':call' for key,call_id in feedback['call_ids'].items())):
                raise ValueError('Question feedback outcome mismatch')
        references = {f'R{i:06d}':view['references'][sid] for i,sid in enumerate(view['materials'],1)}
        expected = question_report(context, report.root, execution['calls'], references)
        if expected != report.material_status.get('question_report'):
            raise ValueError('Question report differs from checked synthesis or retrieval')
    return reader, view


def _check_synthesis(report, view, directory, classified, coverage, check_requests, grounded=False, field_checks=False, direction_checks=False, link_checks=False):
    # Rebuild from the exact record card, then replay the saved link choices without model calls.
    materials = {f'R{i:06d}': m for i, m in enumerate(view['materials'].values(), 1)}
    catalog, subjects = scope_catalog(materials, view['context'].get('identities', []))
    if link_checks and report.material_status.get('record_links') != record_links(subjects):
        raise ValueError('Native record links mismatch')
    refs = {f'R{i:06d}': view['references'][sid] for i,sid in enumerate(view['materials'], 1)}
    cards = {}
    for node in report.graph.values():
        if 'validated_claims' in node:
            children = [report.graph[k] for k in node['dependencies']]
            assessment = node.get('question_review')
            final = report.root and node['id'] == report.root['id']
            if coverage and final:
                if not assessment or assessment.get('provisional') != (report.status != 'completed_selected_scope'):
                    raise ValueError('Missing or inconsistent final question review')
                if any(report.root.get(k) != node.get(k) for k in ('result','question_review','validated_claims')):
                    raise ValueError('Final question review differs from graph')
            withheld = assessment.get('withheld', {}) if grounded and assessment else {}
            assessed = coverage and assessment and (assessment.get('status') == 'validated_links' or withheld)
            schema = (FeedbackSynthesis if check_requests else AssessedSynthesis) if assessed else Synthesis
            response = schema.model_validate(node['result'])
            directions = collection_directions(children, refs) if direction_checks else {}
            if any(need.direction_error(directions) for need in response.evidence_requests):
                raise ValueError('Invalid collection direction')
            result = validate_claims(response, children, catalog, subjects, subject_grounding=grounded,
                                     field_checks=field_checks, link_checks=link_checks)
            if any(result['claims'][cid].get('field_gaps') for cid in response.summary_claims):
                raise ValueError('Insufficient cited fields in summary')
            if any(result['claims'][cid].get('ungrounded_subjects') for cid in response.summary_claims):
                raise ValueError('Unconfirmed subject in summary')
            if check_requests:
                needs = [n for child in children for n in child.get('pending_research_needs', [])]
                needs.extend(n.model_dump() for n in response.evidence_requests)
                if needs != node['pending_research_needs']:
                    raise ValueError('Inconsistent synthesis requests')
                if assessed and request_links(response.question_assessments, needs) != assessment.get('request_links'):
                    raise ValueError('Question request link mismatch')
            if assessed:
                replay = response
                if withheld:
                    rows = node['result']['question_assessments'] + list(withheld.values())
                    replay = schema.model_validate(dict(node['result'], question_assessments=rows))
                excluded = {}
                links = validate_assessments(replay, coverage, result['claims'], report.graph, withheld=excluded)
                if excluded != withheld or (excluded and (
                        assessment.get('reason') != withheld_reason(excluded, result['claims']) or
                        assessment['status'] != ('partially_assessed' if links else 'not_assessed'))):
                    raise ValueError('Question grounding mismatch')
                if links != assessment.get('claim_sources'):
                    raise ValueError('Question assessment source mismatch')
            elif assessment and (assessment.get('status') != 'not_assessed'
                                 or assessment.get('reason') not in ('invalid','capacity')
                                 or 'claim_sources' in assessment):
                raise ValueError('Invalid question review status')
            if result['claims'] != node['validated_claims']:
                raise ValueError('Claim classification or citation mismatch')
            continue
        rid, = node['record_ids']
        if field_checks and rid in materials and 'items' in node:
            if node.get('kind') != native_kind(materials[rid]) or node.get('card_id') != rid:
                raise ValueError('Citation record type mismatch')
        if grounded:
            for item in node.get('items', []):
                finding = item.get('text_finding', {})
                basis = subject_basis(finding['subject'], [s['quote'] for s in finding['spans']],
                                      subjects.get(rid, []), catalog) if finding.get('subject') else None
                if item.get('subject_basis') != basis:
                    raise ValueError('Finding subject basis mismatch')
        if not classified or rid not in materials:
            continue
        material = materials[rid]
        native = native_study_types(material)
        if node.get('study_types') != native['study_types']:
            raise ValueError('Study type differs from source')
        for item in node.get('items', []):
            if 'text_finding' not in item:
                continue
            if rid not in cards:
                cards[rid] = json.loads((directory/'cards'/f'{rid}.json').read_bytes())
            card = cards[rid]
            index = item['finding_index']
            if card['study_classification'] != native or not 0 <= index < len(card['findings']):
                raise ValueError('Invalid classification source card')
            finding = card['findings'][index]
            if (item.get('finding_labels') != compact_labels(finding) or
                    item['text_finding'] != {k:v for k,v in finding.items() if k != 'classification'}):
                raise ValueError('Finding label or content mismatch')
            for axis, vocabulary in LABEL_VOCABULARIES.items():
                for label, spans in finding['classification'][axis].items():
                    if label not in vocabulary or not spans:
                        raise ValueError('Invalid finding label')
                    for span in spans:
                        text = resolve_json_pointer(material['raw_record'], span['field_path'])
                        if (span['record_id'] != rid or not isinstance(text, str)
                                or not 0 <= span['start'] < span['end'] <= len(text)
                                or text[span['start']:span['end']] != span['quote']):
                            raise ValueError('Label quote differs from original text')


def _check_originals(report, view, reader):
    for node in report.graph.values():
        if 'validated_claims' in node:
            continue
        rid, = node['record_ids']
        if rid not in report.ledger:
            if node.get('kind') != 'saved_python_derivation':
                raise ValueError('Missing record in source ledger')
            index = int(rid[1:]) - 1
            sid = view['context']['python_results'][index]['reference_id']
            raw = (reader.execution if 'execution_file' in view['references'][sid]
                   else reader.preparation.model_dump(mode='json'))
        else:
            sid = report.ledger[rid]['snapshot_id']
            raw = view['materials'][sid]['raw_record']
        if report.source_references[rid] != view['references'][sid]:
            raise ValueError('Citation source mismatch')

        def verify_span(span, field):
            text = resolve_json_pointer(raw, span['field_path'])
            if (not isinstance(text, str) or not 0 <= span['start'] < span['end'] <= len(text)
                    or text[span['start']:span['end']] != span[field]):
                raise ValueError('Citation differs from original text')

        if 'text' in node:
            verify_span(node, 'text')
            continue
        facts = list(node['fact_context'])
        for item in node['items']:
            if 'text_finding' in item:
                for span in item['text_finding']['spans']:
                    if span['record_id'] != rid:
                        raise ValueError('Wrong original record')
                    verify_span(span, 'quote')
            else:
                facts.append(item['native_fact'])
        for fact in facts:
            for field in fact['fields']:
                if 'value' in field and digest(field['value']) != digest(resolve_json_pointer(raw, field['pointer'])):
                    raise ValueError('Citation differs from original field')


def _evidence(graph, use, ancestors):
    loc = use['citation']
    node = graph[use['reference_id']]
    if node['id'] != loc['node_id']:
        raise ValueError('Wrong citation node')
    choices = citation_links([node]).values()
    if not any(all(loc.get(k) == v for k, v in choice.items()) for choice in choices):
        raise ValueError('Unknown citation locator')
    result = dict(role=use['role'], subject_ids=use['subject_ids'], node_id=node['id'], scope_checks=use['scope_checks'])
    contexts = [c for c in use['scope_checks'] if 'classification' in c]
    if contexts:
        result['classification_context'] = contexts
    if 'comparison_scope' in use:
        result['comparison_scope'] = use['comparison_scope']
    if loc['kind'] == 'claim':
        key = (node['id'], loc['claim_id'])
        if key in ancestors:
            raise ValueError('Circular claim reference')
        result['child'] = _packet(graph, *key, ancestors | {key})
    elif loc['kind'] == 'readback':
        result['original'] = {k: node[k] for k in ('record_ids', 'field_path', 'start', 'end', 'text')}
    else:
        item = node['items'][loc['item_index']]
        result.update(record=node['card_id'], source=node['source'], anchors=node['anchors'])
        if loc['kind'] == 'finding':
            result['original'] = item['text_finding']['spans']
        else:
            fact = item['native_fact']
            result['original'] = fact['fields']
            if fact['context_fact'] is not None:
                facts = node['fact_context'] + [p['native_fact'] for p in node['items'] if 'native_fact' in p]
                context, = [f for f in facts if f['id'] == fact['context_fact']]
                result['context'] = context['fields']
    return result


def _packet(graph, node_id, claim_id, ancestors):
    claim = graph[node_id]['validated_claims'][claim_id]
    return dict(node_id=node_id, claim_id=claim_id, statement=claim['statement'],
                support_reason=claim.get('support_reason'), support_decision=claim.get('support_decision'),
                model_support_decision=claim.get('model_support_decision', claim.get('support_decision')),
                field_gaps=claim.get('field_gaps', []), ungrounded_subjects=claim.get('ungrounded_subjects', []),
                opposing_evidence=claim.get('opposing_evidence', {}),
                subjects=claim['subjects'], limitations=claim['limitations'],
                evidence=[_evidence(graph, use, ancestors) for use in claim['evidence']])


def review_packets(summary, report_path):
    """Review final and retained claims once each, including their exact nested citation paths."""
    from stage_artifacts import load_agent2_report
    report = load_agent2_report(report_path)
    reader, view = checked_view(summary, report_path, report)
    _check_originals(report, view, reader)
    root = report.root
    if not root:
        raise ValueError('Missing final synthesis')
    retained = [{k: v for k, v in r.items() if k != 'claim'} for r in root['retained']]
    if (root | {'retained': retained}) != report.graph[root['id']]:
        raise ValueError('Missing or inconsistent final synthesis')
    keys = [(root['id'], cid) for cid in root['validated_claims']]
    for item in root['retained']:
        key = (item['node_id'], item['claim_id'])
        if item['claim'] != report.graph[key[0]]['validated_claims'][key[1]]:
            raise ValueError('Inconsistent retained claim')
        keys.append(key)
    for key in dict.fromkeys(keys):
        yield _packet(report.graph, *key, {key})


def assess_claims(summary, report_path, reviewer):
    """Keep a separate support decision per claim and per cited use, in citation order."""
    from evidence_verification import SourceSupportReview
    from pydantic import BaseModel, ConfigDict
    from stage_artifacts import load_agent2_report

    class Assessment(BaseModel):
        model_config = ConfigDict(extra='forbid')
        claim: SourceSupportReview
        citations: list[SourceSupportReview]

    report = load_agent2_report(report_path)
    results = []
    for packet in review_packets(summary, report_path):
        response = reviewer(dict(question=report.original_question, scope=report.scope,
                                 claim=packet), Assessment)
        assessment = Assessment.model_validate(response)
        if len(assessment.citations) != len(packet['evidence']):
            raise ValueError('Review must address each citation exactly once')
        if any(not item.reason.strip() for item in [assessment.claim, *assessment.citations]):
            raise ValueError('Review requires a reason')
        results.append(dict(node_id=packet['node_id'], claim_id=packet['claim_id'],
                            **assessment.model_dump(mode='json')))
    return dict(source_run_id=report.source_run_id, input_hash=report.input_hash,
                report_digest=digest(report.document()), reviews=results, scientific_acceptance='not_validated')

"""Cross-target inventory of verified Organizer research classifications (`research_target_comparison_v1`).

Inputs = one run's saved execution, its first-pass preparation and organization report (a verified pair, as the
Agent 2 reader serves it) + the Plan target entity_refs to compare. Pure Python, no model, no network.
Per target: records attributed only by native retrieval scope (Open Targets native target ID; literature/trial call
subject scope naming exactly one target) -> a call or step naming two compared targets is shared, never attributed.
Unit = study: original research with a verified `original_research` label and a stable citation ID (pmid / pmcid /
doi / single-PMID `literature`); records of one study across sources merged by any shared ID, sources kept.
Reviews, trial registrations, database records, undetermined and unclassified records never enter the denominator.
Counts are an inventory of retrieved material under model-interpreted labels: never evidence strength, no score,
no weight. Comparability per axis (disease, period, query, inclusion, molecular level, classification, truncation,
gaps): `consistent` only with a recorded basis; otherwise `different` / `not_established` with the reason.
Called by execution_organization after the follow-up (plan_comparisons) only for explicit Plan `compare_evidence_types`
steps -> report key `target_comparisons`; absent otherwise.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

import research_classification as rc
from evidence_models import EvidencePreparation

CONTRACT = 'research_target_comparison_v1'
OPERATION = 'compare_evidence_types'  # the Plan operation requesting it; no step -> no comparison
# Evaluation order: search_period derives from query.
AXES = ('disease', 'query', 'search_period', 'inclusion', 'molecular_level', 'classification', 'truncation', 'gaps')
NA = 'NA'
INTERPRETATION = ('Counts of retrieved, citation-traceable records under organizer model labels verified for quote '
                  'traceability only; not evidence strength, efficacy, ranking or completeness of the literature.')
MASK = '<target>'


def _share(numerator: int, denominator: int) -> dict:
    return dict(numerator=numerator, denominator=denominator,
                proportion=NA if denominator == 0 else round(numerator / denominator, 4))


def _citation_ids(raw: dict) -> tuple[set[tuple[str, str]], str | None]:
    """Stable publication IDs of a record, or a reason it names no single study."""
    ids = set()
    for kind in ('pmid', 'pmcid', 'doi'):
        value = raw.get(kind)
        if isinstance(value, (str, int)) and str(value).strip():
            text = str(value).strip()
            ids.add((kind, text.lower() if kind == 'doi' else text.upper() if kind == 'pmcid' else text))
    literature = raw.get('literature')
    if isinstance(literature, list):
        pmids = {str(p).strip() for p in literature if isinstance(p, (str, int)) and str(p).strip()}
        if len(pmids) > 1:
            return set(), 'record_cites_multiple_publications'
        ids |= {('pmid', p) for p in pmids}
    if len({v for k, v in ids if k == 'pmid'}) > 1:
        return set(), 'record_cites_multiple_publications'
    return ids, None if ids else 'no_stable_citation_id'


def _mask(value, terms: list[str]):
    if isinstance(value, str):
        for term in terms:
            value = re.sub(r'(?<!\w)' + re.escape(term) + r'(?!\w)', MASK, value)
        return value
    if isinstance(value, dict):
        return {k: _mask(v, terms) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v, terms) for v in value]
    return value


def _key(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _axis(per_target: dict[str, Any], *, known: bool, reason: str | None = None) -> dict:
    values = {_key(v) for v in per_target.values()}
    status = ('not_established' if not known else 'consistent' if len(values) == 1 else 'different')
    return dict(status=status, per_target=per_target,
                reason=reason if status == 'not_established' else
                'recorded values differ between targets' if status == 'different' else None)


def compare_targets(execution: dict, preparation: EvidencePreparation | dict, organization: dict,
                    target_refs: list[str], *, input_steps: set[str] | None = None) -> dict:
    """Same-definition inventory per target + per-axis comparability; raises ValueError on mismatched inputs."""
    if not isinstance(preparation, EvidencePreparation):
        preparation = EvidencePreparation.model_validate(preparation)
    run_id = execution.get('run_id')
    if not run_id or preparation.source_run_id != run_id or organization.get('source_run_id') != run_id:
        raise ValueError('Execution, preparation and organization must come from one run')
    if len(target_refs) < 2 or len(set(target_refs)) != len(target_refs):
        raise ValueError('Compare at least two distinct target refs')
    context = preparation.query_context
    manifest = context['manifest']
    steps_in_scope = [s for s in manifest['plan_steps'] if input_steps is None or s['step_id'] in input_steps]
    entities = {e['entity_ref']: e for e in manifest['entities']}
    for ref in target_refs:
        if entities.get(ref, {}).get('entity_type') != 'target':
            raise ValueError(f'Not a Plan target entity: {ref}')
    resolved = {e['entity_ref']: e for s in execution['steps'] if s.get('status') == 'success'
                and (input_steps is None or s['step_id'] in input_steps)
                for e in (s.get('result') or {}).get('entities', [])}
    native = {ref: resolved[ref]['id'] for ref in target_refs if ref in resolved}
    if len(set(native.values())) != len(native):
        raise ValueError('Two target refs resolve to one native target ID')
    by_native = {v: k for k, v in native.items()}
    all_targets = {r for r, e in entities.items() if e['entity_type'] == 'target'}
    scopes = defaultdict(list)
    for scope in context.get('retrieval_subject_scopes', []):
        scopes[scope['source_ref']].append(scope)
    native_scope = context.get('native_target_scopes', {})
    calls = {c['call_id']: c for c in context.get('execution_calls', [])}
    collections = {c['datasource_id']: c for c in preparation.source_collections}
    step_status = {s['step_id']: s for s in execution['steps']}

    # Record -> target: native retrieval scope only.
    attributed, shared = defaultdict(list), []
    for record in preparation.source_records:
        call_id = (record.execution_origin or {}).get('call_id')
        if input_steps is not None and calls.get(call_id, {}).get('step_id') not in input_steps:
            continue
        if record.snapshot_id in native_scope:
            refs = [by_native[native_scope[record.snapshot_id]]] if native_scope[record.snapshot_id] in by_native else []
        else:
            named = {s['entity_ref'] for scope in scopes.get(call_id, []) for s in scope['subject_scope']
                     if s.get('entity_type') == 'target'}
            if len(named) > 1 and named & set(target_refs):
                shared.append(dict(snapshot_id=record.snapshot_id, call_id=call_id, target_refs=sorted(named),
                                   reason='retrieval_scope_names_multiple_targets'))
                continue
            refs = [r for r in named if r in target_refs]
        for ref in refs:
            attributed[ref].append(record)

    group_of = {sid: g.group_id for g in preparation.groups for sid in g.snapshot_ids}
    organized = {g['group_id']: g for g in organization.get('groups', [])}
    entries = {}
    for group_id, item in organized.items():
        for entry in ((item.get('result') or {}).get('structured_output') or {}).get('research_classifications', []):
            sid = entry['data_source']['snapshot_id']
            if group_of.get(sid) == group_id:
                entries[sid] = entry

    def group_state(sid):
        item = organized.get(group_of.get(sid))
        if item is None:
            return 'group_not_organized'
        result = item['result']
        if result.get('status') != 'references_validated' or (
                item.get('verification') or {}).get('status') not in {'needs_review', 'source_reviewed_within_scope'}:
            return 'group_not_verified'
        if result.get('research_classification_contract') != rc.CONTRACT:
            return 'no_current_classification_contract'  # legacy/ablation output or Python expression group
        return None if sid in entries else 'record_not_in_classification_output'

    targets, profiles = [], {a: {} for a in AXES}
    for ref in target_refs:
        records = attributed[ref]
        entity = entities[ref]
        terms = sorted({t for t in [native.get(ref), entity.get('mention'), entity.get('canonical_name'),
                                    (resolved.get(ref) or {}).get('name')] +
                        [s.get('search_term') for c in {r.execution_origin['call_id'] for r in records if r.execution_origin}
                         for scope in scopes.get(c, []) for s in scope['subject_scope'] if s.get('entity_ref') == ref]
                        if t}, key=len, reverse=True)
        call_ids = sorted({r.execution_origin['call_id'] for r in records if r.execution_origin})
        steps = [s for s in steps_in_scope if ref in s.get('entity_refs', [])]
        mixed_steps = [s['step_id'] for s in steps if len(set(s['entity_refs']) & all_targets) > 1]
        own_steps = [s for s in steps if s['step_id'] not in mixed_steps]

        excluded, studies, unclassified = defaultdict(int), [], defaultdict(int)
        for record in records:
            state = group_state(record.snapshot_id)
            if state:
                unclassified[state] += 1
                continue
            entry = entries[record.snapshot_id]
            ids, missing = _citation_ids(record.raw_record)
            if missing:
                excluded[missing] += 1
                continue
            studies.append(dict(ids=ids, record=record, entry=entry))
        merged = _merge(studies)
        study_counts = defaultdict(int)
        originals, inventory = [], []
        for study in merged:
            study_counts[study['study_type']] += 1
            inventory.append(study)
            if study['study_type'] == 'original_research':
                originals.append(study)
        determined = sum(n for k, n in study_counts.items() if k not in ('undetermined', 'conflicting_study_type'))
        evidence = {t: _share(sum(t in s['evidence_types'] for s in originals), len(originals)) for t in rc.EVIDENCE_TYPES}

        gaps = [dict(kind='step_not_successful', step_id=s['step_id'], status=step_status.get(s['step_id'], {}).get('status', 'not_executed'))
                for s in own_steps if step_status.get(s['step_id'], {}).get('status') != 'success']
        gaps += [dict(kind='call_not_successful', call_id=c['call_id'], status=c['status'])
                 for c in calls.values() if c['step_id'] in {s['step_id'] for s in own_steps} and c['status'] != 'success']
        gaps += [dict(kind=k, records=n) for k, n in sorted(unclassified.items())]
        if organization.get('supplements'):
            gaps.append(dict(kind='supplement_material_not_compared', records=None))
        truncated = sorted(c for c in call_ids if (collections.get(c) or {}).get('truncated'))
        contracts = sorted({(organized[group_of[r.snapshot_id]]['result'].get('research_classification_contract') or 'legacy')
                            for r in records if group_of.get(r.snapshot_id) in organized})

        profiles['disease'][ref] = sorted({(resolved.get(e) or {}).get('id') or f'unresolved:{e}'
                                           for s in own_steps for e in s['entity_refs']
                                           if (entities.get(e) or {}).get('entity_type') == 'disease'})
        profiles['query'][ref] = sorted({_key(_mask([calls[c]['source'], calls[c]['tool'], calls[c]['arguments']], terms))
                                         for c in call_ids if c in calls})
        # The literature adapter sends the recorded query as-is, with no implicit year filter.
        known_period = bool(call_ids) and all(
            calls.get(c, {}).get('tool') == 'search_publications'
            and calls[c]['source'] == 'europe_pmc' and calls[c]['arguments'].get('query') for c in call_ids)
        profiles['search_period'][ref] = dict(
            date_bounds='Europe PMC query only; no implicit date filter' if known_period else None,
            retrieved_at=[min(r.retrieved_at for r in records).isoformat(),
                          max(r.retrieved_at for r in records).isoformat()] if records else None)
        profiles['inclusion'][ref] = sorted({_key(_mask(dict(
            operation=s['operation'], sources=s.get('sources'), filters=s.get('filters'), collection=s.get('collection'),
            ranking=s.get('ranking'), aggregation=s.get('aggregation'), evidence_query=s.get('evidence_query'),
            entity_refs=sorted(MASK if e == ref else e for e in s['entity_refs'])), terms)) for s in own_steps})
        profiles['molecular_level'][ref] = dict(
            requested_level=entity.get('requested_level'),
            evidence_scopes=sorted({_key({k: s.get(k) for k in ('evidence_scope', 'original_isoform_verified_as_gene_evidence')})
                                    for c in call_ids for scope in scopes.get(c, []) for s in scope['subject_scope']
                                    if s.get('entity_ref') == ref}),
            native_target_id=native.get(ref))
        profiles['classification'][ref] = contracts
        profiles['truncation'][ref] = truncated
        profiles['gaps'][ref] = gaps

        targets.append(dict(
            target_ref=ref, mention=entity.get('mention'), native_target_id=native.get(ref),
            attributed_records=len(records), attributed_calls=call_ids, shared_steps_not_attributed=mixed_steps,
            records_without_usable_classification=dict(unclassified),
            records_excluded_before_study_dedup=dict(excluded),
            distinct_citable_studies=len(inventory),
            study_type_counts={k: study_counts.get(k, 0) for k in rc.STUDY_TYPES + ('conflicting_study_type',)},
            study_type_coverage=_share(determined, len(inventory)),
            original_research_studies=len(originals),
            evidence_types=evidence,
            original_studies_without_evidence_type=sum(not s['evidence_types'] for s in originals),
            original_studies=[_public(s) for s in originals],
            gaps=gaps))

    axes = {}
    for axis in AXES:
        per = profiles[axis]
        if axis == 'disease':
            known = all(v and not any(i.startswith('unresolved:') for i in v) for v in per.values())
            axes[axis] = _axis(per, known=known, reason='a target has no verified disease scope in its Plan steps')
        elif axis == 'query':
            axes[axis] = _axis(per, known=all(per.values()), reason='a target has no attributed source call')
        elif axis == 'search_period':
            # Executor records no period field: bounds = identical call arguments; retrieval times listed, may differ.
            same = axes['query']['status'] == 'consistent' and all(p['date_bounds'] for p in per.values())
            axes[axis] = dict(status='consistent' if same else 'not_established', per_target=per,
                              reason=None if same else 'matching date scope cannot be established from the recorded source queries')
        elif axis == 'inclusion':
            axes[axis] = _axis(per, known=all(per.values()), reason='a target has no Plan step of its own')
        elif axis == 'molecular_level':
            known = all(v['requested_level'] for v in per.values())
            axes[axis] = _axis({k: {**v, 'native_target_id': None} for k, v in per.items()}, known=known,
                               reason='a target has no Plan requested_level')
            axes[axis]['per_target'] = per
        elif axis == 'classification':
            known = all(v == [rc.CONTRACT] for v in per.values())
            axes[axis] = _axis(per, known=known, reason='a target has records without the current classification contract')
        else:
            empty = all(not v for v in per.values())
            axes[axis] = dict(status='consistent' if empty else 'not_established', per_target=per,
                              reason=None if empty else f'{axis} present: counts cover retrieved, classified material only')
    blocking = [a for a in AXES if axes[a]['status'] != 'consistent']
    common = []
    publications = [dict(target_ref=t['target_ref'], ids={(c['kind'], c['value']) for c in s['citation_ids']})
                    for t in targets for s in t['original_studies']]
    for members in _citation_clusters(publications):
        refs = list(dict.fromkeys(m['target_ref'] for m in members))
        ids = set().union(*(m['ids'] for m in members))
        if len(refs) > 1 and not _conflicting_ids(ids):
            common.append(dict(study_key='|'.join(f'{k}:{v}' for k, v in sorted(ids)), target_refs=refs))
    return dict(
        comparison_contract=CONTRACT, source_run_id=run_id, target_refs=list(target_refs),
        status='comparable' if not blocking else 'not_comparable',
        not_comparable_axes=[dict(axis=a, status=axes[a]['status'], reason=axes[a]['reason']) for a in blocking],
        axes=axes, targets=targets, shared_records_not_attributed=shared,
        studies_attributed_to_several_targets=common,
        counting_rules=dict(
            unit='distinct study: verified original_research label + stable citation ID; merged across sources by any shared pmid/pmcid/doi',
            excluded_from_denominator=['review', 'trial_registration', 'database_record', 'undetermined',
                                       'conflicting_study_type', 'no_stable_citation_id', 'record_cites_multiple_publications',
                                       'unclassified or unverified records'],
            multi_label='each evidence type counted once per study', zero_denominator=NA,
            unknown='unlabeled or unclassified is reported apart, never counted as zero or absent'),
        interpretation=INTERPRETATION)


def plan_comparison_steps(execution: dict) -> list[dict]:
    """Plan steps requesting this comparison (explicit `compare_evidence_types` only); empty -> no comparison runs."""
    return [s for s in execution['manifest'].get('plan_steps', []) if s.get('operation') == OPERATION]


def plan_comparisons(execution: dict, preparation: EvidencePreparation, organization: dict) -> list[dict]:
    """Organizer post-processing: one entry per requested Plan step, compared on the first-pass pair.

    Targets = the step's own entity_refs of Plan type `target` (other refs ignored, order kept). Runs only when the
    executor recorded the step `success`; else, or on unusable refs, the entry says why and holds no counts.
    Follow-up material is outside the first-pass pair -> reported in `followup_material_not_compared`, never counted.
    """
    steps = plan_comparison_steps(execution)
    if not steps:
        return []
    entities = {e['entity_ref']: e for e in execution['manifest']['entities']}
    dependencies = {s['step_id']: s.get('depends_on', []) for s in execution['manifest']['plan_steps']}
    status = {s['step_id']: s.get('status') for s in execution['steps']}
    followup = organization.get('followup') or {}
    excluded = dict(followup_status=followup.get('status'), accepted_supplements=len(organization.get('supplements') or []),
                    failed_supplements=len(followup.get('failed_supplements') or []),
                    followup_network_calls=followup.get('network_calls'))
    output = []
    for step in steps:
        refs = [r for r in step.get('entity_refs', []) if (entities.get(r) or {}).get('entity_type') == 'target']
        entry = dict(step_id=step['step_id'], operation=OPERATION, target_refs=refs,
                     execution_step_status=status.get(step['step_id'], 'not_executed'),
                     material_scope='first-pass organization pair only (base execution + its preparation)',
                     followup_material_not_compared=excluded)
        if entry['execution_step_status'] != 'success':
            entry.update(status='not_run', reason='Plan step was not recorded as successful by the executor')
        else:
            try:
                pending = list(dependencies[step['step_id']])
                inputs = set()
                while pending:
                    parent = pending.pop()
                    if parent not in dependencies or parent == step['step_id']:
                        raise ValueError('Invalid comparison dependency')
                    if parent not in inputs:
                        inputs.add(parent)
                        pending.extend(dependencies[parent])
                if not inputs:
                    raise ValueError('No comparison inputs')
                entry['input_step_ids'] = [sid for sid in dependencies if sid in inputs]
                entry.update(status='compared', comparison=compare_targets(
                    execution, preparation, organization, refs, input_steps=inputs))
            except ValueError as exc:  # input mismatch or unusable target refs: stated, never a partial count
                entry.update(status='not_run', reason=str(exc))
        output.append(entry)
    return output


def _citation_clusters(studies: list[dict]):
    """Union records sharing any citation ID; one study keeps every source record."""
    parent = list(range(len(studies)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owner = {}
    for i, study in enumerate(studies):
        for cid in study['ids']:
            if cid in owner:
                parent[find(i)] = find(owner[cid])
            else:
                owner[cid] = i
    clusters = defaultdict(list)
    for i in range(len(studies)):
        clusters[find(i)].append(studies[i])
    return clusters.values()


def _conflicting_ids(ids):
    return any(len({v for k, v in ids if k == kind}) > 1 for kind in ('pmid', 'pmcid', 'doi'))


def _merge(studies: list[dict]) -> list[dict]:
    output = []
    for members in _citation_clusters(studies):
        ids = set().union(*(m['ids'] for m in members))
        labels = {m['entry']['study_type']['label'] for m in members} - {'undetermined'}
        conflict = _conflicting_ids(ids)
        study_type = ('conflicting_study_type' if conflict or len(labels) > 1 else
                      next(iter(labels)) if labels else 'undetermined')
        types = sorted({label['evidence_type'] for m in members for label in m['entry']['evidence_types']['labels']})
        output.append(dict(study_key='|'.join(f'{k}:{v}' for k, v in sorted(ids)), citation_ids=sorted(ids),
                           study_type=study_type, evidence_types=types, members=members))
    return sorted(output, key=lambda s: s['study_key'])


def _public(study: dict) -> dict:
    return dict(
        study_key=study['study_key'], citation_ids=[dict(kind=k, value=v) for k, v in study['citation_ids']],
        evidence_types=study['evidence_types'],
        sources=[dict(m['entry']['data_source'], study_type_support=m['entry']['study_type']['support'],
                      evidence_type_labels=m['entry']['evidence_types']['labels']) for m in study['members']])

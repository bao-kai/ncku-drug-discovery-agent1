"""Runtime validation of the executable contract; vocabulary and bindings live in operation_registry."""
import json
import query_opentargets as ot
from target_evidence_inventory import validate_numeric_filters
from operation_registry import (
    CANDIDATE_PHASE,
    CHEMBL_QUERY_OPERATIONS,
    COMPARISON_REQUEST_OPERATIONS,
    EXACT_PAIR_OPERATIONS,
    EXECUTABLE_SOURCES,
    METRIC_ALIASES,
    NUMERIC_FILTER_FIELDS,
    OPERATION_TABLE,
    PAIR_EVIDENCE_OPERATIONS,
    POCKET_EVIDENCE_FIELD,
    PREDICTED_POCKET_FIELD,
    RANKING_METRICS,
    RESEARCH_MATERIAL_OPERATIONS,
    RESOLVE_OPERATIONS,
    SEARCH_OPERATIONS,
    collection_capability,
    operations_with_handler,
)

INVENTORY_AGGREGATION = {'target_translation_layer': {'method': 'source_evidence_inventory_v1'}}
COMPARISON_REQUEST_CONTRACT = 'evidence_type_comparison_request_v1'


def comparison_scope(plan, step):
    """Input scope of one compare_evidence_types step, from the Plan alone (no execution state).

    Own step of target T = approved research-material ancestor whose only target ref is T; a step naming several
    targets is joint material, never attributed to either. Condition = everything but the target ref (operation,
    sources, other refs = disease scope, collection, evidence_query, filters): different conditions are retained for
    the comparison report to distinguish. -> dict with `problems` (empty = valid).
    """
    by_id = {s.step_id: s for s in plan.plan_steps}
    entities = {e.entity_ref: e for e in plan.entities}
    ancestors, stack = set(), list(step.depends_on)
    while stack:
        dep = stack.pop()
        if dep in by_id and dep not in ancestors:
            ancestors.add(dep)
            stack.extend(by_id[dep].depends_on)
    targets = list(dict.fromkeys(r for r in step.entity_refs if r in entities and entities[r].entity_type == 'target'))
    diseases = [r for r in step.entity_refs if r in entities and entities[r].entity_type == 'disease']
    problems = []
    if len(targets) < 2:
        problems.append(f'compare_evidence_types needs at least two distinct target entity_refs; got {targets}')
    own, conditions, joint = {t: [] for t in targets}, {t: set() for t in targets}, []
    for dep in sorted(ancestors):
        d = by_id[dep]
        if d.operation_status != 'approved' or d.operation not in RESEARCH_MATERIAL_OPERATIONS:
            continue
        named = [r for r in d.entity_refs if r in entities and entities[r].entity_type == 'target']
        if len(set(named)) > 1 and set(named) & set(targets):
            joint.append(dep)
            continue
        if len(named) == 1 and named[0] in own:
            own[named[0]].append(dep)
            conditions[named[0]].add(json.dumps(dict(
                operation=d.operation, sources=sorted(d.sources),
                other_entity_refs=sorted(r for r in d.entity_refs if r != named[0]),
                collection=d.collection.model_dump(mode='json') if d.collection else None,
                evidence_query=d.evidence_query.model_dump(mode='json') if d.evidence_query else None,
                filters=d.filters), sort_keys=True, ensure_ascii=False))
    missing = [t for t in targets if not own[t]]
    if missing:
        problems.append(f'compared targets {missing} have no upstream literature/trial/pair-evidence retrieval of their own '
                        f'(an ancestor in {sorted(RESEARCH_MATERIAL_OPERATIONS)} naming only that target); '
                        f'joint steps {joint} name several targets and count for none')
    distinct = {frozenset(c) for t, c in conditions.items() if own[t]}
    # Retain uneven inputs for the Organizer to report, without claiming shared coverage.
    shared = sorted(next(iter(distinct))) if len(distinct) == 1 else []
    scoped_diseases = {r for group in distinct for c in group for r in json.loads(c)['other_entity_refs']}
    unscoped = [r for r in diseases if r not in scoped_diseases]
    if unscoped and not missing:
        problems.append(f'disease refs {unscoped} of the comparison are not in the compared targets\' upstream retrieval scope')
    return dict(target_refs=targets, disease_refs=diseases, own_steps=own, joint_steps=joint,
                shared_conditions=[json.loads(c) for c in shared], problems=problems)


def validate_runtime_repair(base, candidate):
    """An unavailable capability remains unresolved, not repaired by dropping it.

    Registered operation aliases are normalized before this check. No other
    equivalence between an unavailable operation and an executable one is defined.
    This is a repair regression check, not a semantic evaluator of the first Plan.
    """
    candidates = {s.step_id: s for s in candidate.plan_steps}
    for step in base.plan_steps:
        if step.operation in EXECUTABLE_SOURCES:
            continue
        replacement = candidates.get(step.step_id)
        if replacement is None or (
            replacement.operation_status == 'approved' and replacement.operation in EXECUTABLE_SOURCES
        ):
            operation = step.proposed_operation_name or step.operation
            raise ValueError(
                f'step_id={step.step_id}; unavailable operation {operation} cannot be '
                'removed or replaced with an executable operation without a registered '
                'equivalent binding. Preserve the unresolved capability; do not weaken '
                'the research plan to pass runtime validation.'
            )


def runtime_findings(plan, human_confirmed_context=None):
    findings = []
    ancestors = {}
    by_id = {s.step_id: s for s in plan.plan_steps}
    entity_types = {entity.entity_ref: entity.entity_type for entity in plan.entities}
    for s in plan.plan_steps:
        ancestors[s.step_id] = set(s.depends_on)
        for dep in s.depends_on:
            ancestors[s.step_id].update(ancestors[dep])
        def issue(message,missing=None,input_entity_refs=None):
            item={'step_id': s.step_id, 'operation': s.operation, 'problem': message,
                  'required_correction': 'Use the executable operation/source/method/metric contract supplied in the prompt; do not omit necessary research requirements.'}
            if missing: item['missing']=missing
            if input_entity_refs: item['input_entity_refs']=input_entity_refs
            findings.append(item)
        allowed = EXECUTABLE_SOURCES.get(s.operation)
        if s.operation_status != 'approved' or allowed is None:
            issue(f'operation not implemented: {s.operation}')
            continue
        if set(s.sources) - allowed or (allowed and not s.sources):
            issue(f'executable sources are {sorted(allowed)}; got {s.sources}')
        if len(s.sources) != len(set(s.sources)):
            issue('duplicate sources')
        if s.collection is not None:
            capabilities = [c for c in (collection_capability(s.operation, src) for src in (s.sources or [None])) if c]
            registered = sorted({f for c in capabilities for f in c.fields})
            unknown = [f for f in s.collection.required_fields if f not in registered]
            if unknown:
                issue(f'collection.required_fields {unknown} are not registered native fields of this binding; '
                      f'registered: {registered}')
            if s.collection.scope == 'complete' and s.operation in operations_with_handler('target_inventory'):
                # A whole-population analysis needs the whole population first: every upstream discovery complete.
                # Exact-pair providers are complete for the pairs they name.
                providers = [d for d in sorted(ancestors[s.step_id])
                             if by_id[d].operation in OPERATION_TABLE
                             and 'disease_target_association' in OPERATION_TABLE[by_id[d].operation].provides]
                partial = [d for d in providers if by_id[d].operation in operations_with_handler('discover_targets')
                           and not (by_id[d].collection and by_id[d].collection.scope == 'complete')]
                if not providers or partial:
                    issue('collection.scope=complete on an analysis step requires every upstream discover step to '
                          f'declare collection.scope=complete; association providers {providers}, not complete {partial}')
        if s.evidence_query is not None and s.operation not in PAIR_EVIDENCE_OPERATIONS:
            issue('evidence_query has no executable binding for this operation; only '
                  f'{sorted(PAIR_EVIDENCE_OPERATIONS)} accept it')
        if s.evidence_query is not None:
            # The source rejects an unknown enum value for the whole request (probe 08); refused here, before any call.
            unknown = [d for d in s.evidence_query.datasource_ids if d not in ot.EVIDENCE_DATASOURCES]
            if unknown:
                issue(f'evidence_query.datasource_ids {unknown} are not Open Targets {ot.DATA_RELEASE} datasources; '
                      f'known: {", ".join(ot.EVIDENCE_DATASOURCES)}')
        if s.chembl_query is not None and (s.operation not in CHEMBL_QUERY_OPERATIONS or 'chembl' not in s.sources):
            issue('chembl_query has no executable binding here; only '
                  f'{sorted(CHEMBL_QUERY_OPERATIONS)} with source chembl accept it')
        if s.operation in EXACT_PAIR_OPERATIONS | PAIR_EVIDENCE_OPERATIONS:
            disease_refs = [ref for ref in s.entity_refs if entity_types[ref] == 'disease']
            target_refs = [ref for ref in s.entity_refs if entity_types[ref] == 'target']
            if len(disease_refs) != 1 or not target_refs or (
                s.operation in {'retrieve_exact_pair', *PAIR_EVIDENCE_OPERATIONS} and len(target_refs) != 1
            ):
                issue('Exact pair binding requires one disease and explicit target(s); retrieve_exact_pair and '
                      f'{", ".join(sorted(PAIR_EVIDENCE_OPERATIONS))} require exactly one target')
            for kind, refs in [('disease', disease_refs), ('target', target_refs)]:
                capability = f'resolved_{kind}'
                bound = {
                    ref for dep in ancestors[s.step_id]
                    if by_id[dep].operation in RESOLVE_OPERATIONS
                    and by_id[dep].operation_status == 'approved'
                    and capability in OPERATION_TABLE[by_id[dep].operation].provides
                    for ref in by_id[dep].entity_refs
                }
                missing_refs = [ref for ref in refs if ref not in bound]
                if missing_refs:
                    issue(f'Exact pair requires upstream {capability} for {missing_refs}',
                          [capability], missing_refs)
        if s.operation in COMPARISON_REQUEST_OPERATIONS:
            for problem in comparison_scope(plan, s)['problems']:
                issue(problem)
        if s.operation in SEARCH_OPERATIONS and not s.entity_refs:
            issue('Search requires explicit entity_refs')
        drug_metrics = set()
        if s.operation == 'filter_targets':
            try:
                validate_numeric_filters(s.filters)
            except ValueError as exc:
                issue(str(exc))
            else:
                drug_metrics.update(p['field'] for p in s.filters['all'])
        elif s.filters:
            issue('filters have no executable binding')
        if s.operation == 'stratify_target_evidence_layers':
            if s.aggregation != INVENTORY_AGGREGATION:
                issue('Use exactly aggregation=' + json.dumps(INVENTORY_AGGREGATION) + '; this names a fully defined native inventory algorithm, not free-text interpretation.')
        elif s.aggregation:
            issue('aggregation has no executable binding for this operation')
        if s.ranking:
            metrics = {s.ranking.primary_metric, *s.ranking.secondary_metrics}
            drug_metrics.update(metrics)
            expression_ranking=(s.operation=='retrieve_normal_tissue_expression' and
                                s.ranking.primary_metric=='expression_median' and not s.ranking.secondary_metrics)
            if not expression_ranking and (s.operation != 'rank_targets' or metrics - set(RANKING_METRICS)):
                issue(f'executable ranking metrics: {sorted(RANKING_METRICS)}; no tractability_score is defined')
        drug_metrics.intersection_update({'known_drug_count', CANDIDATE_PHASE})
        if drug_metrics and not any(
            by_id[d].operation == 'retrieve_target_drugs' and 'open_targets' in by_id[d].sources
            for d in ancestors[s.step_id]
        ):
            for metric in sorted(drug_metrics):
                issue(f'{metric} requires upstream retrieve_target_drugs from open_targets')
        if s.operation == 'rank_targets' and not s.ranking:
            issue('rank_targets requires ranking')
        if s.operation in RESOLVE_OPERATIONS and not s.entity_refs:
            issue('resolution requires entity_refs')
        if human_confirmed_context is not None and s.operation not in RESOLVE_OPERATIONS:
            for entity in plan.entities:
                if entity.entity_ref not in s.entity_refs or human_confirmed_context.binding_for(entity) is None:
                    continue
                if not any(by_id[d].operation in RESOLVE_OPERATIONS and entity.entity_ref in by_id[d].entity_refs for d in ancestors[s.step_id]):
                    capabilities=sorted({cap for op in RESOLVE_OPERATIONS
                        if set(OPERATION_TABLE[op].allowed_entity_types)=={entity.entity_type}
                        for cap in OPERATION_TABLE[op].provides})
                    issue(f'Human-confirmed entity {entity.entity_ref} requires upstream native resolution; scope confirmation is not source identity proof',
                          capabilities,[entity.entity_ref])
    return findings


def _collection_contract():
    """operation -> source -> {scopes, max_limit, fields}; rendered from the registry, never hand-written."""
    contract = {}
    for op, sources in sorted(EXECUTABLE_SOURCES.items()):
        for source in (sorted(sources) or [None]):
            c = collection_capability(op, source)
            contract.setdefault(op, {})[source or 'none'] = dict(
                scopes=c.scopes, **({'max_limit': c.max_limit} if c.max_limit else {}),
                **({'fields': c.fields} if c.fields else {}))
    return contract


def _english_list(items):
    return ', '.join(items[:-1]) + ' and ' + items[-1]


def runtime_contract_prompt():
    ranking_metrics = [f'{m} (alias of {METRIC_ALIASES[m]})' if m in METRIC_ALIASES else m for m in RANKING_METRICS]
    return (
        'Executable source bindings (authoritative for this run):\n' +
        json.dumps({op: sorted(sources) for op, sources in sorted(EXECUTABLE_SOURCES.items())}) +
        '\nExact-pair and datasource-score steps require one explicit disease ref and explicit target refs, '
        'each verified by a resolver in that step\'s ancestors. retrieve_exact_pair requires one target; '
        'retrieve_exact_pairs and retrieve_datasource_scores allow multiple targets and return overall and datasource scores. '
        'Discovery candidates do not replace explicit exact-pair target bindings. '
        'retrieve_datasource_evidence returns native Open Targets evidence records (one row per source evidence item, '
        'native score and IDs) for one disease ref and one target ref, both verified by an upstream resolver; use it only '
        'when the question asks for underlying evidence records, not for association or datasource scores. '
        'Optional evidence_query={"datasource_ids":[native Open Targets datasource IDs],"relation":"direct"|"direct_and_indirect"}: '
        'datasource_ids [] or omitted = every datasource; relation direct (default) = evidence annotated to that disease only, '
        'direct_and_indirect adds its ontology descendants, labelled per row. Other steps must omit evidence_query. '
        'Each trial or literature step uses its entity_refs as jointly required search constraints (AND). '
        'A disease and target can constrain one scope; use separate steps for independent subjects. '
        'Description and completion_criteria do not generate keywords, status filters, or limits. ' +
        '\nOnly filter_targets accepts filters. Use an all array of field/operator/value objects, '
        'with the requested numeric value and the operator the question states: gt for strict > (greater than, 大於), '
        'gte for inclusive >= (at least, 大於等於, 至少). Never turn an inclusive bound into gt or a strict bound into gte, '
        'and add no threshold, field or operator the question does not state. '
        'Numeric fields are ' + _english_list(NUMERIC_FILTER_FIELDS) + '. Predicates in all are AND. '
        'Additionally {"field":"' + PREDICTED_POCKET_FIELD + '","operator":"is_true","value":true} requires '
        'upstream retrieve_tractability and selects native SM High-Quality Pocket OR Med-Quality Pocket true. '
        'Both false means false; missing/null without a true flag stays unknown. Approved Drug and other generic flags do not qualify. '
        'To INCLUDE predictions alongside experimental source evidence, use '
        '{"field":"' + POCKET_EVIDENCE_FIELD + '","operator":"is_true","value":true}: '
        'native SM High-Quality Pocket OR Med-Quality Pocket OR Structure with Ligand true, requiring upstream retrieve_tractability. '
        'This inclusive eligibility flag preserves predicted_pocket_flags and experimental_structure_with_ligand separately; '
        'it never relabels computational predictions as experimentally verified pockets or coordinate-level pocket geometry. '
        'predicted_small_molecule_pocket alone intentionally excludes experimental-only candidates and is only suitable when predictions alone are requested. '
        'Keep experimental_structure_with_ligand (native SM Structure with Ligand co-crystal flag) separate from predictions. '
        'gt is strict and gte inclusive; unknown stays unknown, never zero. This filters only retrieved candidates, not the whole database. '
        'No physical-pocket predicate is registered: predicted tractability pockets cannot be silently treated as experimentally known sites. '
        'All other filters must be {}. rank_targets consumes retrieved target rows, including exact-pair results, '
        'and accepts ranking with metrics ' + _english_list(ranking_metrics) + '. '
        'known_drug_count is the count of distinct native Open Targets drug.id values in the retrieved target drug rows, '
        'across all reported indications, not disease-specific approval. Truncated results are observed lower bounds. '
        'max_candidate_phase is the highest explicit numeric phase (PHASE_1 through PHASE_4) in retrieved Open Targets '
        'candidate maxClinicalStage rows per target across indications. Never use it for indication-specific or trial '
        'phase, approval, or molecule-level maximum. Mixed and non-phase labels are not ordered. '
        'For both filtering and ranking these two metrics require upstream retrieve_target_drugs with open_targets. Missing data stays unknown, not zero. '
        'No scalar tractability_score is defined; retain native label/modality/value without scoring it. '
        '\nFor stratify_target_evidence_layers use EXACTLY aggregation=' + json.dumps(INVENTORY_AGGREGATION) + '. '
        'This registered method preserves every disease-target candidate, left-joins source records by native target ID, '
        'keeps association, drug and tractability as separate overlapping descriptive dimensions, '
        'preserves original drug indications and source pointers, and retains missing data as unknown. '
        'ChEMBL protein-component mappings remain separately labelled context, not confirmed single-gene drug binding. '
        'No efficacy/approval/support tier or clinical strength is inferred. No extra aggregation keys are executable. '
        '\nUse compare_evidence_types only when the original question explicitly asks to compare research evidence '
        'between two or more named targets. Its entity_refs name at least two distinct target refs (plus, optionally, '
        'the shared disease ref); sources=[]; no filters, ranking or aggregation. Each compared target needs its own '
        'upstream retrieval step (' + _english_list(sorted(RESEARCH_MATERIAL_OPERATIONS)) + ') whose only target ref '
        'is that target, among the comparison step\'s ancestors: one search naming two targets is joint material and '
        'never counts as evidence of either. Every compared target\'s own retrieval steps must use the same operation, '
        'sources, other entity_refs (disease scope), collection and evidence_query. The step saves the comparison '
        'request and its input scope only; classification and counts happen after organization, with no extra '
        'retrieval, score, weight or threshold. '
        'Other operations use aggregation=null. Analysis steps have sources=[]. '
        'Each step may state collection={"required":true|false,"scope":"bounded"|"complete"|"exact","limit":N,'
        '"required_fields":[native record pointers]}; omitted = the binding default. bounded = first limit native records; '
        'complete = every native record, verified against the source count; exact = the named entity or pair only. '
        'Supported scopes per binding: ' + json.dumps(_collection_contract()) + '. '
        'An unsupported scope or limit is executed at the binding capability and reported unmet, never treated as satisfied. '
        'To list or filter ALL disease-associated targets, set collection.scope="complete" on discover_targets and on the '
        'filter_targets/rank_targets step that consumes it; the analysis then runs only after the complete collection. '
        'For a specific isoform or mutation set the target entity requested_level="isoform"|"variant"; '
        'gene-level records never satisfy it. '
        'Discovery retrieves at most the existing first 10 candidates per disease unless collection says otherwise. '
        'ClinicalTrials.gov searches return the first page of up to 20 native trial records with truncation metadata. '
        'Only retrieve_trial_terminations applies the TERMINATED status filter. '
        'Trial phase is a native study field, not a computed drug-program phase. '
        'Europe PMC safety and negative-literature operations add their registered topic terms. '
        'ClinicalTrials.gov safety retrieval searches the entity constraints without a safety-specific topic filter. '
        'All hits are candidates for review. '
        'ChEMBL target-drug retrieval first uses Open Targets for native protein accessions, then retrieves bounded ChEMBL mapping and mechanism pages. '
        'Only when the question explicitly needs them, that step (source chembl) may set '
        'chembl_query={"records":["activities","assays","drug_indications"]} (any non-empty subset; assays requires activities): '
        'first native page of up to 20 per kind, queried only with ChEMBL IDs from the returned mechanism (or activity) records; '
        'indications use parent molecule IDs only. Omit chembl_query otherwise; other steps must omit it. '
        'retrieve_publications searches the referenced literal topics and confirmed disease scope without requiring canonical target IDs, '
        'up to 20 relevance-ranked records per query and no implicit date cutoff. Do not require a parent-gene ID just to search an isoform topic. '
        'Search hits do not resolve isoform identity; any gene association is gene-level background only. '
        'Evidence content (mutation/expression, possibly overlapping) differs from provenance (literature/database). '
        'The existing downstream organizer supports source-linked content_annotations with explicit model-interpretation labels; '
        'do not invent an executor aggregation just to inventory these categories. Unclassified material stays unknown. '
        'Scores, article counts and clinical stages are not counts/strength of evidence or a universal main-evidence conclusion. '
        'retrieve_normal_tissue_expression returns all available native baseline expression pages per target (no first-20 cap) with native assay/datasource/unit, '
        'and optionally accepts ranking with primary_metric="expression_median", secondary_metrics=[], direction="descending" '
        'to present relatively higher source medians within each native target/source/datatype/unit/cell-type/quality-control scope. '
        'Native tissue/source order breaks equal-median ties; missing or uninterpretable medians remain unknown after known rows. '
        'No averaging, pooled RNA/protein, absolute high cutoff or clinical safety inference is performed. '
        'High specificity is not high abundance. '
        'If the question requires an unsupported operation, do not substitute a weaker research plan to pass validation.'
    )

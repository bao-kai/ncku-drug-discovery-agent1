"""Per-row, per-predicate audit of executed target filters and rankings; pure functions, no new rule.

Record what filter_inventory / rank_inventory already decided: native value, comparison, outcome + reason, the
source call ID + JSON pointer each value came from, the condition's origin when saved data names it, counts and
coverage. No weight, score, threshold or ordering rule of its own: outcomes come from predicate_state, order from
rank_inventory. Callers: the Executor (stores the audit in the step result) and recompute verification.
"""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace
import json

from operation_registry import BOOLEAN_FILTER_FIELDS, CANDIDATE_PHASE, METRIC_ALIASES, NUMERIC_FILTER_OPERATORS, POCKET_EVIDENCE_FIELD, PREDICTED_POCKET_FIELD
from run_records import same_json
from target_evidence_inventory import max_candidate_phase, predicate_state, rank_inventory, row_selection_state, validate_numeric_filters

FILTER_AUDIT_METHOD = 'filter_predicate_audit_v1'
RANK_AUDIT_METHOD = 'rank_order_audit_v1'
_POCKET_LABELS = {PREDICTED_POCKET_FIELD: ['High-Quality Pocket', 'Med-Quality Pocket'],
                  POCKET_EVIDENCE_FIELD: ['High-Quality Pocket', 'Med-Quality Pocket', 'Structure with Ligand']}
_SYMBOL = {**NUMERIC_FILTER_OPERATORS, 'is_true': 'is'}
TIE_RULE = ('Lexicographic over requested metrics; per metric, known values first in the stated direction, missing '
            'values after; rows equal on every metric (missing = missing) keep ascending (disease_id, target_id).')
MISSING_RULE = 'Missing metric value -> after every known value of that metric; never imputed, never compared.'


def _drug_rows_pointer(packet):
    return packet['pointer'] + '/rows'


def value_sources(row, field):
    """Native field -> (derivation, [{call_id, json_pointer, ...}]): where the value the predicate read came from."""
    if field == 'overall_association_score':
        return 'native', [dict(call_id=row.get('source_ref'), json_pointer=f"{row.get('pointer')}/score")]
    if field == CANDIDATE_PHASE:
        return ('highest explicit PHASE_1 to PHASE_4 among retrieved candidate maxClinicalStage rows across indications only',
                [dict(call_id=p['source_ref'], json_pointer=_drug_rows_pointer(p), truncated=p.get('truncated'),
                      stages=[record.get('maxClinicalStage') for record in p['records']])
                 for p in row.get('drug_evidence', [])])
    if field == 'known_drug_count':
        return ('distinct native drug.id across returned rows; lower bound when a packet is truncated',
                [dict(call_id=p['source_ref'], json_pointer=_drug_rows_pointer(p), truncated=p.get('truncated'))
                 for p in row.get('drug_evidence', [])])
    if field in _POCKET_LABELS:
        flags = row.get('pocket_flag_evidence', {})
        return ('any listed SM flag true -> true; all false -> false; otherwise unknown; conflicting copies unknown',
                [dict(call_id=e['source_ref'], json_pointer=e['pointer'], label=label, value=e['value'])
                 for label in _POCKET_LABELS[field] for e in flags.get(label, [])])
    return 'native', [dict(call_id=row.get('source_ref'), json_pointer=None)]


def _reason(field, state, value, sources):
    if state is True:
        return 'source_flag_true' if field in BOOLEAN_FILTER_FIELDS else 'value_satisfies_comparison'
    if state is False:
        return 'source_flag_false' if field in BOOLEAN_FILTER_FIELDS else 'value_fails_comparison'
    if field in BOOLEAN_FILTER_FIELDS:
        values = {}
        for s in sources:
            values.setdefault(s['label'], set()).add(json.dumps(s['value']))
        if not sources:
            return 'tractability_flags_not_returned'
        return 'conflicting_source_flags' if any(len(v) > 1 for v in values.values()) else 'source_flags_unknown'
    if field in ('known_drug_count', CANDIDATE_PHASE) and not sources:
        return 'drug_material_not_collected'
    return 'native_value_missing'


def _comparison(value, predicate):
    text = f"{json.dumps(value)} {_SYMBOL[predicate['operator']]} {json.dumps(predicate['value'])}"
    return text if value is not None else text + ' (not evaluable: value missing)'


def _same_value(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    return type(a) in (int, float) and type(b) in (int, float) and Decimal(str(a)) == Decimal(str(b))


def condition_origins(filters, requirement_findings, step_id):
    """Per predicate: origin only when a saved covered finding names this step AND this predicate; never inferred.

    recorded: finding carries requirement_predicate {field, operator, value} matching the predicate.
    step_level_only: covered findings name the step but not which predicate -> listed, not assigned.
    not_recorded: no covered finding for the step.
    """
    covered = [(i, f) for i, f in enumerate(requirement_findings or [])
               if f.get('rule_id') == 'question_requirement_coverage' and f.get('requirement_status') == 'covered'
               and f.get('step_id') == step_id]
    result = []
    for predicate in filters['all']:
        field = METRIC_ALIASES.get(predicate['field'], predicate['field'])
        named = [(i, f) for i, f in covered if isinstance(f.get('requirement_predicate'), dict)
                 and METRIC_ALIASES.get(f['requirement_predicate'].get('field'), f['requirement_predicate'].get('field')) == field
                 and f['requirement_predicate'].get('operator') == predicate['operator']
                 and _same_value(f['requirement_predicate'].get('value'), predicate['value'])]
        def entry(i, f):
            return dict(origin=f.get('requirement_origin'), excerpt=f.get('requirement_excerpt'),
                        finding_pointer=f'/requirement_findings/{i}')
        if named:
            result.append(dict(state='recorded', findings=[entry(i, f) for i, f in named]))
        elif covered:
            result.append(dict(state='step_level_only', findings=[entry(i, f) for i, f in covered],
                               reason='Saved findings cover this step but do not name the predicate; origin not assigned.'))
        else:
            result.append(dict(state='not_recorded', findings=[],
                               reason='No saved covered question/clarification finding for this step; origin not assumed.'))
    return result


def _row_identity(row):
    return dict(disease_id=row['disease_id'], target_id=row['target_id'], target_symbol=row.get('target_symbol'),
                row_source=dict(call_id=row.get('source_ref'), json_pointer=row.get('pointer')))


def filter_audit(rows, filters, *, step_id, requirement_findings=(), input_population=None):
    """Audit of filter_inventory(rows, filters): same rows, same outcomes, plus values, comparisons and sources."""
    validate_numeric_filters(filters)
    origins = condition_origins(filters, requirement_findings, step_id)
    predicates = [dict(index=i, field=p['field'], native_field=METRIC_ALIASES.get(p['field'], p['field']),
                       operator=p['operator'], symbol=_SYMBOL[p['operator']], value=deepcopy(p['value']),
                       condition_origin=origins[i]) for i, p in enumerate(filters['all'])]
    audited = []
    for row in rows:
        checks = []
        for i, predicate in enumerate(filters['all']):
            state, field, value = predicate_state(row, predicate)
            derivation, sources = value_sources(row, field)
            check = dict(index=i, native_field=field, actual_value=deepcopy(value),
                         comparison=_comparison(value, predicate),
                         outcome={True: 'match', False: 'no_match', None: 'undetermined'}[state],
                         reason=_reason(field, state, value, sources), derivation=derivation, value_sources=sources)
            if field == 'known_drug_count' and row.get('known_drug_count_is_lower_bound'):
                check['value_is_lower_bound'] = True
            checks.append(check)
        state = row_selection_state([{'match': True, 'no_match': False}.get(c['outcome']) for c in checks])
        failed = [c['index'] for c in checks if c['outcome'] == 'no_match']
        open_ = [c['index'] for c in checks if c['outcome'] == 'undetermined']
        reason = ('every predicate matched' if state == 'included' else
                  f'predicate(s) {failed} did not match' if state == 'excluded' else
                  f'no predicate failed; predicate(s) {open_} undeterminable')
        audited.append(dict(**_row_identity(row), selection=state, reason=reason, predicates=checks))
    counts = {k: sum(r['selection'] == k for r in audited) for k in ['included', 'excluded', 'undetermined']}
    return dict(method=FILTER_AUDIT_METHOD, step_id=step_id, logic='all (AND)', predicates=predicates,
                input_count=len(rows), included_count=counts['included'], excluded_count=counts['excluded'],
                undetermined_count=counts['undetermined'], input_population=deepcopy(input_population) or {'state': 'not_recorded'},
                scope='Evaluated rows are the retrieved candidate collection; coverage per input_population.',
                rows=audited)


def _ranking_spec(ranking):
    data = ranking if isinstance(ranking, dict) else dict(primary_metric=ranking.primary_metric,
        direction=ranking.direction, secondary_metrics=list(ranking.secondary_metrics))
    return dict(primary_metric=data['primary_metric'], direction=data['direction'],
                secondary_metrics=list(data.get('secondary_metrics') or []))


def ranking_audit(ranked_rows, ranking, *, step_id, input_population=None):
    """Audit of rank_inventory output order: per row sort values + sources and which key separated it from the row above.

    ranked_rows must equal rank_inventory(ranked_rows, ranking) -> ValueError otherwise (saved order tampered).
    """
    spec = _ranking_spec(ranking)
    metrics = [spec['primary_metric'], *spec['secondary_metrics']]
    if [(r['disease_id'], r['target_id']) for r in rank_inventory(ranked_rows, SimpleNamespace(**spec))] != \
            [(r['disease_id'], r['target_id']) for r in ranked_rows]:
        raise ValueError('Saved ranking order differs from rank_inventory recomputation')
    keys = [dict(metric=m, native_field=METRIC_ALIASES.get(m, m), direction=spec['direction']) for m in metrics]
    audited = []; previous = None
    for position, row in enumerate(ranked_rows, start=1):
        values = []
        for key in keys:
            value = row.get(key['native_field'])
            derivation, sources = value_sources(row, key['native_field'])
            values.append(dict(metric=key['metric'], native_field=key['native_field'], value=deepcopy(value),
                               missing=value is None, derivation=derivation, value_sources=sources))
        if previous is None:
            decided_by = 'first_row'
        else:
            differing = [v['metric'] for v, p in zip(values, previous)
                         if v['missing'] != p['missing'] or (not v['missing'] and v['value'] != p['value'])]
            decided_by = differing[0] if differing else 'native_id_tiebreak'
        audited.append(dict(position=position, **_row_identity(row), sort_values=values, decided_by=decided_by,
                            tied_with_previous=decided_by == 'native_id_tiebreak'))
        previous = values
    return dict(method=RANK_AUDIT_METHOD, step_id=step_id, keys=keys, missing_rule=MISSING_RULE, tie_rule=TIE_RULE,
                row_count=len(ranked_rows), input_population=deepcopy(input_population) or {'state': 'not_recorded'},
                scope='Order of retrieved candidates only; position is display order, not a score.', rows=audited)


def _resolve(document, pointer):
    node = document
    for part in pointer.split('/')[1:]:
        part = part.replace('~1', '/').replace('~0', '~')
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def verify_value_sources(audit, calls):
    """Re-read every cited value from the saved call raw_response -> ValueError on any mismatch or dangling pointer.

    Checks: association score at pointer; pocket flag at pointer; drug count = distinct drug.id over the cited rows.
    """
    by_id = {c['call_id']: c for c in calls}
    def read(source):
        call = by_id.get(source['call_id'])
        if call is None or 'raw_response' not in call:
            raise ValueError(f"Cited call {source['call_id']} has no saved raw_response")
        try:
            return _resolve(call['raw_response'], source['json_pointer'])
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise ValueError(f"Dangling pointer {source['call_id']}{source['json_pointer']}") from exc
    checked = 0
    for row in audit['rows']:
        for item in row.get('predicates', row.get('sort_values', [])):
            field, sources = item['native_field'], item['value_sources']
            value = item.get('actual_value', item.get('value'))
            if field == 'overall_association_score' and value is not None:
                if not same_json(read(sources[0]), value):raise ValueError(f"Association score differs at {sources[0]}")
                checked += 1
            elif field in _POCKET_LABELS:
                for s in sources:
                    if not same_json(read(s), s['value']):raise ValueError(f'Pocket flag differs at {s}')
                    checked += 1
            elif field == CANDIDATE_PHASE:
                records = []
                for source in sources:
                    page = read(source)
                    if [record.get('maxClinicalStage') for record in page] != source['stages']:
                        raise ValueError('Candidate stages differ from cited rows')
                    records.extend(page)
                if not same_json(max_candidate_phase(records), value):
                    raise ValueError('Candidate phase differs from cited rows')
                checked += len(sources)
            elif field == 'known_drug_count' and value is not None:
                ids = {r.get('drug', {}).get('id') for s in sources for r in read(s)}
                if len(ids) != value:raise ValueError(f"Drug count {value} differs from cited rows ({len(ids)})")
                checked += 1
    return checked


def verify_audit(saved, recomputed):
    """Type-strict equality of a saved audit with its recomputation -> ValueError when tampered."""
    if not same_json(saved, recomputed):
        raise ValueError(f"Saved {recomputed.get('method')} differs from recomputation")

"""Per-record research-content classification for the Organizer, verified against native text.

Model reads each record's native fields and proposes study type + multi-label evidence types, each label citing
a catalog evidence ID and a verbatim quote. Python checks only traceability: record, native field, record ID,
verbatim text, provenance -> label semantics stay model interpretation. Labels without verified support are
demoted to `undetermined` with a reason code; nothing is inferred from adapter, datasource, IDs or search terms.
Contract `research_content_v1` is the default for `references_v1` preparations;
`query_context[SETTING] = None` keeps the legacy content_types-only organizer runnable (ablation).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from evidence_models import resolve_json_pointer
from evidence_selection import OrganizerSelection

CONTRACT = 'research_content_v1'
SETTING = 'research_classification_contract'
STUDY_TYPES = ('original_research', 'review', 'trial_registration', 'database_record', 'undetermined')
EVIDENCE_TYPES = ('mutation', 'rna', 'protein', 'functional', 'clinical')
# Leaf keys that name a source, channel or locator, never research content: a quote from them would classify
# by source name or identifier. Matched on the nearest dict key of the quoted string leaf.
PROVENANCE_KEYS = frozenset({
    'id', 'source', 'pmid', 'pmcid', 'doi', 'nctId', 'datasourceId', 'datatypeId', 'datasourceName',
    'literature', 'studyId', 'variantId', 'variantRsId', 'targetId', 'diseaseId', 'targetFromSourceId', 'diseaseFromSourceId', 'url', 'source_url', 'journalIssn',
})
UNLABELED_MEANING = 'not_established_from_cited_text; never a negative finding'
VERIFICATION_SCOPE = ('Python verified record, native field, record ID and verbatim quote only; '
                      'label semantics are organizer model interpretation, not efficacy or ranking.')


class QuotedSupport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    evidence_id: str = Field(description='One native catalog evidence ID whose records include this record_index.')
    quote: str = Field(min_length=1, description=(
        'Verbatim contiguous text copied from that field of this record; no paraphrase, translation or ellipsis.'))


class EvidenceTypeLabel(BaseModel):
    model_config = ConfigDict(extra='forbid')
    evidence_type: Literal['mutation', 'rna', 'protein', 'functional', 'clinical']
    support: list[QuotedSupport] = Field(min_length=1)


class ResearchClassification(BaseModel):
    model_config = ConfigDict(extra='forbid')
    record_index: int = Field(description='Index into records.rows of this packet.')
    study_type: Literal['original_research', 'review', 'trial_registration', 'database_record', 'undetermined']
    study_type_support: list[QuotedSupport] = Field(default_factory=list)
    study_type_undetermined_reason: str | None = Field(default=None, description=(
        "Only when study_type is undetermined: what the record's text lacks, in the user's language."))
    evidence_types: list[EvidenceTypeLabel] = Field(default_factory=list)
    evidence_types_undetermined_reason: str | None = Field(default=None, description=(
        "Only when evidence_types is empty: what the record's text lacks, in the user's language."))


class ResearchOrganizerSelection(OrganizerSelection):
    research_classifications: list[ResearchClassification] = Field(default_factory=list)


PROMPT = (
    '\nresearch_classifications: classify records by their actual native content, one item per record_index '
    '(records.rows order). study_type is original_research, review, trial_registration, database_record or '
    'undetermined. evidence_types is a multi-label subset of mutation, rna, protein, functional, clinical. '
    'Every label needs support: an evidence_id of a native catalog unit that contains that record, and quote = '
    'verbatim contiguous text copied from that record field (no paraphrase, translation or ellipsis). '
    'Never classify from the source, database or datasource name, datatype, identifiers, or the search query: '
    'a record retrieved by a mutation query is not thereby mutation evidence. If the text does not state it, use '
    'study_type undetermined or evidence_types [] with a short reason in the user\'s language. An unlisted type '
    'means not established, never absent. This is a content inventory, not efficacy assessment or ranking. '
    'research_classifications stays an array; each evidence_id is one key string. Python verifies every quote '
    'and demotes unsupported labels to undetermined.\n'
)


def configured_contract(preparation) -> str | None:
    """Default on for references_v1; explicit None selects the legacy organizer (ablation)."""
    if preparation.model_input_contract != 'references_v1':
        return None
    value = preparation.query_context.get(SETTING, CONTRACT)
    if value not in (None, CONTRACT):
        raise ValueError(f'Unknown research classification contract: {value}')
    return value


def apply_schema(response_schema: dict, record_count: int) -> None:
    """Bind record_index to this packet and support IDs to the native-only evidence domain."""
    defs = response_schema['$defs']
    defs['ResearchClassification']['properties']['record_index'] = {
        'type': 'integer', 'enum': list(range(record_count)), 'description': 'Index into records.rows of this packet.'}
    # NativeEvidenceId: defined by the references_v1 schema builder (raw_record units only); the wire maps it.
    defs['QuotedSupport']['properties']['evidence_id'] = {
        '$ref': '#/$defs/NativeEvidenceId', 'description': defs['QuotedSupport']['properties']['evidence_id']['description']}


def _normal(text: str) -> str:
    return ' '.join(text.split())


def _escape(key: str) -> str:
    return key.replace('~', '~0').replace('/', '~1')


def _string_leaves(value, pointer='', key=None):
    """(record-relative pointer, nearest dict key, text) for every string leaf."""
    if isinstance(value, str):
        yield pointer, key, value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield from _string_leaves(item, f'{pointer}/{_escape(name)}', name)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _string_leaves(item, f'{pointer}/{index}', key)


def _search_terms(preparation, record) -> list[str]:
    """String arguments of the call that retrieved this record (query text, IDs)."""
    call_id = (record.execution_origin or {}).get('call_id')
    terms = []
    for call in preparation.query_context.get('execution_calls', []):
        if call.get('call_id') == call_id:
            terms.extend(_normal(t).casefold() for _, _, t in _string_leaves(call.get('arguments')) if t.strip())
    return terms


def _unit_leaves(record, unit):
    """String leaves of the unit's native value; a scalar unit keeps its own field name as key."""
    pointer = unit['json_pointer']
    name = next((part.replace('~1', '/').replace('~0', '~')
                 for part in reversed(pointer.split('/')) if part and not part.isdigit()), None)
    return _string_leaves(resolve_json_pointer(record.raw_record, pointer), '', name)


def _eligible_leaves(record, unit) -> list[tuple[str, str]]:
    return [(unit['json_pointer'] + sub, text) for sub, key, text in _unit_leaves(record, unit)
            if key not in PROVENANCE_KEYS and _normal(text)]


def _verify(support: QuotedSupport, index: int, ids: list[str], units: dict, records: dict, preparation):
    """Verified support dict, or (None, reason code)."""
    unit = units.get(support.evidence_id)
    if unit is None:
        raise ValueError(f'Unknown evidence ID in group: {support.evidence_id}')
    snapshot = ids[index]
    if unit['reference_scope'] != 'raw_record' or unit['field_state'] != 'populated':
        return None, 'cited_field_not_populated_native_content'
    if snapshot not in unit['snapshot_ids']:
        return None, 'cited_field_belongs_to_another_record'
    quote = _normal(support.quote)
    if not any(c.isalnum() for c in quote):
        return None, 'quote_has_no_text'
    record = records[snapshot]
    matches = [pointer for pointer, text in _eligible_leaves(record, unit) if quote in _normal(text)]
    if not matches:
        provenance = any(quote in _normal(text) for _, key, text in _unit_leaves(record, unit) if key in PROVENANCE_KEYS)
        return None, 'quote_only_in_source_name_or_identifier' if provenance else 'quote_not_verbatim_in_cited_field'
    if any(quote.casefold() in term for term in _search_terms(preparation, record)):
        return None, 'quote_only_repeats_search_terms'
    origin = (record.execution_origin or {}).get('json_pointer')
    return dict(evidence_id=support.evidence_id, quote=support.quote, field_pointer=unit['json_pointer'],
                quote_pointers=matches,
                **({'origin_quote_pointers': [origin + p for p in matches]} if origin is not None else {})), None


def _reason(code: str, model_text: str | None = None) -> dict:
    return dict(code=code, model_text=model_text)


def _data_source(index: int, record) -> dict[str, Any]:
    origin = record.execution_origin or {}
    source_id = record.raw_record.get('datasourceId')
    if not source_id and record.datasource_id != origin.get('call_id'):
        source_id = record.datasource_id
    return dict(record_index=index, snapshot_id=record.snapshot_id, record_id=record.record_id,
                adapter=record.source, datasource_id=source_id, source_run_id=record.source_run_id,
                source_url=record.source_url, call_id=origin.get('call_id'), origin_pointer=origin.get('json_pointer'))


def _unclassified(index, record, units, ids) -> dict:
    quotable = any(ids[index] in u['snapshot_ids'] and u['reference_scope'] == 'raw_record'
                   and u['field_state'] == 'populated' and _eligible_leaves(record, u) for u in units.values())
    reason = _reason('not_classified_by_model' if quotable else 'no_quotable_native_text_in_packet')
    return dict(data_source=_data_source(index, record),
                study_type=dict(label='undetermined', support=[], undetermined_reason=reason),
                evidence_types=dict(labels=[], undetermined_reason=reason, unlabeled_meaning=UNLABELED_MEANING),
                rejected_model_labels=[], classification_basis='python_default_no_model_label',
                verification_scope=VERIFICATION_SCOPE)


def assemble_research_classifications(items: list[ResearchClassification], preparation, group,
                                      units: dict[str, dict]) -> list[dict]:
    """One entry per group record (context records only when classified); order = records.rows."""
    ids = group.snapshot_ids + group.context_snapshot_ids
    records = {r.snapshot_id: r for r in preparation.source_records}
    by_index = {}
    for item in items:
        if not 0 <= item.record_index < len(ids):
            raise ValueError('Classification record_index is outside this packet')
        if item.record_index in by_index:
            raise ValueError('Duplicate classification for one record')
        if len({label.evidence_type for label in item.evidence_types}) != len(item.evidence_types):
            raise ValueError('Duplicate evidence type in one classification')
        by_index[item.record_index] = item
    output = []
    for index, snapshot in enumerate(ids):
        record = records[snapshot]
        item = by_index.get(index)
        if item is None:
            if snapshot in group.snapshot_ids:
                output.append(_unclassified(index, record, units, ids))
            continue
        rejected = []

        def verified(axis, label, supports):
            kept = []
            for support in supports:
                result, code = _verify(support, index, ids, units, records, preparation)
                if result is None:
                    rejected.append(dict(axis=axis, label=label, evidence_id=support.evidence_id,
                                         quote=support.quote, reason=code))
                else:
                    kept.append(result)
            return kept

        if item.study_type == 'undetermined':
            for support in item.study_type_support:
                rejected.append(dict(axis='study_type', label='undetermined', evidence_id=support.evidence_id,
                                     quote=support.quote, reason='support_given_for_undetermined'))
            study = dict(label='undetermined', support=[],
                         undetermined_reason=_reason('model_reported_undetermined', item.study_type_undetermined_reason))
        else:
            support = verified('study_type', item.study_type, item.study_type_support)
            study = (dict(label=item.study_type, support=support, undetermined_reason=None) if support else
                     dict(label='undetermined', support=[], undetermined_reason=_reason(
                         'model_label_without_support' if not item.study_type_support else 'support_failed_verification',
                         item.study_type_undetermined_reason)))
        labels = []
        for label in item.evidence_types:
            support = verified('evidence_type', label.evidence_type, label.support)
            if support:
                labels.append(dict(evidence_type=label.evidence_type, support=support))
        if labels:
            types_reason = None
        elif item.evidence_types:
            types_reason = _reason('support_failed_verification', item.evidence_types_undetermined_reason)
        else:
            types_reason = _reason('model_reported_undetermined', item.evidence_types_undetermined_reason)
        output.append(dict(data_source=_data_source(index, record), study_type=study,
                           evidence_types=dict(labels=labels, undetermined_reason=types_reason,
                                               unlabeled_meaning=UNLABELED_MEANING),
                           rejected_model_labels=rejected, classification_basis='organizer_model_interpretation',
                           verification_scope=VERIFICATION_SCOPE))
    return output

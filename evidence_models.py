"""Prepared-evidence data models and pure record primitives.

Bottom of the Agent 1 evidence stage: imports no other repository module, so catalog,
coverage, follow-up, material, preparation and verification modules all depend on it
and never on each other for these types.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_QUESTION = "針對查詢的疾病與標的，這組來源提供哪些相關引用與原始觀察？本次還缺哪些原始資料？"


class ModelEvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str
    reference_scope: Literal["raw_record", "collection_metadata"] = "raw_record"
    json_pointer: str = Field(description="RFC 6901 pointer into the chosen reference_scope")


class OrganizedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str
    predicate: str
    statement: str
    qualifications: list[str]
    evidence_refs: list[ModelEvidenceReference] = Field(min_length=1)


class OrganizationReviewFlag(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str
    missing_information: list[str]
    evidence_refs: list[ModelEvidenceReference] = Field(min_length=1)


class OrganizedGroupOutput(BaseModel):
    """Provisional semantic response shape, not an approved scientific taxonomy."""

    model_config = ConfigDict(extra="forbid")
    group_id: str
    claims: list[OrganizedClaim]
    review_flags: list[OrganizationReviewFlag]


class PreparedSourceRecord(BaseModel):
    snapshot_id: str
    source: Literal["open_targets", "clinicaltrials_gov", "chembl", "europe_pmc"]
    record_id: str | None
    source_run_id: str | None = None
    datasource_id: str | None = None
    source_url: str
    retrieved_at: datetime
    raw_record: dict[str, Any]
    execution_origin: dict[str, str] | None = None


class EvidenceGroup(BaseModel):
    group_id: str
    source: str
    datasource_id: str | None
    disease_id: str
    target_id: str
    drug_name_key: str | None
    drug_name_variants: list[str]
    snapshot_ids: list[str]
    context_snapshot_ids: list[str]
    record_count: int
    field_inventory: dict[str, dict[str, int]]
    scalar_value_counts: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)


class PreparedModelInput(BaseModel):
    group_id: str
    messages: list[dict[str, str]]
    serialized_messages_bytes: int
    response_schema: dict[str, Any]
    input_contract: Literal['expanded_v1','references_v1'] = 'expanded_v1'


class EvidencePreparation(BaseModel):
    research_question: str = DEFAULT_QUESTION
    model_input_contract: Literal['expanded_v1','references_v1'] = 'expanded_v1'
    schema_version: Literal["0.1"] = "0.1"
    stage: Literal["ready_for_model"] = "ready_for_model"
    model_invoked: Literal[False] = False
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_run_id: str
    query_context: dict[str, Any]
    source_collections: list[dict[str, Any]]
    source_records: list[PreparedSourceRecord]
    source_field_claims: list[dict[str, Any]]
    collection_review_flags: list[dict[str, Any]]
    supplemental_requests: list[dict[str, Any]]
    groups: list[EvidenceGroup]
    model_inputs: list[PreparedModelInput]
    limitations: list[str]





def parse_organized_group_json(text: str, *, object_pairs_hook=None) -> dict[str, Any]:
    text = text.strip()
    if text.startswith(("```json\n", "```\n")) and text.endswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    elif text.endswith("\n```"):
        text = text[:-4].rstrip()
    payload = json.loads(text, object_pairs_hook=object_pairs_hook)
    if not isinstance(payload, dict):
        raise ValueError("Expected one JSON object")
    return payload


def resolve_json_pointer(record: Any, pointer: str) -> Any:
    """Resolve a source-field reference, including nested arrays and escaped keys."""
    if pointer == "":
        return record
    if not pointer.startswith("/"):
        raise ValueError("JSON Pointer must be empty or start with /")
    value = record
    for token in pointer[1:].split("/"):
        # Reject invalid escapes rather than silently interpreting a wrong path.
        index = 0
        while index < len(token):
            if token[index] == "~":
                if index + 1 == len(token) or token[index + 1] not in "01":
                    raise ValueError("Invalid JSON Pointer escape")
                index += 1
            index += 1
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and key.isascii() and key.isdecimal() and (
            key == "0" or not key.startswith("0")
        ) and int(key) < len(value):
            value = value[int(key)]
        else:
            raise ValueError(f"Source field does not exist: {pointer}")
    return value


def resolve_evidence_reference(
    preparation: EvidencePreparation, ref: ModelEvidenceReference,
) -> Any:
    """Resolve native data or the exact run/datasource metadata of its anchor."""
    matches = [s for s in preparation.source_records if s.snapshot_id == ref.snapshot_id]
    if len(matches) != 1:
        raise ValueError("Reference must identify exactly one source snapshot")
    source = matches[0]
    if ref.reference_scope == "raw_record":
        document = source.raw_record
    else:
        collections = [c for c in preparation.source_collections
                       if c["datasource_id"] == source.datasource_id
                       and source.source_run_id == preparation.source_run_id]
        if len(collections) != 1:
            raise ValueError("Metadata reference needs one matching run/datasource collection")
        document = collections[0]
    return resolve_json_pointer(document, ref.json_pointer)


def validate_organized_group(
    payload: dict[str, Any], preparation: EvidencePreparation, group_id: str,
) -> OrganizedGroupOutput:
    """Check a future response's shape and source links, not scientific entailment."""
    result = OrganizedGroupOutput.model_validate(payload)
    if result.group_id != group_id:
        raise ValueError("Response group_id differs from the requested group")
    group = next((g for g in preparation.groups if g.group_id == group_id), None)
    if group is None:
        raise ValueError("Unknown evidence group")
    allowed = set(group.snapshot_ids + group.context_snapshot_ids)
    for item in [*result.claims, *result.review_flags]:
        for ref in item.evidence_refs:
            if ref.snapshot_id not in allowed:
                raise ValueError("Evidence reference is outside the supplied group/context")
            resolve_evidence_reference(preparation, ref)
    return result


def record_field_inventory(records: list[PreparedSourceRecord], declared: set[str]) -> dict[str, dict[str, int]]:
    fields = declared | {key for record in records for key in record.raw_record}
    result = {}
    for key in sorted(fields):
        counts = dict(populated=0, null=0, empty=0, absent=0)
        for record in records:
            if key not in record.raw_record:
                counts["absent"] += 1
            elif record.raw_record[key] is None:
                counts["null"] += 1
            elif record.raw_record[key] in ("", [], {}):
                counts["empty"] += 1
            else:
                counts["populated"] += 1
        result[key] = counts
    return result


def record_scalar_counts(records: list[PreparedSourceRecord]) -> dict[str, list[dict[str, Any]]]:
    """Count top-level scalar values exactly; do not flatten nested source data."""
    counts: dict[str, dict[str, dict[str, Any]]] = {}
    for record in records:
        for field, value in record.raw_record.items():
            if isinstance(value, (dict, list)):
                continue
            marker = json.dumps(value, ensure_ascii=False)
            values = counts.setdefault(field, {})
            item = values.setdefault(marker, {"value": value, "count": 0})
            item["count"] += 1
    return {field: list(values.values()) for field, values in sorted(counts.items())}


def field_value_state(value):
    if value is None:
        return 'null'
    if value is False:
        return 'false'
    if not isinstance(value, bool) and isinstance(value, (int, float)) and value == 0:
        return 'zero'
    if isinstance(value, str) and not value:
        return 'empty_string'
    if isinstance(value, list) and not value:
        return 'empty_array'
    if isinstance(value, dict) and not value:
        return 'empty_object'
    return 'value'

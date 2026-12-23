"""Encode model choices as a unique-key set; preserve the delivery contract."""

from copy import deepcopy
import json
import re

from evidence_models import parse_organized_group_json


INSTRUCTION = (
    "For this wire response, claims is a set of selected evidence references, encoded as an object: "
    "question_id -> selected evidence_id keys with value true. Include only selected IDs, each once; "
    "do not enumerate unselected IDs or output false. Omission is set nonmembership, not missing source "
    "data or negative evidence. A present question must contain at least one selected ID. "
    "If there is no claim for a question omit that question; any required missing material still belongs "
    "in review_flags under the existing rules. Python reconstructs the same question/evidence/source-form "
    "inventory; native nested observations stay intact. review_flags is question_id -> exact missing_material "
    "text key -> nonempty array of distinct contexts. Each context retains evidence_ids, subject_ref, "
    "followup_request_id and coverage_refs without merging separate pairings. Write each material need "
    "once; collection availability is supplied by Python, not one missing-material statement per evidence ID. "
    "All evidence_ids, coverage_refs and content_types fields are objects of selected keys with value true, "
    "not arrays. coverage_refs may remain null or omitted. Empty claims/review_flags are {}. "
    "content_annotations remains an array of distinct interpretations. Keep exact reason text and all "
    "legitimate contexts; do not paraphrase a repeated material need to enumerate it again. "
    "The allowed keys of each selection object are its listed properties, or else the values of the $defs entry "
    "its description names; "
    "any other key makes the whole response invalid."
)

# Hosted NIM grammar (llguidance) rejects propertyNames and not ("Unimplemented keys"); do not add them back.
# Small fixed vocabularies (content types: 4; coverage options: <=63 per saved Q6 packet) -> each allowed key listed
# under properties + additionalProperties false, so the grammar forbids other keys (2026-12-20 live: E2 as content type).
ENUMERATED_SETS = ('ContentTypeSet', 'CoverageReferenceSet')
# Evidence-ID sets (up to ~1700 IDs, listed x3) -> shape only on the wire; key domain is a plain enum def no grammar
# keyword references, named by the set's description. decode_selected_references checks every set either way.
KEY_DOMAINS = {'ClaimReferenceSet': 'ClaimKey', 'GapReferenceSet': 'GapKey', 'NativeReferenceSet': 'NativeKey'}


def _keys(definitions, definition):
    """Concrete ordered keys of a finite key schema: $ref, enum, allOf + not-enum exclusions, or False (none)."""
    if definition is False:return []
    if '$ref' in definition:return _keys(definitions, definitions[definition['$ref'].split('/')[-1]])
    if 'enum' in definition:return list(definition['enum'])
    if 'allOf' in definition:
        result=_keys(definitions, definition['allOf'][0])
        for part in definition['allOf'][1:]:
            if 'not' in part:result=[k for k in result if k not in part['not']['enum']]
        return result
    raise ValueError('Unknown finite key schema')


def prepare_selection_request(messages, schema):
    """Derive a finite set of possible keys from the authoritative packet catalog."""
    schema = deepcopy(schema)
    messages = deepcopy(messages)
    data = json.loads(messages[1]["content"])
    questions = list(data.get("data", data)["questions"])
    definitions=schema['$defs']
    evidence_ids = definitions["EvidenceId"]["enum"]
    def finite(name,key_schema,minimum=0):
        # Resolve against the source defs before NativeEvidenceId/GapEvidenceId leave the wire.
        keys=_keys(definitions,key_schema);minimum={'minProperties':minimum} if minimum else {}
        if name in ENUMERATED_SETS:
            definitions[name]={'type':'object','properties':{key:{'const':True} for key in keys},'additionalProperties':False,**minimum}
        else:
            domain=KEY_DOMAINS[name]
            definitions[domain]={'$ref':'#/$defs/EvidenceId'} if keys==evidence_ids else {'type':'string','enum':keys}
            definitions[name]={'type':'object','description':'Keys: values of $defs/'+domain+'.',
                'additionalProperties':{'const':True} if keys else False,**minimum}
        return {'$ref':'#/$defs/'+name}
    claim_set=finite('ClaimReferenceSet',{'$ref':'#/$defs/EvidenceId'},1)
    schema["properties"]["claims"] = {
        "type": "object",
        "properties": {question: claim_set for question in questions},
        "additionalProperties": False,
    }
    gap=definitions['OrganizerGap'];props=gap['properties']
    gap_ids=props['evidence_ids']['items']
    props['evidence_ids']=finite('GapReferenceSet',gap_ids)
    if 'coverage_refs' in props:
        coverage=props['coverage_refs']
        options=next(x for x in coverage['anyOf'] if x.get('type')=='array')['items']['enum']
        props['coverage_refs']={'anyOf':[finite('CoverageReferenceSet',{'enum':options}),{'type':'null'}],'default':None}
    for field in ('question_id','missing_material'):props.pop(field)
    gap['required']=[k for k in gap.get('required',[]) if k not in ('question_id','missing_material')]
    schema['properties']['review_flags']={'type':'object','properties':{q:{'type':'object',
        'additionalProperties':{'type':'array','minItems':1,'items':{'$ref':'#/$defs/OrganizerGap'}}} for q in questions},'additionalProperties':False}
    annotation=definitions['OrganizerAnnotation']['properties']
    # Shared finite definitions: one property table per selector namespace.
    native_keys={'$ref':'#/$defs/NativeEvidenceId'} if 'NativeEvidenceId' in definitions else annotation['evidence_ids']['items']
    annotation['evidence_ids']=finite('NativeReferenceSet',native_keys,1)
    annotation['content_types']=finite('ContentTypeSet',annotation['content_types']['items'],1)
    if 'QuotedSupport' in definitions:
        # Research classification: one native key per support item (string, not a set); same domain as annotations.
        support=definitions['QuotedSupport']['properties']['evidence_id']
        definitions['QuotedSupport']['properties']['evidence_id']={'$ref':'#/$defs/NativeKey','description':support.get('description','')}
    # Now carried by NativeKey/GapKey; NativeEvidenceId may hold allOf+not.
    for name in ('NativeEvidenceId','GapEvidenceId'):definitions.pop(name,None)
    prefix, _ =messages[0]["content"].rsplit("\nResponse schema:\n", 1)
    prefix=re.sub(r'\b(claims|review_flags)(\s*[:=]\s*)\[\]',r'\1\2{}',prefix)
    messages[0]["content"] = (prefix + "\n" + INSTRUCTION + "\nResponse schema:\n"
                              + json.dumps(schema, ensure_ascii=False, separators=(",", ":")))
    return messages, schema


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def decode_selected_references(text, schema):
    """Reject duplicate keys before parsing loses them, then restore original links."""
    raw = parse_organized_group_json(text, object_pairs_hook=_unique)
    def selected(value,name,minimum=0):
        # Only enforcement for KEY_DOMAINS sets; ENUMERATED_SETS are also grammar-constrained.
        if name in ENUMERATED_SETS:domain=name+'.properties';allowed=list(schema['$defs'][name]['properties'])
        else:domain=KEY_DOMAINS[name];allowed=_keys(schema['$defs'],schema['$defs'][domain])
        if not isinstance(value,dict):raise ValueError(f'Invalid finite selection: {name} must be an object')
        unknown=[key for key in value if key not in allowed]
        if unknown:raise ValueError(f'Invalid finite selection: {name} keys outside {domain}: {unknown}')
        if len(value)<minimum:raise ValueError(f'Invalid finite selection: {name} needs at least {minimum} key(s)')
        if any(v is not True for v in value.values()):raise ValueError(f'Invalid finite selection: {name} values must be true')
        return [key for key in allowed if key in value]
    if not isinstance(raw,dict) or 'review_flags' not in raw:raise ValueError('Required review_flags missing')
    flags=raw['review_flags']
    if not isinstance(flags,dict) or not set(flags)<=set(schema['properties']['review_flags']['properties']):raise ValueError('Invalid gap question map')
    gaps=[]
    for question,reasons in flags.items():
        if not isinstance(reasons,dict):raise ValueError('Gap reasons must be an object')
        for reason,contexts in reasons.items():
            if not reason or not isinstance(contexts,list) or not contexts:raise ValueError('Gap requires exact reason and nonempty contexts')
            seen=set()
            for context in contexts:
                if not isinstance(context,dict) or 'question_id' in context or 'missing_material' in context:raise ValueError('Invalid gap context')
                gap=deepcopy(context)
                gap['evidence_ids']=selected(gap.get('evidence_ids'),'GapReferenceSet')
                if gap.get('coverage_refs') is not None:
                    if 'CoverageReferenceSet' not in schema['$defs']:raise ValueError('Coverage selections unavailable')
                    gap['coverage_refs']=selected(gap['coverage_refs'],'CoverageReferenceSet')
                canonical={**gap,'subject_ref':gap.get('subject_ref'),'followup_request_id':gap.get('followup_request_id'),'coverage_refs':gap.get('coverage_refs')}
                marker=json.dumps(canonical,sort_keys=True,ensure_ascii=False)
                if marker in seen:raise ValueError('Duplicate gap context')
                seen.add(marker);gaps.append(dict(gap,question_id=question,missing_material=reason))
    annotations=deepcopy(raw.get('content_annotations',[]))
    if not isinstance(annotations,list):raise ValueError('Annotations must be an array')
    seen_annotations=set()
    for annotation in annotations:
        if not isinstance(annotation,dict):raise ValueError('Annotation must be an object')
        annotation['evidence_ids']=selected(annotation.get('evidence_ids'),'NativeReferenceSet',1)
        annotation['content_types']=selected(annotation.get('content_types'),'ContentTypeSet',1)
        marker=json.dumps(annotation,sort_keys=True,ensure_ascii=False)
        if marker in seen_annotations:raise ValueError('Duplicate annotation')
        seen_annotations.add(marker)
    if not isinstance(raw.get("claims"), dict):
        raise ValueError("claims must be the selected-reference set")
    expected = schema["properties"]["claims"]["properties"]
    if not set(raw["claims"]) <= set(expected):
        raise ValueError("Unknown question selection key")
    claims = []
    for question in expected:
        if question in raw["claims"]:
            claims.append({"question_id": question,
                           "evidence_ids": selected(raw["claims"][question], 'ClaimReferenceSet', 1)})
    return {**raw, "claims": claims,'review_flags':gaps,'content_annotations':annotations}

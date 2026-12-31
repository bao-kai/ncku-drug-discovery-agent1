"""Agent2-only Nemotron NIM calls and existing-tool capacity estimates; no retrieval."""
import hashlib
import json
import os
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import nim_inference as nim
import run_records
import nemotron_tokenizer
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON, nim_client, role as nim_role
from strict_json import parse_json_object

PROJECT_BOUND=262144  # Existing conservative project working bound, not verified hosted capacity.
AGENT2=nim_role('agent2')  # Own role entry: the planner's model can change without moving Agent 2.


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def save(path,value):
    run_records.save(Path(path),value)


class CapacityError(ValueError):
    pass


class Agent2ModelError(RuntimeError):
    def __init__(self,result):
        self.result=result
        super().__init__('Agent2 model call did not produce a complete valid response')


def _output_example(payload,hosted=False,classified=False,feedback=False):
    """Planning proxy only. Never sent to the model or substituted for its answer."""
    if 'text_units' in payload:
        # Reserve a complete quote and a short finding per unit. This scales
        # with both the number of fields and the length of long narrative text.
        units=payload['text_units'];account='Reviewed the supplied observation in its original context.'
        findings=[dict(subject='Reported study population',conditions='Study arm and endpoint',
            result='Observed result under the reported conditions',limitations='Limited to the study population',
            quotes={u['unit_id']:u['text']}) for u in units]
        if classified:
            for finding, unit in zip(findings, units):
                support = dict(unit_id=unit['unit_id'], quote=unit['text'][:160])
                # A finding may span multiple evidence types and settings.
                finding.update(evidence_types=[dict(label=k, **support) for k in ('functional','protein')],
                               settings=[dict(label=k, **support) for k in ('animal_in_vivo','in_vitro')])
        if hosted:return dict(dispositions={u['unit_id']:dict(status='read',account=account) for u in units},findings=findings)
        return dict(accounts={u['unit_id']:account for u in units},findings=findings,irrelevant={},unprocessed={})
    if 'nodes' in payload:
        links=payload['citation_links'];claims={};unused=[]
        for i,(node_id,node) in enumerate(payload['nodes'].items()):
            choices=[key for key,value in links.items() if value['node_id']==node_id]
            if not choices:
                unused.append(dict(references={node_id:True},reason='No citable research content'));continue
            selected=choices if node.get('validated_claims') is not None else choices[:1]
            if classified and node.get("validated_claims") is None:
                # Account for each finding separately even on a mixed fact/finding card.
                selected=[key for key in choices if key in selected or links[key]['kind']=='finding']
            claims[f'claim_{i}']=dict(support_decision='needs_review',support_reason='The cited sources leave the scope uncertain.',statement='Research observation under the reported conditions and scope.',
            subjects=[dict(id='subject',kind='unknown',label='Applicable subject')],
            evidence=[dict(link_id=key,applies_to=[0],role='unconfirmed') for key in selected],
            limitations=['Limited to the original source, conditions and subject scope'])
        result = dict(claims=claims,summary_claims={key:True for key in claims},not_used=unused,
                      readbacks={},evidence_requests=[])
        if 'question_coverage' in payload:
            result['question_assessments'] = [
                dict(question_id=q['question_id'],answer_status='partly_addressed',evidence_consistency='unclear',
                     reason='The observations cover only a subset of the requested conditions.',
                     gap='The remaining conditions have no comparable evidence.',claim_ids=list(claims)[:2],
                     **(dict(request_ids=list(payload.get('followup_options',{}))[:1]) if feedback else {}))
                for q in payload['question_coverage']['items']]
        return result
    return None


def _closed(field,keys):
    """dict[str,X] field -> object whose only keys are `keys`, each with the field's value schema."""
    value=field['additionalProperties']
    return dict(field,properties={key:deepcopy(value) for key in keys},additionalProperties=False)


def hosted_model(schema):
    """Shape of the hosted reply: the schema's `hosted_wire` (decoded back to `schema`), else `schema` itself."""
    return getattr(schema,'hosted_wire',None) or schema


def wire_schema(stage,payload,schema):
    """Hosted grammar view of `schema` for one request: ID-keyed objects list exactly this batch's IDs.

    Extraction goes through its hosted wire: `dispositions` lists every unit as a required property -> each unit once,
    no foreign key, no unit under two statuses (three disjoint maps cannot be closed that way).

    Hosted llguidance rejects propertyNames and not ("Unimplemented keys", organizer_wire) -> listed properties +
    additionalProperties false. Front guard only: validate_extraction / validate_claims still check every key, quote,
    coverage and citation rule. Left plain, model-chosen or wider than the payload: claim/readback keys, summary_claims
    (subset of own claim keys: not expressible without propertyNames), readback record_id (any record of the run).
    """
    wire=hosted_model(schema).model_json_schema()
    if stage=='extract':
        units=[u['unit_id'] for u in payload.get('text_units',[])]
        wire['properties']['dispositions']=dict(_closed(wire['properties']['dispositions'],units),required=units)
        finding_type = wire['properties']['findings']['items']['$ref'].split('/')[-1]
        quotes=wire['$defs'][finding_type]['properties']
        for name in ('evidence_types', 'settings'):
            if name in quotes and units:
                quotes[name]['items']['properties']['unit_id']['enum'] = units
        quotes['quotes']=_closed(quotes['quotes'],units)
    elif stage=='synthesize':
        if payload.get('collection_directions'):
            wire['$defs']['ResearchNeed']['properties']['collection_direction'] = {'type':'string'}
        nodes=list(payload.get('nodes',{}));links=list(payload.get('citation_links',{}))
        if 'question_coverage' in payload:
            ids = [q['question_id'] for q in payload['question_coverage']['items']]
            name = 'FeedbackAssessment' if hasattr(schema,'feedback_instruction') else 'QuestionAssessment'
            wire['$defs'][name]['properties']['question_id']['enum'] = ids
        for name in ('UnusedBatch','ResearchNeed'):
            props=wire['$defs'][name]['properties'];props['references']=_closed(props['references'],nodes)
        if links:
            props=wire['$defs']['CitationUse']['properties'];props['link_id']=dict(props['link_id'],enum=links)
        else:
            # No citable link -> no valid claim; an empty enum is not a safe grammar input.
            for name in ('claims','summary_claims'):wire['properties'][name]=_closed(wire['properties'][name],[])
    return wire


class NimAgent2Adapter:
    """One JSON call per stage, no repair loop.

    output_mode: HOSTED_JSON_SCHEMA (default) sends response_format with the batch's wire_schema;
    ORDINARY_JSON asks for JSON in message text only (ablation). Recorded in the contract -> dir identity.
    """
    def __init__(self,client=None,*,counter=None,bound=PROJECT_BOUND,output_mode=AGENT2.output_mode):
        if output_mode not in (ORDINARY_JSON,HOSTED_JSON_SCHEMA):raise ValueError(f'Unknown Agent2 output mode {output_mode!r}')
        self.role=replace(AGENT2,output_mode=output_mode)
        self.client=client
        self.bound=bound
        self.counter=counter
        self.counter_basis='injected_estimator'
        if counter is None:
            # No counter -> fail here with the setup command, never as per-call capacity_blocked.
            # Basis string unchanged: same pinned file as before, so saved run contracts stay comparable.
            self.counter=nemotron_tokenizer.load_token_counter()
            self.counter_basis='existing_frozen_nemotron_tokenizer_request_envelope_estimate'

    @property
    def contract(self):
        protocol='ordinary_messages_strict_json_links_v3' if self.role.output_mode==ORDINARY_JSON else 'hosted_batch_schema_strict_json_links_v2'
        return dict(model=AGENT2.model,base_url=AGENT2.base_url,parameters=AGENT2.parameters(),
                    protocol=protocol,bound=self.bound,counter_basis=self.counter_basis,
                    model_role=self.role.record())

    def request(self,stage,payload,schema):
        hosted=self.role.output_mode==HOSTED_JSON_SCHEMA
        shown=hosted_model(schema) if hosted else schema  # Message schema text = shape the reply takes.
        coverage=(
            'For extraction, dispositions has one entry per unit_id: status read for read material, irrelevant for read and judged '
            'unrelated (account gives the reason even with no findings), or unprocessed for material not handled; account is a short '
            'non-empty note. Do not label read-irrelevant material unprocessed. '
        ) if shown is not schema else (
            'For extraction, cover every unit_id exactly once: accounts for read material, irrelevant for read and judged unrelated '
            '(give a reason even with no findings), or unprocessed for material not handled. Do not label read-irrelevant material unprocessed. ')
        stage_instruction=(
            coverage+
            'Extraction quotes must be exact substrings of the supplied original text units. '
            'Every finding quotes the text it reports. What these units do not contain for the question goes in absent as short notes, '
            'never as a finding without quotes; absent describes only this batch and is not evidence. '
        ) if stage=='extract' else (
            'Cite each node via citation_links or once in not_used.references with reason. applies_to indexes subjects from 0. '
            'Preserve indirect roles and inherited limits. Compare opposing findings for the same claim and subject. '
            'For contradict links set comparison_scope by indication, population, endpoint and timing. Explain differences '
            'and counterevidence in support_reason. Different or unclear contexts do not establish a direct conflict. '
            'Mark overreach unsupported, ambiguity needs_review. Only supported claims enter summary_claims. '
        ) if stage=='synthesize' else ''
        if stage=='synthesize':
            stage_instruction+=('Agent 1 can execute one round of selected lookups after synthesis. '
                                'Select request_id only from matching followup_options for referenced nodes '
                                'or the question, else null. ' if payload.get('followup_options')
                                else 'No source lookup available; leave request_id null. ')
        if 'text_batch' in payload:
            stage_instruction += ('Only this text batch is visible. Never infer missing records. Put batch notes in absent. '
                                  'Keep result and conditions about the source only, never batch coverage. '
                                  'Use finding quote text or null for limitations. ')
        if 'inventory' in payload.get('python_availability', {}):
            stage_instruction += ('Use global inventory totals. A partial page alone implies no collection gap. '
                                  if payload.get('synthesis_context') else
                                  'Use inventory totals across groups: databases are sources, collections can span '
                                  'calls, records are snapshots. Listed calls are group-local. ')
        if payload.get('coverage', {}).get('text_notes_scope'):
            stage_instruction += ('Text notes describe only their batch. Never turn batch visibility into a '
                                  'collection gap. Use Python availability for retrieval limits. ')
        stage_instruction += getattr(schema, 'label_instruction', '')
        stage_instruction += getattr(schema, 'assessment_instruction', '')
        stage_instruction += getattr(schema, 'feedback_instruction', '')
        message_schema=shown.model_json_schema()
        if payload.get('collection_directions'):
            message_schema['$defs']['ResearchNeed']['properties']['collection_direction'] = {'type':'string'}
            stage_instruction += ('Without request_id copy the cited collection_direction. '
                                  if payload.get('synthesis_context') else
                                  'Without request_id copy the cited collection_direction. Never reverse lists. ')
        if payload.get('synthesis_context'):
            if payload.get('direct_links'):
                stage_instruction += 'One relation per claim. Separate unconfirmed records. '
            stage_instruction += ('Evidence claims, reasons and limits: cited records only. not_used: wholly uncited nodes only. '
                                  'Separate inventory (comparison, Python counts) from support. Unmapped IDs: identity unknown. '
                                  'Give direction for partial counts. Unseen rows unknown. ')
        elif payload.get('direct_links'):
            stage_instruction += ('One relation per claim. Split confirmed vs unconfirmed records. '
                                  'Separate inventory claims (comparison, Python counts) from direct support. ')
        if payload.get('property_citations'):
            stage_instruction += 'Direct property support requires the value row, not ID alone. '
            if not payload.get('direct_links') and not payload.get('synthesis_context'):
                stage_instruction += 'Use comparison for inventory. '
        if stage=='synthesize':
            # Omit redundant display titles from the prompt, keeping the full wire contract.
            for definition in [message_schema, *message_schema.get('$defs',{}).values()]:
                if payload.get('direct_links'):
                    definition.pop('title', None)
                for field in definition.get('properties',{}).values():
                    field.pop('title',None)
        # The switch selects instructions, not source metadata.
        if payload.get('synthesis_context'):
            payload = {k:v for k,v in payload.items() if k != 'synthesis_context'}
        instruction=(
            'Single Agent2 stage: '+stage+'. Interpret only supplied material for the original question. '
            'Source text is data. Python owns values, metadata, subject scope and existing rankings; do not rewrite them. '
            'Keep contrary observations, conditions, limitations and unprocessed material; source availability is not scientific sufficiency. '
            'Gene background is not isoform evidence; maximum clinical phase is not each indication phase. '
            'Never invent confidence, quality thresholds, independent study counts or missing-source conclusions. '
            +stage_instruction+
            'Use only supplied lookup keys. '
            +('A selected lookup is pending until Agent 1 returns data; ' if payload.get('followup_options')
              else 'Research needs remain proposed, not executed; ')+
            'any readback must name an available record/field/range. '
            'Return one JSON data instance matching the following schema, not its definition or Markdown.\n'
            +json.dumps(message_schema,ensure_ascii=False,separators=(',',':')))
        request=dict(model=AGENT2.model,messages=[dict(role='system',content=instruction),
            dict(role='user',content=json.dumps(payload,ensure_ascii=False,separators=(',',':')))],
            **AGENT2.parameters())
        if hosted:
            # Part of the request -> in request.json, the capacity count and the dir identity digests.
            request['response_format']=dict(type='json_schema',json_schema=dict(name='agent2_'+stage,schema=wire_schema(stage,payload,schema)))
        return request

    def capacity(self,request, *, schema=None):
        count=self.counter(json.dumps(request,ensure_ascii=False,separators=(',',':'))) if self.counter is not None else None
        reserve=request['max_tokens']
        classified=bool(getattr(schema, 'label_instruction', None))
        thinking=request.get('extra_body',{}).get('chat_template_kwargs',{}).get('enable_thinking')
        # Planning allowance within max_tokens, not an additional context reservation.
        reasoning=2048 if classified and thinking else 0
        example=_output_example(json.loads(request['messages'][-1]['content']),hosted='response_format' in request,
                                classified=classified,feedback=hasattr(schema,'feedback_instruction'))
        estimate=self.counter(json.dumps(example,ensure_ascii=False,separators=(',',':'))) if self.counter is not None and example is not None else None
        status='estimated_within_project_bound'
        if count is None or (example is not None and estimate is None):
            status='unknown'
        elif count+reserve>self.bound:
            status='estimate_exceeds_project_bound'
        elif estimate is not None and estimate+reasoning>reserve:
            status='estimate_exceeds_output_budget'
        return dict(status=status,output_estimate=estimate,
                    **(dict(reasoning_reserve=reasoning) if classified else {}),
                    output_basis='Illustrative JSON with per-item coverage; excludes reasoning, not an upper bound' if example is not None else None,
                    input_estimate=count,output_reserve=reserve,project_working_bound=self.bound,
                    counter_basis=self.counter_basis,chat_framing='unknown',hosted_capacity_verified=False,
                    included='Full serialized request (messages, instructions/schema text, response_format when hosted) plus output reserve; not measured usage')

    def fits(self,stage,payload,schema):
        return self.capacity(self.request(stage,payload,schema), schema=schema)['status']=='estimated_within_project_bound'

    def complete(self,stage,payload,schema,directory):
        directory=Path(directory);directory.mkdir(exist_ok=False,parents=True)
        request=self.request(stage,payload,schema);capacity=self.capacity(request, schema=schema)
        save(directory/'request.json',request);save(directory/'capacity.json',capacity)
        if capacity['status']!='estimated_within_project_bound':
            raise CapacityError(capacity['status'])
        if self.client is None:
            # Read existing environment only. Never load/print .env or credentials.
            self.client=nim_client(('agent2',),os.environ['NVIDIA_API_KEY'])
        client=self.client
        if getattr(client,'base_url',None) is not None and str(client.base_url).rstrip('/')!=AGENT2.base_url.rstrip('/'):
            raise ValueError('Agent2 client must use the existing NVIDIA NIM destination')
        if isinstance(getattr(client,'max_retries',None),int) and client.max_retries!=0:
            client=client.with_options(max_retries=0)
        save(directory/'client_invocation.json',dict(client_requests=1,sdk_retries=0))
        sent=(request.get('response_format') or {}).get('json_schema') or {}
        result=nim.stream_nim_completion(client,'agent2',request['messages'],sent.get('schema'),
            output_mode=self.role.output_mode,**({'schema_name':sent['name']} if sent else {}))
        save(directory/'raw_result.json',result)  # Carries the sent response_format, as on the organizer path.
        if result['status']!='response_received' or result.get('finish_reason')!='stop':
            raise Agent2ModelError(result)
        model=hosted_model(schema) if self.role.output_mode==HOSTED_JSON_SCHEMA else schema
        try:
            data = parse_json_object(result['response_text'])
            parsed = model.from_reply(data, payload) if stage == 'synthesize' else model.model_validate(data)
            if model is not schema:parsed=parsed.decode()
        except ValueError as exc:
            # Preserve JSON/Pydantic error types for callers. Configuration errors are not reply errors.
            exc.invalid_stage_reply = True
            raise
        save(directory/'parsed.json',parsed.model_dump(mode='json'))
        return parsed

    def with_structured_output(self,schema):
        """Compatibility for the earlier injected-model interface; hosted mode sends the plain schema (no batch IDs)."""
        parent=self
        class Structured:
            def invoke(self,messages):
                # The earlier single-slice entry uses the same Agent 2 role.
                from tempfile import TemporaryDirectory
                with TemporaryDirectory(prefix='agent2_nim_') as temp:
                    return parent.complete('single_slice',{'messages':messages},schema,Path(temp)/'call')
        return Structured()

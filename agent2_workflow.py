"""A single Agent2: complete material ledger, extraction and bounded hierarchical synthesis."""
from copy import deepcopy
from pathlib import Path
import json
import re

from agent2_nim import NimAgent2Adapter,CapacityError,Agent2ModelError,digest,save
from agent2_evidence import (CLASSIFICATION_CONTRACT, LABEL_VOCABULARIES, ClassifiedExtraction,
    ClassifiedSynthesis, Extraction, Synthesis, compact_labels, native_card, source_links,
    validate_extraction, exact_findings, fact_index, fact_items)
from evidence_models import resolve_json_pointer
from run_records import error_record
from schemas import Agent2RequestDraft,EvidenceRequest
from stage_artifacts import Agent2Report,save_agent2_report
from agent2_scope import directed_collections, LINK_CONTRACT, record_links, withheld_reason, PROPERTY_PATHS, collection_directions, SUBJECT_CONTRACT, subject_basis, QUESTION_CONTRACT, question_report, request_links, scope_catalog,validate_claims,citation_links,validate_assessments
from agent2_evidence import AssessedSynthesis, AssessedClassifiedSynthesis, FeedbackSynthesis, ClassifiedFeedbackSynthesis
from agent2_material import analysis_context


MAX_CONSECUTIVE_LOCAL_FAILURES = 3


def quoted_limitation(text, limit):
    words = limit.split()
    if not words:
        return False
    phrase = r'\s+'.join(map(re.escape, words))
    return re.search(r'(?<!\w)' + phrase + r'(?!\w)', text) is not None


class Agent2EvidenceWorkflow:
    """One model, staged local processing. No source tools, voting, repair or free recursion."""
    def __init__(self,adapter=None, *, research_classification=False, question_coverage=False, question_feedback=False, subject_grounding=True,
                 material_inventory=True, batch_scope=True, field_checks=True, direction_checks=True, link_checks=True, synthesis_context=True):
        self.synthesis_context = synthesis_context
        self.field_checks = field_checks
        self.direction_checks = direction_checks
        self.material_inventory = material_inventory
        self.batch_scope = batch_scope
        self.subject_grounding = subject_grounding
        self.link_checks = subject_grounding and link_checks
        self.question_feedback = question_feedback
        self.question_coverage = question_coverage or question_feedback
        self.research_classification = research_classification
        self.extraction_schema = ClassifiedExtraction if research_classification else Extraction
        self.synthesis_schema = ClassifiedSynthesis if research_classification else Synthesis
        self.adapter=adapter or NimAgent2Adapter()

    def run_saved(self,summary_path,output_dir,**scope):
        from agent2_material import Agent2MaterialReader
        from evidence_feedback import finish_feedback
        reader=Agent2MaterialReader(summary_path)
        report=self.run(reader,output_dir,**scope)
        if scope or not report['evidence_requests'] or report['status']!='completed_selected_scope':
            return report
        return finish_feedback(self,reader,report)

    def _payload(self,**data):
        return dict(question=self.view['original_question'],scope=self.view['scope'],
            question_context={k:self.context.get(k) for k in ('human_confirmed_context','research_clarification')},
            subject_catalog=getattr(self,'subject_catalog',{}),
            workflow_status=self.view['material_status'],identity_context=self.identities,**data)

    def _call(self,stage,payload,schema):
        if self.halted:raise RuntimeError('Earlier model stage failed; no further model calls')
        row=dict(stage=stage,number=len(self.calls)+1,status='planned',input_hash=digest(payload),
                 capacity=self.adapter.capacity(self.adapter.request(stage,payload,schema), schema=schema))
        self.calls.append(row);folder=self.run_dir/'model_calls'/f'{len(self.calls):05d}_{stage}'
        row['artifact']=str(folder)
        if row['capacity']['status']!='estimated_within_project_bound':
            row['status']='capacity_blocked';raise CapacityError(row['capacity']['status'])
        row['status']='attempted'
        try:
            response=self.adapter.complete(stage,payload,schema,folder)
            if stage == 'synthesize' and response._rejected_requests:
                row['rejected_requests'] = response._rejected_requests
            if stage == 'synthesize' and response._rejected_summary_claims:
                row['rejected_summary_claims'] = response._rejected_summary_claims
            row['status']='response_parsed'
            return response
        except Exception as exc:
            row.update(status='failed',error=error_record(exc))
            truncated = (isinstance(exc, Agent2ModelError) and exc.result.get('status') == 'incomplete_response'
                         and exc.result.get('finish_reason') == 'length')
            self.halted = not (stage == 'extract' and (truncated or getattr(exc, 'invalid_stage_reply', False)))
            raise
        finally:
            save(self.run_dir/'model_calls.json',self.calls)

    def _text_payload(self,units):
        owners={u['record_id'] for u in units}
        payload = self._payload(records={rid:dict(kind=self.cards[rid]['kind'],source=self.cards[rid]['source'],
            anchors=self.cards[rid]['anchors']) for rid in sorted(owners)},text_units=units)
        if self.batch_scope:
            payload.pop('workflow_status')
            payload['text_batch'] = dict(record_count=len(owners), unit_count=len(units))
        return payload

    def _unit(self,text,start,end):
        return dict(record_id=text['record_id'],field_path=text['field_path'],start=start,end=end,
                    text=text['text'][start:end],unit_id=f"T{text['field_number']}_{start}")

    def _text_groups(self,record_id,texts):
        # Run-local field number plus original offset. Trial cuts in the
        # binary search keep the same ID. text_plan.json holds the mapping.
        texts=[dict(t,field_number=i) for i,t in enumerate(texts,self.next_field)]
        self.next_field+=len(texts)
        whole=[self._unit(t,0,len(t['text'])) for t in texts]
        if self.adapter.fits('extract',self._text_payload(whole),self.extraction_schema):return [whole]
        units=[]
        for text in texts:
            full=self._unit(text,0,len(text['text']))
            if self.adapter.fits('extract',self._text_payload([full]),self.extraction_schema):units.append(full);continue
            start=0
            while start<len(text['text']):
                lo,hi,best=start+1,len(text['text']),None
                while lo<=hi:
                    mid=(lo+hi)//2;candidate=self._unit(text,start,mid)
                    if self.adapter.fits('extract',self._text_payload([candidate]),self.extraction_schema):best=mid;lo=mid+1
                    else:hi=mid-1
                if best is None:raise CapacityError('Even one original text character plus scope/instructions cannot fit; no truncation')
                units.append(self._unit(text,start,best))
                if best==len(text['text']):break
                start=best-min(64,(best-start)//8)  # Strict progress, original offsets and overlap retained.
        return self._pack(units,lambda group:self._text_payload(group),self.extraction_schema,'extract')

    def _pack(self,items,payload,schema,stage):
        groups=[];start=0
        while start<len(items):
            if not self.adapter.fits(stage,payload(items[start:start+1]),schema):
                raise CapacityError('One complete positioned entry cannot fit; retained locally, not trimmed')
            # Grow from a known fitting entry, rather than repeatedly tokenizing
            # half of a very large ledger for every small bounded batch.
            best=start+1;probe=best+1
            while probe<=len(items) and self.adapter.fits(stage,payload(items[start:probe]),schema):
                best=probe
                if best==len(items):break
                probe=min(len(items),start+2*(best-start))
            low,high=best+1,min(probe-1,len(items))
            while low<=high:
                end=(low+high)//2
                if self.adapter.fits(stage,payload(items[start:end]),schema):best=end;low=end+1
                else:high=end-1
            groups.append(items[start:best]);start=best
        return groups

    def _node_payload(self,nodes):
        calls={self.view['references'].get(self.record_map.get(r,''),{}).get('call_id') for n in nodes for r in n['record_ids']}
        from evidence_feedback import batch_options
        payload = self._payload(followup_options=batch_options(self.lookups,nodes),nodes={n['id']:self._model_node(n) for n in nodes},
            citation_links=citation_links(nodes),python_availability=dict(
            plan_status=self.context.get('plan_material_status',[]),
            **({'plan_lookup_gaps': self.context['plan_lookup_gaps']} if 'plan_lookup_gaps' in self.context else {}),
            collections=[c for c in self.synthesis_collections if c.get('datasource_id') in calls],
            note='Python availability/Plan metadata, not research evidence requiring an assessment'),coverage=dict(
            selected_records=len(self.ledger),full_ledger_records=self.view['material_status'].get('full_ledger_record_count'),
            unprocessed_records=[r for r,s in self.ledger.items() if s['extraction'] not in ('completed','not_required','reused')],
            scope_note='Read/assessment coverage is mechanical, not evidence sufficiency, study independence or biomedical approval'))

        if self.direction_checks:
            directions = collection_directions(nodes, self.direction_refs)
            if directions:
                payload['collection_directions'] = directions
        if self.synthesis_context:
            payload['coverage']['scope_note'] = 'Coverage alone proves no claim.'
            payload['python_availability']['note'] = 'Metadata only.'
        elif self.link_checks or 'collection_directions' in payload:
            payload['coverage']['scope_note'] = 'Coverage is not study count or scientific support.'
            payload['python_availability']['note'] = 'Metadata only, not evidence.'
        if self.link_checks:
            payload['direct_links'] = True
        if self.synthesis_context:
            payload['synthesis_context'] = True
        if self.field_checks and any(n.get('kind') in PROPERTY_PATHS for n in nodes):
            payload['property_citations'] = True
        if 'inventory' in self.context:
            # Avoid repeating counts in three places on every hierarchical request.
            payload['python_availability']['inventory'] = {
                k:v for k,v in self.context['inventory'].items() if k != 'by_database'}
            payload['coverage'].pop('selected_records')
            payload['coverage'].pop('full_ledger_records')
            payload['workflow_status'] = {k:v for k,v in payload['workflow_status'].items()
                                          if k != 'selected_record_count'}
        if self.batch_scope and any(n.get('text_dispositions') for n in nodes):
            payload['coverage']['text_notes_scope'] = 'extraction_batch_only'
        return payload

    def _model_node(self,node):
        view={k:v for k,v in node.items() if k not in ('result','reference','retained','validated_claims','question_review')}
        if self.batch_scope and node.get('text_dispositions'):
            view['text_dispositions'] = {key: {k:v for k,v in state.items() if k != 'reason'}
                                         for key,state in node['text_dispositions'].items()}
        if any('text_finding' in item for item in node.get('items', [])):
            view['items'] = deepcopy(node['items'])
            for item in view['items']:
                finding = item.get('text_finding')
                if not finding:
                    continue
                if item.get('subject_basis') == 'unconfirmed':
                    finding['subject'] = None
                # Retain the original annotation on disk. Only quoted limitations are source evidence.
                limit = finding.get('limitations')
                if self.batch_scope and limit and not any(quoted_limitation(s['quote'], limit) for s in finding['spans']):
                    finding['limitations'] = None
        def claim_view(claim):
            omit = {'evidence'}
            if self.link_checks and claim.get('ungrounded_subjects'):
                omit.add('support_reason')
            item = {k:deepcopy(v) for k,v in claim.items() if k not in omit}|dict(evidence=[
                {k:deepcopy(v) for k,v in use.items() if k not in ('citation','source_entities')} for use in claim['evidence']])
            if self.link_checks:
                for prior in item.get('inherited_qualifications', []):
                    if 'support_reason' in prior:
                        original = self.graph[prior['reference_id']]['validated_claims'][prior['claim_id']]
                        if original.get('ungrounded_subjects'):
                            del prior['support_reason']
            return item
        if 'validated_claims' in node:view['validated_claims']={k:claim_view(v) for k,v in node['validated_claims'].items()}
        if 'retained' in node:
            # In the prompt only, point repeated checks at their exact node-local originals.
            checks = {}
            if self.research_classification and any(loc['node_id'] != node['id'] for loc in node['retained']):
                for key, claim in view['validated_claims'].items():
                    token = key.replace('~','~0').replace('/','~1')
                    for i, use in enumerate(claim['evidence']):
                        for j, check in enumerate(use['scope_checks']):
                            checks[digest(check)] = f'/validated_claims/{token}/evidence/{i}/scope_checks/{j}'
            view['retained']=[]
            for locator in node['retained']:
                item=deepcopy(locator)
                if locator['node_id']!=node['id']:
                    claim=self.graph[locator['node_id']]['validated_claims'][locator['claim_id']]
                    item.update(statement=claim['statement'],subjects=claim['subjects'],limitations=claim['limitations'],
                        roles=sorted({e['role'] for e in claim['evidence']}),
                        scope_checks=[c for e in claim['evidence'] for c in e['scope_checks']])
                    if checks:
                        item['scope_checks'] = [
                            {'same_scope_check_in_this_node': checks[key]} if (key := digest(c)) in checks else c
                            for c in item['scope_checks']]
                    if claim.get('opposing_evidence'):
                        if not (self.link_checks and claim.get('ungrounded_subjects')):
                            item['support_reason'] = claim['support_reason']
                        item.update(support_decision=claim['support_decision'],
                                    comparison_scopes=[e['comparison_scope'] for e in claim['evidence'] if e['role']=='contradict'])
                view['retained'].append(item)
        return view

    def _card_nodes(self,card):
        rid=card['record_id'];base=dict(card_id=rid,kind=card['kind'],source=card['source'],anchors=card['anchors'],
            source_entities=self.record_subjects.get(rid,[]),reference=card['reference'],
            text_dispositions=card.get('text_dispositions',{}),
            unclassified_text_fields=card.get('unclassified_text_fields',[]),
            record_ids=[rid],extraction_status=card['text_status'],part_scope='Same original record; parts are not independent studies')
        if 'study_classification' in card:
            base['study_types'] = card['study_classification']['study_types']
        parts = fact_items(card)
        for index, finding in enumerate(card['findings']):
            item = dict(text_finding={k:v for k,v in finding.items() if k!='classification'}, finding_index=index)
            if self.research_classification:
                item['finding_labels'] = compact_labels(finding)
            if self.subject_grounding and finding.get('subject'):
                item['subject_basis'] = subject_basis(finding['subject'], [s['quote'] for s in finding['spans']],
                                                     self.record_subjects.get(rid, []), self.subject_catalog)
            parts.append(item)
        facts={p['native_fact']['id']:p['native_fact'] for p in parts if 'native_fact' in p}
        def positioned(group,name):
            present={p['native_fact']['id'] for p in group if 'native_fact' in p}
            needed={p['native_fact']['context_fact'] for p in group if 'native_fact' in p}-present-{None}
            return dict(id=name,**base,items=group,fact_context=[facts[k] for k in sorted(needed)])
        whole=positioned(parts,rid)
        if self.adapter.fits('synthesize',self._node_payload([whole]),self.synthesis_schema):return [whole]
        groups=self._pack(parts,lambda g:self._node_payload([positioned(g,rid+':part')]),self.synthesis_schema,'synthesize')
        return [positioned(g,rid+':'+str(i+1)) for i,g in enumerate(groups)]

    def _validate_synthesis(self,response,nodes):
        ids={n['id'] for n in nodes}
        normalized=validate_claims(response,nodes,self.subject_catalog,self.record_subjects,
                                   subject_grounding=self.subject_grounding, field_checks=self.field_checks, link_checks=self.link_checks)
        for cid in list(response.summary_claims):
            claim = normalized['claims'][cid]
            issues = {k:claim[k] for k in ('ungrounded_subjects','field_gaps') if claim.get(k)}
            if issues:
                del response.summary_claims[cid]
                self.calls[-1].setdefault('rejected_summary_claims', []).append(
                    dict(claim_id=cid, support_decision='needs_review', **issues))
        from evidence_feedback import batch_options
        options=batch_options(self.lookups,nodes)
        directions = collection_directions(nodes, self.direction_refs) if self.direction_checks else {}
        if any(need.rejection(ids, options) or need.direction_error(directions) for need in response.evidence_requests):
            raise ValueError('Unvalidated research request')
        requests=[]
        for r in response.readbacks.values():
            if r.record_id not in self.record_map:raise ValueError('Unknown original record readback reference')
            requests.append((r.record_id,r.field_path,r.start,r.end))
        if len(requests)!=len(set(requests)):raise ValueError('Duplicate original readback reference')
        return normalized

    def _cost(self,groups):
        return sum(self.adapter.capacity(self.adapter.request('synthesize',self._node_payload(g),self.synthesis_schema), schema=self.synthesis_schema)['input_estimate'] for g in groups)

    def _synthesis_call(self, group, root):
        payload = self._node_payload(group)
        coverage = self.context.get('question_coverage') if root else None
        if not coverage:
            return self._call('synthesize',payload,self.synthesis_schema), None
        questions = deepcopy(coverage)
        for item in questions['items']:
            del item['answer_status'], item['evidence_consistency']
        enriched = dict(payload, question_coverage=questions)
        request = self.adapter.request('synthesize',enriched,self.assessment_schema)
        capacity = self.adapter.capacity(request,schema=self.assessment_schema)
        if capacity['status'] != 'estimated_within_project_bound':
            return self._call('synthesize',payload,self.synthesis_schema), dict(
                status='not_assessed',reason='capacity',capacity=capacity)
        return self._call('synthesize',enriched,self.assessment_schema), None

    def _synthesize(self,nodes,label):
        level=0
        while nodes:
            for node in nodes:self.graph.setdefault(node['id'],deepcopy(node))
            groups=self._pack(nodes,self._node_payload,self.synthesis_schema,'synthesize')
            old_cost=self._cost(groups);new=[]
            for index,group in enumerate(groups):
                result, review = self._synthesis_call(group, len(groups)==1)
                try:validated=self._validate_synthesis(result,group)
                except ValueError as exc:
                    self.calls[-1].update(status='validation_failed',error=error_record(exc))
                    save(Path(self.calls[-1]['artifact'])/'validation_error.json',error_record(exc))
                    raise
                nid=f'{label}_L{level}_G{index}'
                originals=sorted({r for n in group for r in n['record_ids']})
                retained=[entry for n in group for entry in n.get('retained',[]) ]
                retained.extend(dict(node_id=nid,claim_id=k,scope='Retained for review, not automatically cited')
                    for k,v in validated['claims'].items() if v['support_decision']!='supported' or v['limitations'] or any(e['role']=='contradict' for e in v['evidence']))
                inherited_needs=[n for child in group for n in child.get('pending_research_needs',[])]
                inherited_needs.extend(n.model_dump() for n in result.evidence_requests)
                node=dict(id=nid,record_ids=originals,result=result.model_dump(mode='json'),retained=retained,
                          validated_claims=validated['claims'],cited_record_ids=validated['cited_record_ids'],
                          node_dispositions=validated['dispositions'],pending_record_ids=validated['pending_record_ids'],
                          pending_research_needs=inherited_needs,
                          dependencies=[n['id'] for n in group])
                if isinstance(result, AssessedSynthesis):
                    try:
                        withheld = {}
                        links = validate_assessments(result,self.context['question_coverage'],validated['claims'],
                                                     self.graph, withheld=withheld)
                        review = dict(status='validated_links',claim_sources=links)
                        if withheld:
                            review.update(status='partially_assessed' if links else 'not_assessed',
                                          reason=withheld_reason(withheld, validated['claims']), withheld=withheld)
                            result.question_assessments = [row for row in result.question_assessments
                                                           if row.question_id not in withheld]
                            node['result']['question_assessments'] = [row.model_dump(mode='json')
                                                                      for row in result.question_assessments]
                        if self.question_feedback:
                            review['request_links'] = request_links(result.question_assessments, inherited_needs)
                    except ValueError as exc:
                        # Keep the raw reply in the call artifact, never promote broken links.
                        node['result'].pop('question_assessments')
                        review = dict(status='not_assessed',reason='invalid',error=str(exc))
                if review is not None:
                    node['question_review'] = review
                self.graph[nid]=deepcopy(node);new.append(node)
                self.requests.extend((nid,need) for need in result.evidence_requests)
                self.readbacks.extend(result.readbacks.values())
                save(self.run_dir/'synthesis'/f'{nid}.json',node)
            if len(groups)==1:return new[0]
            next_groups=self._pack(new,self._node_payload,self.synthesis_schema,'synthesize')
            next_cost=self._cost(next_groups)
            self.level_costs.append(dict(level=level,input_nodes=len(nodes),output_nodes=len(new),
                current_full_request_estimate=old_cost,next_full_request_estimate=next_cost))
            # Single-card compression is allowed once only if the next level can merge.
            if next_cost>=old_cost or (len(new)>=len(nodes) and len(next_groups)>=len(new)):
                raise CapacityError('Hierarchical synthesis makes no measured next-input progress; all nodes retained unprocessed')
            nodes=new;level+=1
        raise CapacityError('No synthesis nodes available')

    def _originals(self,requests):
        nodes=[];seen=set();outcomes=[]
        for r in requests:
            key=(r.record_id,r.field_path,r.start,r.end)
            if key in seen:continue
            seen.add(key)
            try:
                sid=self.record_map[r.record_id]
                text=resolve_json_pointer(self.reader.records[sid]['raw_record'],r.field_path)
                if not isinstance(text,str) or not 0<=r.start<r.end<=len(text):
                    raise ValueError('Readback is not a valid original text range')
                start=r.start;part_ids=[]
                while start<r.end:
                    lo,hi,best=start+1,r.end,None
                    while lo<=hi:
                        end=(lo+hi)//2
                        node=dict(id='readback_'+str(len(nodes)),record_ids=[r.record_id],field_path=r.field_path,
                            start=start,end=end,text=text[start:end],meaning='Original range/overlap, not an independent study')
                        if self.research_classification:
                            node['study_types'] = self.cards[r.record_id]['study_classification']['study_types']
                        if self.adapter.fits('synthesize',self._node_payload([node]),self.synthesis_schema):best=end;lo=end+1
                        else:hi=end-1
                    if best is None:raise CapacityError('One original character with scope cannot fit readback comparison')
                    node.update(end=best,text=text[start:best]);part_ids.append(node['id']);nodes.append(node)
                    if best==r.end:break
                    start=best-min(64,(best-start)//8)
                outcomes.append(dict(request=r.model_dump(),status='local_range_loaded',node_ids=part_ids))
            except (ValueError,KeyError,CapacityError) as exc:
                outcomes.append(dict(request=r.model_dump(),status='unresolved',error=error_record(exc)))
        self.readback_outcomes=outcomes
        return nodes

    def run(self,reader,output_dir,**scope):
        return self._analyze(reader,output_dir,scope)

    def analyze_feedback(self,reader,output_dir):
        # Only the immediately preceding, completed in-memory pass can supply these cards.
        previous=(self.extraction_context,self.extraction_keys,self.cards,self.ledger)
        return self._analyze(reader,output_dir,{},previous)

    def _analyze(self,reader,output_dir,scope,previous=None):
        from evidence_feedback import lookup_options
        self.next_field=1
        self.reader=reader;self.view=reader.select(**scope);self.cards={};self.ledger={};self.calls=[]
        self.context=analysis_context(reader,self.view,include_questions=self.question_coverage,
                                      include_inventory=self.material_inventory)
        self.graph={};self.requests=[];self.readbacks=[];self.readback_outcomes=[];self.level_costs=[];self.halted=False;self.card_states={}
        self.identities=[dict(mention=u.get('mention'),binding={k:v for k,v in u.get('binding',{}).items()
            if k in ('original_mention','status','parent_gene','parent_gene_id','scope')}) for u in self.view['context'].get('identities',[])]
        out=Path(output_dir);out.mkdir(parents=True,exist_ok=True)
        self.record_map={f'R{i+1:06d}':sid for i,sid in enumerate(self.view['materials'])}
        self.lookups=lookup_options(reader,self.record_map,self.view) if not scope else []
        alias_materials={rid:self.view['materials'][sid] for rid,sid in self.record_map.items()}
        self.subject_catalog,self.record_subjects=scope_catalog(alias_materials,self.context.get('identities',[]))
        references={rid:self.view['references'][sid] for rid,sid in self.record_map.items()}
        self.direction_refs = references
        self.synthesis_collections = self.context.get('collections', [])
        if self.synthesis_context:
            self.synthesis_collections = directed_collections(self.synthesis_collections, references)
        # Dir identity = what Agent 2 reads (verified view + run context) + what it sends: model contract and the full
        # extraction/synthesis requests (instruction text, schema, derived inputs: subject catalog, identities, question
        # context) with no records. Source file bytes and code files stay out: an edit that leaves all of these unchanged
        # keeps the dir resumable.
        # Exercise conditional instructions even though the identity has no material nodes.
        def synthesis_contract(schema, **extra):
            if self.direction_checks:
                extra['collection_directions'] = {'sample': []}
            if self.field_checks:
                extra['property_citations'] = True
            if self.link_checks:
                extra['direct_links'] = True
            if self.synthesis_context:
                extra['synthesis_context'] = True
            if self.material_inventory:
                extra['python_availability'] = dict(inventory={})
            if self.batch_scope:
                extra['coverage'] = dict(text_notes_scope='extraction_batch_only')
            return self.adapter.request('synthesize', self._payload(**extra), schema)

        extraction = self._text_payload([]) if self.batch_scope else self._payload()
        identity=dict(source_run_id=reader.run_id,question=self.view['original_question'],scope=self.view['scope'],
            material_view=digest(dict(view=self.view,context=self.context)),model_contract=self.adapter.contract,
            extraction_contract=digest(self.adapter.request('extract',extraction,self.extraction_schema)),
            synthesis_contract=digest(synthesis_contract(self.synthesis_schema)))
        # Coverage counts and file paths change on append. They are not extraction inputs
        # about an individual record. Rebuild all coverage and synthesis from the new view.
        context=self._payload()
        context.pop('workflow_status')
        if self.field_checks:
            identity['field_checks'] = 'native_fields_v1'
        if self.link_checks:
            identity['link_checks'] = LINK_CONTRACT
        if self.synthesis_context:
            identity['synthesis_context'] = 'synthesis_context_v1'
        if self.direction_checks:
            identity['direction_checks'] = 'collection_direction_v1'
        if self.material_inventory:
            identity['material_inventory'] = 'selected_inventory_v1'
        if self.batch_scope:
            identity['batch_scope'] = 'text_batch_v1'
            context['text_batch'] = {}
        self.extraction_context=digest([reader.run_id,self.adapter.contract,
            self.adapter.request('extract',context,self.extraction_schema)])
        self.extraction_keys={}
        if previous and previous[0]!=self.extraction_context:
            previous=None
        if self.subject_grounding:
            identity['subject_grounding'] = SUBJECT_CONTRACT
        if self.research_classification:
            identity['research_classification'] = CLASSIFICATION_CONTRACT
        if 'question_coverage' in self.context:
            if self.question_feedback:
                identity['question_coverage'] = QUESTION_CONTRACT
                self.assessment_schema = ClassifiedFeedbackSynthesis if self.research_classification else FeedbackSynthesis
            else:
                identity['question_coverage'] = 'question_assessments_v1'
                self.assessment_schema = AssessedClassifiedSynthesis if self.research_classification else AssessedSynthesis
            identity['synthesis_contract'] = digest([identity['synthesis_contract'],
                synthesis_contract(self.assessment_schema, question_coverage=self.context['question_coverage'])])
        fingerprint=digest(identity)
        source_files={k:self.view['material_delivery'].get(k) for k in ('preparation_file','execution_file')}
        source_files.update(summary_file=str(reader.summary_path),organization_file=reader.organization_path)
        manifest_path=out/'manifest.json'
        present=manifest_path.exists()
        saved=json.loads(manifest_path.read_text(encoding='utf8')) if present else None
        # Present = owned by some run: a malformed one ({}, null, no hash) is refused, never overwritten as if absent.
        if present and not (isinstance(saved,dict) and isinstance(saved.get('input_hash'),str)):
            raise ValueError('Output directory manifest.json is not a valid Agent 2 manifest; '
                             'write this run to a new output directory')
        if saved is not None and saved['input_hash']!=fingerprint:
            raise ValueError('Output directory belongs to an incompatible material view/question/scope/model contract '
                             '(or to an earlier identity scheme); write this run to a new output directory')
        if saved is None:
            save(manifest_path,dict(input_hash=fingerprint,**identity,sources={k:p for k,p in source_files.items() if p}))
        self.run_dir=out/f'run_{len(list(out.glob("run_*")))+1:03d}';self.run_dir.mkdir(exist_ok=False)
        for folder in ('cards','synthesis','model_calls'):(self.run_dir/folder).mkdir()
        save(self.run_dir/'material_context.json',self.context)
        cache=out/'completed_cards';cache.mkdir(exist_ok=True)
        batch_cache = out/'completed_batches'
        plan=[];all_units={};cache_keys={};reused=[]
        for rid,material in alias_materials.items():
            card,texts=native_card(rid,material,references[rid], research_classification=self.research_classification)
            key=digest([fingerprint,rid,card,texts]);cache_keys[rid]=key
            self.ledger[rid]=dict(snapshot_id=self.record_map[rid],native_card='ready',extraction='pending' if texts else 'not_required',
                                  synthesis='pending',citation_status='not_cited',units={},unclassified_fields=card['unclassified_text_fields'],source_status=material.get('group_scopes',{}))
            cache_path=cache/f'{key[:16]}.json'
            # Preserve field IDs, source identity, exact raw values and the record's group scope.
            source={k:v for k,v in references[rid].items() if k not in ('execution_file','preparation_file')}
            self.extraction_keys[rid]=digest([rid,self.next_field,source,material])
            if previous and previous[1].get(rid)==self.extraction_keys[rid]:
                old=previous[2][rid]
                state=previous[3][rid]
                if state['extraction'] in ('completed','reused','not_required'):
                    card['findings']=deepcopy(old['findings'])
                    if 'extraction_artifacts' in old:
                        card['extraction_artifacts']=list(old['extraction_artifacts'])
                    self.cards[rid]=card
                    self.ledger[rid].update(units=deepcopy(state['units']),extraction='reused')
                    self.next_field+=len(texts)
                    reused.append(rid)
                    continue
            if cache_path.exists():
                cached=json.loads(cache_path.read_text(encoding='utf8'))
                if cached['cache_key']!=key:raise ValueError('Completed-card cache key collision')
                if cached.get('card_hash')!=digest(cached['card']):raise ValueError('Completed-card cache content differs from its stored version')
                if cached.get('unit_states_hash')!=digest(cached['unit_states']):raise ValueError('Cached extraction dispositions differ from their stored version')
                if any(cached['card'][k]!=card[k] for k in ('record_id','kind','source','anchors','native_entries','facts','reference','unclassified_text_fields')):
                    raise ValueError('Cached native card differs from original source')
                if cached['card'].get('study_classification') != card.get('study_classification'):
                    raise ValueError('Cached study classification differs from native fields')
                for f in cached['card']['findings']:
                    spans = list(f['spans'])
                    if self.research_classification:
                        compact_labels(f)
                        for field, vocabulary in LABEL_VOCABULARIES.items():
                            for label, support in f['classification'][field].items():
                                if label not in vocabulary or not support:
                                    raise ValueError('Invalid cached finding label')
                                spans.extend(support)
                    for span in spans:
                        original=resolve_json_pointer(material['raw_record'],span['field_path'])
                        if (span['record_id'] != rid or not isinstance(original, str)
                                or not 0 <= span['start'] < span['end'] <= len(original)
                                or original[span['start']:span['end']] != span['quote']):
                            raise ValueError('Cached quote differs from original source positions')
                self.cards[rid]=cached['card']
                self.ledger[rid]['units']=deepcopy(cached['unit_states'])
                # Preserve the original packing across mixed short and split records.
                if texts and batch_cache.exists():
                    plan.extend(self._text_groups(rid,texts))
                else:
                    self.next_field+=len(texts)
                self.ledger[rid]['extraction']='reused';reused.append(rid);continue
            self.cards[rid]=card
            if texts:
                try:
                    groups=self._text_groups(rid,texts);plan.extend(groups)
                    for group in groups:
                        for unit in group:
                            all_units[unit['unit_id']]=unit
                            self.ledger[rid]['units'][unit['unit_id']]=dict(field_path=unit['field_path'],start=unit['start'],end=unit['end'],
                                status='unprocessed',read_status='not_read',citation_status='not_determined_at_unit_level')
                except CapacityError as exc:
                    self.ledger[rid].update(extraction='capacity_blocked',error=str(exc))
        # Complete source records are packed together when possible; long records retain segment ownership.
        try:
            batches=self._pack(plan,lambda groups:self._text_payload([u for group in groups for u in group]),self.extraction_schema,'extract') if all_units else []
        except CapacityError as exc:
            batches=[]
            for row in self.ledger.values():
                if row['extraction']=='pending':row.update(extraction='capacity_blocked',error=str(exc))
        save(self.run_dir/'text_plan.json',list(all_units.values()));save(self.run_dir/'initial_ledger.json',self.ledger)
        extraction_failed = False
        streak = skipped = 0
        reused_ids = set(reused)
        for batch in batches:
            units=[u for group in batch for u in group]
            pending = [u for u in units if u['record_id'] not in reused_ids]
            if not pending:
                continue
            if self.halted:break
            payload = self._text_payload(units)
            key = digest([fingerprint, payload])
            checkpoint = batch_cache/f'{key[:16]}.json'
            if not checkpoint.exists() and len(pending) != len(units):
                units = pending
                payload = self._text_payload(units)
                key = digest([fingerprint, payload])
                checkpoint = batch_cache/f'{key[:16]}.json'
            if checkpoint.exists():
                saved = json.loads(checkpoint.read_bytes())
                if saved['key'] != key or saved['hash'] != digest([key, saved['artifact'], saved['response']]):
                    raise ValueError('Extraction batch checkpoint mismatch')
                parsed = self.extraction_schema.model_validate(saved['response'])
                findings = validate_extraction(parsed, units)
                artifact = saved['artifact']
                self.calls.append(dict(stage='extract',number=len(self.calls)+1,status='reused',
                                       input_hash=digest(payload),artifact=artifact,absent=list(parsed.absent)))
            else:
                if streak >= MAX_CONSECUTIVE_LOCAL_FAILURES:
                    skipped += 1
                    continue
                before_call = len(self.calls)
                try:
                    parsed=self._call('extract',payload,self.extraction_schema)
                    try:
                        findings=validate_extraction(parsed,units)
                    except ValueError as exc:
                        self.calls[-1].update(status='validation_failed',error=error_record(exc))
                        raise
                except Exception as exc:
                    extraction_failed = True
                    if len(self.calls) == before_call or self.calls[-1]['status'] not in ('failed','validation_failed'):
                        self.halted = True
                    if not self.halted:
                        streak += 1
                        self.calls[-1]['consecutive_local_failures'] = streak
                    for unit in units:
                        self.ledger[unit['record_id']]['units'][unit['unit_id']].update(
                            status='failed',read_status='failed',error=error_record(exc))
                    save(self.run_dir/'model_calls.json',self.calls)
                    continue
                streak = 0
                artifact = self.calls[-1]['artifact']
                self.calls[-1]['absent']=list(parsed.absent)
                save(self.run_dir/'model_calls.json',self.calls)
                if not parsed.unprocessed:
                    batch_cache.mkdir(exist_ok=True)
                    response = parsed.model_dump(mode='json', exclude_unset=True)
                    save(checkpoint,dict(key=key,artifact=artifact,response=response,
                                         hash=digest([key,artifact,response])))
            for finding in findings:
                owner = finding['spans'][0]['record_id']
                if owner not in reused_ids:
                    self.cards[owner]['findings'].append(finding)
            extracted={key for f in parsed.findings for key in f.quotes}
            for unit in pending:
                key=unit['unit_id'];state=self.ledger[unit['record_id']]['units'][key]
                state.update(status='extracted' if key in extracted else 'reviewed_no_findings' if key in parsed.accounts else
                             'read_irrelevant' if key in parsed.irrelevant else 'unprocessed',
                             read_status='read' if key in parsed.accounts or key in parsed.irrelevant else 'not_completed',
                             reason=parsed.accounts.get(key) or parsed.irrelevant.get(key) or parsed.unprocessed.get(key))
                paths=self.cards[unit['record_id']].setdefault('extraction_artifacts',[])
                if artifact not in paths:paths.append(artifact)
        for rid,card in self.cards.items():
            row=self.ledger[rid]
            if row['extraction']=='pending':
                row['extraction']='completed' if row['units'] and all(u['status'] in ('extracted','reviewed_no_findings','read_irrelevant') for u in row['units'].values()) else 'incomplete'
            if row['unclassified_fields'] and row['extraction'] in ('completed','not_required'):
                row['extraction']='unclassified_fields_pending'
            card['findings']=exact_findings(card['findings']);card['text_status']=row['extraction']
            card['text_dispositions']=deepcopy(row['units'])
            save(self.run_dir/'cards'/f'{rid}.json',card)
            cache_path=cache/f'{cache_keys[rid][:16]}.json'
            if row['extraction'] in ('completed','not_required','reused') and not cache_path.exists():
                save(cache_path,dict(cache_key=cache_keys[rid],card_hash=digest(card),card=card,
                     unit_states=deepcopy(row['units']),unit_states_hash=digest(row['units'])))
        # Existing Python derivations are structured cards, not another model extraction task.
        for i,item in enumerate(self.view['context'].get('python_results',[])):
            rid=f'P{i+1:06d}';ref=self.view['references'][item['reference_id']];result=item['result']
            anchors={k:deepcopy(v) for k,v in result.items() if k not in ('rows',)} if 'rows' in result else dict(scope=item['scope'])
            values=result['rows'] if 'rows' in result else [dict(field=k,value=v) for k,v in result.items()]
            self.cards[rid]=dict(record_id=rid,kind='saved_python_derivation',source='python',anchors=anchors,
                native_entries=[dict(pointer=(ref['row_pointers'][j] if 'row_pointers' in ref else
                                              ref['pointer']+'/rows/'+str(j) if 'rows' in result else ref['pointer']+'/'+str(v['field'])),
                                     value=deepcopy(v),native_row='rows' in result and isinstance(v,dict),meaning='Saved original Python value and scope; not recomputed') for j,v in enumerate(values)],
                reference=deepcopy(ref),findings=[],text_status='not_required')
            self.cards[rid]['facts']=fact_index(self.cards[rid]['native_entries'])
            references[rid]=ref;save(self.run_dir/'cards'/f'{rid}.json',self.cards[rid])
        # Source/Plan availability is evidence scope, not research interpretation.
        # Send it as positioned nodes, rather than repeating the full ledger per batch.
        if self.ledger:
            for field in ('plan_steps','collections','plan_material_status','plan_lookup_gaps'):
                for index,item in enumerate(self.context.get(field,[])):
                    rid=f'C{len([k for k in self.cards if k.startswith("C")])+1:06d}'
                    ref=dict(source_run_id=reader.run_id,material_context_file=str(self.run_dir/'material_context.json'),
                             pointer=f'/{field}/{index}',validation_scope='Saved Plan/source status, not scientific sufficiency')
                    self.cards[rid]=dict(record_id=rid,kind='saved_plan_source_status',source='saved_context',
                        anchors=dict(scope=self.view['scope']),native_entries=[dict(pointer=ref['pointer'],value=deepcopy(item),
                        meaning='Original requirement/availability; retrieved or available is not sufficient evidence')],
                        reference=ref,findings=[],text_status='not_required')
                    references[rid]=ref;save(self.run_dir/'cards'/f'{rid}.json',self.cards[rid])
        root=None;failure=None;pending_readbacks=[]
        try:
            if skipped:
                raise RuntimeError(f'Stopped after {streak} consecutive local extraction failures, '
                                   f'{skipped} uncached batches not attempted')
            if self.halted or extraction_failed:raise RuntimeError('Model interrupted/invalid; remaining planned work is not completed')
            nodes=[]
            for card in self.cards.values():
                rid=card['record_id']
                if card['kind']=='saved_plan_source_status':
                    self.card_states[rid]=dict(status='python_metadata_not_research_input');continue
                try:
                    parts=self._card_nodes(card);nodes.extend(parts)
                    self.card_states[rid]=dict(status='comparison_nodes_ready',parts=[p['id'] for p in parts])
                except CapacityError as exc:
                    self.card_states[rid]=dict(status='capacity_blocked',error=str(exc));raise
            if nodes:
                root=self._synthesize(nodes,'initial')
                requested=list(self.readbacks);self.readbacks=[]
                originals=self._originals(requested)
                if originals:root=self._synthesize([root]+originals,'readback')
                # Only exact ranges successfully loaded in this pass are resolved.
                loaded = [x['request'] for x in self.readback_outcomes if x['status'] == 'local_range_loaded']
                pending_readbacks = [request for r in self.readbacks if (request := r.model_dump()) not in loaded]
            else:raise CapacityError('No analysis-ready cards')
        except Exception as exc:failure=error_record(exc)
        complete=root is not None and failure is None and not pending_readbacks and not any(x['status']=='unresolved' for x in self.readback_outcomes)
        complete=complete and all(r['extraction'] in ('completed','not_required','reused') for r in self.ledger.values())
        complete=complete and not (root or {}).get('pending_record_ids')
        if root and 'question_review' in root:
            root['question_review']['provisional'] = not complete
            self.graph[root['id']] = deepcopy(root)
            save(self.run_dir/'synthesis'/f"{root['id']}.json",root)
        for rid,row in self.ledger.items():
            row['citation_status']='cited' if rid in (root or {}).get('cited_record_ids',[]) else 'not_cited'
            row['synthesis']='completed_selected_scope' if complete else self.card_states.get(rid,{}).get('status','incomplete')
            if not complete and row['synthesis']=='comparison_nodes_ready':row['synthesis']='incomplete'
        proposals=[]
        for origin,need in self.requests:
            draft=Agent2RequestDraft(requested_material=need.requested_material,reason=need.reason,evidence_refs=list(need.references))
            proposal=EvidenceRequest(**draft.model_dump(),local_material=reader.local_request_status(draft,self.view['scope'])).model_dump()
            if need.collection_direction:
                proposal['collection_direction'] = need.collection_direction
            if need.request_id is not None:proposal['request_id']=need.request_id
            proposal['origin_node']=origin;proposals.append(proposal)
        delivered_root=deepcopy(root)
        if delivered_root is not None:
            for locator in delivered_root['retained']:
                locator['claim']=deepcopy(self.graph[locator['node_id']]['validated_claims'][locator['claim_id']])
        report=dict(schema_version=Agent2Report.CURRENT,status='completed_selected_scope' if complete else 'incomplete',source_run_id=reader.run_id,
            original_question=self.view['original_question'],input_hash=fingerprint,scope=self.view['scope'],
            material_status=self.view['material_status'],material_delivery=self.view['material_delivery'],
            material_context_file=str(self.run_dir/'material_context.json'),
            ledger=self.ledger,card_states=self.card_states,root=delivered_root,graph=self.graph,source_references=references,
            subject_catalog=self.subject_catalog,
            source_identifier_links=source_links(alias_materials),independent_study_count=None,
            readback_outcomes=self.readback_outcomes,pending_readbacks=pending_readbacks,evidence_requests=proposals,
            calls=self.calls,model_invocations=sum(c['status'] in ('attempted','failed','response_parsed','validation_failed') for c in self.calls),
            reused_cards=reused,level_capacity_progress=self.level_costs,error=failure,
            coverage_note='Reading, relevance, extraction, disposition and actual citation are distinct; coverage is not biomedical validation.',
            scientific_acceptance='not_validated',hosted_capacity_verified=False,
            artifacts=str(self.run_dir))
        if self.material_inventory:
            report['material_status'] = dict(report['material_status'], inventory=self.context['inventory'])
        if self.link_checks:
            report['material_status'] = dict(report['material_status'], record_links=record_links(self.record_subjects))
        if self.question_feedback and 'question_coverage' in self.context:
            report['material_status'] = dict(report['material_status'], question_report=question_report(
                self.context, delivered_root, reader.execution['calls'], references))
        save_agent2_report(report,self.run_dir/'report.json')
        save(self.run_dir/'model_calls.json',self.calls)
        return report

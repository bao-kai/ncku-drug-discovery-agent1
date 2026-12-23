"""A single Agent2: complete material ledger, extraction and bounded hierarchical synthesis."""
from copy import deepcopy
import hashlib
from pathlib import Path
import json

from agent2_nim import NimAgent2Adapter,CapacityError,Agent2ModelError,digest,save
from agent2_evidence import (Extraction,Synthesis,native_card,source_links,validate_extraction,exact_findings,fact_index,fact_items)
from evidence_models import resolve_json_pointer
from run_records import error_record
from schemas import Agent2RequestDraft,EvidenceRequest
from stage_artifacts import Agent2Report,save_agent2_report
from agent2_scope import scope_catalog,validate_claims,citation_links

# Builds of the old dir identity (main 861c5a1..4e59f1c: input_hash over these files' sha256). Equal hashes = reusable
# extraction work only: same extraction contract, and each completed card is re-verified against today's native card
# before reuse. Not identical synthesis: modules outside this table also shape synthesis input (local_material.plan_status:
# a31bbc3 vs 4e59f1c -> 3 vs 4 Plan rows under one input_hash); main resumed across them the same way. Synthesis and
# context cards are rebuilt every run -> their dirs resume here as they resumed under their own build. Per file: git blob
# bytes and autocrlf checkout bytes (line endings leave Python semantics unchanged); schemas.py at 78bfc52 and at
# 4e59f1c. Any other build's dir is refused, as each refused every other. All these builds predate Extraction.absent ->
# their extraction contract != today's -> no real dir matches since that change.
MAIN_SCHEME_BUILDS={
    'agent2_workflow.py':{'ac122c2337ac97210b15f5ba6c0146447d2c8e1d68265efbfb6b193024343e51','2c244e14d63e916f732bf6c3401c6e1d650016061c89c7115244efa8929531ce'},
    'agent2_evidence.py':{'a6904d2756e3d5f7fdf8599140547e10061a7e9a59f1c8667d4d4213b85a03e9','b5b52f0c939a9c9bae286f4a018e3127ffdf6255c4f75f9bb13b1e1e214ccf83'},
    'agent2_nim.py':{'93c4b6ecc4ddf4e0b0267e079b762176bbec7d6b8fc47b76bd146f3a130cafae','6dc6cdf86b9245e1ecee0d0a9ffcf6aefa8a15105621689a29619438a19a32aa'},
    'agent2_scope.py':{'b585a4407204f96e22c75802bd28888fc3b37e4840bbc9ee93cb6507beec87f8','b1cbcf7724825d99a3206ee22bd3d188eba36203f635642e8b043f68b4de3ab1'},
    'agent2_material.py':{'741dab29670d80fe9aa579b1cbc699fb0e1b0cd7db0cdc32e8a3ef322b3f8ac0','9ec64dd35b03699d8372f714c938308c4d3ab5e18c826106f7c64a7bdba7f5fc'},
    'schemas.py':{'0ac33fd7c9758aebd94085b3dbf4bd53cf16ac3e73b45445669b3074cd11cebc','62e00b12b84e5df2f23b2c837212e03440403adbbb4d555c24201d061c5b0cef',
                  '1ebaf6de658e9ed2bf02bbf34153a52362e4210cf460f4aa5a82c840fc898b79','0fd03d7ea7cce41511576b336118b3597501ba9cc17054f8592a93f16bfa34d3'},
    'strict_json.py':{'b0c0df12cc4aaaaffbfeb5b7b5f0835f116278184ab590dc91b3e50692e15892','2a7a4866e7e932405d712e92574124f6606d866e1ba2bfb7a85a5fa7c31a8a2e'},
    'stage_artifacts.py':{'26d502213405e772b34a912eb95db44bdbee619137c326d7ac9d3365f8370618','171b90c17397ddf3a044bdb94314d51506b7c7b2b4a8c9ecf5420795fd39300a'},
}


class Agent2EvidenceWorkflow:
    """One model, staged local processing. No source tools, voting, repair or free recursion."""
    def __init__(self,adapter=None):
        self.adapter=adapter or NimAgent2Adapter()

    def run_saved(self,summary_path,output_dir,**scope):
        from agent2_material import Agent2MaterialReader
        return self.run(Agent2MaterialReader(summary_path),output_dir,**scope)

    def _payload(self,**data):
        return dict(question=self.view['original_question'],scope=self.view['scope'],
            question_context={k:self.context.get(k) for k in ('human_confirmed_context','research_clarification')},
            subject_catalog=getattr(self,'subject_catalog',{}),
            workflow_status=self.view['material_status'],identity_context=self.identities,**data)

    def _call(self,stage,payload,schema):
        if self.halted:raise RuntimeError('Earlier model stage failed; no further model calls')
        row=dict(stage=stage,number=len(self.calls)+1,status='planned',input_hash=digest(payload),
                 capacity=self.adapter.capacity(self.adapter.request(stage,payload,schema)))
        self.calls.append(row);folder=self.run_dir/'model_calls'/f'{len(self.calls):05d}_{stage}'
        row['artifact']=str(folder)
        if row['capacity']['status']!='estimated_within_project_bound':
            row['status']='capacity_blocked';raise CapacityError(row['capacity']['status'])
        row['status']='attempted'
        try:
            response=self.adapter.complete(stage,payload,schema,folder)
            row['status']='response_parsed'
            return response
        except Exception as exc:
            row.update(status='failed',error=error_record(exc));self.halted=True
            raise
        finally:
            save(self.run_dir/'model_calls.json',self.calls)

    def _text_payload(self,units):
        owners={u['record_id'] for u in units}
        return self._payload(records={rid:dict(kind=self.cards[rid]['kind'],source=self.cards[rid]['source'],
            anchors=self.cards[rid]['anchors']) for rid in sorted(owners)},text_units=units)

    def _unit(self,text,start,end):
        return dict(record_id=text['record_id'],field_path=text['field_path'],start=start,end=end,
                    text=text['text'][start:end],unit_id=f"T{text['field_number']}_{start}")

    def _text_groups(self,record_id,texts):
        # Run-local field number plus original offset. Trial cuts in the
        # binary search keep the same ID. text_plan.json holds the mapping.
        texts=[dict(t,field_number=i) for i,t in enumerate(texts,self.next_field)]
        self.next_field+=len(texts)
        whole=[self._unit(t,0,len(t['text'])) for t in texts]
        if self.adapter.fits('extract',self._text_payload(whole),Extraction):return [whole]
        units=[]
        for text in texts:
            full=self._unit(text,0,len(text['text']))
            if self.adapter.fits('extract',self._text_payload([full]),Extraction):units.append(full);continue
            start=0
            while start<len(text['text']):
                lo,hi,best=start+1,len(text['text']),None
                while lo<=hi:
                    mid=(lo+hi)//2;candidate=self._unit(text,start,mid)
                    if self.adapter.fits('extract',self._text_payload([candidate]),Extraction):best=mid;lo=mid+1
                    else:hi=mid-1
                if best is None:raise CapacityError('Even one original text character plus scope/instructions cannot fit; no truncation')
                units.append(self._unit(text,start,best))
                if best==len(text['text']):break
                start=best-min(64,(best-start)//8)  # Strict progress, original offsets and overlap retained.
        return self._pack(units,lambda group:self._text_payload(group),Extraction,'extract')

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
        return self._payload(nodes={n['id']:self._model_node(n) for n in nodes},
            citation_links=citation_links(nodes),python_availability=dict(
            plan_status=self.context.get('plan_material_status',[]),
            collections=[c for c in self.context.get('collections',[]) if c.get('datasource_id') in calls],
            note='Python availability/Plan metadata, not research evidence requiring an assessment'),coverage=dict(
            selected_records=len(self.ledger),full_ledger_records=self.view['material_status'].get('full_ledger_record_count'),
            unprocessed_records=[r for r,s in self.ledger.items() if s['extraction'] not in ('completed','not_required','reused')],
            scope_note='Read/assessment coverage is mechanical, not evidence sufficiency, study independence or biomedical approval'))

    def _model_node(self,node):
        view={k:v for k,v in node.items() if k not in ('result','reference','retained','validated_claims')}
        def claim_view(claim):
            return {k:deepcopy(v) for k,v in claim.items() if k!='evidence'}|dict(evidence=[
                {k:deepcopy(v) for k,v in use.items() if k not in ('citation','source_entities')} for use in claim['evidence']])
        if 'validated_claims' in node:view['validated_claims']={k:claim_view(v) for k,v in node['validated_claims'].items()}
        if 'retained' in node:
            view['retained']=[]
            for locator in node['retained']:
                item=deepcopy(locator)
                if locator['node_id']!=node['id']:
                    claim=self.graph[locator['node_id']]['validated_claims'][locator['claim_id']]
                    item.update(statement=claim['statement'],subjects=claim['subjects'],limitations=claim['limitations'],
                        roles=sorted({e['role'] for e in claim['evidence']}),
                        scope_checks=[c for e in claim['evidence'] for c in e['scope_checks']])
                view['retained'].append(item)
        return view

    def _card_nodes(self,card):
        rid=card['record_id'];base=dict(card_id=rid,kind=card['kind'],source=card['source'],anchors=card['anchors'],
            source_entities=self.record_subjects.get(rid,[]),reference=card['reference'],
            text_dispositions=card.get('text_dispositions',{}),
            unclassified_text_fields=card.get('unclassified_text_fields',[]),
            record_ids=[rid],extraction_status=card['text_status'],part_scope='Same original record; parts are not independent studies')
        parts=fact_items(card)+[dict(text_finding=x,finding_index=i) for i,x in enumerate(card['findings'])]
        facts={p['native_fact']['id']:p['native_fact'] for p in parts if 'native_fact' in p}
        def positioned(group,name):
            present={p['native_fact']['id'] for p in group if 'native_fact' in p}
            needed={p['native_fact']['context_fact'] for p in group if 'native_fact' in p}-present-{None}
            return dict(id=name,**base,items=group,fact_context=[facts[k] for k in sorted(needed)])
        whole=positioned(parts,rid)
        if self.adapter.fits('synthesize',self._node_payload([whole]),Synthesis):return [whole]
        groups=self._pack(parts,lambda g:self._node_payload([positioned(g,rid+':part')]),Synthesis,'synthesize')
        return [positioned(g,rid+':'+str(i+1)) for i,g in enumerate(groups)]

    def _validate_synthesis(self,response,nodes):
        ids={n['id'] for n in nodes}
        normalized=validate_claims(response,nodes,self.subject_catalog,self.record_subjects)
        if any(not set(need.references)<=ids for need in response.evidence_requests):raise ValueError('Unknown research request reference')
        requests=[]
        for r in response.readbacks.values():
            if r.record_id not in self.record_map:raise ValueError('Unknown original record readback reference')
            requests.append((r.record_id,r.field_path,r.start,r.end))
        if len(requests)!=len(set(requests)):raise ValueError('Duplicate original readback reference')
        return normalized

    def _cost(self,groups):
        return sum(self.adapter.capacity(self.adapter.request('synthesize',self._node_payload(g),Synthesis))['input_estimate'] for g in groups)

    def _synthesize(self,nodes,label):
        level=0
        while nodes:
            for node in nodes:self.graph.setdefault(node['id'],deepcopy(node))
            groups=self._pack(nodes,self._node_payload,Synthesis,'synthesize')
            old_cost=self._cost(groups);new=[]
            for index,group in enumerate(groups):
                result=self._call('synthesize',self._node_payload(group),Synthesis)
                try:validated=self._validate_synthesis(result,group)
                except ValueError as exc:
                    self.calls[-1].update(status='validation_failed',error=error_record(exc))
                    save(Path(self.calls[-1]['artifact'])/'validation_error.json',error_record(exc))
                    raise
                nid=f'{label}_L{level}_G{index}'
                originals=sorted({r for n in group for r in n['record_ids']})
                retained=[entry for n in group for entry in n.get('retained',[]) ]
                retained.extend(dict(node_id=nid,claim_id=k,scope='Retained for review, not automatically cited')
                    for k,v in validated['claims'].items() if v['limitations'] or any(e['role']=='contradict' for e in v['evidence']))
                inherited_needs=[n for child in group for n in child.get('pending_research_needs',[])]
                inherited_needs.extend(n.model_dump() for n in result.evidence_requests)
                node=dict(id=nid,record_ids=originals,result=result.model_dump(mode='json'),retained=retained,
                          validated_claims=validated['claims'],cited_record_ids=validated['cited_record_ids'],
                          node_dispositions=validated['dispositions'],pending_record_ids=validated['pending_record_ids'],
                          pending_research_needs=inherited_needs,
                          dependencies=[n['id'] for n in group])
                self.graph[nid]=deepcopy(node);new.append(node)
                self.requests.extend((nid,need) for need in result.evidence_requests)
                self.readbacks.extend(result.readbacks.values())
                save(self.run_dir/'synthesis'/f'{nid}.json',node)
            if len(groups)==1:return new[0]
            next_groups=self._pack(new,self._node_payload,Synthesis,'synthesize')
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
                        if self.adapter.fits('synthesize',self._node_payload([node]),Synthesis):best=end;lo=end+1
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

    def _main_scheme_hash(self,saved,reader,source_files):
        """input_hash of a dir written by the code-file-hash scheme when this code would resume it exactly as its own
        build did; None else (refused, as each build of that scheme refused every other).
        Needs: a build in MAIN_SCHEME_BUILDS (same extraction contract as this code -> reusable extraction work, not
        identical synthesis; no saved request log consulted: those are optional and may be cut mid-write) + the input_hash that build computed for today's run,
        question, scope, source file bytes and contracts. Cards stay keyed by the old hash and are re-verified on reuse."""
        hashes=saved.get('implementation_hashes')
        if (not isinstance(hashes,dict) or hashes.keys()!=MAIN_SCHEME_BUILDS.keys()
                or any(h not in MAIN_SCHEME_BUILDS[name] for name,h in hashes.items())):return None
        sources={k:dict(path=p,sha256=hashlib.sha256(Path(p).read_bytes()).hexdigest())
                 for k,p in source_files.items() if p and Path(p).is_file()}
        main=dict(source_run_id=reader.run_id,question=self.view['original_question'],scope=self.view['scope'],sources=sources,
            model_contract=self.adapter.contract,extraction_contract=digest(self.adapter.request('extract',{},Extraction)),
            synthesis_contract=Synthesis.model_json_schema(),implementation_hashes=hashes)
        return saved['input_hash'] if digest(main)==saved['input_hash'] else None

    def run(self,reader,output_dir,**scope):
        self.next_field=1
        self.reader=reader;self.view=reader.select(**scope);self.cards={};self.ledger={};self.calls=[]
        self.context=deepcopy(self.view['context'])
        if not scope and reader.preparation is not None:
            # Zero-record/failed Plan steps also belong to a full-run analysis.
            self.context['plan_steps']=deepcopy(reader.preparation.query_context.get('manifest',{}).get('plan_steps',[]))
            self.context['collections']=deepcopy(reader.preparation.source_collections)
            self.context['plan_material_status']=deepcopy(reader.plan_material_status)
        self.graph={};self.requests=[];self.readbacks=[];self.readback_outcomes=[];self.level_costs=[];self.halted=False;self.card_states={}
        self.identities=[dict(mention=u.get('mention'),binding={k:v for k,v in u.get('binding',{}).items()
            if k in ('original_mention','status','parent_gene','parent_gene_id','scope')}) for u in self.view['context'].get('identities',[])]
        out=Path(output_dir);out.mkdir(parents=True,exist_ok=True)
        self.record_map={f'R{i+1:06d}':sid for i,sid in enumerate(self.view['materials'])}
        alias_materials={rid:self.view['materials'][sid] for rid,sid in self.record_map.items()}
        self.subject_catalog,self.record_subjects=scope_catalog(alias_materials,self.context.get('identities',[]))
        references={rid:self.view['references'][sid] for rid,sid in self.record_map.items()}
        # Dir identity = what Agent 2 reads (verified view + run context) + what it sends: model contract and the full
        # extraction/synthesis requests (instruction text, schema, derived inputs: subject catalog, identities, question
        # context) with no records. Source file bytes and code files stay out: an edit that leaves all of these unchanged
        # keeps the dir resumable.
        identity=dict(source_run_id=reader.run_id,question=self.view['original_question'],scope=self.view['scope'],
            material_view=digest(dict(view=self.view,context=self.context)),model_contract=self.adapter.contract,
            extraction_contract=digest(self.adapter.request('extract',self._payload(),Extraction)),
            synthesis_contract=digest(self.adapter.request('synthesize',self._payload(),Synthesis)))
        fingerprint=digest(identity)
        source_files={k:self.view['material_delivery'].get(k) for k in ('preparation_file','execution_file')}
        source_files.update(summary_file=str(reader.summary_path),organization_file=reader.organization_path)
        manifest_path=out/'manifest.json'
        present=manifest_path.exists()
        saved=json.loads(manifest_path.read_text(encoding='utf8')) if present else None
        # Present = owned by some run: a malformed one ({}, null, no hash) is refused, never overwritten as if absent.
        if present and not (isinstance(saved,dict) and isinstance(saved.get('input_hash'),str)
                                      and isinstance(saved.get('migrated_from',''),str)):
            raise ValueError('Output directory manifest.json is not a valid Agent 2 manifest; '
                             'write this run to a new output directory')
        legacy=saved.get('migrated_from') if saved is not None and saved['input_hash']==fingerprint else None
        if saved is not None and saved['input_hash']!=fingerprint:
            legacy=self._main_scheme_hash(saved,reader,source_files)
            if legacy is None:
                raise ValueError('Output directory belongs to an incompatible material view/question/scope/model contract; '
                                 'write this run to a new output directory')
        if saved is None or saved['input_hash']!=fingerprint:
            save(manifest_path,dict(input_hash=fingerprint,**identity,sources={k:p for k,p in source_files.items() if p},
                                    **({'migrated_from':legacy} if legacy else {})))
        self.run_dir=out/f'run_{len(list(out.glob("run_*")))+1:03d}';self.run_dir.mkdir(exist_ok=False)
        for folder in ('cards','synthesis','model_calls'):(self.run_dir/folder).mkdir()
        save(self.run_dir/'material_context.json',self.context)
        cache=out/'completed_cards';cache.mkdir(exist_ok=True)
        plan=[];all_units={};cache_keys={};reused=[]
        for rid,material in alias_materials.items():
            card,texts=native_card(rid,material,references[rid]);key=digest([fingerprint,rid,card,texts]);cache_keys[rid]=key
            self.ledger[rid]=dict(snapshot_id=self.record_map[rid],native_card='ready',extraction='pending' if texts else 'not_required',
                                  synthesis='pending',citation_status='not_cited',units={},unclassified_fields=card['unclassified_text_fields'],source_status=material.get('group_scopes',{}))
            cache_path=cache/f'{key[:16]}.json';expected=key
            if legacy and not cache_path.exists():  # completed under the main-scheme hash; re-verified below as any cached card
                expected=digest([legacy,rid,card,texts]);cache_path=cache/f'{expected[:16]}.json'
            if cache_path.exists():
                cached=json.loads(cache_path.read_text(encoding='utf8'))
                if cached['cache_key']!=expected:raise ValueError('Completed-card cache key collision')
                if cached.get('card_hash')!=digest(cached['card']):raise ValueError('Completed-card cache content differs from its stored version')
                if cached.get('unit_states_hash')!=digest(cached['unit_states']):raise ValueError('Cached extraction dispositions differ from their stored version')
                if any(cached['card'][k]!=card[k] for k in ('record_id','kind','source','anchors','native_entries','facts','reference','unclassified_text_fields')):
                    raise ValueError('Cached native card differs from original source')
                for f in cached['card']['findings']:
                    for span in f['spans']:
                        original=resolve_json_pointer(material['raw_record'],span['field_path'])
                        if span['record_id']!=rid or original[span['start']:span['end']]!=span['quote']:
                            raise ValueError('Cached quote differs from original source positions')
                self.cards[rid]=cached['card']
                self.ledger[rid]['units']=deepcopy(cached['unit_states'])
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
            batches=self._pack(plan,lambda groups:self._text_payload([u for group in groups for u in group]),Extraction,'extract') if plan else []
        except CapacityError as exc:
            batches=[]
            for row in self.ledger.values():
                if row['extraction']=='pending':row.update(extraction='capacity_blocked',error=str(exc))
        save(self.run_dir/'text_plan.json',list(all_units.values()));save(self.run_dir/'initial_ledger.json',self.ledger)
        for batch in batches:
            units=[u for group in batch for u in group]
            if self.halted:break
            try:
                parsed=self._call('extract',self._text_payload(units),Extraction)
                findings=validate_extraction(parsed,units)
                self.calls[-1]['absent']=list(parsed.absent)  # batch-scoped audit notes; never reach cards or synthesis
                save(self.run_dir/'model_calls.json',self.calls)  # _call saved the row before absent -> resave, an interrupted run keeps it
                for finding in findings:self.cards[finding['spans'][0]['record_id']]['findings'].append(finding)
                extracted={key for f in parsed.findings for key in f.quotes}
                for unit in units:
                    key=unit['unit_id'];state=self.ledger[unit['record_id']]['units'][key]
                    state.update(status='extracted' if key in extracted else 'reviewed_no_findings' if key in parsed.accounts else
                                 'read_irrelevant' if key in parsed.irrelevant else 'unprocessed',
                                 read_status='read' if key in parsed.accounts or key in parsed.irrelevant else 'not_completed',
                                 reason=parsed.accounts.get(key) or parsed.irrelevant.get(key) or parsed.unprocessed.get(key))
                    paths=self.cards[unit['record_id']].setdefault('extraction_artifacts',[])
                    if self.calls[-1]['artifact'] not in paths:paths.append(self.calls[-1]['artifact'])
            except Exception as exc:
                self.halted=True
                if self.calls and self.calls[-1]['status']=='response_parsed':
                    self.calls[-1].update(status='validation_failed',error=error_record(exc))
                for unit in units:self.ledger[unit['record_id']]['units'][unit['unit_id']].update(status='failed',read_status='failed',error=error_record(exc))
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
            if row['extraction'] in ('completed','not_required') and not cache_path.exists():
                save(cache_path,dict(cache_key=cache_keys[rid],card_hash=digest(card),card=card,
                     unit_states=deepcopy(row['units']),unit_states_hash=digest(row['units'])))
        # Existing Python derivations are structured cards, not another model extraction task.
        for i,item in enumerate(self.view['context'].get('python_results',[])):
            rid=f'P{i+1:06d}';ref=self.view['references'][item['reference_id']];result=item['result']
            anchors={k:deepcopy(v) for k,v in result.items() if k not in ('rows',)} if 'rows' in result else dict(scope=item['scope'])
            values=result['rows'] if 'rows' in result else [dict(field=k,value=v) for k,v in result.items()]
            self.cards[rid]=dict(record_id=rid,kind='saved_python_derivation',source='python',anchors=anchors,
                native_entries=[dict(pointer=ref['pointer']+'/rows/'+str(j) if 'rows' in result else ref['pointer']+'/'+str(v['field']),
                                     value=deepcopy(v),native_row='rows' in result and isinstance(v,dict),meaning='Saved original Python value and scope; not recomputed') for j,v in enumerate(values)],
                reference=deepcopy(ref),findings=[],text_status='not_required')
            self.cards[rid]['facts']=fact_index(self.cards[rid]['native_entries'])
            references[rid]=ref;save(self.run_dir/'cards'/f'{rid}.json',self.cards[rid])
        # Source/Plan availability is evidence scope, not research interpretation.
        # Send it as positioned nodes, rather than repeating the full ledger per batch.
        if self.ledger:
            for field in ('plan_steps','collections','plan_material_status'):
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
            if self.halted:raise RuntimeError('Model interrupted/invalid; remaining planned work is not completed')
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
                pending_readbacks=[r.model_dump() for r in self.readbacks]  # At most one local reread round.
            else:raise CapacityError('No analysis-ready cards')
        except Exception as exc:failure=error_record(exc)
        complete=root is not None and failure is None and not pending_readbacks and not any(x['status']=='unresolved' for x in self.readback_outcomes)
        complete=complete and all(r['extraction'] in ('completed','not_required','reused') for r in self.ledger.values())
        complete=complete and not (root or {}).get('pending_record_ids')
        for rid,row in self.ledger.items():
            row['citation_status']='cited' if rid in (root or {}).get('cited_record_ids',[]) else 'not_cited'
            row['synthesis']='completed_selected_scope' if complete else self.card_states.get(rid,{}).get('status','incomplete')
            if not complete and row['synthesis']=='comparison_nodes_ready':row['synthesis']='incomplete'
        proposals=[]
        for origin,need in self.requests:
            draft=Agent2RequestDraft(requested_material=need.requested_material,reason=need.reason,evidence_refs=list(need.references))
            proposal=EvidenceRequest(**draft.model_dump(),local_material=reader.local_request_status(draft,self.view['scope'])).model_dump()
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
        save_agent2_report(report,self.run_dir/'report.json')
        save(self.run_dir/'model_calls.json',self.calls)
        return report

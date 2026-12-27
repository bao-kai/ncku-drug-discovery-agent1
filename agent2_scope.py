"""Native identity checks for staged Agent2 claims; no free-text biomedical judgment."""
from copy import deepcopy
from agent2_nim import digest


def scope_catalog(materials,identities):
    catalog={};record_subjects={}
    def add(key,kind,canonical=None,**data):
        if key:catalog[str(key)]=dict(id=str(canonical or key),kind=kind,**data)
    for rid,m in materials.items():
        raw=m['raw_record'];subjects=[];target=m.get('native_target_id')
        if target:
            add(target,'gene');subjects.append(dict(id=target,kind='gene'))
            native=raw.get('target') or {}
            if native.get('id')==target:add(native.get('approvedSymbol'),'gene',target)
        drug=(raw.get('drug') or {}).get('id') or raw.get('molecule_chembl_id')
        if drug:add(drug,'drug');subjects.append(dict(id=drug,kind='drug'))
        # A ChEMBL target identity does not establish an Ensembl/isoform mapping.
        chembl=raw.get('target_chembl_id')
        if chembl:add(chembl,'target');subjects.append(dict(id=chembl,kind='target'))
        record_subjects[rid]=subjects
    for item in identities:
        binding=item.get('binding') or {}
        if binding.get('status')!='verified':continue
        parent=binding.get('parent_gene_id')
        if not parent:continue
        add(parent,'gene');add(binding.get('parent_gene'),'gene',parent)
        isoforms={iso for match in binding.get('source_matches',[])
                  if match.get('scope')=='source_verified_isoform_parent'
                  for iso in (match.get('isoform') or {}).get('ids',[])}
        for iso in sorted(isoforms):add(iso,'isoform',parent_gene_id=parent)  # set order would follow PYTHONHASHSEED into both prompts
        if len(isoforms)==1:
            add(binding.get('original_mention') or item.get('mention'),'isoform',next(iter(isoforms)),parent_gene_id=parent)
    return catalog,record_subjects


def check_use(subject,role,native_subjects,catalog):
    known=catalog.get(subject.id)
    if known and subject.kind!='unknown' and known['kind']!=subject.kind:
        raise ValueError('Claim subject kind conflicts with verified native identity')
    if not known:return dict(status='unconfirmed',subject=subject.id,role=role)
    same=[n for n in native_subjects if n['kind']==known['kind'] and n['id']==known['id']]
    if same:return dict(status='native_identity_matches',subject=subject.id,role=role)
    # Only compare identities in a comparable native family, never infer from labels.
    target_kinds={'gene','isoform'}
    comparable=[n for n in native_subjects if n['kind']==known['kind'] or n['kind'] in target_kinds and known['kind'] in target_kinds]
    if not comparable:return dict(status='unconfirmed',subject=subject.id,role=role)
    if role in ('support','contradict'):
        raise ValueError('Known native subject scope cannot directly support/contradict this claim subject')
    parent=known.get('parent_gene_id')
    relation='parent_gene_background' if parent and any(n['kind']=='gene' and n['id']==parent for n in comparable) else 'cross_subject_context'
    return dict(status=relation,subject=subject.id,role=role,native_subjects=deepcopy(comparable))


def citation_links(nodes):
    """Batch-local choices; native entities are read-only node metadata."""
    links={}
    for node in nodes:
        previous=node.get('validated_claims')
        if previous is not None:
            choices=[dict(node_id=node['id'],kind='claim',claim_id=key) for key in previous]
        elif 'text' in node:
            choices=[dict(node_id=node['id'],kind='readback')]
        else:
            choices=[]
            for index,item in enumerate(node.get('items',[])):
                if 'native_fact' in item:
                    choices.append(dict(node_id=node['id'],kind='fact',item_index=index,fact_id=item['native_fact']['id']))
                elif 'text_finding' in item:
                    choices.append(dict(node_id=node['id'],kind='finding',item_index=index,finding_index=item['finding_index']))
        for choice in choices:links[f'L{len(links)}']=choice
    return links


def _opposing_evidence(evidence, catalog):
    """Pair roles only within a claim and canonical subject. Indices address this claim's evidence."""
    groups = {}
    for index, use in enumerate(evidence):
        if use['role'] not in ('support', 'contradict'):
            continue
        for name in dict.fromkeys(catalog.get(s, {}).get('id', s) for s in use['subject_ids']):
            group = groups.setdefault(name, {'support': [], 'contradict': []})
            group[use['role']].append(index)
    return {name: group for name, group in groups.items() if group['support'] and group['contradict']}


def _classification(node, link, role, prior_pairs):
    # A claim link can cover several subjects. Only inherit the matched record/subject pair.
    if link['kind'] == 'claim':
        contexts = [check['classification'] for _, check in prior_pairs if 'classification' in check]
        if not contexts:
            return None
        findings = {digest(f): f for ctx in contexts for f in ctx['findings']}
        return dict(study_types=contexts[0]['study_types'], findings=list(findings.values()))
    if 'study_types' not in node:
        return None
    findings = []
    if link['kind'] == 'finding':
        item = node['items'][link['item_index']]
        findings.append(dict(finding_index=item['finding_index'], original_role=role, **item['finding_labels']))
    return dict(study_types=node['study_types'], findings=findings)


def validate_claims(response,nodes,catalog,record_subjects):
    """Normalize real citation lineage separately from whole-batch dependencies."""
    by_id={n['id']:n for n in nodes};links_by_id=citation_links(nodes);used=set();normalized={};pending=set();dispositions={}
    if not set(response.summary_claims)<=response.claims.keys():raise ValueError('Unknown summary claim reference')
    for cid,claim in response.claims.items():
        if cid in response.summary_claims and claim.support_decision != 'supported':
            raise ValueError('Summary claim lacks semantic support')
        if not cid.strip():raise ValueError('Empty claim identifier')
        subjects={s.id:s for s in claim.subjects}
        if len(subjects)!=len(claim.subjects):raise ValueError('Duplicate claim subject')
        evidence=[];seen=set();inherited=[]
        for use in claim.evidence:
            if use.link_id not in links_by_id:raise ValueError('Unknown citation link')
            if len(use.applies_to)!=len(set(use.applies_to)) or any(slot<0 or slot>=len(claim.subjects) for slot in use.applies_to):
                raise ValueError('Citation applicability must select distinct claim-local subject slots')
            link=links_by_id[use.link_id];ref=link['node_id']
            subject_ids=[claim.subjects[slot].id for slot in use.applies_to]
            claim_ids=[link['claim_id']] if link['kind']=='claim' else []
            key=(use.link_id,tuple(use.applies_to),use.role)
            if key in seen:raise ValueError('Duplicate claim evidence use')
            seen.add(key);used.add(ref);node=by_id[ref]
            previous=node.get('validated_claims')
            if previous is not None:
                selected=[previous[k] for k in claim_ids]
                origins=sorted({r for old in selected for e in old['evidence'] for r in e['source_records']})
                # Preserve the already checked pair relation, not a Cartesian
                # product of a merged citation's records and subjects.
                links=[(c['record_id'],[c['subject']]) for old in selected for e in old['evidence'] for c in e['scope_checks']]
                for child_id,old in zip(claim_ids,selected):
                    inherited.extend(deepcopy(old.get('inherited_qualifications',[])))
                    inherited.append(dict(reference_id=ref,claim_id=child_id,limitations=old['limitations'],
                        original_roles=sorted({e['role'] for e in old['evidence']})))
                    if old.get('opposing_evidence'):
                        inherited[-1].update(opposing_evidence=deepcopy(old['opposing_evidence']),
                            comparison_scopes={str(i): e['comparison_scope'] for i,e in enumerate(old['evidence'])
                                               if e['role']=='contradict'},
                            support_reason=old['support_reason'], support_decision=old['support_decision'])
            else:
                origins=list(node['record_ids'])
                links=[]
            checks=[]
            for subject_id in subject_ids:
                canonical=catalog.get(subject_id,{}).get('id',subject_id)
                linked_origins={r for r,prior_subjects in links if any(catalog.get(s,{}).get('id',s)==canonical for s in prior_subjects)}
                # Review replays this ordered list in a different process.
                for origin in sorted(linked_origins) or origins:
                    prior_pairs=[(e,c) for old in selected for e in old['evidence'] for c in e['scope_checks']
                        if c['record_id']==origin and catalog.get(c['subject'],{}).get('id',c['subject'])==canonical] if previous is not None else []
                    if use.role in ('support','contradict') and prior_pairs and not any(e['role'] in ('support','contradict') for e,c in prior_pairs):
                        raise ValueError('A qualified child citation cannot become direct through synthesis')
                    checked=check_use(subjects[subject_id],use.role,record_subjects.get(origin,[]),catalog)
                    if previous is not None and use.role in ('support','contradict') and checked['status']=='native_identity_matches':
                        confirmed_before=any(c['status']=='native_identity_matches' and e['role'] in ('support','contradict') for e,c in prior_pairs)
                        if not confirmed_before:raise ValueError('An unconfirmed/unlinked child claim cannot upgrade to confirmed direct support')
                    context = _classification(node, link, use.role, prior_pairs)
                    if context is not None:
                        checked['classification'] = deepcopy(context)
                    checks.append(dict(record_id=origin,**checked))
            cited=sorted({c['record_id'] for c in checks})
            locator=dict(**link,card_id=node.get('card_id'),reference=deepcopy(node.get('reference',{})))
            if link['kind']=='fact':
                fact=node['items'][link['item_index']]['native_fact']
                locator.update(native_paths=[f['pointer'] for f in fact['fields']],context_fact=fact['context_fact'])
            elif link['kind']=='finding':locator['spans']=[{k:v for k,v in span.items() if k!='quote'} for span in node['items'][link['item_index']]['text_finding']['spans']]
            elif link['kind']=='readback':locator.update(field_path=node['field_path'],start=node['start'],end=node['end'])
            evidence.append(dict(reference_id=ref,claim_ids=claim_ids,subject_ids=subject_ids,role=use.role,
                citation=locator,source_entities={r:deepcopy(record_subjects.get(r,[])) for r in cited},
                source_records=cited,scope_checks=checks))
            if use.role == 'contradict':
                evidence[-1]['comparison_scope'] = use.comparison_scope or 'unclear'
        linked={s for e in evidence for s in e['subject_ids']}
        subject_dispositions={}
        for s in subjects:
            checks=[c for e in evidence for c in e['scope_checks'] if c['subject']==s]
            roles={e['role'] for e in evidence if s in e['subject_ids']}
            status='unconfirmed_no_evidence_link' if s not in linked else 'unconfirmed' if any(c['status']=='unconfirmed' for c in checks) else \
                'qualified_context' if not roles.intersection({'support','contradict'}) else 'known_identity_scope_matches'
            subject_dispositions[s]=dict(status=status,canonical_identity=deepcopy(catalog.get(s)))
        inherited=list({digest(q):q for q in inherited}.values())
        normalized[cid]=dict(**claim.model_dump(exclude={'evidence'}),evidence=evidence,inherited_qualifications=inherited,
                             subject_dispositions=subject_dispositions)
        opposing = _opposing_evidence(evidence, catalog)
        if opposing:
            normalized[cid]['opposing_evidence'] = opposing
    unused=[]
    for group in response.not_used:
        for ref in group.references:
            if ref not in by_id:raise ValueError('Unknown not-used reference')
            unused.append(ref);dispositions[ref]=dict(status=group.status,reason=group.reason)
            if group.status=='unprocessed':pending.update(by_id[ref]['record_ids'])
    if len(unused)!=len(set(unused)) or used&set(unused) or used|set(unused)!=by_id.keys():
        raise ValueError('Every input node must be cited or explicitly not used exactly once')
    for ref in used:dispositions[ref]=dict(status='used_in_claims')
    # Preserve earlier unprocessed work even when a later summary omits it.
    pending.update(r for n in nodes for r in n.get('pending_record_ids',[]))
    return dict(claims=normalized,dispositions=dispositions,pending_record_ids=sorted(pending),
                cited_record_ids=sorted({r for c in normalized.values() for e in c['evidence'] for r in e['source_records']}))

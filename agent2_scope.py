"""Native identity checks for staged Agent2 claims; no free-text biomedical judgment."""
import re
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


def _comparable_opposition(claim, graph):
    # Follow each cited subject through the exact child claim. A sibling use
    # can mention the same subject without citing that child's opposition.
    pending = [(claim, None)]
    seen = set()
    while pending:
        current, subject = pending.pop()
        for name, pair in current.get('opposing_evidence', {}).items():
            if subject is None or name == subject:
                if any(current['evidence'][i]['comparison_scope'] == 'comparable' for i in pair['contradict']):
                    return True
        for use in current['evidence']:
            for child in use['claim_ids']:
                for key in use['subject_ids']:
                    identity = current['subject_dispositions'][key]['canonical_identity']
                    name = (identity or {}).get('id', key)
                    link = (use['reference_id'], child, name)
                    if link in seen or (subject is not None and name != subject):
                        continue
                    seen.add(link)
                    pending.append((graph[use['reference_id']]['validated_claims'][child], name))
    return False


QUESTION_CONTRACT = 'question_feedback_v1'


def request_links(answers, needs):
    """A gap can refer to an already selected lookup but cannot authorize one."""
    selected = {n['request_id'] for n in needs if n.get('request_id')}
    links = {}
    for row in answers:
        ids = row.request_ids
        result = dict(linked=[], rejected=[], stated=ids is not None)
        links[row.question_id] = result
        if ids is None:
            continue
        if not isinstance(ids, list):
            result['rejected'].append(dict(reason='invalid_list'))
            continue
        for key in ids:
            if not isinstance(key, str):
                result['rejected'].append(dict(reason='invalid_id'))
            elif not row.gap:
                result['rejected'].append(dict(request_id=key, reason='no_gap'))
            elif key not in selected:
                result['rejected'].append(dict(request_id=key, reason='not_selected'))
            elif key in result['linked']:
                result['rejected'].append(dict(request_id=key, reason='duplicate'))
            else:
                result['linked'].append(key)
    return links


def withheld_reason(rows, claims):
    return ('insufficient_fields' if any(claims[cid].get('field_gaps')
            for row in rows.values() for cid in row['claim_ids']) else 'ungrounded_subject')


def question_report(context, root, calls, references):
    """Join only the last root's judgments to source states and actual lookup outcomes."""
    coverage = context['question_coverage']
    review = (root or {}).get('question_review', {})
    answers = {a['question_id']: a for a in (root or {}).get('result', {}).get('question_assessments', [])}
    history = {}
    for call in calls:
        for flag in call.get('origin_flags') or []:
            if 'proposal_number' not in flag:
                continue
            for qid, gap in flag.get('question_gaps', {}).items():
                history.setdefault(qid, {})[flag['request_id']] = dict(
                    gap=gap, status=call['status'], call_id=call['call_id'])
    rows = []
    for item in coverage['items']:
        qid = item['question_id']
        answer = answers.get(qid, {})
        lookups = history.get(qid, {})
        selection = review.get('request_links', {}).get(qid, {})
        for key in selection.get('linked', []):
            lookups.setdefault(key, dict(gap=answer['gap'], status='proposed_not_executed', call_id=None))
        claims = {cid: dict(statement=root['validated_claims'][cid]['statement'],
                            support_decision=root['validated_claims'][cid]['support_decision'],
                            source_records=records)
                  for cid, records in review.get('claim_sources', {}).get(qid, {}).items()}
        cited = {rid for claim in claims.values() for rid in claim['source_records']}
        for lookup in lookups.values():
            records = [rid for rid, ref in references.items() if rid.startswith('R') and lookup['call_id']
                       and ref.get('call_id') == lookup['call_id']]
            lookup.update(records=records, cited_records=[rid for rid in records if rid in cited])
        rows.append(dict(question_id=qid, quote=item['quote'], request_links=selection,
                         retrieval=[context['plan_material_status'][i] for i in item['plan_status_indices']],
                         answer_status=answer.get('answer_status'), evidence_consistency=answer.get('evidence_consistency'),
                         reason=(withheld_reason({qid:review['withheld'][qid]}, root['validated_claims'])
                                 if qid in review.get('withheld', {}) else answer.get('reason')),
                         gap=answer.get('gap'), claims=claims, lookups=lookups))
    return dict(basis=coverage['basis'], status=review.get('status','not_assessed'),
                reason=review.get('reason') if root else 'no_root',
                provisional=review.get('provisional',True), items=rows)


def validate_assessments(response, coverage, claims, graph, *, withheld=None):
    """Resolve model judgments only through validated claims from this synthesis."""
    expected = {item['question_id'] for item in coverage['items']}
    ids = [row.question_id for row in response.question_assessments]
    if len(ids) != len(expected) or set(ids) != expected:
        raise ValueError('Question assessments must cover each question exactly once')
    links = {}
    for row in response.question_assessments:
        refs = row.claim_ids
        if len(set(refs)) != len(refs) or not set(refs) <= claims.keys():
            raise ValueError('Duplicate or unknown assessment claim')
        if row.answer_status != 'addressed' and not row.gap:
            raise ValueError('Incomplete answer requires a gap')
        decisions = {claims[c]['support_decision'] for c in refs}
        if (withheld is not None and row.answer_status == 'addressed' and 'supported' not in decisions
                and any(claims[c].get('ungrounded_subjects') or claims[c].get('field_gaps') for c in refs)):
            withheld[row.question_id] = row.model_dump(mode='json')
            continue
        if row.answer_status == 'addressed' and (row.gap is not None or 'supported' not in decisions):
            raise ValueError('Full answer requires a supported claim and no remaining gap')
        if row.answer_status == 'partly_addressed' and not decisions.intersection({'supported','needs_review'}):
            raise ValueError('Partial answer requires a cited claim that is not unsupported')
        if row.answer_status == 'not_addressed' and 'supported' in decisions:
            raise ValueError('Unanswered item cannot claim a supported answer')
        comparable = any(_comparable_opposition(claims[cid], graph) for cid in refs)
        if row.evidence_consistency == 'consistent' and comparable:
            raise ValueError('Comparable opposing evidence cannot be called consistent')
        if row.evidence_consistency == 'conflicting' and not comparable:
            raise ValueError('Conflict requires comparable linked opposing evidence')
        if not refs and row.evidence_consistency != 'unclear':
            raise ValueError('Consistency judgment requires cited evidence')
        links[row.question_id] = {}
        for cid in refs:
            records = sorted({r for use in claims[cid]['evidence'] for r in use['source_records']})
            if not records:
                raise ValueError('Assessment claim has no source record')
            links[row.question_id][cid] = records
    return links


LINK_CONTRACT = 'direct_links_v1'


def record_links(record_subjects):
    by_identity = {}
    missing = []
    for rid, subjects in record_subjects.items():
        if not subjects:
            missing.append(rid)
        for key in dict.fromkeys(s['id'] for s in subjects):
            by_identity.setdefault(key, []).append(rid)
    return dict(by_identity=by_identity, without_native_identity=missing)


SUBJECT_CONTRACT = 'subject_grounding_v1'


def subject_basis(subject, quotes, native, catalog):
    """Count only literal mentions and verified aliases, never model labels."""
    if not subject or not subject.strip():
        return 'unspecified'
    known = catalog.get(subject)
    if known and any(n['id'] == known['id'] and n['kind'] == known['kind'] for n in native):
        return 'native_identity_matches'
    terms = {subject}
    if known:
        terms.update(name for name, entry in catalog.items()
                     if entry['id'] == known['id'] and entry['kind'] == known['kind'] and len(name) > 1)
    for quote in quotes:
        if any(re.search(r'(?<![\w-])' + re.escape(term) + r'(?![\w-])', quote) for term in terms):
            return 'quoted_mention'
    return 'unconfirmed'


def _mention_basis(subject, node, link, catalog, prior_pairs):
    if link['kind'] == 'claim':
        return next((c['status'] for e,c in prior_pairs if e['role'] == 'support'
                     and c['status'] in ('quoted_mention', 'native_study_id', 'native_disease_id', 'record_id')), None)
    if subject.kind in ('study','unknown') and subject.id in node['record_ids']:
        return 'record_id'
    if link['kind'] == 'readback':
        texts = [node['text']]
    elif link['kind'] == 'finding':
        texts = [s['quote'] for s in node['items'][link['item_index']]['text_finding']['spans']]
    else:
        fields = node['items'][link['item_index']]['native_fact']['fields']
        for field in fields:
            if str(field.get('value') or '') != subject.id:
                continue
            path = field['pointer']
            if subject.kind in ('disease','unknown') and path in (
                    '/disease/id','/disease/name','/diseaseId','/diseaseName'):
                return 'native_disease_id'
            if subject.kind in ('study','unknown') and (
                    path in ('/protocolSection/identificationModule/nctId','/pmid','/doi')
                    or (path == '/id' and node.get('kind') == 'publication_record')):
                return 'native_study_id'
        return None
    return subject_basis(subject.id, texts, [], catalog)


# A record identifier can locate a row without establishing its measured property.
PROPERTY_PATHS = {
    'native_tractability': ('/tractability',),
    'native_expression': ('/median',),
    'native_mechanism': ('/mechanism_of_action', '/action_type'),
    'disease_target_association': ('/score', '/datasourceScores'),
}


def _property_value(field, paths):
    pointer = field['pointer']
    for path in paths:
        if pointer != path and not pointer.startswith(path + '/'):
            continue
        value = field.get('value')
        if isinstance(value, dict):
            value = value.get('value' if path == '/tractability' else 'score')
        # Zero and False are observations too.
        return value is not None and not isinstance(value, (list, dict)) and str(value).strip() != ''
    return False


def field_gaps(evidence, nodes, catalog):
    """Require the property on the same direct record/subject/role, including across split nodes."""
    required, covered = {}, set()
    for use in evidence:
        if use['role'] not in ('support', 'contradict'):
            continue
        loc = use['citation']
        node = nodes[loc['node_id']]
        if loc['kind'] == 'claim':
            child = node['validated_claims'][loc['claim_id']]
            for gap in child.get('field_gaps', []):
                canonical = catalog.get(gap['subject'], {}).get('id', gap['subject'])
                for sid in use['subject_ids']:
                    if (gap['record_id'] in use['source_records']
                            and catalog.get(sid, {}).get('id', sid) == canonical):
                        required[(gap['record_id'], sid, use['role'])] = gap['required_paths']
            continue
        paths = PROPERTY_PATHS.get(node.get('kind'))
        if not paths or loc['kind'] != 'fact':
            continue
        fields = node['items'][loc['item_index']]['native_fact']['fields']
        for sid in use['subject_ids']:
            key = (node['card_id'], sid, use['role'])
            required[key] = list(paths)
            if any(_property_value(f, paths) for f in fields):
                covered.add(key)
    return [dict(record_id=r, subject=s, role=role, required_paths=paths)
            for (r,s,role),paths in required.items() if (r,s,role) not in covered]


def _native_direction(ref):
    if ref.get('source') == 'open_targets':
        path = ref.get('native_pointer', '')
        for prefix, direction in (('/disease/associatedTargets/rows/', 'disease_to_targets'),
                                  ('/target/drugAndClinicalCandidates/rows/', 'target_to_drugs'),
                                  ('/target/baselineExpression/rows/', 'target_to_expression')):
            if path.startswith(prefix):
                return direction
    return None


def collection_directions(nodes, references):
    result = {}
    for node in nodes:
        directions = {_native_direction(references.get(rid, {})) for rid in node['record_ids']}
        directions.discard(None)
        if directions:
            result[node['id']] = sorted(directions)
    return result


def directed_collections(collections, references):
    # A merged node may span multiple calls. Bind counts to their own call only.
    by_call = {}
    for ref in references.values():
        by_call.setdefault(ref['call_id'], set()).add(_native_direction(ref))
    rows = []
    for row in collections:
        directions = by_call.get(row['datasource_id'], set())
        if len(directions) == 1 and None not in directions:
            row = dict(row, direction=next(iter(directions)))
        rows.append(row)
    return rows


def validate_claims(response,nodes,catalog,record_subjects, *, subject_grounding=False, field_checks=False, link_checks=False):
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
                    if subject_grounding and checked['status'] == 'unconfirmed':
                        basis = _mention_basis(subjects[subject_id], node, link, catalog, prior_pairs)
                        if basis:
                            checked['status'] = basis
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
            if status == 'known_identity_scope_matches' and any(c['status']=='quoted_mention' for c in checks):
                status = 'quoted_mention'
            subject_dispositions[s]=dict(status=status,canonical_identity=deepcopy(catalog.get(s)))
        inherited=list({digest(q):q for q in inherited}.values())
        normalized[cid]=dict(**claim.model_dump(exclude={'evidence'}),evidence=evidence,inherited_qualifications=inherited,
                             subject_dispositions=subject_dispositions)
        if subject_grounding and claim.support_decision == 'supported':
            missing = []
            for sid in subjects:
                direct = [c for e in evidence if e['role'] == 'support'
                          for c in e['scope_checks'] if c['subject'] == sid]
                # A quote may ground another citation from the same record only.
                confirmed = {}
                for check in direct:
                    key = check['record_id'] if link_checks else sid
                    confirmed[key] = confirmed.get(key, False) or check['status'] != 'unconfirmed'
                if sid not in linked or not all(confirmed.values()):
                    missing.append(sid)
            if missing:
                normalized[cid].update(support_decision='needs_review', model_support_decision='supported',
                                       ungrounded_subjects=missing)
        if field_checks:
            gaps = field_gaps(evidence, by_id, catalog)
            if gaps:
                normalized[cid]['field_gaps'] = gaps
                if claim.support_decision == 'supported':
                    normalized[cid].update(support_decision='needs_review', model_support_decision='supported')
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

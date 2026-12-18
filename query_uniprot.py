"""Basic human target identity and protein isoform lists; no isoform deep retrieval."""
from datetime import datetime,timezone
from urllib.parse import urlparse
import re
import requests
from source_http import request, record_failure
from diagnosis_stream import redact

ENDPOINT='https://rest.uniprot.org/uniprotkb/search'
FIELDS='accession,id,gene_names,protein_name,organism_id,cc_alternative_products,xref_ensembl'


def normal(value):return re.sub(r'[^a-z0-9]','',value.casefold())


def search_lead(mention):
    # A suffix can suggest a query, but can NEVER verify a parent relationship.
    value=mention.strip()
    if re.fullmatch(r'[A-Z0-9]{6,10}-\d+',value,re.I):return value.rsplit('-',1)[0]
    return re.sub(r'(?:\s+isoform\s+\S+|\.\d+)$','',value,flags=re.I)


def explicit_targets(plan):
    question=plan.original_question
    return [e for e in plan.entities if e.entity_type=='target' and
            re.search(r'(?<![A-Za-z0-9_])'+re.escape(e.mention)+r'(?![A-Za-z0-9_])',question,re.I)]


def lookup_target(mention, *, gene_id=None):
    lead=gene_id if gene_id and re.fullmatch(r'ENSG\d+(?:\.\d+)?',gene_id) else search_lead(mention)
    escaped=lead.replace('\\','\\\\').replace('"','\\"')
    if re.fullmatch(r'ENSG\d+(?:\.\d+)?',lead):
        clause=f'xref:ensembl-{lead.split(".")[0]}'
    elif re.fullmatch(r'(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})',lead,re.I):
        clause=f'accession:{lead}'
    else:
        clause=f'gene_exact:"{escaped}" OR protein_name:"{escaped}"'
    params=dict(query=f'({clause}) AND (organism_id:9606)',format='json',fields=FIELDS,size=500)
    result=dict(source='uniprot',source_url=requests.Request('GET',ENDPOINT,params=params).prepare().url,
        retrieved_at=datetime.now(timezone.utc).isoformat(),query_parameters=params,search_lead=lead,
        status='error',raw_pages=[],entries=[],isoform_list_state='not_obtained',error=None,http_attempts=[])
    url=ENDPOINT;seen=set()
    try:
        while url:
            if url in seen:raise ValueError('Repeated UniProt pagination URL')
            seen.add(url)
            response=request(requests.get,'GET',url,audit=result['http_attempts'],params=params if url==ENDPOINT else None,timeout=30)
            response.raise_for_status();payload=response.json()
            result['raw_pages'].append(payload)
            for index,entry in enumerate(payload['results']):
                if entry.get('organism',{}).get('taxonId')!=9606:raise ValueError('UniProt organism mismatch')
                result['entries'].append(dict(**basic_entry(entry),raw_pointer=f'/raw_pages/{len(result["raw_pages"])-1}/results/{index}'))
            url=response.links.get('next',{}).get('url')
            if url and (urlparse(url).scheme!='https' or urlparse(url).netloc!='rest.uniprot.org'):
                raise ValueError('Invalid UniProt continuation origin')
        result['status']='success' if result['entries'] else 'not_found'
        if any(e['isoforms'] for e in result['entries']):result['isoform_list_state']='obtained_from_returned_entries'
    except (requests.RequestException,ValueError,KeyError,TypeError) as exc:
        record_failure(result['http_attempts'],exc)
        result['error']=f'{type(exc).__name__}: {redact(str(exc))}'
    result['http_get_attempt_count']=len(result['http_attempts'])
    return result


def basic_entry(entry):
    isoforms=[]
    for index,comment in enumerate(entry.get('comments',[])):
        if comment.get('commentType')!='ALTERNATIVE PRODUCTS':continue
        for number,isoform in enumerate(comment.get('isoforms',[])):
            isoforms.append(dict(ids=isoform.get('isoformIds',[]),name=isoform.get('name'),
                synonyms=isoform.get('synonyms',[]),pointer=f'/comments/{index}/isoforms/{number}'))
    genes=entry.get('genes',[])
    ensembl=sorted({p['value'].split('.')[0] for ref in entry.get('uniProtKBCrossReferences',[])
                   if ref.get('database')=='Ensembl' for p in ref.get('properties',[])
                   if p.get('key')=='GeneId' and re.fullmatch(r'ENSG\d+(?:\.\d+)?',p.get('value',''))})
    return dict(accession=entry['primaryAccession'],entry_name=entry.get('uniProtkbId'),
        protein_name=entry.get('proteinDescription'),genes=genes,ensembl_gene_ids=ensembl,
        organism=entry.get('organism'),isoforms=isoforms,
        isoform_list_state='obtained' if isoforms else 'not_obtained_not_evidence_of_absence')


def bind_mention(mention,result):
    matches=[]
    for entry in result.get('entries',[]) if result.get('status')=='success' else []:
        gene_names=[n['value'] for g in entry['genes'] for k in ['geneName','synonyms']
                    for n in ([g[k]] if isinstance(g.get(k),dict) else g.get(k,[])) if n.get('value')]
        primary=[g['geneName']['value'] for g in entry['genes'] if g.get('geneName',{}).get('value')]
        for isoform in entry['isoforms']:
            labels=[*isoform['ids'],*(n['value'] for n in [isoform.get('name') or {},*isoform['synonyms']] if n.get('value'))]
            labels += [gene+' isoform '+(isoform.get('name') or {}).get('value','') for gene in primary]
            if any(normal(mention)==normal(label) for label in labels):
                matches.append(dict(entry=entry,scope='source_verified_isoform_parent',isoform=isoform))
        if any(normal(mention)==normal(name) for name in gene_names+[entry['accession']]):
            matches.append(dict(entry=entry,scope='gene_or_canonical_protein_identity'))
    parents={g['geneName']['value'] for m in matches for g in m['entry']['genes'] if g.get('geneName',{}).get('value')}
    gene_ids={i for m in matches for i in m['entry']['ensembl_gene_ids']}
    verified=len(parents)==1 and bool(matches)
    return dict(original_mention=mention,status='verified' if verified else 'unresolved',
        parent_gene=next(iter(parents)) if verified else None,
        parent_gene_id=next(iter(gene_ids)) if verified and len(gene_ids)==1 else None,
        scope='gene_background_for_specified_isoform' if verified and any(m['scope']=='source_verified_isoform_parent' for m in matches) else
              'gene_or_canonical_protein_identity' if verified else 'unconfirmed_no_parent_substitution',
        source_matches=[dict(accession=m['entry']['accession'],scope=m['scope'],**({'isoform':m['isoform']} if 'isoform' in m else {})) for m in matches],
        limitation='Parent-gene observations are background, never isoform-specific evidence. Missing isoform lists mean not obtained, not nonexistent.')

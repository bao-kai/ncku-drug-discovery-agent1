"""Synthetic source responses verify contracts, not live CLDN18.2 alias availability."""
from copy import deepcopy
import json
import pytest
import query_uniprot as u
from query_uniprot import lookup_target as real_lookup
from plan_execution import PlanExecutor
from test_agent1_new_bindings import entity,step,payload


def native(gene='GENE1', accession='P12345', gene_id='ENSG00000000001'):
    return dict(primaryAccession=accession,uniProtkbId='TEST_HUMAN',
        organism={'taxonId':9606},genes=[{'geneName':{'value':gene},'synonyms':[{'value':'ALIAS1'}]}],
        comments=[{'commentType':'ALTERNATIVE PRODUCTS','isoforms':[
            {'isoformIds':[accession+'-2'],'name':{'value':'Isoform two'},'synonyms':[{'value':gene+'.2'}]}]}],
        uniProtKBCrossReferences=[{'database':'Ensembl','properties':[{'key':'GeneId','value':gene_id+'.1'}]}])


def response(entry=None):
    row=native() if entry is None else entry
    return dict(status='success',entries=[u.basic_entry(row)],raw_pages=[{'results':[row]}],
        source_url=u.ENDPOINT,retrieved_at='2026-11-24T00:00:00+00:00',isoform_list_state='obtained')


class Reply:
    def __init__(self, rows, next_url=None):
        self.rows=rows;self.links={'next':{'url':next_url}} if next_url else {}
    def raise_for_status(self):pass
    def json(self):return {'results':self.rows}


def test_http_adapter_pagination_raw_provenance_and_missing_list(monkeypatch):
    rows=[Reply([native()],u.ENDPOINT+'?cursor=next'),Reply([{**native('GENE2','P12346'),'comments':[]}])]
    calls=[]
    monkeypatch.setattr(u.requests,'get',lambda url,**kw:calls.append((url,kw)) or rows.pop(0))
    result=real_lookup('GENE1')
    assert result['status']=='success' and len(result['raw_pages'])==2
    assert result['entries'][1]['isoform_list_state']=='not_obtained_not_evidence_of_absence'
    assert result['entries'][0]['raw_pointer']=='/raw_pages/0/results/0'
    assert calls[1][1]['params'] is None
    assert 'organism_id:9606' in calls[0][1]['params']['query']


@pytest.mark.parametrize('mention,gene_id,expected',[
    ('ALIAS1','ENSG00000000001','xref:ensembl-ENSG00000000001'),
    ('P12345-2',None,'accession:P12345'),('GENE1',None,'gene_exact:"GENE1"')])
def test_lookup_uses_native_identifiers_or_named_query(monkeypatch,mention,gene_id,expected):
    seen=[]
    monkeypatch.setattr(u.requests,'get',lambda url,**kw:seen.append(kw['params']['query']) or Reply([]))
    r=real_lookup(mention,gene_id=gene_id)
    assert expected in seen[0] and r['status']=='not_found'
    assert r['isoform_list_state']=='not_obtained'


def test_partial_pages_error_preserves_native_material(monkeypatch):
    calls=[]
    def get(*a,**kw):
        calls.append(1)
        if len(calls)==1:return Reply([native()],u.ENDPOINT+'?cursor=next')
        raise u.requests.Timeout('test timeout')
    monkeypatch.setattr(u.requests,'get',get)
    r=real_lookup('GENE1')
    assert r['status']=='error' and r['raw_pages'] and r['entries']
    assert u.bind_mention('GENE1.2',r)['status']=='unresolved'


def test_suffix_is_not_proof_of_parent_and_ambiguity_not_silently_chosen():
    r=response();r['entries'][0]['isoforms'][0]['synonyms']=[]
    assert u.bind_mention('GENE1.2',r)['status']=='unresolved'
    r=response()
    assert u.bind_mention('GENE1.2',r)['scope']=='gene_background_for_specified_isoform'
    other=u.basic_entry(native('OTHER'));other['isoforms'][0]['synonyms']=[{'value':'GENE1.2'}]
    r['entries'].append(other)
    assert u.bind_mention('GENE1.2',r)['status']=='unresolved'


def test_named_targets_only_deduplicated_aliases_and_saved_before_graphql(monkeypatch,tmp_path):
    p=payload([entity('a','GENE1','target','ENSG00000000001'),entity('b','ALIAS1','target','ENSG00000000001')],
        [step('resolve','resolve_targets',['a','b'],['open_targets'])])
    p.original_question='GENE1 and ALIAS1'
    seen=[];out=tmp_path/'execution.json'
    monkeypatch.setattr(u,'lookup_target',lambda **kw:seen.append(kw) or response())
    import plan_execution as x
    def graphql(query,variables):
        assert json.loads(out.read_text(encoding='utf-8'))['uniprot_calls'][0]['raw_response']['raw_pages']
        return {'target':{'id':variables['ensemblId'],'approvedSymbol':'GENE1'}}
    monkeypatch.setattr(x.ot,'_graphql',graphql)
    result=PlanExecutor().run(p,out)
    assert result['status']=='completed',result
    assert len(seen)==1 and len(result['uniprot_targets'])==2
    assert len(result['uniprot_calls'])==1
    assert result['manifest']['entities'][1]['mention']=='ALIAS1'


def test_isoform_parent_is_background_and_unknown_parent_blocks(monkeypatch):
    p=payload([entity('a','GENE1.2')],[step('resolve','resolve_target',['a'],['open_targets']),
        step('tract','retrieve_tractability',['a'],['open_targets'],['resolve'])])
    monkeypatch.setattr(u,'lookup_target',lambda **kw:response())
    import plan_execution as x
    monkeypatch.setattr(x.ot,'_graphql',lambda query,variables:{'target':{'id':variables['ensemblId'],'approvedSymbol':'GENE1',
        **({'tractability':[]} if 'tractability' in query else {})}})
    result=PlanExecutor().run(p)
    assert result['status']=='completed',result
    resolved=result['steps'][0]['result']['entities'][0]
    assert resolved['evidence_scope']=='gene_background_for_specified_isoform'
    assert result['manifest']['entities'][0]['mention']=='GENE1.2'
    r=response();r['entries'][0]['isoforms']=[]
    monkeypatch.setattr(u,'lookup_target',lambda **kw:r)
    result=PlanExecutor().run(p)
    assert result['status']=='incomplete' and result['steps'][1]['status']=='blocked'
    assert result['calls']==[]


def test_source_failure_does_not_block_known_gene_query(monkeypatch):
    p=payload([entity('a','GENE1',id='ENSG00000000001')],
        [step('resolve','resolve_target',['a'],['open_targets'])])
    monkeypatch.setattr(u,'lookup_target',lambda **kw:{'status':'error','entries':[],'error':'unavailable'})
    import plan_execution as x
    monkeypatch.setattr(x.ot,'_graphql',lambda query,variables:{'target':{'id':variables['ensemblId'],'approvedSymbol':'GENE1'}})
    r=PlanExecutor().run(p)
    assert r['status']=='completed' and r['uniprot_targets'][0]['source_status']=='error'
    assert r['uniprot_targets'][0]['isoform_list_state']=='not_obtained'


def test_discovery_entities_and_substrings_are_not_explicit_targets():
    p=payload([entity('a','GENE1'),entity('b','GENERATED'),entity('c','MET')],
        [step('resolve','resolve_targets',['a','b','c'],['open_targets'])])
    p.original_question='GENE1 in metastatic disease'
    assert [e.entity_ref for e in u.explicit_targets(p)]==['a']


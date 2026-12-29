"""Offline extraction budget audit. Never invokes a client or writes to a saved run."""
from collections import Counter
from dataclasses import dataclass, asdict
import json
import hashlib
from functools import lru_cache
import subprocess
from pathlib import Path

from agent2_evidence import native_card
from agent2_material import Agent2MaterialReader, analysis_context
from agent2_nim import AGENT2, NimAgent2Adapter, _output_example, digest
from agent2_scope import scope_catalog
from agent2_workflow import Agent2EvidenceWorkflow
from nemotron_tokenizer import load_token_counter, TOKENIZER_SHA256


@dataclass(frozen=True)
class Scenario:
    classified: bool = True
    evidence: int = 2
    settings: int = 2
    quote_chars: int = 160
    reasoning: int = 2048 if AGENT2.parameters()['extra_body']['chat_template_kwargs']['enable_thinking'] else 0
    findings: int = 1


CASES = dict(off=Scenario(classified=False, reasoning=0), current=Scenario(),
             one_evidence=Scenario(evidence=1), one_setting=Scenario(settings=1),
             short_quote=Scenario(quote_chars=80), no_reasoning=Scenario(reasoning=0),
             two_findings=Scenario(findings=2),off_reserve=Scenario(classified=False,reasoning=2048),
             empty_labels=Scenario(evidence=0,settings=0),larger_reserve=Scenario(reasoning=4096))


def example(units, case):
    data = _output_example({'text_units':units}, hosted=True, classified=case.classified)
    if case.classified:
        for finding, unit in zip(data['findings'], units):
            for field, count in [('evidence_types',case.evidence), ('settings',case.settings)]:
                finding[field] = finding[field][:count]
                for label in finding[field]:
                    label['quote'] = unit['text'][:case.quote_chars]
    data['findings'] *= case.findings
    return data


def size(counter, obj):
    return counter(json.dumps(obj,ensure_ascii=False,separators=(',',':')))


class AuditAdapter(NimAgent2Adapter):
    def __init__(self, counter, case):
        super().__init__(counter=counter)
        self.case = case

    def complete(self,*args,**kwargs):
        raise RuntimeError('Offline audit cannot invoke inference')

    def measure(self,payload,schema):
        req = self.request('extract',payload,schema)
        units = payload['text_units']
        return dict(units=len(units),input=size(self.counter,req),
                    output=size(self.counter,example(units,self.case)),
                    reasoning=self.case.reasoning,limit=req['max_tokens'])

    def fits(self,stage,payload,schema):
        row = self.measure(payload,schema)
        return row['output']+row['reasoning']<=row['limit'] and row['input']+row['limit']<=self.bound


def replay(flow, records, counter, case):
    adapter = flow.adapter = AuditAdapter(counter,case)
    flow.next_field = 1
    plan = [group for rid,texts in records for group in flow._text_groups(rid,texts)]
    def payload(groups):
        return flow._text_payload([u for g in groups for u in g])
    batches = flow._pack(plan,payload,flow.extraction_schema,'extract')
    rows = [adapter.measure(payload(b),flow.extraction_schema) for b in batches]
    units = [u for b in batches for g in b for u in g]
    return dict(settings=asdict(case),batches=len(rows),units=len(units),unit_hash=digest(units),
                totals={k:sum(r[k] for r in rows) for k in ('input','output','reasoning')},details=rows),units


def setup(reader, classified):
    flow = Agent2EvidenceWorkflow(AuditAdapter(len,Scenario()),research_classification=classified)
    flow.view = view = reader.select()
    flow.context = analysis_context(reader,view)
    flow.identities = [dict(mention=u.get('mention'),binding={k:v for k,v in u.get('binding',{}).items()
                       if k in ('original_mention','status','parent_gene','parent_gene_id','scope')})
                       for u in view['context'].get('identities',[])]
    materials = {f'R{i:06d}':m for i,m in enumerate(view['materials'].values(),1)}
    flow.subject_catalog,_ = scope_catalog(materials,flow.context.get('identities',[]))
    flow.cards = {}
    records = []
    for sid,(rid,m) in zip(view['materials'],materials.items()):
        card,texts = native_card(rid,m,view['references'][sid],research_classification=classified)
        if texts:
            records.append((rid,texts))
            flow.cards[rid] = card
    return flow,records


def length_costs(units,counter):
    """Standalone one-unit JSON examples, never a sum of actual batch costs."""
    rows = {}
    for u in units:
        n = len(u['text'])
        bucket = '<160' if n<160 else '160-999' if n<1000 else '1000+'
        row = rows.setdefault(bucket,Counter())
        base = size(counter,example([u],CASES['off']))
        empty = size(counter,example([u],Scenario(evidence=0,settings=0)))
        labeled = size(counter,example([u],CASES['current']))
        row.update(units=1,characters=n,base=base,arrays=empty-base,labels=labeled-empty)
    return rows


def history(outputs, provenance, counter):
    """Use separately verified run provenance, never infer from timing or model name."""
    for path in sorted(outputs.glob('**/model_calls/*_extract/raw_result.json')):
        folder = path.parent
        result = json.loads(path.read_bytes())
        cap = json.loads((folder/'capacity.json').read_bytes())
        run = folder.parent.parent
        manifest = run.parent/'manifest.json'
        contract = json.loads(manifest.read_bytes()) if manifest.exists() else {}
        rel = path.relative_to(outputs)
        transport = result.get('transport') or {}
        origin = provenance.get(rel.parts[0],'unknown')
        if origin=='unknown' and transport.get('request_id') and transport.get('http_status'):
            origin = 'transport_recorded'
        yield dict(path=rel.as_posix(),origin=origin,
                   model=result['model'],classification=contract.get('research_classification'),
                   status=result['status'],finish=result.get('finish_reason'),
                   input_estimate=cap.get('input_estimate'),output_estimate=cap.get('output_estimate'),
                   reply_tokens=counter(result.get('response_text') or ''),
                   reasoning_tokens=counter(result['reasoning_text']) if result.get('reasoning_text') else None,
                   parsed=(folder/'parsed.json').is_file(),provider_usage=result.get('usage'))


def fixed_costs(units, rows, counter, case):
    start = 0
    outputs = []
    for row in rows:
        end = start+row['units']
        outputs.append(size(counter,example(units[start:end],case)))
        start = end
    if start != len(units):
        raise ValueError('Reference batches do not cover units')
    return dict(output=sum(outputs),peak=max(outputs,default=0),
                over_budget=sum(v+case.reasoning>r['limit'] for v,r in zip(outputs,rows)))


def audit(summary, counter):
    reader = Agent2MaterialReader(summary)
    result = {}
    for enabled in (False,True):
        flow,records = setup(reader,enabled)
        for name,case in CASES.items():
            if case.classified == enabled:
                result[name], units = replay(flow,records,counter,case)
                if name=='current':
                    result['length_costs'] = length_costs(units,counter)
                    result['fixed_current_batches'] = {k:fixed_costs(units,result[name]['details'],counter,v)
                                                       for k,v in CASES.items()}
    for name in CASES:
        result[name]['same_units_as_current'] = result[name]['unit_hash']==result['current']['unit_hash']
    return result


def report(summary, outputs, origins):
    counter = lru_cache(maxsize=256)(load_token_counter())
    contract = NimAgent2Adapter(counter=counter).contract
    contract['counter_basis'] = 'pinned_nemotron_tokenizer'
    provenance = dict(summary=str(summary.resolve()),summary_sha256=hashlib.sha256(summary.read_bytes()).hexdigest(),
                      revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=Path(__file__).parent,text=True).strip(),
                      tokenizer_sha256=TOKENIZER_SHA256,model_contract=contract,
                      outputs=str(outputs.resolve()) if outputs else None,documented_origins=origins)
    result = audit(summary,counter)
    if outputs:
        result['history'] = list(history(outputs,origins,counter))
    return dict(provenance=provenance,**result)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('summary',type=Path)
    parser.add_argument('--outputs',type=Path)
    parser.add_argument('--origins',type=Path)
    args = parser.parse_args()
    origins = json.loads(args.origins.read_bytes()) if args.origins else {}
    print(json.dumps(report(args.summary,args.outputs,origins),indent=2))

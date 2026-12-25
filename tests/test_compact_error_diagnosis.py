"""Offline failure handoff tests; no live models or source requests."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
import agent1_workflow as workflow
import compact_error_diagnosis as diagnosis
import diagnosis_stream as stream
import run_records


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('This suite is offline')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)


def write(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')


def summary(question='SYNTHETIC_A', run_id='run-a'):
    return dict(schema_version='1.0',question=question,run_id=run_id,status='blocked_at_execution',stages={},
                output_dir='synthetic',elapsed_seconds=0.0)


def failed_run(directory, question='SYNTHETIC_A', run_id='run-a'):
    data=dict(manifest=dict(original_question=question,
        entities=[dict(entity_ref='t',mention=question,entity_type='target')],
        plan_steps=[dict(step_id='s1',operation='retrieve_publications',entity_refs=['t'],depends_on=[],sources=['europe_pmc']),
                    dict(step_id='unrelated',operation='retrieve_publications',entity_refs=['t'],depends_on=[],sources=['europe_pmc'])]),
        steps=[dict(step_id='s1',operation='retrieve_publications',status='error',error='Source HTTP 529')],
        calls=[dict(call_id='c1',step_id='s1',source='europe_pmc',tool='search_publications',
                    arguments=dict(query=question),status='error',error='HTTP 529',raw_response={'DO_NOT_SEND':'raw source body'})])
    write(directory/'execution.json',data)
    return summary(question,run_id)


def test_error_packet_selects_recorded_steps_arguments_and_exact_contracts(tmp_path):
    s=failed_run(tmp_path)
    execution=run_records.read(tmp_path/'execution.json')
    execution['calls'].insert(0,dict(call_id='earlier-success',step_id='s1',source='europe_pmc',
        status='success',arguments=dict(query='EARLIER_SUCCESS_DO_NOT_SEND')))
    write(tmp_path/'execution.json',execution)
    m,refs=diagnosis.build_materials(s,tmp_path)
    assert m['known_errors'][0]['kind']=='technical'
    assert m['known_errors'][0]['origin']=='execution.json#/steps/0'
    assert m['tool_parameters'][0]['arguments']=={'query':'SYNTHETIC_A'}
    assert [x['step_id'] for x in m['related_plan']['steps']]==['s1']
    assert 'DO_NOT_SEND' not in json.dumps(m)
    assert len(m['tool_parameters'])==1
    assert 'unrelated' not in json.dumps(m)
    for quote in m['excerpts']:
        p=diagnosis.ROOT/quote['path']
        assert run_records.digest(p)==quote['sha256']
        lo,hi=quote['lines']
        assert quote['text']=='\n'.join(p.read_text(encoding='utf-8').splitlines()[lo-1:hi])
    assert refs[0]['sha256']==run_records.digest(tmp_path/'execution.json')


def test_planner_findings_keep_expected_actual_and_rule_origin(tmp_path):
    write(tmp_path/'planner.report.json',dict(attempts=[dict(candidate_plan=dict(plan_steps=[
        dict(step_id='s',operation='retrieve_safety_evidence',entity_refs=[],depends_on=[])],entities=[]),
        operation_rule_evaluation=dict(findings=[dict(rule_id='required_inputs_must_exist',severity='hard_error',
            step_id='s',operation='retrieve_safety_evidence',problem='missing upstream',required_correction='add provider')]))]))
    m,_=diagnosis.build_materials({**summary(),'status':'blocked_at_planner'},tmp_path)
    f=m['known_errors'][0]
    assert (f['expected'],f['actual'])==('add provider','missing upstream')
    assert any(q['id']=='R:required_inputs_must_exist' and 'text' in q for q in m['excerpts'])


def test_organization_failure_selects_steps_using_saved_group_provenance(tmp_path):
    s=failed_run(tmp_path)
    execution=run_records.read(tmp_path/'execution.json')
    execution['steps'][0]['status']='success';execution['calls'][0]['status']='success'
    write(tmp_path/'execution.json',execution)
    write(tmp_path/'organization.json',dict(groups=[dict(group_id='g',result=dict(status='invalid_response',
        error={'message':'invalid reference'}),verification=dict(status='failed',automated_checks=[
            dict(check='reference',status='failed',message='Unknown snapshot')]))]))
    write(tmp_path/'organization.preparation.json',dict(groups=[dict(group_id='g',snapshot_ids=['r'])],
        source_records=[dict(snapshot_id='r',execution_origin={'call_id':'c1'},raw_record={'secret_body':'DO_NOT_SEND'})]))
    material,_=diagnosis.build_materials({**s,'status':'incomplete'},tmp_path)
    assert material['related_plan']['steps'][0]['step_id']=='s1'
    assert material['tool_parameters'][0]['call_id']=='c1'
    assert 'DO_NOT_SEND' not in json.dumps(material)


def commit(run, status, **extra):
    """What a fake _run_query leaves: one committed layout 1.1 manifest."""
    run.commit({**dict(schema_version='1.1', run_id='run-a', question='SYNTHETIC_A', status=status,
                       elapsed_seconds=0.0, stages={}, files={}, material=None, working={}), **extra})


@pytest.mark.parametrize('status',['references_validated','no_material'])
def test_success_does_not_diagnose(monkeypatch,tmp_path,status):
    monkeypatch.setattr(workflow,'_run_query',lambda run,*a,**k: commit(run,status))
    def forbidden(*a,**k):raise AssertionError('success must not diagnose')
    monkeypatch.setattr(workflow,'diagnose_failure',forbidden)
    result=workflow.run_query('q',object(),tmp_path)
    assert result['status']==status and 'diagnosis' not in result


def test_diagnosis_failure_preserves_original_status_and_only_calls_once(monkeypatch,tmp_path):
    failed_run(tmp_path/'source')
    saved=(tmp_path/'source'/'execution.json').read_text(encoding='utf-8')
    def run(r,*a,**k):
        r.seal('execution.json',saved)
        commit(r,'blocked_at_execution',files=dict(execution='execution.json'),
               material=dict(execution='execution.json',preparation=None))
    monkeypatch.setattr(workflow,'_run_query',run)
    calls=[]
    def fail(*args):calls.append(1);raise TimeoutError('diagnostic failure')
    monkeypatch.setattr(workflow,'diagnose_failure',fail)
    result=workflow.run_query('q',object(),tmp_path/'run')
    assert result['status']=='blocked_at_execution'
    assert result['diagnosis']['status']=='diagnosis_failed'
    assert run_records.read(tmp_path/'run'/'summary.json')['diagnosis']['status']=='diagnosis_failed'
    assert calls==[1] and (tmp_path/'run'/'execution.json').read_text(encoding='utf-8')==saved


def test_diagnosis_inside_a_layout_1_1_run_writes_only_through_run_records(monkeypatch,tmp_path):
    """S3 bypass guard over a blocked 1.1 run_query with the real diagnose_failure, supervise and worker (worker run
    in-process as the 'subprocess', model client mocked): no diagnosis/ write escapes run_records."""
    import openai
    from interrupt_flows import guarded
    failed_run(tmp_path/'source')
    saved=(tmp_path/'source'/'execution.json').read_text(encoding='utf-8')
    def run(r,*a,**k):
        r.seal('execution.json',saved)
        commit(r,'blocked_at_execution',files=dict(execution='execution.json'),
               material=dict(execution='execution.json',preparation=None))
    monkeypatch.setattr(workflow,'_run_query',run)
    proposal=dict(decision='rules',reasons=[dict(text='test proposal',evidence_ids=['F1'])],
        optional_draft='never executed',scope_and_counterexample='test only',uncertainties=[])
    events=[dict(choices=[dict(delta=dict(reasoning_content='reason',content=None),finish_reason=None)]),
            dict(choices=[dict(delta=dict(reasoning_content=None,content=json.dumps(proposal)),finish_reason='stop')])]
    def chunk(event):
        choices=[SimpleNamespace(delta=SimpleNamespace(**c['delta']),finish_reason=c['finish_reason']) for c in event['choices']]
        return SimpleNamespace(choices=choices,usage=None,model_dump=lambda **k:event)
    class Stream:
        def __enter__(self):return iter([chunk(e) for e in events])
        def __exit__(self,*args):pass
    class Response:
        status_code=200
        headers={'x-request-id':'id'}
        def parse(self):return Stream()
    class Client:
        def __init__(self,**kwargs):
            self.chat=SimpleNamespace(completions=SimpleNamespace(with_raw_response=SimpleNamespace(create=lambda **kw:Response())))
        def __enter__(self):return self
        def __exit__(self,*args):pass
    monkeypatch.setenv('NVIDIA_API_KEY','offline-test-key')
    monkeypatch.setattr(openai,'OpenAI',Client)
    def child(args,stdout,stderr):
        assert args[-2:]==['--worker',args[-1]]
        stream.worker(Path(args[-1]))
        return SimpleNamespace(wait=lambda timeout=None:0,returncode=0)
    monkeypatch.setattr(stream.subprocess,'Popen',child)
    with guarded(tmp_path/'run') as writes:
        result=workflow.run_query('q',object(),tmp_path/'run')
    assert writes.bypass==[]
    assert result['diagnosis']['status']=='pending_human_review'
    directory=tmp_path/'run'/'diagnosis'
    assert {p.name for p in directory.iterdir()}=={'input.json','request.json','runner.py.snapshot.txt','manifest.json',
        'environment.json','started','worker.log','progress.jsonl','headers.json','events.jsonl','status.json',
        'reasoning.txt','content.txt','proposal.json','result.json'}
    assert (directory/'runner.py.snapshot.txt').read_bytes()==(diagnosis.ROOT/'diagnosis_stream.py').read_bytes()
    assert (directory/'started').read_bytes()==b'' and (directory/'reasoning.txt').read_text(encoding='utf-8')=='reason'
    assert run_records.read(directory/'proposal.json')==proposal


def test_workflow_exception_identity_preserved_on_failed_diagnosis(monkeypatch,tmp_path):
    original=RuntimeError('original source failure')
    def run(r,*a,**k):commit(r,'running');raise original
    monkeypatch.setattr(workflow,'_run_query',run)
    def fail(*a):raise ValueError('diagnostic parse failure')
    monkeypatch.setattr(workflow,'diagnose_failure',fail)
    with pytest.raises(RuntimeError) as caught:workflow.run_query('q',object(),tmp_path)
    assert caught.value is original
    saved=run_records.read(tmp_path/'summary.json')
    assert saved['original_error']['type']=='RuntimeError' and saved['status']=='workflow_error'


def test_exception_before_the_first_commit_leaves_no_run_and_no_diagnosis(monkeypatch,tmp_path):
    def run(*a,**k):raise RuntimeError('before any commit')
    monkeypatch.setattr(workflow,'_run_query',run)
    monkeypatch.setattr(workflow,'diagnose_failure',lambda *a:pytest.fail('no run to diagnose'))
    with pytest.raises(RuntimeError,match='before any commit'):workflow.run_query('q',object(),tmp_path)
    assert list(tmp_path.iterdir())==[]


def test_layout_1_1_diagnosis_reads_the_files_its_manifest_names(tmp_path):
    # Attempt 2 failed (working); attempt 1 and a stray legacy-named organization.json must not be read.
    s=failed_run(tmp_path)
    execution=run_records.read(tmp_path/'execution.json')
    execution['steps'][0]['status']='success';execution['calls'][0]['status']='success'
    write(tmp_path/'execution.json',execution)
    failed=dict(groups=[dict(group_id='g',result=dict(status='invalid_response',error={'message':'invalid reference'}),
        verification=dict(status='passed'))])
    write(tmp_path/'organization.2.json',failed)
    write(tmp_path/'organization.2.preparation.json',dict(groups=[dict(group_id='g',snapshot_ids=['r'])],
        source_records=[dict(snapshot_id='r',execution_origin={'call_id':'c1'})]))
    for decoy in ('organization.json','organization.1.json'):
        write(tmp_path/decoy,dict(groups=[dict(group_id='decoy',result=dict(status='api_error'),verification={})]))
    manifest=dict(s,schema_version='1.1',status='workflow_error',files=dict(execution='execution.json',
        organization='organization.1.json'),material=None,working=dict(organization='organization.2.json'))
    assert diagnosis.run_files(manifest)['organization']=='organization.2.json'
    material,refs=diagnosis.build_materials(manifest,tmp_path)
    assert [e['origin'] for e in material['known_errors'] if 'group_id' in e]==['organization.2.json#/groups/0/result']
    assert material['tool_parameters'][0]['call_id']=='c1'  # via organization.2.preparation.json provenance
    assert {r['path'] for r in refs}=={'execution.json','organization.2.json','organization.2.preparation.json'}
    assert diagnosis.run_files({**s,'files':{}})==diagnosis.LEGACY_FILES  # legacy summary: fixed names


def emit_proposal(directory,limit):
    proposal=dict(decision='rules',reasons=[dict(text='test proposal',evidence_ids=['F1'])],
        optional_draft='This must never execute',scope_and_counterexample='test only',uncertainties=[])
    write(directory/'status.json',dict(status='response_complete'))
    with (directory/'events.jsonl').open('w',encoding='utf-8') as f:
        f.write(json.dumps(dict(event=dict(choices=[dict(delta=dict(content=json.dumps(proposal)),finish_reason='stop')])) )+'\n')


def test_proposal_only_saved_not_applied_and_no_second_attempt(monkeypatch,tmp_path):
    s=failed_run(tmp_path)
    hashes={n:run_records.digest(diagnosis.ROOT/n) for n in ['operation_rules.py','operation_registry.py']}
    calls=[]
    def send(directory,limit):calls.append(directory);emit_proposal(directory,limit)
    monkeypatch.setattr(diagnosis,'supervise',send)
    result=diagnosis.diagnose_failure(s,tmp_path)
    assert result['status']=='pending_human_review' and result['adopted'] is False
    assert (tmp_path/'diagnosis/proposal.json').exists()
    assert hashes=={n:run_records.digest(diagnosis.ROOT/n) for n in hashes}
    with pytest.raises(FileExistsError):diagnosis.diagnose_failure(s,tmp_path)
    assert len(calls)==1


def test_distinct_runs_have_no_other_question_or_tool_arguments(monkeypatch,tmp_path):
    monkeypatch.setattr(diagnosis,'supervise',emit_proposal)
    for label in ['A','B','C','D','E','F']:
        directory=tmp_path/label
        s=failed_run(directory,'PRIVATE_'+label,'run-'+label)
        diagnosis.diagnose_failure(s,directory)
        packet=(directory/'diagnosis/input.json').read_text(encoding='utf-8')
        assert 'PRIVATE_'+label in packet
        for other in set('ABCDEF')-{label}:assert 'PRIVATE_'+other not in packet


def test_timeout_partial_not_a_proposal(monkeypatch,tmp_path):
    s=failed_run(tmp_path)
    def deadline(directory,limit):
        write(directory/'status.json',dict(status='hard_deadline_partial'))
        (directory/'events.jsonl').write_text('{"event":{"choices":[{"delta":{"reasoning_content":"partial"}}]}}\n',encoding='utf-8')
    monkeypatch.setattr(diagnosis,'supervise',deadline)
    result=diagnosis.diagnose_failure(s,tmp_path)
    assert result['status']=='diagnosis_failed'
    assert (tmp_path/'diagnosis/reasoning.txt').read_text()=='partial'
    assert not (tmp_path/'diagnosis/proposal.json').exists()


def test_hard_deadline_terminates_blocked_child_and_keeps_partial(monkeypatch,tmp_path):
    real_popen=subprocess.Popen
    def child(args,**kwargs):
        # A real local child blocks without any socket/model calls.
        code="from pathlib import Path; import time; p=Path(__import__('sys').argv[1]); (p/'events.jsonl').write_text('partial'); time.sleep(60)"
        return real_popen([sys.executable,'-c',code,str(tmp_path)],**kwargs)
    monkeypatch.setattr(stream.subprocess,'Popen',child)
    started=time.monotonic();stream.supervise(tmp_path,1)
    assert time.monotonic()-started<8
    assert run_records.read(tmp_path/'status.json')['status']=='hard_deadline_partial'
    assert (tmp_path/'events.jsonl').read_text()=='partial'


def test_error_chain_redacts_credentials_and_safe_headers():
    cause=ConnectionError('https://user:password@proxy.invalid Bearer sensitive nvapi-secret')
    original=RuntimeError('outer');original.__cause__=cause
    record=run_records.error_record(original)
    text=json.dumps(record)
    assert 'password' not in text and 'sensitive' not in text and 'nvapi-secret' not in text
    assert [c['type'] for c in record['causes']]==['RuntimeError','ConnectionError']


def test_529_is_preserved_as_technical_without_rule_inference(tmp_path):
    write(tmp_path/'planner.report.json',dict(attempts=[dict(errors=['Planner generation failed: api_error'])]))
    write(tmp_path/'planner_call_1.result.json',dict(status='api_error',error=dict(type='APIStatusError',http_status=529),
        reasoning_text='DO_NOT_SEND',response_text='DO_NOT_SEND'))
    material,_=diagnosis.build_materials({**summary(),'status':'blocked_at_planner'},tmp_path)
    technical=[f for f in material['known_errors'] if f['kind']=='technical']
    assert technical[0]['actual']['error']['http_status']==529
    assert not any(f['kind']=='research_validation' for f in material['known_errors'])
    assert material['excerpts']==[] and 'DO_NOT_SEND' not in json.dumps(material)


def test_organization_transport_failed_checks_stay_technical(tmp_path):
    write(tmp_path/'organization.json',dict(groups=[dict(group_id='g',result=dict(status='api_error',
        error=dict(type='APIStatusError',http_status=529)),verification=dict(status='failed',automated_checks=[
            dict(check='transport_completed',status='failed',message='Transport error')]))]))
    material,_=diagnosis.build_materials({**summary(),'status':'incomplete'},tmp_path)
    assert {f['kind'] for f in material['known_errors']}=={'technical'}


def test_service_error_logs_status_body_cause_and_only_safe_headers(monkeypatch,tmp_path):
    import openai
    write(tmp_path/'request.json',dict(model=diagnosis.DIAGNOSER.model,messages=[],**diagnosis.DIAGNOSER.parameters()))
    error=RuntimeError('service unavailable')
    error.status_code=529;error.request_id='request-test'
    error.response=SimpleNamespace(headers={'retry-after':'30','authorization':'private'})
    error.body={'error':'temporarily overloaded','api_key':'private'}
    error.__cause__=ConnectionError('inner cause')
    class Client:
        def __init__(self,**kwargs):
            def fail(**kw):raise error
            self.chat=SimpleNamespace(completions=SimpleNamespace(with_raw_response=SimpleNamespace(create=fail)))
        def __enter__(self):return self
        def __exit__(self,*args):pass
    monkeypatch.setenv('NVIDIA_API_KEY','offline-test-key')
    monkeypatch.setattr(openai,'OpenAI',Client)
    stream.worker(tmp_path)
    record=run_records.read(tmp_path/'error.json')
    assert record['http_status']==529 and record['request_id']=='request-test'
    assert record['safe_headers']=={'retry-after':'30'}
    assert record['safe_body']['api_key']=='[redacted]'
    assert [c['type'] for c in record['causes']]==['RuntimeError','ConnectionError']
    assert stream.last_progress(tmp_path)['status']=='api_error'


def test_worker_stream_append_journal_headers_and_usage_without_network(monkeypatch,tmp_path):
    import openai
    write(tmp_path/'request.json',dict(model=diagnosis.DIAGNOSER.model,messages=[],**diagnosis.DIAGNOSER.parameters()))
    class Chunk:
        def __init__(self,delta,finish=None,usage=None):
            self.choices=[] if delta is None else [SimpleNamespace(delta=SimpleNamespace(**delta),finish_reason=finish)]
            self.usage=usage
        def model_dump(self,**kwargs):return {'offline':True}
    chunks=[Chunk(dict(reasoning_content='reason',content=None)),
            Chunk(dict(reasoning_content=None,content='{}'),'stop'),
            Chunk(None,usage=SimpleNamespace(model_dump=lambda **k:dict(total_tokens=7)))]
    class Stream:
        def __enter__(self):return iter(chunks)
        def __exit__(self,*args):pass
    class Response:
        status_code=200
        headers={'x-request-id':'id','authorization':'must not save'}
        def parse(self):return Stream()
    params=[]
    def create(**kwargs):params.append(kwargs);return Response()
    class Client:
        def __init__(self,**kwargs):
            assert kwargs['max_retries']==0 and kwargs['base_url']==diagnosis.DIAGNOSER.base_url
            self.chat=SimpleNamespace(completions=SimpleNamespace(with_raw_response=SimpleNamespace(create=create)))
        def __enter__(self):return self
        def __exit__(self,*args):pass
    monkeypatch.setenv('NVIDIA_API_KEY','offline-test-key')
    monkeypatch.setattr(openai,'OpenAI',Client)
    stream.worker(tmp_path)
    assert len(params)==1
    progress=stream.last_progress(tmp_path)
    assert progress['status']=='response_complete' and progress['usage']=={'total_tokens':7}
    assert len((tmp_path/'progress.jsonl').read_text().splitlines())>=6
    assert 'authorization' not in (tmp_path/'headers.json').read_text()
    with (tmp_path/'progress.jsonl').open('a') as f:f.write('{')
    assert stream.last_progress(tmp_path)==progress

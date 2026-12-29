"""Offline startup and wire tests for model selection in a new process."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from model_roles import _agent2_role, role


def test_default_restore_and_invalid_selection(monkeypatch):
    baseline = role('agent2')
    for value in (None, '', '  ', 'ultra'):
        if value is None:
            monkeypatch.delenv('NIM_AGENT2_MODEL', raising=False)
        else:
            monkeypatch.setenv('NIM_AGENT2_MODEL', value)
        assert _agent2_role() == baseline
    monkeypatch.setenv('NIM_AGENT2_MODEL', 'bad')
    with pytest.raises(ValueError, match='NIM_AGENT2_MODEL'):
        _agent2_role()


_PROBE = """
import json, socket, sys
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock
from dotenv import load_dotenv
def denied(*a, **kw):
    raise AssertionError('Offline only')
socket.socket.connect = socket.create_connection = socket.getaddrinfo = denied
load_dotenv(Path(sys.argv[1])/'.env')
from agent2_nim import NimAgent2Adapter
from agent2_evidence import ClassifiedSynthesis, Synthesis
from agent2_capacity_audit import CASES
from experiment_runs import run_grouped
from model_roles import role
from test_nim_evidence import FakeStream, chunk

base=Path(sys.argv[1])
mode=sys.argv[2]
client=SimpleNamespace(max_retries=0,base_url=role('agent2').base_url)
send=Mock(return_value=FakeStream([chunk('{"claims":{}}'),chunk(finish='stop')]))
client.chat=SimpleNamespace(completions=SimpleNamespace(create=send))
adapter=NimAgent2Adapter(client,counter=len,output_mode=mode)
payload=dict(nodes={},citation_links={})
def invoke(output):
    adapter.complete('synthesize',payload,Synthesis,output)
    return dict(status='ok',artifacts=output)
args=SimpleNamespace(command='agent2',experiment_group='test',output_dir=base,summary='x',output_mode=mode)
out,_=run_grouped(args,invoke)
out=Path(out)
exp=json.loads((out.parent/'experiment.json').read_bytes())['models']['agent2']
raw=json.loads((out/'raw_result.json').read_bytes())
saved=json.loads((out/'request.json').read_bytes())
assert send.call_count==1 and send.call_args.kwargs==saved
assert exp['model']==raw['model']==saved['model']==adapter.contract['model']
assert exp['generation_parameters']==raw['generation_parameters']==adapter.contract['parameters']
assert exp['output_mode']==raw['model_role']['output_mode']==mode
capacity=adapter.capacity(adapter.request('synthesize',payload,ClassifiedSynthesis),schema=ClassifiedSynthesis)
assert CASES['current'].reasoning==capacity['reasoning_reserve']
print(json.dumps([saved['model'],capacity['reasoning_reserve'],role('planner').model,role('organizer').model]))
"""


@pytest.mark.parametrize('mode',['hosted_json_schema','ordinary_json'])
@pytest.mark.parametrize('override',[False,True])
def test_startup_and_recorded_selection(tmp_path,mode,override):
    root = Path(__file__).resolve().parents[1]
    (tmp_path/'.env').write_text('NIM_AGENT2_MODEL=lightning\n')
    env = dict(os.environ,NIM_PLANNER_MODEL='glm-flash',PYTHONPATH=str(root/'tests'))
    if not override:
        env.pop('NIM_AGENT2_MODEL')
    output = subprocess.check_output([sys.executable,'-c',_PROBE,str(tmp_path),mode],cwd=root,env=env)
    model, reserve, planner, organizer = json.loads(output)
    assert planner=='z-ai/glm-5.3-flash' and organizer=='nvidia/nemotron-3.5-lightning-30b-a3b'
    assert model == (role('agent2').model if override else organizer)
    assert reserve == (2048 if override else 0)


def test_switch_refuses_cross_model_resume_and_rolls_back(tmp_path, monkeypatch):
    import agent2_nim
    import model_roles
    from test_agent2_complete_evidence import NIM, papers, runner

    reader = papers(tmp_path,['Observation'])
    out = tmp_path/'out'
    original = runner(NIM()).run(reader,out)
    before = (out/'manifest.json').read_bytes()
    with monkeypatch.context() as patch:
        patch.setenv('NIM_AGENT2_MODEL','lightning')
        alternate = _agent2_role()
        patch.setitem(model_roles.ROLES,'agent2',alternate)
        patch.setattr(agent2_nim,'AGENT2',alternate)
        other = NIM()
        with pytest.raises(ValueError,match='incompatible'):
            runner(other).run(reader,out)
        assert not other.requests and (out/'manifest.json').read_bytes()==before
    resumed = runner(NIM()).run(reader,out)
    assert resumed['input_hash']==original['input_hash'] and resumed['reused_cards']


def test_404_makes_one_attempt_without_fallback(tmp_path):
    import httpx2
    from openai import NotFoundError
    from agent2_nim import NimAgent2Adapter, Agent2ModelError
    from agent2_evidence import Synthesis
    from types import SimpleNamespace
    from unittest.mock import Mock

    response = httpx2.Response(404,request=httpx2.Request('POST',role('agent2').base_url))
    send = Mock(side_effect=NotFoundError('Unavailable',response=response,body={'status':404}))
    client = SimpleNamespace(max_retries=0,chat=SimpleNamespace(completions=SimpleNamespace(create=send)))
    with pytest.raises(Agent2ModelError):
        NimAgent2Adapter(client,counter=len).complete('synthesize',dict(nodes={},citation_links={}),
                                                    Synthesis,tmp_path/'call')
    assert send.call_count==1 and send.call_args.kwargs['model']==role('agent2').model
    raw = json.loads((tmp_path/'call'/'raw_result.json').read_bytes())
    assert raw['status']=='api_error' and raw['model']==role('agent2').model

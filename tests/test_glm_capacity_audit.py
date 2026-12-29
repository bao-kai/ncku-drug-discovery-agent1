import hashlib
import json

import pytest
from tokenizers import Tokenizer, models, pre_tokenizers

import glm_capacity_audit as audit


def fixture_tokenizer(tmp_path,monkeypatch):
    t = Tokenizer(models.WordLevel({'[UNK]':0, 'alpha':1, 'beta':2},unk_token='[UNK]'))
    t.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
    t.enable_truncation(max_length=1)
    t.enable_padding(length=8)
    path = tmp_path/'tokenizer.json'
    t.save(str(path))
    monkeypatch.setattr(audit,'SHA256',hashlib.sha256(path.read_bytes()).hexdigest())
    return path


def test_local_only_and_pin(tmp_path):
    path = tmp_path/'missing'
    with pytest.raises(FileNotFoundError):
        audit.load_counter(path)
    path.write_bytes(b'{}')
    with pytest.raises(ValueError,match='SHA256'):
        audit.load_counter(path)


@pytest.mark.parametrize('effort',[None,'low','high'])
def test_length_and_usage_remain_separate(tmp_path,monkeypatch,effort):
    path = fixture_tokenizer(tmp_path,monkeypatch)
    req = dict(model=audit.MODEL,max_tokens=4,messages=[dict(content='測試')])
    if effort:
        req['reasoning_effort'] = effort
    usage = {'completion_tokens':4} if effort else None
    raw = dict(model=audit.MODEL,status='incomplete_response',finish_reason='length',
               reasoning_text='alpha beta', response_text='alpha',usage=usage)
    (tmp_path/'request.json').write_text(json.dumps(req))
    (tmp_path/'raw_result.json').write_text(json.dumps(raw))
    report = audit.audit([tmp_path],path)
    row, = report['calls']
    assert not report['hosted_capacity_verified']
    assert report['tokenizer_sha256']==audit.SHA256
    assert row['reasoning_effort']==(effort or 'provider_default')
    assert row['finish_reason']=='length' and row['provider_usage']==usage
    assert row['reasoning_tokens']==2 and row['answer_tokens']==1
    assert row['visible_output_tokens']==3 and row['limit_minus_visible_output']==1
    assert row['envelope_bytes']==len(json.dumps(req,ensure_ascii=False,separators=(',',':')).encode())
    assert row['envelope_tokens']==1
    raw['model']='wrong'
    (tmp_path/'raw_result.json').write_text(json.dumps(raw))
    with pytest.raises(ValueError,match='GLM'):
        audit.audit([tmp_path],path)

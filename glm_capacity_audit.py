"""Offline GLM 5.3 Flash capacity audit of saved Agent 2 calls. No model or asset retrieval."""
import argparse
import hashlib
import json
from pathlib import Path

from strict_json import parse_json_object

MODEL = 'z-ai/glm-5.3-flash'
REVISION = '46a050bec13002ad29ee795c16e61cf4fa3c4a9c'
SHA256 = '19e773648cb4e65de8660ea6365e10acca112d42a854923df93db4a6f333a82d'
TOKENIZER = Path(__file__).resolve().parent/'model_assets'/'glm-5.3-flash'/'tokenizer.json'


def load_counter(path):
    from tokenizers import Tokenizer

    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError('GLM 5.3 Flash tokenizer SHA256 mismatch')
    tokenizer = Tokenizer.from_str(data.decode('utf-8'))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids)


def measure_call(directory, count):
    request_bytes = (directory/'request.json').read_bytes()
    raw_bytes = (directory/'raw_result.json').read_bytes()
    request = parse_json_object(request_bytes.decode('utf-8'))
    raw = parse_json_object(raw_bytes.decode('utf-8'))
    if request['model'] != MODEL or raw['model'] != MODEL:
        raise ValueError('Expected GLM 5.3 Flash request and reply')
    envelope = json.dumps(request,ensure_ascii=False,separators=(',',':'))
    reasoning = raw['reasoning_text']
    answer = raw['response_text']
    reasoning_count, answer_count = count(reasoning), count(answer)
    generated = reasoning_count + answer_count
    return dict(directory=str(directory), request_sha256=hashlib.sha256(request_bytes).hexdigest(),
                raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                reasoning_effort=request.get('reasoning_effort','provider_default'),
                status=raw['status'], finish_reason=raw['finish_reason'],
                max_tokens=request['max_tokens'], envelope_bytes=len(envelope.encode('utf-8')),
                envelope_tokens=count(envelope), reasoning_tokens=reasoning_count,
                answer_tokens=answer_count, visible_output_tokens=generated,
                limit_minus_visible_output=request['max_tokens']-generated,
                provider_usage=raw.get('usage'))


def audit(directories, tokenizer=TOKENIZER):
    count = load_counter(tokenizer)
    return dict(model=MODEL, revision=REVISION, tokenizer_sha256=SHA256,
                counter_basis='local_glm_5_3_flash_serialized_request_and_separate_saved_texts',
                hosted_capacity_verified=False, calls=[measure_call(d,count) for d in directories])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories',type=Path,nargs='+')
    parser.add_argument('--tokenizer',type=Path,default=TOKENIZER)
    args = parser.parse_args()
    print(json.dumps(audit(args.directories,args.tokenizer),ensure_ascii=False,indent=2))

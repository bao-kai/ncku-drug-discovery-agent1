"""Single hosted diagnostic stream; bounded subprocess, append-only progress."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent
LIMIT = 1200
NETWORK_TIMEOUT = dict(connect=30, read=1200, write=30, pool=30)
HEADERS = {'x-request-id', 'request-id', 'nvcf-reqid', 'retry-after', 'content-type', 'date'}

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, obj):
    temporary = path.with_name(path.name + '.pending')
    with temporary.open('w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.flush()
    temporary.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def redact(value, max_string_length=4096):
    if isinstance(value, dict):
        return {str(k): '[redacted]' if re.search(r'authorization|api.?key|password|secret|token|proxy', str(k), re.I)
                else redact(v, max_string_length) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, max_string_length) for v in value]
    if isinstance(value, str):
        value = re.sub(r'(?i)Bearer\s+\S+|nvapi-[\w-]+', '[redacted]', value)
        value = re.sub(r'(https?://)[^/\s@]+@', r'\1[redacted]@', value)
        return value[:max_string_length] if max_string_length is not None else value
    return value


def error_record(exc):
    chain, seen = [], set()
    node = exc
    while node is not None and id(node) not in seen:
        seen.add(id(node))
        chain.append(dict(type=type(node).__name__, message=redact(str(node))))
        node = node.__cause__ or node.__context__
    response = getattr(exc, 'response', None)
    return dict(type=type(exc).__name__, causes=chain,
                http_status=getattr(exc, 'status_code', None), request_id=getattr(exc, 'request_id', None),
                safe_headers={k: v for k, v in response.headers.items() if k.lower() in HEADERS} if response is not None else {},
                safe_body=redact(getattr(exc, 'body', None)))


def worker(directory):
    started = monotonic()
    metrics = dict(status='starting', utc_started=datetime.now(timezone.utc).isoformat(),
                   api_attempts=0, first_headers_seconds=None, first_event_seconds=None,
                   first_reasoning_seconds=None, first_content_seconds=None,
                   last_event_seconds=None, event_count=0, finish_reason=None, usage=None,
                   request_id=None)

    def state(status=None):
        if status:
            metrics['status'] = status
        metrics['elapsed_seconds'] = round(monotonic() - started, 3)
        with (directory / 'progress.jsonl').open('a', encoding='utf-8') as f:
            f.write(json.dumps(metrics, ensure_ascii=False) + '\n')
            f.flush()

    state()
    from dotenv import load_dotenv
    from openai import OpenAI, Timeout

    load_dotenv(ROOT / '.env')
    req = read(directory / 'request.json')
    try:
        with OpenAI(base_url='https://integrate.api.nvidia.com/v1', api_key=os.environ['NVIDIA_API_KEY'],
                    max_retries=0, timeout=Timeout(**NETWORK_TIMEOUT)) as client:
            metrics['api_attempts'] = 1
            state('waiting_headers')
            response = client.chat.completions.with_raw_response.create(**req)
            metrics['first_headers_seconds'] = round(monotonic() - started, 3)
            safe_headers = {k: v for k, v in response.headers.items() if k.lower() in HEADERS}
            metrics['request_id'] = (safe_headers.get('x-request-id') or safe_headers.get('request-id')
                                     or safe_headers.get('nvcf-reqid'))
            save(directory / 'headers.json', dict(status_code=response.status_code, headers=safe_headers))
            state('waiting_first_event')
            with response.parse() as stream, (directory / 'events.jsonl').open('w', encoding='utf-8') as f:
                for event in stream:
                    elapsed = round(monotonic() - started, 3)
                    f.write(json.dumps(dict(seconds=elapsed, event=event.model_dump(mode='json')), ensure_ascii=False)+'\n')
                    f.flush()
                    metrics['event_count'] += 1
                    metrics['first_event_seconds'] = metrics['first_event_seconds'] if metrics['first_event_seconds'] is not None else elapsed
                    metrics['last_event_seconds'] = elapsed
                    if event.usage is not None:
                        metrics['usage'] = event.usage.model_dump(mode='json')
                    for choice in event.choices:
                        if getattr(choice.delta, 'reasoning_content', None) and metrics['first_reasoning_seconds'] is None:
                            metrics['first_reasoning_seconds'] = elapsed
                        if choice.delta.content and metrics['first_content_seconds'] is None:
                            metrics['first_content_seconds'] = elapsed
                        if choice.finish_reason:
                            metrics['finish_reason'] = choice.finish_reason
                    state('receiving')
            state('response_complete' if metrics['finish_reason'] == 'stop' else 'incomplete')
    except Exception as exc:
        save(directory / 'error.json', error_record(exc))
        state('local_io_error' if isinstance(exc, OSError) else 'api_error')


def last_progress(directory):
    journal = directory / 'progress.jsonl'
    if journal.exists():
        for line in reversed(journal.read_text(encoding='utf-8').splitlines()):
            try:
                return json.loads(line)
            except ValueError:
                continue
    old = directory / 'progress.json'
    return read(old) if old.exists() else None


def supervise(directory, limit=LIMIT):
    start = monotonic()
    args = [sys.executable, str(Path(__file__).resolve()), '--worker', str(directory)]
    with (directory / 'worker.log').open('w', encoding='utf-8') as log:
        child = subprocess.Popen(args, stdout=log, stderr=log)
        try:
            child.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            status = 'hard_deadline_partial'
        else:
            progress = last_progress(directory)
            status = progress['status'] if child.returncode == 0 and progress else 'worker_failed'
        save(directory / 'status.json', dict(status=status, exit_code=child.returncode,
             hard_limit_seconds=limit, parent_total_seconds=round(monotonic()-start, 3),
             last_progress=last_progress(directory)))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        worker(Path(sys.argv[2]))
    else:
        raise SystemExit('This worker is started by compact_error_diagnosis, not a workflow CLI.')

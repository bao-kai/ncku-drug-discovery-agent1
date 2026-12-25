"""Generic run-record helpers: atomic JSON files, file digests, secret redaction, exception records.

Lowest utility layer: source transport, model inference, workflows and failure diagnosis import it;
it imports no repository module.
"""
import hashlib
import json
import os
import re
from pathlib import Path
import tempfile

HEADERS = {'x-request-id', 'request-id', 'nvcf-reqid', 'retry-after', 'content-type', 'date'}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def same_json(a, b):
    """Type-strict JSON equality: False != 0, 0 != 0.0, 0.0 != -0.0; Python `==` coerces all three."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same_json(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(same_json(x, y) for x, y in zip(a, b))
    if isinstance(a, float):
        return repr(a) == repr(b)  # shortest round-trip text: keeps -0.0 distinct, NaN equal to NaN
    return a == b


TEMP_PREFIX = '~'  # write_text temp names: '~' + mkstemp's 8 random chars


def _unlimited(directory):
    """Windows: absolute extended-length (\\\\?\\) form, exempt from MAX_PATH (260 chars); elsewhere unchanged."""
    if os.name != 'nt':
        return directory
    full = os.path.abspath(directory)
    if full.startswith(('\\\\?\\', '\\\\.\\')):
        return full
    return '\\\\?\\UNC\\' + full[2:] if full.startswith('\\\\') else '\\\\?\\' + full


def write_text(path, text, encoding='utf-8', newline=None):
    """Atomic Path.write_text: unique same-dir temp + os.replace -> a stop mid-write leaves the previous file whole.
    Temp created exclusively (mkstemp) per write: a fixed name would clobber a real sibling file and let two writers of
    one path interleave into one temp. Temp opened by extended-length path -> its length never limits the write (a temp
    name longer than the target's would push a path at MAX_PATH over it); the replace names the target as given -> the
    target path fails or succeeds exactly as the plain write's.
    Removed on an error; a killed process leaves it. Text mode as Path.write_text -> same bytes as the plain write;
    newline='' -> no newline translation (exact bytes of a decoded file)."""
    path = Path(path)
    descriptor, name = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=_unlimited(path.parent))
    temporary = Path(name)
    try:
        os.close(descriptor)
        with temporary.open('w', encoding=encoding, newline=newline) as f:
            f.write(text)
            f.flush()
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def save(path, obj, encoding='utf-8'):
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2), encoding)


def make_directory(path):
    """Exclusive mkdir of a run subdirectory: FileExistsError if the name is taken -> created once, never reused.
    One directory entry, atomic by itself -> no temp."""
    Path(path).mkdir()


def journal(path):
    """Append handle of an append-only text journal (progress lines, model event stream, subprocess log).
    Not atomic on purpose: a stop tears at most the last line, which the line readers (diagnosis_stream.last_progress,
    compact_error_diagnosis._extract) skip; the log has no parser. A whole-file
    replace per line (write_text) would be quadratic in the stream length."""
    return Path(path).open('a', encoding='utf-8')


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

"""Bounded source HTTP read retry and local attempt metadata; no model requests."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timezone
from time import monotonic, sleep
from email.utils import parsedate_to_datetime
import requests
from diagnosis_stream import error_record, redact

_ledger = ContextVar('source_http_attempts', default=None)


@contextmanager
def capture_http_attempts():
    """Keep transport metadata beside a logical call, outside native payloads."""
    attempts = []
    token = _ledger.set(attempts)
    try:
        yield attempts
    finally:
        _ledger.reset(token)


def record_failure(attempts, exc):
    if attempts and attempts[-1]['error'] is None:
        attempts[-1].update(status='error', stage='response_validation', error=error_record(exc))
    # Native-data adapters can keep their existing return/exception contracts.
    exc.http_attempts = attempts


def service_retry_delay(headers):
    """Honor a short Retry-After; defer rather than wait indefinitely."""
    value = next((v for k,v in headers.items() if k.lower()=='retry-after'), None)
    if value is None:
        return 1.0
    try:
        delay = float(value)
    except (ValueError, TypeError):
        try:
            delay = (parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return 1.0
    if delay != delay or delay > 5:
        return None
    return max(0.0, delay)


def request(send, method, url, *, audit, retry_503=False, **kwargs):
    """At most two requests total; ReadTimeout and opted-in 503 share budget."""
    parent = _ledger.get()
    for number in (1, 2):
        attempt = dict(attempt=len(audit)+1, retry_number=number, method=method,
            url=url, query_parameters=deepcopy(kwargs.get('params')),
            timeout_seconds=kwargs['timeout'], started_at=datetime.now(timezone.utc).isoformat(),
            status='started', http_status=None, error=None, stage='http_request')
        if 'json' in kwargs:
            attempt['request_body'] = deepcopy(kwargs['json'])
        audit.append(attempt)
        if parent is not None and parent is not audit:
            parent.append(attempt)
        started = monotonic()
        response = None
        try:
            response = send(url, **kwargs)
            history = getattr(getattr(getattr(response, 'raw', None), 'retries', None), 'history', None)
            status_code = getattr(response, 'status_code', None)
            attempt.update(status='response_received', stage='response_validation',
                http_status=status_code if isinstance(status_code, int) else None,
                transport_retry_history=[dict(method=h.method, url=h.url, status=h.status,
                    error=error_record(h.error) if h.error else None) for h in history]
                    if isinstance(history, (tuple, list)) else None)
            if retry_503 and status_code == 503:
                response.raise_for_status()
            return response
        except requests.RequestException as exc:
            attempt.update(status='error', error=error_record(exc), elapsed_seconds=round(monotonic()-started, 3))
            service_unavailable = retry_503 and response is not None and response.status_code == 503
            if service_unavailable:
                attempt['error']['http_status'] = 503
                attempt['error']['safe_body'] = redact(response.text)
            exc.http_attempts = audit
            if isinstance(exc, requests.ReadTimeout) and number == 1:
                continue
            if service_unavailable and number == 1:
                delay = service_retry_delay(attempt['error']['safe_headers'])
                attempt['retry_delay_seconds'] = delay
                if delay is not None:
                    response.close()
                    sleep(delay)
                    continue
                attempt['retry_deferred'] = 'Retry-After exceeds bounded wait'
            raise
        finally:
            attempt.setdefault('elapsed_seconds', round(monotonic()-started, 3))

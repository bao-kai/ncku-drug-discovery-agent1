"""Shared streamed NIM request for evidence organization and semantic checking."""

from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic, sleep
from typing import Any
from copy import deepcopy
from diagnosis_stream import error_record, HEADERS
from source_http import service_retry_delay


MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
BASE_URL = "https://integrate.api.nvidia.com/v1"
GENERATION_PARAMETERS = {
    "temperature": 1,
    "top_p": 0.95,
    "max_tokens": 16384,
    "extra_body": {"chat_template_kwargs": {"enable_thinking": True}},
    "stream": True,
}
ORGANIZER_MODEL = 'nvidia/nemotron-3.5-lightning-30b-a3b'
ORGANIZER_GENERATION_PARAMETERS = {
    "temperature": 1, "top_p": 0.95, "max_tokens": 16384, "stream": True,
    "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
}


def _completion_attempt(client, result, request_kwargs):
    reasoning, answer = [], []
    stream = None
    stage = 'create'
    started = monotonic()
    try:
        stream = client.chat.completions.create(**deepcopy(request_kwargs))
        response = getattr(stream, 'response', None)
        if response is not None:
            headers = {k: v for k, v in response.headers.items() if k.lower() in HEADERS}
            result['transport'] = dict(http_status=response.status_code, safe_headers=headers,
                request_id=next((v for k, v in headers.items() if k.lower() in {'x-request-id','request-id','nvcf-reqid'}), None))
        stage = 'iterate'
        for chunk in stream:
            usage = getattr(chunk, "usage", None)
            if usage is not None:
                result["usage"] = usage.model_dump(mode="json")
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            if getattr(choice.delta, "reasoning_content", None):
                reasoning.append(choice.delta.reasoning_content)
            if choice.delta.content is not None:
                answer.append(choice.delta.content)
            if choice.finish_reason is not None:
                result["finish_reason"] = choice.finish_reason
        result["status"] = "response_received"
    except Exception as exc:
        result["error"] = dict(**error_record(exc), stage=stage)
    finally:
        if stream is not None:
            try:
                stream.close()
            except Exception as exc:
                result["status"] = "api_error"
                if result["error"] is None:
                    result["error"] = dict(**error_record(exc), stage='close')
                else:
                    result['close_error'] = dict(**error_record(exc), stage='close')
        result["elapsed_seconds"] = round(monotonic() - started, 3)
        result["reasoning_text"] = "".join(reasoning)
        result["response_text"] = "".join(answer)
    if result["status"] == "response_received" and result["finish_reason"] != "stop":
        result["status"] = "incomplete_response"
        result["error"] = {"type": "IncompleteGeneration",
                           "message": "Generation did not finish with stop; see finish_reason."}
    return result


def stream_nim_completion(client: Any, messages: list[dict[str, str]], response_schema: dict | None = None) -> dict[str, Any]:
    # Planner keeps its existing request. Organizer supplies the actual per-packet
    # schema to a model whose hosted endpoint advertises structured output.
    model = MODEL if response_schema is None else ORGANIZER_MODEL
    parameters = GENERATION_PARAMETERS if response_schema is None else ORGANIZER_GENERATION_PARAMETERS
    request_messages = messages
    wire_schema = None
    if response_schema is not None and 'EvidenceId' in response_schema.get('$defs', {}):
        from organizer_wire import prepare_selection_request
        request_messages, wire_schema = prepare_selection_request(messages, response_schema)
    format_args = {} if response_schema is None else {'response_format': {
        'type': 'json_schema', 'json_schema': {'name': 'organizer_selection', 'schema': deepcopy(wire_schema if wire_schema is not None else response_schema)}}}
    result: dict[str, Any] = {
        "model": model, "base_url": BASE_URL,
        "generation_parameters": deepcopy(parameters),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "api_error", "reasoning_text": "", "response_text": "",
        "finish_reason": None, "error": None, "usage": None,
    }
    if format_args:result.update(deepcopy(format_args))
    if wire_schema is not None:
        result["selection_wire_contract"] = "selected_reference_set_v1"
    started = monotonic()
    request_kwargs = dict(model=model, messages=request_messages, **parameters, **format_args)
    if response_schema is not None and isinstance(getattr(client, 'max_retries', None), int) and client.max_retries != 0:
        client = client.with_options(max_retries=0)
    attempts = []
    # Only source organization gets the new service retry. Planner's existing
    # bounded generation/repair and Diagnoser's separate worker stay unchanged.
    for number in range(1, 3 if response_schema is not None else 2):
        current = _completion_attempt(client, deepcopy(result), request_kwargs)
        current['attempt'] = number
        attempts.append(current)
        error = current.get('error') or {}
        body = error.get('safe_body') or {}
        transient = current['status']=='api_error' and (
            error.get('stage')=='create' and error.get('http_status')==503 or
            error.get('stage')=='iterate' and isinstance(body,dict) and
            body.get('type')=='service_unavailable' and str(body.get('code'))=='503')
        if not transient or number==2 or response_schema is None:
            break
        headers = error.get('safe_headers') or (current.get('transport') or {}).get('safe_headers', {})
        delay = service_retry_delay(headers)
        current['retry_delay_seconds'] = delay
        if delay is None:
            current['retry_deferred'] = 'Retry-After exceeds bounded wait'
            break
        sleep(delay)
    result = deepcopy(attempts[-1])
    result['elapsed_seconds'] = round(monotonic()-started, 3)
    if response_schema is not None:
        result['attempts'] = attempts
        result['attempt_count'] = len(attempts)
    if result["status"] == "response_received" and wire_schema is not None:
        from organizer_wire import decode_selected_references
        try:
            result["selection_output"] = decode_selected_references(result["response_text"], wire_schema)
        except ValueError as exc:
            result["status"] = "invalid_response"
            result["error"] = {"type": type(exc).__name__, "message": str(exc)}
    return result

"""Streamed NIM completion for one named model role (`model_roles`): planner, organizer, Agent 2, checker."""

from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic, sleep
from typing import Any
from copy import deepcopy
from dataclasses import replace
from run_records import error_record, HEADERS
from source_http import service_retry_delay
from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON, role as nim_role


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


def stream_nim_completion(client: Any, role: str, messages: list[dict[str, str]], response_schema: dict | None = None, *,
                          output_mode: str | None = None, schema_name: str = 'organizer_selection') -> dict[str, Any]:
    """One logical streamed completion for a named `model_roles` role; the role alone sets model, parameters and retries.

    output_mode: run's choice replacing the role default (recorded in model_role); None -> role default.
    schema_name: response_format json_schema name; default = organizer's wire name (its request bytes unchanged).
    """
    spec = nim_role(role)
    if output_mode is not None:
        if output_mode not in (ORDINARY_JSON, HOSTED_JSON_SCHEMA):
            raise ValueError(f'Unknown output mode {output_mode!r}')
        spec = replace(spec, output_mode=output_mode)
    if (spec.output_mode == HOSTED_JSON_SCHEMA) != (response_schema is not None):
        raise ValueError(f'Role {spec.name} ({spec.output_mode}) and response_schema disagree')
    parameters = spec.parameters()
    request_messages = messages
    wire_schema = None
    if response_schema is not None and 'EvidenceId' in response_schema.get('$defs', {}):
        from organizer_wire import prepare_selection_request
        request_messages, wire_schema = prepare_selection_request(messages, response_schema)
    format_args = {} if response_schema is None else {'response_format': {
        'type': 'json_schema', 'json_schema': {'name': schema_name, 'schema': deepcopy(wire_schema if wire_schema is not None else response_schema)}}}
    result: dict[str, Any] = {
        "model": spec.model, "base_url": spec.base_url,
        "generation_parameters": deepcopy(parameters),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "api_error", "reasoning_text": "", "response_text": "",
        "finish_reason": None, "error": None, "usage": None,
        "model_role": spec.record(),
    }
    if format_args:result.update(deepcopy(format_args))
    if wire_schema is not None:
        result["selection_wire_contract"] = "selected_reference_set_v1"
    started = monotonic()
    request_kwargs = dict(model=spec.model, messages=request_messages, **parameters, **format_args)
    if isinstance(getattr(client, 'max_retries', None), int) and client.max_retries != spec.sdk_retries:
        client = client.with_options(max_retries=spec.sdk_retries)
    attempts = []
    # Only a qualifying service 503 earns another identical request, up to the role's max_attempts.
    for number in range(1, spec.max_attempts + 1):
        current = _completion_attempt(client, deepcopy(result), request_kwargs)
        current['attempt'] = number
        attempts.append(current)
        error = current.get('error') or {}
        body = error.get('safe_body') or {}
        transient = current['status']=='api_error' and (
            error.get('stage')=='create' and error.get('http_status')==503 or
            error.get('stage')=='iterate' and isinstance(body,dict) and
            body.get('type')=='service_unavailable' and str(body.get('code'))=='503')
        if not transient or number==spec.max_attempts:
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
    if spec.max_attempts > 1:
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

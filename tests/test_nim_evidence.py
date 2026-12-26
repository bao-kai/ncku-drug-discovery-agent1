"""NIM integration checks with simulated streams; no NVIDIA requests."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from openai.types import CompletionUsage

import evidence_organizer as organizer
import run_nim_evidence as nim
from evidence_preparation import prepare_evidence
from nim_inference import stream_nim_completion
from model_roles import role as nim_role

PLANNER = nim_role('planner')
ORGANIZER = nim_role('organizer')
from test_evidence_followup import saved_run


def test_planner_switch_preserves_ultra_and_isolates_other_roles(monkeypatch):
    import model_roles
    monkeypatch.delenv('NIM_PLANNER_MODEL', raising=False)
    original = model_roles._planner_role()
    assert original.model == 'nvidia/nemotron-3-ultra-550b-a55b'
    assert original.parameters()['extra_body']['chat_template_kwargs']['enable_thinking']
    monkeypatch.setenv('NIM_PLANNER_MODEL', 'glm-flash')
    alternate = model_roles._planner_role()
    assert alternate.model == 'z-ai/glm-5.3-flash'
    assert alternate.parameters() == {'stream': True, 'temperature': 1, 'top_p': 0.95, 'max_tokens': 16384}
    assert alternate.record() == original.record()
    assert nim_role('agent2').model == original.model
    monkeypatch.setenv('NIM_PLANNER_MODEL', 'ultra')
    assert model_roles._planner_role() == original
    monkeypatch.setenv('NIM_PLANNER_MODEL', 'unknown')
    with pytest.raises(ValueError, match='NIM_PLANNER_MODEL'):
        model_roles._planner_role()


def chunk(content=None, reasoning=None, finish=None):
    return SimpleNamespace(choices=[SimpleNamespace(
        delta=SimpleNamespace(content=content, reasoning_content=reasoning),
        finish_reason=finish,
    )])


class FakeStream:
    def __init__(self, chunks):
        self.chunks = chunks
        self.close = Mock()

    def __iter__(self):
        for item in self.chunks:
            if isinstance(item, Exception):
                raise item
            yield item


def fixture_response():
    prepared = prepare_evidence(saved_run())
    group = prepared.groups[0]
    catalog = json.loads(prepared.model_inputs[0].messages[1]["content"])["catalog"]
    reason = next(key for key, unit in catalog.items() if unit["json_pointer"] == "/trialWhyStopped")
    response = {
        "claims": [{"question_id": "Q1", "evidence_ids": [reason]}],
        "review_flags": [{"question_id": "Q1", "evidence_ids": [], "missing_material": "具體停試公告原文"}],
    }
    return prepared, response


@pytest.mark.parametrize("placement", ["none", "with_choice", "usage_only"])
def test_stream_retains_reported_usage_without_requesting_new_parameters(placement):
    expected = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
    usage = CompletionUsage(**expected)
    response = chunk("{}", finish="stop")
    chunks = [response]
    if placement == "with_choice":
        response.usage = usage
    elif placement == "usage_only":
        chunks.append(SimpleNamespace(choices=[], usage=usage))
    client = Mock()
    client.chat.completions.create.return_value = FakeStream(chunks)
    messages = [{"role": "user", "content": "offline test"}]
    result = stream_nim_completion(client, 'planner', messages)
    assert result["status"] == "response_received"
    assert result["response_text"] == "{}"
    assert result["usage"] == (None if placement == "none" else usage.model_dump(mode="json"))
    client.chat.completions.create.assert_called_once_with(
        model=PLANNER.model, messages=messages, **PLANNER.parameters()
    )
    assert result["model_role"] == PLANNER.record()


@pytest.mark.parametrize("role,schema", [("planner", {"type": "object"}), ("organizer", None), ("agent2", None)])
def test_role_and_response_schema_must_agree_before_any_request(role, schema):
    client = Mock()
    with pytest.raises(ValueError, match=role):
        stream_nim_completion(client, role, [{"role": "user", "content": "offline"}], schema)
    client.chat.completions.create.assert_not_called()


def test_client_factory_serves_only_roles_sharing_endpoint_and_timeout(monkeypatch):
    import openai
    import model_roles
    made = []
    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: made.append(kwargs))
    model_roles.nim_client(("planner", "organizer"), "fake-key")
    model_roles.nim_client(("diagnoser",), "fake-key")
    assert made[0] == dict(base_url="https://integrate.api.nvidia.com/v1", api_key="fake-key", max_retries=0, timeout=1200)
    assert (made[1]["timeout"].connect, made[1]["timeout"].read) == (30, 1200) and made[1]["max_retries"] == 0
    for roles in [("planner", "diagnoser"), ("unknown",), ()]:
        with pytest.raises(ValueError):
            model_roles.nim_client(roles, "fake-key")


def test_one_request_uses_official_parameters_and_separates_reasoning_from_json():
    prepared, response = fixture_response()
    text = json.dumps(response, ensure_ascii=False)
    stream = FakeStream([SimpleNamespace(choices=[]), chunk(reasoning="推理內容"),
                         chunk(text[:30]), chunk(text[30:]), chunk(finish="stop")])
    client = Mock()
    client.chat.completions.create.return_value = stream
    result = organizer.run_prepared_group(prepared, prepared.groups[0].group_id, client)
    client.chat.completions.create.assert_called_once_with(
        model=ORGANIZER.model, messages=prepared.model_inputs[0].messages,
        **ORGANIZER.parameters(),
        response_format={'type':'json_schema','json_schema':{
            'name':'organizer_selection','schema':prepared.model_inputs[0].response_schema}},
    )
    assert result["reasoning_text"] == "推理內容"
    assert result["response_text"] == text
    fact = next(iter(result["structured_output"]["source_facts"].values()))
    assert fact["value"] == "Sponsor's Decision"
    assert result["structured_output"]["claims"] == [{**response["claims"][0], "source_form": "source_field"}]
    gap = result["structured_output"]["review_flags"][0]
    assert gap["missing_material"] == response["review_flags"][0]["missing_material"]
    assert gap["subject_ref"] == "NCT04241068"
    assert result["structured_output"]["source_facts"][gap["evidence_ids"][0]]["value"] == "nct04241068"
    assert response["review_flags"][0]["evidence_ids"] == []
    assert result["structured_output"]["group_id"] == prepared.groups[0].group_id
    assert result["structured_output"]["questions"] == {"Q1": prepared.research_question}
    assert result["status"] == "references_validated"
    assert result["validation_scope"] == "source_assembly_and_references_only"
    assert result['model']=='nvidia/nemotron-3.5-lightning-30b-a3b'
    assert result['response_format']['json_schema']['schema']==prepared.model_inputs[0].response_schema
    stream.close.assert_called_once()


@pytest.mark.parametrize("finish", ["length", None])
def test_truncated_or_interrupted_stream_cannot_be_marked_valid(finish):
    prepared, response = fixture_response()
    client = Mock()
    client.chat.completions.create.return_value = FakeStream([
        chunk(json.dumps(response)), chunk(finish=finish),
    ])
    result = organizer.run_prepared_group(prepared, prepared.groups[0].group_id, client)
    assert result["status"] == "incomplete_response"
    assert result["structured_output"] is None
    assert result["response_text"]


def test_invalid_answer_is_saved_for_diagnosis_without_repair_requests():
    prepared, response = fixture_response()
    response["claims"][0]["evidence_ids"] = ["not-supplied"]
    text = json.dumps(response)
    client = Mock()
    client.chat.completions.create.return_value = FakeStream([chunk(text), chunk(finish="stop")])
    result = organizer.run_prepared_group(prepared, prepared.groups[0].group_id, client)
    assert result["status"] == "invalid_response"
    assert result["response_text"] == text
    assert result["structured_output"] is None
    assert client.chat.completions.create.call_count == 1


def test_stream_error_preserves_partial_response_and_does_not_log_exception_secrets():
    prepared, _ = fixture_response()
    error = RuntimeError("network failed Bearer fake-secret-key-in-network-exception")
    error.status_code = 403
    client = Mock()
    stream = FakeStream([chunk("partial"), error])
    client.chat.completions.create.return_value = stream
    result = organizer.run_prepared_group(prepared, prepared.groups[0].group_id, client)
    assert result["status"] == "api_error"
    assert result['error']['type'] == 'RuntimeError' and result['error']['http_status'] == 403
    assert result['error']['stage'] == 'iterate'
    assert result['error']['causes'][0]['message'] == 'network failed [redacted]'
    assert result["response_text"] == "partial"
    assert "fake-secret-key" not in json.dumps(result)
    stream.close.assert_called_once()


def test_markdown_json_fence_is_accepted_but_unknown_group_never_calls_model():
    prepared, response = fixture_response()
    client = Mock()
    client.chat.completions.create.return_value = FakeStream([
        chunk("```json\n" + json.dumps(response) + "\n```"), chunk(finish="stop"),
    ])
    assert organizer.run_prepared_group(prepared, prepared.groups[0].group_id, client)["status"] == "references_validated"
    client.reset_mock()
    with pytest.raises(ValueError, match="exactly one"):
        organizer.run_prepared_group(prepared, "unknown", client)
    client.chat.completions.create.assert_not_called()


def test_empty_api_key_stops_before_creating_client(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    monkeypatch.setattr(nim, "load_dotenv", Mock())
    with pytest.raises(SystemExit, match="Fill NVIDIA_API_KEY"):
        nim.main()


def test_hosted_schema_uses_packet_local_enums_and_schema_error_never_falls_back():
    from test_lossless_evidence_packet import prepared as local_packet
    _,p,g,packet,units=local_packet()
    class UnsupportedSchema(Exception):status_code=400
    client=Mock();client.chat.completions.create.side_effect=UnsupportedSchema('unsupported schema')
    result=organizer.run_prepared_group(p,g.group_id,client)
    assert result['status']=='api_error' and result['error']['http_status']==400
    assert result['structured_output'] is None
    assert client.chat.completions.create.call_count==1
    request=client.chat.completions.create.call_args.kwargs
    schema=request['response_format']['json_schema']['schema']
    from organizer_wire import prepare_selection_request
    _, expected_wire = prepare_selection_request(packet.messages, packet.response_schema)
    assert schema==expected_wire
    assert schema['properties']['claims']['type']=='object'
    assert schema['$defs']['ClaimReferenceSet']['additionalProperties']=={'const':True}
    assert schema['$defs']['EvidenceId']['enum']==list(units)
    assert list(schema['$defs']['CoverageReferenceSet']['properties'])==packet.response_schema['$defs']['OrganizerGap']['properties']['coverage_refs']['anyOf'][0]['items']['enum']
    assert schema['$defs']['CoverageReferenceSet']['additionalProperties'] is False
    assert request['model']=='nvidia/nemotron-3.5-lightning-30b-a3b'
    assert request['extra_body']=={'chat_template_kwargs':{'enable_thinking':False}}


def test_nonconforming_service_json_is_still_rejected_without_repair():
    p,_=fixture_response();client=Mock()
    broken='{"claims":[] "review_flags":[]}'
    client.chat.completions.create.return_value=FakeStream([chunk(broken,finish='stop')])
    result=organizer.run_prepared_group(p,p.groups[0].group_id,client)
    assert result['status']=='invalid_response' and result['structured_output'] is None
    assert result['error']['type']=='JSONDecodeError'
    assert result['response_text']==broken
    assert client.chat.completions.create.call_count==1


def test_main_uses_only_one_model_call_and_keeps_semantics_pending(monkeypatch, tmp_path):
    import openai

    prepared, response = fixture_response()
    source = tmp_path / "prepared.json"
    source.write_text(prepared.model_dump_json(), encoding="utf-8")
    output = tmp_path / "result.json"
    monkeypatch.setenv("NVIDIA_API_KEY", "fake-unit-test-key")
    dotenv = Mock()
    monkeypatch.setattr(nim, "load_dotenv", dotenv)
    monkeypatch.setattr(nim, "INPUT_PATH", source)
    monkeypatch.setattr(nim, "OUTPUT_PATH", output)
    client = Mock()
    client.chat.completions.create.side_effect = [
        FakeStream([chunk(json.dumps(response)), chunk(finish="stop")]),
        AssertionError("The default runner must not make a second model call"),
    ]
    constructor = Mock()
    constructor.return_value.__enter__ = Mock(return_value=client)
    constructor.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(openai, "OpenAI", constructor)
    nim.main()
    dotenv.assert_called_once_with(nim.PROJECT_ROOT / ".env")
    constructor.assert_called_once_with(
        base_url=ORGANIZER.base_url, api_key="fake-unit-test-key", max_retries=0, timeout=1200,
    )
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["status"] == "references_validated"
    assert result["structured_output"]["claims"][0]["evidence_ids"] == response["claims"][0]["evidence_ids"]
    assert "fake-unit-test-key" not in output.read_text(encoding="utf-8")
    assert client.chat.completions.create.call_count == 1
    assert not output.with_suffix(".semantic.json").exists()
    verification = json.loads(output.with_suffix(".verification.json").read_text(encoding="utf-8"))
    assert verification["status"] == "needs_review"
    assert verification["review_method"] == "source_comparison"
    assert verification["source_comparison_pending"] is True


def test_main_fails_when_source_checks_fail_despite_valid_response_refs(monkeypatch, tmp_path):
    import openai

    prepared, response = fixture_response()
    prepared.source_records[0].raw_record["targetFromSourceId"] = "WRONG_TARGET"
    source = tmp_path / "prepared.json"
    source.write_text(prepared.model_dump_json(), encoding="utf-8")
    output = tmp_path / "result.json"
    monkeypatch.setenv("NVIDIA_API_KEY", "fake-unit-test-key")
    monkeypatch.setattr(nim, "load_dotenv", Mock())
    monkeypatch.setattr(nim, "INPUT_PATH", source)
    monkeypatch.setattr(nim, "OUTPUT_PATH", output)
    client = Mock()
    client.chat.completions.create.return_value = FakeStream([
        chunk(json.dumps(response)), chunk(finish="stop"),
    ])
    constructor = Mock()
    constructor.return_value.__enter__ = Mock(return_value=client)
    constructor.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(openai, "OpenAI", constructor)
    with pytest.raises(SystemExit) as stopped:
        nim.main()
    assert stopped.value.code == 1
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "references_validated"
    assert json.loads(output.with_suffix(".verification.json").read_text(encoding="utf-8"))["status"] == "failed"

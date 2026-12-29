"""Every hosted NVIDIA NIM model role in one table, plus the one SDK client factory.

Role -> model, endpoint, generation parameters (key order kept: saved request files are hashed), output mode,
retry limit, SDK timeout. Call sites name their role explicitly; nothing picks a model from argument shape.
Each role is its own entry: changing one role's model never moves another role. Saved model results carry
`NimRole.record()` next to the model/base_url/generation_parameters they already store.
Local LangChain paths (`model_factory.get_chat_model`, env-driven Ollama/Anthropic) are separate and not here.
"""
from __future__ import annotations

import os
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

NIM_BASE_URL = 'https://integrate.api.nvidia.com/v1'
ORDINARY_JSON = 'ordinary_json'  # JSON asked for in message text; no response_format sent
HOSTED_JSON_SCHEMA = 'hosted_json_schema'  # response_format json_schema from the caller's per-request schema


@dataclass(frozen=True)
class NimRole:
    name: str
    model: str
    generation_parameters: dict[str, Any]  # read via parameters(): callers get a copy
    output_mode: str
    max_attempts: int  # client requests per logical completion; a 2nd only after a qualifying service 503
    timeout: float | dict[str, float] = 1200  # SDK timeout per network operation, not a wall-clock total
    base_url: str = NIM_BASE_URL
    sdk_retries: int = 0  # hidden SDK retries always off: retries are counted and recorded by the caller

    def parameters(self) -> dict[str, Any]:
        return deepcopy(self.generation_parameters)

    def record(self) -> dict[str, Any]:
        return dict(name=self.name, output_mode=self.output_mode, max_attempts=self.max_attempts,
                    sdk_retries=self.sdk_retries, timeout=deepcopy(self.timeout))


def _planner_role():
    selection = os.getenv('NIM_PLANNER_MODEL', '').strip() or 'ultra'
    if selection == 'glm-flash':
        return NimRole('planner', 'z-ai/glm-5.3-flash',
                       {'stream': True, 'temperature': 1, 'top_p': 0.95, 'max_tokens': 16384},
                       ORDINARY_JSON, 1)
    if selection != 'ultra':
        raise ValueError('NIM_PLANNER_MODEL must be ultra or glm-flash')
    return NimRole('planner', 'nvidia/nemotron-3-ultra-550b-a55b',
                   {'temperature': 1, 'top_p': 0.95, 'max_tokens': 16384,
                    'extra_body': {'chat_template_kwargs': {'enable_thinking': True}}, 'stream': True},
                   ORDINARY_JSON, 1)


def _agent2_role():
    selection = os.getenv('NIM_AGENT2_MODEL', '').strip() or 'ultra'
    models = {'ultra': 'nvidia/nemotron-3-ultra-550b-a55b',
              'lightning': 'nvidia/nemotron-3.5-lightning-30b-a3b'}
    if selection not in models:
        raise ValueError('NIM_AGENT2_MODEL must be ultra or lightning')
    return NimRole('agent2', models[selection],
                   {'temperature': 1, 'top_p': 0.95, 'max_tokens': 16384,
                    'extra_body': {'chat_template_kwargs': {'enable_thinking': selection == 'ultra'}},
                    'stream': True},
                   HOSTED_JSON_SCHEMA, 1)


ROLES = {r.name: r for r in (
    # Natural-language -> Plan JSON; repair is the planner workflow's own bounded loop, not a transport retry.
    _planner_role(),
    # Per-packet evidence selection. NIM guide: thinking off for structured output.
    NimRole('organizer', 'nvidia/nemotron-3.5-lightning-30b-a3b',
            {'temperature': 1, 'top_p': 0.95, 'max_tokens': 16384, 'stream': True,
             'extra_body': {'chat_template_kwargs': {'enable_thinking': False}}},
            HOSTED_JSON_SCHEMA, 2),
    # Agent 2 extraction and synthesis: one model for both stages, strict local JSON parsing, no repair.
    # Output mode = default only: NimAgent2Adapter(output_mode=ORDINARY_JSON) keeps the message-only ablation runnable.
    _agent2_role(),
    # Retained initial source-support checker (evidence_semantic_checker); no production caller.
    NimRole('semantic_checker', 'nvidia/nemotron-3-ultra-550b-a55b',
            {'temperature': 1, 'top_p': 0.95, 'max_tokens': 16384,
             'extra_body': {'chat_template_kwargs': {'enable_thinking': True}}, 'stream': True},
            ORDINARY_JSON, 1),
    # Failure diagnosis, one call in a bounded subprocess (diagnosis_stream.worker).
    NimRole('diagnoser', 'z-ai/glm-5.3-flash',
            {'stream': True, 'temperature': 1, 'top_p': 0.95, 'max_tokens': 16384},
            ORDINARY_JSON, 1, timeout={'connect': 30, 'read': 1200, 'write': 30, 'pool': 30}),
)}


def role(name: str) -> NimRole:
    try:
        return ROLES[name]
    except KeyError:
        raise ValueError(f'Unknown NIM role {name!r}; known: {sorted(ROLES)}') from None


def nim_client(roles: tuple[str, ...], api_key: str):
    """One OpenAI SDK client for roles that share endpoint, timeout and SDK retries; mismatch -> ValueError."""
    specs = [role(name) for name in roles]
    if not specs or len({(s.base_url, repr(s.timeout), s.sdk_retries) for s in specs}) != 1:
        raise ValueError(f'Roles {roles} need different clients')
    from openai import OpenAI, Timeout
    spec = specs[0]
    timeout = Timeout(**spec.timeout) if isinstance(spec.timeout, dict) else spec.timeout
    return OpenAI(base_url=spec.base_url, api_key=api_key, max_retries=spec.sdk_retries, timeout=timeout)

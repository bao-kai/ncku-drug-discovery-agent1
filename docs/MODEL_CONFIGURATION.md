# Model Configuration and Replacement

2026-12-03 new Agent2 analysis entries use `agent2_nim.NimAgent2Adapter` with the
existing NVIDIA endpoint and Nemotron550B generation settings. Agent1 choices and
legacy `TargetEvidenceInterpreterAgent`/CLI factory remain unchanged. Since 2026-12-24 the adapter sends hosted `response_format` `json_schema` by default (ordinary messages + strict JSON parsing kept as a per-run mode, see the `agent2` role below) and makes one SDK-retries-zero request per stage. Full-request local
tokenizer estimates plus output reserve use the existing conservative project
bound 262144; framing and actual hosted capacity remain unverified. No new model
or research-source calls were made during implementation. See
[Agent2 complete-evidence workflow](AGENT2_COMPLETE_EVIDENCE.md).

Since 2026-12-19 the tokenizer is a declared dependency: `tokenizers==0.23.3` in `requirements.txt`, and `python agent.py setup-tokenizer` downloads `tokenizer.json` from `https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B-NVFP4/resolve/02462641f13d3af838b904f48195b9bb8a1e4ebc/tokenizer.json` into the git-ignored `model_assets/nemotron_tokenizer/`, keeping it only if its SHA256 is `623c34567aebb18582765289fbe23d901c62704d6518d71866e0e58db892b5b7` (`nemotron_tokenizer.py`). The Lightning repos ship the byte-identical file, so one tokenizer serves both models. Nothing from the model repo is committed. `NimAgent2Adapter` without an injected counter fails at construction, naming the setup command, when the package or the verified file is missing.

## GLM 5.3 Flash offline audit (51-4 and 51-5)

GLM remains a Planner option only. [NVIDIA's hosted model card](https://build.nvidia.com/z-ai/glm-5-3-flash/modelcard) lists `low`, `high` and `max` for `reasoning_effort`, with `max` the documented default. The original request omitted the field. The server did not report the effective effort or token usage. Keep the output cap fixed when comparing efforts.

`glm_capacity_audit.py` reads local Agent 2 call directories containing `request.json` and `raw_result.json`. It requires the [pinned Z.ai tokenizer](https://huggingface.co/zai-org/GLM-5.3-Flash/blob/46a050bec13002ad29ee795c16e61cf4fa3c4a9c/tokenizer.json) at `model_assets/glm-5.3-flash/tokenizer.json` or a path supplied by `--tokenizer`. It checks SHA256 before parsing and disables truncation and padding. There is no network access or fallback counter. The existing setup command is for Nemotron only.

```powershell
python glm_capacity_audit.py outputs/51-2-glm-20261230/run_001/model_calls/00003_synthesize outputs/51-4-glm-20261230/low1 outputs/51-4-glm-20261230/low2 outputs/51-4-glm-20261230/high
```

The input estimate counts a compact serialization including the response schema. Server framing may differ. The output estimate adds the separate counts of saved reasoning and answer text. `limit_minus_visible_output` can be negative. It cannot establish spare capacity or billing. Compare the old length-limited reply against its 16,384 cap before calibrating. Budget reasoning and answer together within that cap. Compare each stage separately, include larger held-out batches and check JSON validity, grounded citations, pending readbacks and final workflow status before selecting a reserve. No GLM reserve or model fallback has been enabled.

## Agent 2 selection (51-3)

Set `NIM_AGENT2_MODEL` before starting the command. The CLI loads the local `.env` without overriding an existing process variable. Python callers set it before importing `model_roles`. Restart after changing it.

| Value | Model | Thinking | Status |
| --- | --- | --- | --- |
| `ultra`, empty or unset | [Nemotron 3 Ultra 550B](https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/modelcard) | on | Original default |
| `lightning` | [Nemotron 3.5 Lightning 30B](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/modelcard) | off | Experimental, failed live synthesis checks |

Both settings use the same pinned Nemotron tokenizer, the same output-mode choices and one attempt. There is no automatic fallback. An unsupported selection fails at role initialization. Planner and Organizer selections are independent. The selection covers extraction, synthesis and the older default single-slice adapter.

Use a separate output directory per model. The model and generation parameters are part of the analysis identity. To return to Ultra, restore `ultra` and resume its original directory with otherwise matching settings. Grouped experiments record the role in `experiment.json`. Classified runs reserve 2,048 reasoning tokens with Ultra and zero with Lightning. This can change batch boundaries. For the standalone capacity audit, export the variable in the process environment before launch. Its `current` scenario follows that selection.

## Hosted NIM roles (`model_roles.py`)

Since 2026-12-19 every hosted NVIDIA NIM role is one entry in `model_roles.ROLES`: model, endpoint, generation parameters, output mode, `max_attempts` (client requests per logical completion; a second only after a qualifying service 503), SDK timeout, SDK retries (always 0). The table lists defaults. The hosted Planner in `agent.py run-query` reads `NIM_PLANNER_MODEL` at startup. Set it in the project's `.env` to `glm-flash` for `z-ai/glm-5.3-flash` without Nemotron's thinking parameter. Set it to `ultra` or remove it to restore the original model and parameters. Existing process environment variables take precedence. Restart the command after a change. Library users set the environment before importing model_roles. No automatic failover. Other roles, including Agent 2, stay independent.

| Role | Model | Output mode | Max attempts | Caller |
|---|---|---|---|---|
| `planner` | `nvidia/nemotron-3-ultra-550b-a55b`, thinking on | ordinary JSON | 1 | `agent1_workflow.HostedPlannerModel` |
| `organizer` | `nvidia/nemotron-3.5-lightning-30b-a3b`, thinking off | hosted `json_schema` (wire-encoded for reference catalogs) | 2 | `evidence_organizer.run_prepared_group` |
| `agent2` | Ultra by default, experimental Lightning as above | hosted `json_schema` (batch-keyed wire schema) by default; ordinary JSON per run | 1 | `agent2_nim.NimAgent2Adapter` (extract and synthesize) |
| `semantic_checker` | `nvidia/nemotron-3-ultra-550b-a55b`, thinking on | ordinary JSON | 1 | retained `evidence_semantic_checker` |
| `diagnoser` | `z-ai/glm-5.3-flash` | ordinary JSON | 1 | `compact_error_diagnosis` -> `diagnosis_stream.worker` subprocess, per-operation timeouts 30/1200/30/30 s |

`nim_inference.stream_nim_completion(client, role, messages, response_schema=None, *, output_mode=None, schema_name='organizer_selection')` takes the role by name; a `hosted_json_schema` role requires a schema and every other role refuses one. `output_mode` replaces the role's default for one call and is what the saved `model_role.output_mode` records; `schema_name` is the `response_format` `json_schema` name (organizer requests unchanged). Since 2026-12-24 the `agent2` role defaults to hosted; `NimAgent2Adapter(output_mode=ORDINARY_JSON)` runs the message-only ablation, and the mode is part of the Agent 2 model contract and output-dir identity ([Agent2 complete-evidence workflow](AGENT2_COMPLETE_EVIDENCE.md), capacity and output contract). `model_roles.nim_client(roles, api_key)` is the only OpenAI SDK client constructor (`agent.py` run-query/organize-evidence, `run_nim_evidence.main`, `NimAgent2Adapter`, `diagnosis_stream.worker`); it refuses roles that would need different clients. Every saved stream result carries `model_role` (`name`, `output_mode`, `max_attempts`, `sdk_retries`) beside its existing `model`, `base_url` and `generation_parameters`; the diagnosis `manifest.json` and the Agent 2 model contract carry it too. Requests sent, saved request files and client construction were byte-identical before and after this binding on the offline fixtures for every role.

The local/LangChain model paths below use `model_factory.py` and `get_chat_model()`.
The hosted `run-query` workflow uses the `planner` and `organizer` roles and
`compact_error_diagnosis.py` the `diagnoser` role. As of 2026-11-25, Diagnoser uses
`z-ai/glm-5.3-flash` at `https://integrate.api.nvidia.com/v1` with the existing
`NVIDIA_API_KEY`. Its prompt, streaming, generation parameters, no-retry policy
and hard deadline are unchanged. Historical MiniMax requests remain historical.

As of 2026-11-26, Organizer uses `nvidia/nemotron-3.5-lightning-30b-a3b`
in place of GLM, with `extra_body.chat_template_kwargs.enable_thinking=false`.
Its per-packet `PreparedModelInput.response_schema` remains the authoritative
selection/source contract. For the current compact contract, `organizer_wire.py`
derives a model wire schema in `response_format` of type `json_schema`: selected
question/evidence IDs are unique object keys with value true, rather than free
ID arrays. All catalog IDs can be selected; there is no arbitrary cap. Python
restores the original claim list and source-form separation. Raw response text
and normalized `selection_output` are stored separately; source verification
re-decodes the raw text against the prepared catalog instead of trusting cached
normalization. Duplicate raw JSON keys are rejected before they can be lost.
Hosted NIM's grammar (llguidance) rejects `propertyNames` and `not`, so small fixed vocabularies (content types, coverage options: `organizer_wire.ENUMERATED_SETS`) list each allowed key under `properties` with `additionalProperties: false`, while evidence-ID sets constrain shape only and name their key domain in a plain enum def (`organizer_wire.KEY_DOMAINS`). Python checks every set after decoding.
The final product claims/source format is unchanged; annotations, gaps and
original empty-response/source validation retain their contracts.

Nemotron Ultra remains the Planner; Diagnoser retains separate GLM configuration.
As of 2026-12-02, one Organizer logical completion may make at most two identical
client requests: only create HTTP503 or iterate APIError with explicit
service_unavailable/code503 qualifies. SDK retries are disabled; each attempt's
partial, usage, safe error/body/cause/headers is retained separately. The final
response is one attempt, never a concatenation. Invalid format, references,
length and generic APIError do not trigger this retry. Short Retry-After is
honored up to five seconds; longer instructions defer, not an unbounded wait.
Planner's existing bounded workflow and Diagnoser's one-call worker are unchanged.
Organizer keeps streaming, temperature=1, top_p=0.95 and max_tokens=16384. No
plain-text retry or model fallback is performed if the service rejects a schema.
Saved-packet model regression and production-path offline replay verify the
repeated-selection repair. This does not establish scientific correctness,
universal model reliability or full Q2 completeness: case 010 still omits five
native drug identity/mechanism objects. See PROJECT_STATUS.md and
`outputs/lightning_schema_repair_20261127/report.md` for evidence and limits.

NVIDIA lists Lightning as 30B total / 3B active with up to 1M context, a free
hosted endpoint and structured-output support. Its NIM guide recommends disabling
thinking for structured-output tasks. These advertised capabilities do not
establish measured hosted speed or scientific quality for this workflow.

- [Hosted model and availability](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b)
- [Thinking controls and structured JSON](https://docs.nvidia.com/nim/large-language-models/2.0.10/get-started/advanced/get-started-nemotron-3.5-lightning)

## Option A — Replace the Ollama model without code changes

1. Install the model:

```powershell
ollama pull <model-tag>
```

2. Edit the local `.env`:

```dotenv
LLM_PROVIDER=ollama
OLLAMA_PROFILE=development
OLLAMA_MODEL=<model-tag>
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_NUM_CTX=8192
OLLAMA_NUM_PREDICT=4096
LLM_TEMPERATURE=0
OLLAMA_KEEP_ALIVE=30m
```

`OLLAMA_MODEL` overrides the model selected by `OLLAMA_PROFILE`. The profile name must still be one of `lightweight`, `development`, or `validation`.

3. Verify Ollama:

```powershell
ollama list
ollama run <model-tag> "Return a JSON object with one key named ok."
```

4. Run model-factory tests, then one plan:

```powershell
python -m pytest -q tests/test_model_factory.py -p no:cacheprovider
python agent.py plan-query --max-attempts 1 --question "Your test question" --output outputs/plans/model_smoke_test.json
```

Changing a tag does not prove compatibility. Review the sibling report for schema validity, model calls, timeout, and semantic gaps.

## Option B — Use a remote Ollama server

Keep `LLM_PROVIDER=ollama` and change:

```dotenv
OLLAMA_BASE_URL=http://<server-host>:11434
OLLAMA_MODEL=<server-model-tag>
```

The remote server must already have the model. Protect the endpoint at the network layer; this project does not add authentication to Ollama.

## Option C — Use the supported Anthropic backend

Install the optional dependency:

```powershell
pip install -r requirements-anthropic.txt
```

Configure the local `.env`:

```dotenv
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=<local-secret>
ANTHROPIC_MODEL=<supported-model-id>
LLM_TEMPERATURE=0
```

Never put a real key in `.env.example` or commit `.env`.

Ollama-specific timeout cleanup and keep-alive behavior do not apply to Anthropic.

## Option D — Add another provider

Other providers are not currently supported by configuration alone. A contributor must:

1. Add the provider dependency to a separate optional requirements file.
2. Add a new explicit provider branch in `get_chat_model()`.
3. Read the model ID and credentials from environment variables.
4. Return a LangChain-compatible chat model.
5. Add tests for selection, missing credentials, invalid provider, and parameter mapping.
6. Verify both direct one-shot JSON generation and any staged Planner path.
7. Record provider, exact model ID/version, context limit, output limit, and timeout behavior in diagnostics.
8. Update `.env.example` using placeholders only.

Do not give retrieval tools to the Natural-language Planner when adding a provider.

## Minimum practical model capabilities

A replacement model should:

- Follow Traditional Chinese and English technical instructions.
- Return one complete JSON object after optional thinking text.
- Handle the full operation catalog and schema within its context window.
- Preserve exact snake_case identifiers.
- Distinguish `step_id`, `depends_on`, `outputs`, and `entity_refs`.
- Avoid inventing verified biomedical IDs.
- Support stable low-temperature generation.
- Complete within configured attempt and total deadlines.

## Context and output sizing

`OLLAMA_NUM_CTX` is the input/context capacity. `OLLAMA_NUM_PREDICT` bounds reasoning plus final output. Too little context may omit operation contracts; an excessive context or output budget can cause slow context shifting or memory pressure.

Start with:

```dotenv
OLLAMA_NUM_CTX=8192
OLLAMA_NUM_PREDICT=4096
```

Then measure rather than guessing. Smaller hardware may require a smaller model or context.

## Model replacement acceptance checklist

- Offline tests pass.
- The model is reported under the intended provider and ID.
- One simple plan is schema-valid.
- One representative complex development case is evaluated.
- No retrieval runs during plan-only tests.
- No unverified IDs are accepted.
- Runtime, attempt count, timeout, and model digest/version are recorded.
- Scientific quality is manually reviewed; passing schema is not enough.

# Agent 1 Handoff

## Purpose

Agent 1 is the project's evidence-acquisition boundary. It plans research, resolves biomedical entities, retrieves evidence through approved sources, validates provenance and completeness, and prepares a Stage 1 package for Agent 2. Agent 2 must not query external sources directly.

## Optional question mapping (49-01 to 06)

Use `run-query --question-coverage` to ask the hosted Planner for a nonempty `subquestions` list in the same plan call. The default Planner schema and prompt remain unchanged. Each entry has a unique `question_id`, an exact nonblank `quote`, zero-based Unicode character `start`, one or more existing `step_ids` and an `entity_refs` list (possibly empty). Python locates unique quotes and requires an explicit start for repeated text. Links can overlap between questions. Step and entity references must be unique within each list. For mapped plans only, a repair can replace affected step and entity links through question_links keyed by existing question ID. Quotes and IDs stay fixed. Revalidation checks the whole graph after repair. This validates provenance, not the interpretation or completeness of the decomposition.

The sealed plan and execution carry these fields. Enable `--question-coverage` separately on Agent 2 for the [full-run handoff](AGENT2_COMPLETE_EVIDENCE.md#question-coverage-handoff-49-01-to-06). Neither flag initiates an additional model stage.

## Current status

### Implemented and tested

- Disease-only target discovery and top-N Open Targets ranking.
- Exact disease-target pair lookup using verified IDs.
- Overall and per-datasource association scores.
- Partial underlying Open Targets evidence retrieval.
- Provenance, pagination, truncation, limitations, and expert-review views.
- Query Manifest v1 and plan-first Query Manifest V2.
- Tool-free Natural-language Planner with hidden semantic acceptance.
- Operation contracts, dependency and metric validation, bounded repairs, timeouts, checkpoints, and diagnostic reports.
- Historical Planner regression catalog.
- One operation registry (`operation_registry.py`) for Plan vocabulary, source bindings and executor handlers.
- QueryManifestV2 source execution for the supported operation subset (`agent.py execute-plan`, `plan_execution.py`; see [PLAN_TOOL_EXECUTION](PLAN_TOOL_EXECUTION.md)).
- Organization of a saved execution without repeating its source calls (`agent.py organize-evidence`; hosted NIM organizer, needs `NVIDIA_API_KEY`, follow-up round can send new Europe PMC / ClinicalTrials.gov requests) and evidence-stage verification; the offline tests cover it with mocked model and source calls.

The offline suite is the baseline; run it rather than relying on a recorded count (see Contributor workflow).

### Experimental (live-tested on few cases, not accepted)

- Hosted end-to-end `agent.py run-query`: NIM planning, bounded Open Targets / ChEMBL / Europe PMC / ClinicalTrials.gov / UniProt calls, organization, one-round grounded follow-up ([AUTOMATIC_FOLLOWUP](AUTOMATIC_FOLLOWUP.md)).
- Real-model Qwen/Ollama planning and local repair.
- `plan-query-staged`.
- Resume-from-report repair.

### Designed but incomplete

- Arbitrary analysis/filter/aggregation steps in Plan execution.
- Per-source bounded collection policies (`agent1-planned` stops with `collection_policy_not_configured`).
- Final `Stage1EvidencePackage`.
- Execution of Agent 2 `EvidenceRequest` proposals (saved, never executed).
- Parquet/DuckDB persistence and structured claims/review flags.

## Non-negotiable boundaries

- The LLM cannot verify or invent entity IDs.
- Open Targets scores are not probabilities of causality, efficacy, or success.
- Missing or incomplete retrieval is not negative evidence.
- Raw facts, deterministic derivations, and model interpretation remain separate.
- Preserve identifiers, sources, time, pagination, truncation, and failures.
- Do not add numerical confidence before team approval.
- Unknown operations remain blocked until human approval.
- Do not add case-specific rules merely to pass one acceptance example.

## Contributor workflow

1. Install dependencies, copy `.env.example` to `.env`, and run `python agent.py setup-tokenizer` (Agent 2 tokenizer).
2. Run `python -m pytest tests -q -p no:cacheprovider`. For Windows temp directory errors, see [Tests](../README.md#tests).
3. Read the "Current state" section of [PROJECT_STATUS](../PROJECT_STATUS.md) and the current reference docs listed in the [docs index](README.md); dated records there are history, not instructions.
4. Select one backlog item with explicit acceptance criteria.
5. Add offline regression tests before costly model runs.
6. Record runtime, attempts, tool calls, timeouts, record counts, and artifacts without committing credentials.
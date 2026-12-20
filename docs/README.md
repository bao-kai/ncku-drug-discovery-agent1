# Docs index

Start with "Current state" in [PROJECT_STATUS](../PROJECT_STATUS.md): what runs, contracts, blockers, open decisions. Then the current reference docs below. Dated records are history: they describe the code as of their date and are not instructions.

## Local evidence (`outputs/`)

`outputs/`, `tmp/` and `deliverables/` are git-ignored. A path such as `outputs/<run>/...` cited in any doc (status entries, audits, interface docs) names a local run artifact on the machine that produced it; it is absent from a clone and cannot be re-checked there. Clone-replayable evidence lives in `tests/fixtures/` and the offline tests.

## Current reference

Describe the code on `main`; a change to the interface updates the owning doc.

| Doc | Owns |
| --- | --- |
| [PROJECT_HANDOFF_ZH](PROJECT_HANDOFF_ZH.md) | Chinese cross-agent handoff, decision rationale, rejected alternatives and evidence limits |
| [AGENT1_HANDOFF](AGENT1_HANDOFF.md) | Agent 1 purpose, status by maturity, non-negotiable boundaries, contributor workflow |
| [ARCHITECTURE](ARCHITECTURE.md) | Layers, main files and status; evidence-stage import layers; execution policy |
| [USER_GUIDE](USER_GUIDE.md) | Install, setup, common commands, reading results |
| [MODEL_CONFIGURATION](MODEL_CONFIGURATION.md) | Hosted NIM roles (`model_roles.py`), local Ollama profiles, model replacement |
| [PLAN_TOOL_EXECUTION](PLAN_TOOL_EXECUTION.md) | QueryManifestV2 -> source execution subset (`plan_execution.py`, `execute-plan`) |
| [SOURCE_TOOL_CAPABILITIES](SOURCE_TOOL_CAPABILITIES.md) | ClinicalTrials.gov and Europe PMC tool limits and paging |
| [EXECUTION_ORGANIZATION](EXECUTION_ORGANIZATION.md) | Execution -> evidence organization bridge |
| [EVIDENCE_PREPARATION](EVIDENCE_PREPARATION.md) | Organizer input preparation (no model call) |
| [EVIDENCE_VERIFICATION](EVIDENCE_VERIFICATION.md) | Source verification report |
| [AUTOMATIC_FOLLOWUP](AUTOMATIC_FOLLOWUP.md) | One-round grounded follow-up |
| [AGENT2_COMPLETE_EVIDENCE](AGENT2_COMPLETE_EVIDENCE.md) | Agent 2 reader trust boundary, staged extraction and synthesis |
| [ACCEPTANCE_CRITERIA](ACCEPTANCE_CRITERIA.md) | Agent 1 acceptance levels |
| [DECISIONS_REQUIRED](DECISIONS_REQUIRED.md) | Research-team decisions engineers must not make |
| [GTC_EVALUATION_PROTOCOL](GTC_EVALUATION_PROTOCOL.md) | Frozen organizer pilot protocol |
| [PLANNER_CAPABILITY_MATRIX_V1](../PLANNER_CAPABILITY_MATRIX_V1.md) | Phase-1 Plan-only acceptance map |

Retained but outside the default flow: [AGENT2_INITIAL](AGENT2_INITIAL.md) (single-slice Agent 2 prototype, superseded by AGENT2_COMPLETE_EVIDENCE), [SEMANTIC_CHECKER](SEMANTIC_CHECKER.md) (model semantic check, removed from the default runner).

## Dated records

Audits, plans, pilots and run reports. Not maintained; a later status entry or reference doc wins where they disagree.

- Proposal lists, self-marked historical: [IMPROVEMENT_BACKLOG](IMPROVEMENT_BACKLOG.md), [CURRENT_PROBLEMS_AND_SOLUTIONS](CURRENT_PROBLEMS_AND_SOLUTIONS.md).
- Agent 2 plans and phase notes: [AGENT2_INITIAL_PLAN_20261203](AGENT2_INITIAL_PLAN_20261203.md), [AGENT2_COMPLETE_EVIDENCE_PLAN_20261203](AGENT2_COMPLETE_EVIDENCE_PLAN_20261203.md), [AGENT2_PHASES123_20261213](AGENT2_PHASES123_20261213.md).
- Evidence-organization pilots: [EVIDENCE_SELECTION_PILOT](EVIDENCE_SELECTION_PILOT.md), [EVIDENCE_FOLLOWUP_CASE](EVIDENCE_FOLLOWUP_CASE.md), [GENERATION_INPUT_AUDIT_20261114](GENERATION_INPUT_AUDIT_20261114.md), [REVIEWER_FEASIBILITY_DESIGN_20261114](REVIEWER_FEASIBILITY_DESIGN_20261114.md), [TEXT_SEARCH_SCOPE_20261115](TEXT_SEARCH_SCOPE_20261115.md).
- GTC submission and live runs (2026-11): [GTC_SUBMISSION_DRAFT](GTC_SUBMISSION_DRAFT.md), [GTC_EXECUTABLE_WORKFLOW](GTC_EXECUTABLE_WORKFLOW.md), [GTC_PILOT_RESULTS](GTC_PILOT_RESULTS.md), [GTC_QWEN_COMPARISON_PLAN](GTC_QWEN_COMPARISON_PLAN.md), and every `GTC_*_2026MMDD.md` file in this directory.
- Root: [AGENT1_APP_EVIDENCE_FIELD_REVIEW](../AGENT1_APP_EVIDENCE_FIELD_REVIEW.md) (review of one local APP run).

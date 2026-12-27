# NCKU Open-Model Drug Discovery Assistant

An independent continuation of the NCKU drug-discovery assistant. The original
Open Targets and ChEMBL workers are preserved, while the paid Claude dependency
is replaced by local Ollama by default.

## Current scope

What runs today, current contracts, blockers and open decisions: the "Current state" section of [PROJECT_STATUS.md](PROJECT_STATUS.md). Every doc, current reference vs dated record: [docs index](docs/README.md). The notes below describe the evidence workflow as of their dates.

Since 2026-12-27, ordinary `run-query` and `execute-plan --run` deliver material through Python.
Check `delivery.status` for record availability and `delivery.plan_material_status` for coverage.
Agent 2 interprets the raw evidence. The hosted Organizer runs separately on explicit request
or for a Plan containing `compare_evidence_types`. Its status is under `stages.organization`.
[Run layout and legacy switch](docs/ARCHITECTURE.md#run-directory-layout-11).

As of 2026-11-25, Python compares saved source material with Plan requirements
and dispatches only grounded missing-material lookups. Organizer prose does not
expand the research scope. Normal-tissue expression measurements and existing
relative rankings are delivered directly by Python with native pointers;
text/trial material uses local Organizer views. Full raw records remain saved.
Explicitly named targets receive a deduplicated UniProt protein/isoform inventory;
source-verified parent-gene results remain labeled background for specified
isoforms. See PROJECT_STATUS.md and docs/AUTOMATIC_FOLLOWUP.md for boundaries.

Automatic follow-up uses append-only supplementation (2026-11-23). Initial
organization and citations remain intact. Only newly supplied material is
organized in separate, verified packets linked to the original gaps. Invalid
supplements remain failure records; receiving material does not resolve a gap
or settle conflicts. Existing collection limits and failure diagnosis remain.

The preserved disease-target path provides:

1. **Bioinformatics Evidence Agent** resolves a disease and target, queries Open
   Targets, and produces stable JSON with the overall association score,
   datasource scores, IDs, provenance, retrieval time, and limitations.
2. **Target Evidence Interpretation Agent** interprets only that JSON and returns
   a structured research report. It does not invent a confidence score because
   the research team has not defined the scoring framework.

The original ChEMBL drug-properties worker remains available and unchanged in
scope. Outputs are for research use and are not clinical recommendations.

Plan-retrieved material is delivered independently of Organizer selections.
The material pair Agent 2 reads is an execution file (all raw responses, failures and identity calls included) plus its preparation (the complete saved native-record ledger and its source/Plan context): in a layout 1.1 run `summary.json` names it as `material.execution` / `material.preparation` (preparation `null` = source-only partial); in a legacy run `summary.delivery.material_delivery` (else the organization report's `material_delivery`) gives `execution_file` / `preparation_file`.
Follow-up points to the newer complete ledger while original files and results remain saved; in layout 1.1 each organizer attempt writes its own `organization.<r>.*` files.
Model-selected claims do not remove material from this handoff.
These file references do not send the whole ledger as one model context. The legacy Agent 2 interpreter (`agent2-legacy`) still uses its separate Agent 1 JSON input.
A new Python prototype reads scoped `run-query` material and performs structured analysis through an injectable model, with Python-bound source references and research EvidenceRequest proposals saved without execution. It has passed offline mock contracts, not live-model or biomedical acceptance.
The newer `Agent2EvidenceWorkflow.run_saved(summary_path, output_dir)` (CLI `agent2`, [below](#run-agent-2-on-a-saved-run)) processes all selected records through native Python cards, batched text extraction and traceable hierarchical synthesis, with at most one local-original readback round. Its default is existing NIM Nemotron550B; the legacy interpreter's model behaviour is unchanged.
The `agent2` command can trigger one additional Agent 1 lookup round and a second analysis if new records arrive. This consumes source and NIM quota. Unmapped needs remain proposals. `run-query` never starts Agent 2. See [complete-evidence interface](docs/AGENT2_COMPLETE_EVIDENCE.md)
for capacity estimates, offline-only validation and research-quality limits.

## Contributor handoff

Before changing Agent 1, read:

- [Project status: Current state](PROJECT_STATUS.md)
- [Agent 1 handoff](docs/AGENT1_HANDOFF.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Research-team decisions](docs/DECISIONS_REQUIRED.md)
- [Acceptance criteria](docs/ACCEPTANCE_CRITERIA.md)
- [User guide](docs/USER_GUIDE.md)
- [Model configuration and replacement](docs/MODEL_CONFIGURATION.md)
- [Docs index](docs/README.md): the other current reference docs, and which docs are dated records

The GitHub repository is the shared canonical source. Generated files under
`outputs/` are run artifacts and Planner diagnostics, not source code. They are
git-ignored: an `outputs/...` path cited in a doc is local evidence on the
machine that produced it and is absent from a clone.

To rerun the hosted Agent 1 workflow, install `requirements.txt`, copy
`.env.example` to `.env`, and set your own `NVIDIA_API_KEY`. Run from the repository root:

```shell
python agent.py run-query --question "List targets associated with asthma." --output-dir outputs/asthma
```

This command calls NVIDIA NIM and the sources selected by the Plan. The local
output directory receives the Plan, retrieval and organization records. To
run the offline regression suite, follow [Tests](#tests).

`--output-dir` must be new or empty: it becomes a run directory (layout 1.1).
Files are written once; `summary.json` (the run manifest, Agent 2's entry point)
is replaced atomically and names the effective files, so a stopped run keeps its
last committed state. Re-organize a run as a new organizer attempt with
`python agent.py organize-evidence --run outputs/asthma`; execute a saved Plan
into a new run with `python agent.py execute-plan --plan PLAN.json --run DIR [--organize]`
(ordinary saved Plans need no model key, but retrieval and Plan follow-up can call sources).
A run written before layout 1.1 is converted on its first write (`organize-evidence --run`, or `execution_organization.resume_organization(RunDirectory.open(DIR), client)` to continue its organization checkpoint's follow-up): the old summary is kept byte-identical as `summary.legacy.json`, legacy files stay as written, Agent 2 reads the same pair as before, and organizer attempts start at `organization.1`; reading never converts. A legacy run whose files lie outside its directory, or without a base execution, is refused.
Bare files keep the in-place forms `organize-evidence --execution FILE --output FILE` and `execute-plan --plan PLAN.json --output FILE [--organize]`.

### Run Agent 2 on a saved run

```shell
python agent.py agent2 --summary outputs/asthma/summary.json --output-dir outputs/asthma_agent2
```

Runs the complete-evidence workflow (`Agent2EvidenceWorkflow.run_saved`) on the run's material; needs `NVIDIA_API_KEY` (from `.env`) and the tokenizer from `setup-tokenizer`, and spends NIM `agent2` quota per batch. `--output-dir` is new, or one written for the same material view, scope and model contract (completed cards are reused); each invocation adds `run_NNN/` with its `report.json`, and a directory of another identity is refused. `--output-mode` defaults to the `agent2` role's `hosted_json_schema`; `ordinary_json` (JSON in message text only) is kept for the ablation (`--output-mode ordinary_json`); the mode is part of the directory identity, so a later run of the other mode in the same directory is refused (two first runs started at the same moment in one empty directory are not guarded: use separate directories). Use a fresh directory for the inline support schema. After automatic supplementation the final report is under `run_NNN/feedback/analysis/run_001/`. The command prints `status; output dir; report path` and exits 1 unless the status is `completed_selected_scope`.
The former interpreter form `agent2 --evidence FILE` moved to `agent2-legacy` ([below](#run-each-evidence-agent-separately)); the old form stops with an error naming it.
Replay fixtures live in `tests/fixtures/`.

Organizer uses NVIDIA-hosted `nvidia/nemotron-3.5-lightning-30b-a3b` with
`chat_template_kwargs.enable_thinking=false`. The API schema derives from the
packet catalog: selected question/evidence links use unique JSON keys, and
Python restores the existing delivered claims/source references. Raw wire
responses stay saved; duplicate JSON keys are rejected before parsing loses
them. A rejected schema does not trigger an unconstrained retry. Planner remains
Nemotron Ultra. Saved-packet replay validates the repeat-selection repair, not
complete Q2 coverage or biomedical correctness; see PROJECT_STATUS.md for the
known omitted drug material in case 010.

If a hosted workflow still fails after its existing bounded repair, it sends one
compact packet of the recorded errors, relevant Plan steps/tool arguments and
operation/rule excerpts to NVIDIA NIM `z-ai/glm-5.3-flash`, using the
same `NVIDIA_API_KEY`. Successful workflows do not invoke this diagnosis.
The separate diagnostic request has SDK retries disabled and a 1,200-second
hard deadline. Its inputs, streaming journal and proposal are saved under the
run's `diagnosis/` directory. A proposal remains pending human review; it never
modifies the operation table/rules or reruns the workflow. Diagnostic failures
preserve the original workflow error. Technical/API failures are identified
separately and do not establish a research-rule defect.

## Architecture

Current hosted path (`run-query`; layers and status in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)):

```text
Question ──> NIM Planner ──> QueryManifestV2 ──> validation ──> PlanExecutor source tools
         ──> evidence preparation ──> NIM Organizer ──> verification ──> one follow-up round
         ──> saved run ──> agent2 --summary (Agent2EvidenceWorkflow.run_saved)
```

Preserved legacy paths:

```text
Natural language chat ──> Supervisor ──> Open Targets worker
                                  └────> ChEMBL drug-properties worker

Disease + target ──> Agent 1: deterministic evidence JSON
                 └─> Agent 2 (agent2-legacy): constrained structured interpretation
```

## Windows setup with Ollama

1. Install Python 3.11 or newer.
2. Install Ollama from <https://ollama.com/download>.
3. Open PowerShell and download the development model:

   ```powershell
   ollama pull qwen3:14b
   ```

4. Create and activate a Python virtual environment:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   Copy-Item .env.example .env
   python agent.py setup-tokenizer
   ```

   `setup-tokenizer` downloads the Nemotron `tokenizer.json` from a commit-pinned Hugging Face URL into the git-ignored `model_assets/` and refuses it unless its SHA256 matches. Agent 2 needs it for token estimates; when it is missing, the Agent 2 NIM workflow stops when its model adapter is built and the single-slice Agent 2 entry returns `not_analyzed`, both naming this command. The legacy LangChain CLI does not use it.

5. Verify Ollama:

   ```powershell
   ollama list
   ollama run qwen3:14b "Reply with OK"
   ```

### Portable Windows fallback

If the installer reports `Failed to expand shell folder constant
"localappdata"`, download the official `ollama-windows-amd64.zip` package,
extract it, and start the server from a PowerShell window:

```powershell
.\ollama.exe serve
```

Keep that window open while using the assistant. In a second PowerShell window:

```powershell
.\ollama.exe pull qwen3:8b
```

This project includes three presets tuned for the current 32 GB RAM and 8 GB
NVIDIA GPU laptop:

| Profile | Model | Context | Use |
| --- | --- | ---: | --- |
| `lightweight` | `qwen3:8b` | 4096 | Fast deployment/fallback |
| `development` | `qwen3:14b` | 4096 | Default feature development |
| `validation` | `qwen3:32b` | 2048 | Slow quality comparison only |

The 32B profile relies heavily on system RAM. Close memory-heavy applications
before using it. It is deliberately assigned a smaller context to reduce the
risk of exhausting the machine's 32 GB RAM.

## Run the two-agent evidence pipeline

```powershell
python agent.py evidence `
  --disease "pancreatic ductal adenocarcinoma" `
  --target "KRAS"
```

The command returns one JSON object containing `agent_1_evidence` and
`agent_2_interpretation`.

## Run each evidence agent separately

Discover the first 10 candidate targets from a disease name. This mode uses
Open Targets overall association score only for initial ordering and does not
download the underlying evidence records:

```powershell
python agent.py discover-targets `
  --disease "Alzheimer's disease" `
  --top 10 `
  --output "D:\NCKU_Drug_Discovery\outputs"
```

The discovery filename is generated from the disease input. For example,
`--disease "pancreatic cancer" --top 10` produces
`pancreatic_cancer_top10_targets.json`. If an old JSON filename is supplied to
`--output`, only its parent directory is used so the filename cannot retain a
different disease name.

Run Agent 1 and save its evidence JSON:

```powershell
python agent.py agent1 `
  --disease "pancreatic ductal adenocarcinoma" `
  --target "KRAS" `
  --max-evidence-records 500 `
  --output "agent1_output.json"
```

Agent 1 now expands the `clinical_precedence` datasource score into its
underlying Open Targets evidence rows. The evidence field list is generated
from the live GraphQL schema, so release-specific clinical report fields are
preserved without LLM reconstruction. The JSON reports total/fetched counts,
whether the records were truncated, and an estimated complete byte size. Raise
`--max-evidence-records` only after reviewing that estimate.

Run the legacy Agent 2 interpreter from the saved Agent 1 JSON (formerly `agent2 --evidence`; `agent2` now runs the [complete-evidence workflow](#run-agent-2-on-a-saved-run)):

```powershell
python agent.py agent2-legacy `
  --evidence "agent1_output.json" `
  --output "agent2_output.json"
```

The `--output` option is optional. Without it, JSON is printed in the terminal.

## LLM Research Planner

The deterministic commands remain available and do not require an LLM. Use
Qwen through Ollama to create a schema-validated plan without collecting the
planned evidence:

```powershell
python agent.py plan `
  --disease "pancreatic cancer" `
  --disease-id "MONDO_0005192" `
  --top 10 `
  --output "D:\NCKU_Drug_Discovery\outputs\plans"
```

Add `--target "KRAS"` for specified disease-target planning. Use
`agent1-planned` to enter the policy-gated execution flow. It currently returns
`collection_policy_not_configured` without bulk retrieval because safe limits
for the four sources have not yet been established.

For phase-1 free-text Plan-only testing, use `plan-query`. When an acceptance
case is selected, its rubric remains hidden on the first attempt. Optional
`PLANNER_FEW_SHOT_MODE=synthetic_v1` adds two synthetic planning demonstrations;
`off` (default) restores the baseline. Examples live in `planner_examples.py`
and are experimental drafts, not expert-approved research standards. They
assert no biomedical results and do not alter model weights or the 18 cases.

Schema-valid failed Plans are repaired with bounded `QueryManifestPatch`
responses by default. Python applies only explicit entity, step, ordering, or
top-level-field edits to the previous candidate and then reruns the complete
schema, operation rules, and hidden acceptance checks. This avoids regenerating
already-correct content. Python derives an authorized repair scope from the
actual findings and rejects edits to unrelated entities, steps, or top-level
fields. A candidate becomes the next repair base only when it preserves every
previously accepted capability and reduces the total blocking-issue count;
otherwise repair rolls back to the better base. Invalid patches add their error
to the still-unresolved feedback instead of replacing it. Repair prompts include
only operations already in the Plan or explicitly named by the findings, while
the blind first Plan still receives the configured complete catalog. Set
`PLANNER_REPAIR_MODE=full_rewrite` to restore the former whole-Plan repair flow
for comparison; `local_patch` is the default.
Patch responses intentionally omit parent-Plan metadata such as
`schema_version`, `manifest_id`, `original_question`, and `generated_at`; Python
preserves those authoritative values. Internal structured-output retries are
avoided entirely for patch calls: Python invokes the chat model exactly once,
extracts one JSON object from the final text (after any thinking text), and
validates it locally. One invalid response therefore returns to the bounded
outer repair loop instead of repeatedly calling the model inside one attempt.

Planner diagnostic reports use schema 1.1. Each outer attempt contains a
`model_calls` list recording every underlying chat-model request observed by
LangChain callbacks: start/end time, duration, actual message payload, raw
response, status and error. This distinguishes hidden-rubric repair attempts
from structured-output retries inside one attempt. On an outer timeout, any
currently running call is marked `timed_out`; all earlier completed calls remain
in the checkpoint. These local reports can be large and contain the user's full
question, so review before sharing them.

`QueryManifestV2.generated_at` is runtime metadata and now defaults in Python;
the Planner is explicitly told not to generate it. The prompt also shows the
fixed `characteristics` object and clarifies that `entity_refs` can only reuse
top-level declared references. The first two changes removed their observed
schema errors in a KRAS rerun, but prompt wording alone did not stop the model
from treating prior output names as entity references. See the corresponding
`RESULT.md` before changing the manifest contract or adding normalization.

The approved safe normalization now removes such a value only if it is a
uniquely identified output of a direct or transitive upstream step. The existing
dependency chain retains data flow and every removal is reported. Arbitrary,
downstream, unrelated, or ambiguous references still fail validation. In the first real
KRAS rerun this reduced five retrying calls to one completed schema-valid call;
the Plan then failed the separate semantic rubric, so normalization does not
turn weak research content into a passing Plan.

For the standard `plan-query` repair flow, when an acceptance
case is selected, the first attempt is blind: the case rubric is held by the
Python evaluator and is not included in the model prompt. A sibling
`.report.json` records each attempt, timing, available token metadata, missing
or incorrect items, repairs, and zero retrieval tools. The Plan file is written
only after hidden acceptance passes.

Ranking instructions in `QueryManifestV2` use a fixed contract:
`primary_metric`, `direction` (`ascending` or `descending`), and optional
`secondary_metrics`. Legacy `sort_by`/`rank_by`/`order_by` values and ordered
`sort` lists are normalized into that contract. An unordered `criteria` list is
rejected because it does not identify the primary metric or direction.

The Planner uses one authoritative operation table containing canonical names,
human-reviewed equivalents, meanings, and approval status. A reviewed alias is
normalized to its canonical operation. If no equivalent capability exists, the
Planner must emit `proposed_new_operation` with a proposed name and reason. Such
a Plan is blocked for human review and cannot proceed to execution until the
operation table is updated.

After schema validation, every candidate Plan is also checked against the
general `operation_rules.py` rule table. Seven rules block acceptance or require
repair. Operation-specific entity types, required upstream capabilities,
provided capabilities, safeguards, aggregation requirements, reserved outputs,
and supported filters now come from the authoritative operation table instead
of parallel rule-specific registries. A filter, ranking, or aggregation may use
a reviewed metric only when the current operation or an upstream dependency
provides its required evidence; unsupported filters and unregistered ranking
metrics require review. Three deliberately conservative checks only warn: explicit
aliases split into multiple entities, explicitly separate comparison groups
being collapsed, and numeric thresholds not stated in the question. Findings
name the affected step, the missing item, and the required correction. They do
not retrieve data or silently rewrite research operations.

`tests/test_planner_regression_catalog.py` is the fast offline regression
catalog. It records minimal versions of failures observed in real Planner runs,
classifies the layer responsible, and pairs blocking cases with reasonable Plan
alternatives that must remain accepted. Add a case here only for a previously
observed general failure; case-specific scientific expectations remain in the
acceptance fixtures.

Top-level entities must also be grounded in the original question after
case/width/whitespace/punctuation normalization. Explicit full names,
abbreviations and parenthetical aliases remain valid. A generated collection or
step output cannot be declared as an entity; downstream data flow must use
`depends_on`.

Full-Plan and patch generation each use one direct model call followed by local
Python JSON extraction and validation. This prevents structured-output
middleware from repeatedly asking the model to repair the same schema error
inside one attempt. `depends_on` accepts earlier `step_id` values, never output
names. Python converts an output-name dependency only when it has exactly one
prior producer; unknown, ambiguous, and future references remain errors.

Reviewed operation capability contracts also prevent one canonical operation
from claiming another operation's reserved output. Evidence-layer
stratification and category-distribution operations must describe their actual
aggregation method, but the global rule does not impose a case-specific JSON
key. Category-distribution aggregation cannot claim the reviewed
`target_translation_layer` output. Approval-status metrics require upstream
approval evidence, not merely a target-drug relation.

`PLANNER_OPERATION_CATALOG_MODE=grouped_compact` is an experimental reversible
prompt view: it groups all canonical operations and reviewed equivalents while
expanding only easily confused boundaries. Python still validates against the
complete table. Set the value to `full` to restore every expanded operation
description without changing code or acceptance data.

The reversible `plan-query-staged` experiment avoids asking one model call to
both design the research and recall the whole operation table. Stage 1 produces
atomic evidence/analysis needs without operation names. Python searches the
complete authoritative table and supplies at most five candidates per need to
Stage 2, which must choose a canonical candidate or propose a new operation for
human review. Python then compiles `QueryManifestV2` and runs the same hidden
acceptance checks. The original `plan-query` path remains available unchanged.

Each model attempt has a 20-minute wall-clock limit and each question has a
60-minute total limit by default. A checkpoint report is rewritten after every
completed attempt, so a stalled later repair cannot discard earlier candidate
Plans. Ollama keeps the model loaded for 30 minutes to avoid unnecessary unloads.
If generation exceeds its limit, the runner requests `ollama stop`, monitors the
model for up to 90 seconds, and records whether `Stopping` was observed, cleanup
succeeded, or stopping itself timed out. It never starts retrieval after such a
failure. Override only when needed with `PLANNER_ATTEMPT_TIMEOUT_SECONDS`,
`PLANNER_TOTAL_TIMEOUT_SECONDS`, and the documented Ollama cleanup settings.
The `plan-query` command permits one to five total attempts and defaults to four,
so an initial Plan can be followed by separate structure, filtering, and ranking
repair batches without removing the total wall-clock bound. Use
`--max-attempts 3` to restore the previous limit.

Repair feedback is grouped before it reaches the model. Upstream structure and
dependency defects are handled first, filtering controls second, and ranking
controls last. The authorized patch scope is narrowed to the selected group.
When a patch only updates existing steps, a stale incomplete `step_order` is
ignored and the base order is preserved; incomplete ordering remains an error
when steps are actually added or removed.

Patch dependency order is compiled by Python using a stable topological sort.
The model declares dependency edges; missing step references and cycles remain
errors. Existing-step updates preserve omitted fields, while supplied objects
and lists replace that field completely. The prompt exposes the validator's
reviewed metric registry. Resumed reports retain their seed and source and are
reported separately from blind first-attempt results. These flow-review changes
have not yet been tested (user requested implementation only).

```powershell
python agent.py plan-query `
  --acceptance-case pdac_known_targets `
  --question "胰臟癌（pancreatic ductal adenocarcinoma, PDAC）目前有哪些已知的治療標的？" `
  --output "D:\NCKU_Drug_Discovery\outputs\plans\pdac_known_targets_blind.json"
```

To compare the staged route on the same case:

```powershell
python agent.py plan-query-staged `
  --acceptance-case pdac_known_targets `
  --question "胰臟癌（pancreatic ductal adenocarcinoma, PDAC）目前有哪些已知的治療標的？" `
  --output "D:\NCKU_Drug_Discovery\outputs\plans\pdac_known_targets_staged_v1.json"
```

If a free-text disease or target does not have exactly one matching canonical
name, planning stops before Qwen and prints candidate IDs. Review the intended
scope, then rerun with `--disease-id`; use `--target-id` when a target is also
ambiguous. The explicit ID is verified against Open Targets before planning.
`agent2-legacy` strictly requires an Agent 1 output containing `producer: "agent1"`, a
valid UUID `run_id`, `generated_at`, and schema-valid `agent_1_evidence`.
Handwritten evidence JSON or the older metadata-free format is rejected before
the local model is started.

## Use the preserved chat assistant

```powershell
python agent.py chat "What are the top targets for pancreatic ductal adenocarcinoma?"
```

## Change the local model

Select a profile in `.env`:

```dotenv
LLM_PROVIDER=ollama
OLLAMA_PROFILE=development
```

Or select one for the current PowerShell session and optionally download it:

```powershell
.\ollama-profile.ps1 lightweight
.\ollama-profile.ps1 development -Pull
.\ollama-profile.ps1 validation -Pull
```

`OLLAMA_MODEL` and `OLLAMA_NUM_CTX` can still override a profile when running
experiments. Start with `development`, compare important results with
`validation`, and switch to `lightweight` after the workflow is stable.

The current development override uses `OLLAMA_NUM_CTX=8192` and
`OLLAMA_NUM_PREDICT=4096`. The first leaves room for the full operation catalog,
structured-output schema, reasoning and final JSON; the second bounds reasoning
plus answer generation so Ollama cannot context-shift indefinitely. Thinking is
not disabled. The per-attempt timeout (`PLANNER_ATTEMPT_TIMEOUT_SECONDS`,
default 1200 s = 20 minutes) remains a final safety guard.

### Model storage

Keep large Ollama models on the D drive because the C drive has limited free
space. Before starting Ollama, set a persistent Windows user variable and then
restart Ollama:

```powershell
[Environment]::SetEnvironmentVariable("OLLAMA_MODELS", "D:\\OllamaModels", "User")
```

Moving an existing model store is intentionally not automated; verify the new
location works before removing the original files.

## Optional Claude compatibility

Claude is no longer required. To compare with the original paid backend:

```powershell
pip install -r requirements-anthropic.txt
```

Then set:

```dotenv
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=your-key
ANTHROPIC_MODEL=claude-sonnet-4-6
```

## Tests

```powershell
pip install pytest
python -m pytest tests -q -p no:cacheprovider
```

From the repository root, pytest defaults to `tests/`. If Windows reports WinError 5 under `%TEMP%\pytest-of-<user>`, create the parent directory first and use a dedicated temporary directory for this run. Replace `<task>` with your task name in both commands.

```powershell
New-Item -ItemType Directory -Force .tmp/<task>
python -m pytest tests -q -p no:cacheprovider --basetemp=.tmp/<task>/pt
```

Unit tests do not require Ollama or live biomedical APIs; `tests/conftest.py`
blocks every socket. A live `run-query` needs `NVIDIA_API_KEY` plus internet
access to the sources its Plan selects; the local planning commands (`plan`,
`plan-query`) need Ollama.

## Evidence and scoring policy

- Database values and provenance are collected by deterministic code.
- The LLM interprets supplied evidence but may not fabricate missing data.
- Open Targets association scores are not presented as clinical confidence.
- The confidence score remains `null` with status
  `pending_research_team_definition` until the team approves a scoring method.

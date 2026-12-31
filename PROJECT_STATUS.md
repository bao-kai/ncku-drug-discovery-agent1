# Project Framework and Coordination Status

中文交接與決策理由見 [專案交接](docs/PROJECT_HANDOFF_ZH.md)，包含未採用方案、六題驗收界線與待決事項。

## Current state (summary updated 2026-12-27 for Agent 1 delivery)

This section is rewritten in place, not appended; the dated sections below are the change log, newest first. All docs, current vs dated: [docs/README.md](docs/README.md).

**What runs** (repository root; `python agent.py --help` lists every subcommand):

- Setup: `pip install -r requirements.txt`, copy `.env.example` to `.env`, then `python agent.py setup-tokenizer` (SHA256-pinned Nemotron tokenizer, needed by Agent 2).
- Hosted Agent 1 end to end: `python agent.py run-query --question "..." --output-dir outputs/<name>`. NIM Planner -> executable Plan -> source tools -> Python preparation -> bounded Plan follow-up -> verified material. Requires planner credentials, network and a new or empty directory. Only an explicit `compare_evidence_types` Plan step triggers automatic hosted Organizer analysis after delivery.
- Run directory, layout 1.1 ([ARCHITECTURE](docs/ARCHITECTURE.md#run-directory-layout-11)): write-once files + `summary.json`, the run manifest and Agent 2's entry point, replaced atomically and naming the effective files; a hard stop leaves the last committed state. Each organizer attempt writes its own `organization.<r>.*` family; superseded attempts stay on disk (no automatic prune). Runs written before 1.1 are read by the legacy pair rule and converted on a writer's first touch (`summary.legacy.json` kept); reading never converts.
- Saved-run steps: `execute-plan --plan P --run DIR` performs retrieval, Plan follow-up and delivery without a Planner. Ordinary saved Plans need no model key. `--organize` or an explicit comparison requires a hosted Organizer key. `organize-evidence --run DIR` adds a separate report to Python deliveries. Older runs retain their Organizer-driven follow-up (possible source calls) and checkpoint resume. Bare-file forms keep the legacy in-place layout.
- Agent 2 complete evidence: `python agent.py agent2 --summary <run>/summary.json --output-dir DIR [--output-mode hosted_json_schema|ordinary_json]` = `agent2_workflow.Agent2EvidenceWorkflow.run_saved(summary_path, output_dir)` on the full run; needs `NVIDIA_API_KEY` and spends NIM `agent2` quota. Scoped runs: Python API only.
- Local Ollama planning, no retrieval: `plan`, `plan-query`, `plan-query-staged` (experimental).
- Legacy disease-target path: `discover-targets`, `agent1`, `agent2-legacy` (formerly `agent2 --evidence`), `evidence`, `chat`. `agent1-planned` stops with `collection_policy_not_configured`.
- Tests: [AGENTS.md](AGENTS.md) "Definition of done", [README Tests](README.md#tests); offline, sockets blocked.

**Contracts and the doc that owns each:**

| Contract | Code | Owning doc |
| --- | --- | --- |
| Plan operation vocabulary, source bindings, executor handlers | `operation_registry.py` | [ARCHITECTURE](docs/ARCHITECTURE.md), [PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md) |
| Executable Plan subset, source limits | `plan_execution.py`, `query_*.py` | [PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md), [SOURCE_TOOL_CAPABILITIES](docs/SOURCE_TOOL_CAPABILITIES.md) |
| Hosted model roles (model, parameters, retries) | `model_roles.py` | [MODEL_CONFIGURATION](docs/MODEL_CONFIGURATION.md) |
| Evidence-stage models and import layers | `evidence_models.py` ... `execution_organization.py`, `tests/test_import_layers.py` | [ARCHITECTURE](docs/ARCHITECTURE.md) |
| Stage artifacts (run manifest, execution, organization, Agent 2 report; legacy summary / organization read-only), versions, Agent 1 -> Agent 2 handoff | `stage_artifacts.py` | [ARCHITECTURE](docs/ARCHITECTURE.md#stage-artifacts-and-the-agent-1---agent-2-handoff) |
| Run directory layout 1.1 (seal / checkpoint / commit, attempt families, legacy conversion), atomic run-file writes | `run_layout.py`, `run_records.py` | [ARCHITECTURE](docs/ARCHITECTURE.md#run-directory-layout-11) |
| Organization and follow-up | `execution_organization.py`, `automatic_followup.py` | [EXECUTION_ORGANIZATION](docs/EXECUTION_ORGANIZATION.md), [AUTOMATIC_FOLLOWUP](docs/AUTOMATIC_FOLLOWUP.md) |
| Agent 2 reader trust boundary and workflow | `agent2_material.py`, `agent2_workflow.py` | [AGENT2_COMPLETE_EVIDENCE](docs/AGENT2_COMPLETE_EVIDENCE.md) |
| Agent 1 boundaries, no numerical confidence | all | [AGENT1_HANDOFF](docs/AGENT1_HANDOFF.md), [DECISIONS_REQUIRED](docs/DECISIONS_REQUIRED.md), [ACCEPTANCE_CRITERIA](docs/ACCEPTANCE_CRITERIA.md) |

**Known blockers and limits:**

- Agent 1 Organizer: hosted organization validates again on Q3 (2026-12-20, one group, `references_validated`, verification `needs_review`; dated section 2026-12-20). Evidence-ID keys are checked by Python only, not by the grammar; Q6 literature packets not re-run. In that run the model used the field name `missing_material` as the gap reason text and selected all four content types: semantic quality unreviewed.
- Agent 2 complete-evidence workflow: offline mock coverage and limited live attempts. Q5 (2026-12-15) stopped at invalid JSON before citation validation. No full live-model or biomedical acceptance.
- Saved run `outputs/gtc_human_confirmed_q2_20261109/q2_initial` is rejected by the Agent 2 reader (its preparation omits `native_target_scopes`); readable again only after re-running organization on it, a live organizer call.
- `agent1-planned`: no per-source collection policy yet ([DECISIONS_REQUIRED](docs/DECISIONS_REQUIRED.md)).
- 19 saved `summary.json` files without `run_id` (pre-handoff generation) are not linked runs: rejected with `ArtifactVersionError` (before: `KeyError`).
- Layout 1.1 resume (`resume_organization` of a 1.1 working attempt) requires the first-pass preparation byte-equal to its recompute: once `prepare_execution` output changes between code versions, every such resume is refused (re-organize instead).
- Original Ultra 550B Planner check still pending (GLM checks below) (Open Targets migration S2 drug scope kept `bounded` for this reason; S3 re-pinned the golden with the 26.12 pair-evidence text, dated section 2026-12-25 S3): check owed when the NIM planner model (404) is reachable.
- Open Targets 26.12 (pinned, migration S1-S5): every path is offline-tested only, no live run since the migration; a pair-evidence datasource whose scope exceeds about 24k evidence ids fails closed on the source (`source_query_size_limit`; AD/APP `europepmc`). Other planned datasources continue, with no fallback for the oversized collection.
- Confidence scores stay `null` until the research team defines a method.
- Evidence paths under `outputs/` cited in docs are local run artifacts, absent from a clone.

**Open maintainer decisions** (`G<n>`: item of the maintainer's improvement plan, also tagged in the dated section titles below; `A<n>`: module group of the G1 inventory, which is not tracked in this repository):

- Legacy-module retirement inventory (G1): groups A1-A3, A5, A7-A12 parked; A4 kept; A6 done (2026-12-19, batch few-shot comparison removed).
- Architecture review 2 (2026-12-20, dated entry below): Agent 2 CLI, which legacy commands retire (G1). Settled: run layout 1.1 (write-once files + run manifest); the 1.1 writers are pinned by a spec-derived hard-stop property, the live legacy writers still by the frozen 6206aad matrix.
- Move shared handler logic of `plan_execution.PlanExecutor` into the operation registry (follow-up to G2).
- Re-run organization for `q2_initial` (live call, above).
- Docs layout: replace this file with one page, move dated audits to `docs/history/`, commit `outputs/` evidence.

## 2026-12-31 Agent 2 synthesis context (51-20 to 51-22-03)

- Scope statements, reasons and limitations to cited records. Keep inventory comparisons separate and preserve uncertainty for unmapped identifiers. Show list direction beside call counts when known. No new validation gate or model stage.
- Use `--no-synthesis-context` to reproduce a4adea9 with matching settings. See `docs/AGENT2_COMPLETE_EVIDENCE.md`.
- Offline replay of 51-19-04 with the switch off matched both saved requests and the input hash. With it on, the association count now carries `disease_to_targets`. Reusing the same response still accepts the original prose. The live effect on wording is untested.

## 2026-12-31 Agent 2 direct links and review (51-17, 51-18, 51-19 through offline replay)

- Default `direct_links_v1` supersedes the mixed-record exception in 51-10. Every directly supporting record must ground its declared subject. The report separates native identity mappings from counts. Use a fresh directory or `--no-link-checks` for the previous behavior. See `docs/AGENT2_COMPLETE_EVIDENCE.md`.
- Review exposes the model rationale alongside the effective decision and individual checks. Parent prompts suppress reasons for subject demotions even through retained and inherited opposition. Saved evidence remains intact.
- Offline replay of the fixed 51-16 Ultra replies reproduced the old requests and input hash with the switch off. With it on, only two of five records have native identity T. The single mixed claim left the summary as `needs_review`. Both reports completed and passed structural review. No fresh generation was tested. Whether Ultra separates claims and writes accurate reasons remains open.

## 2026-12-31 Agent 2 citation fields and collection direction (51-14, 51-15)

[Field and direction checks](docs/AGENT2_COMPLETE_EVIDENCE.md#citation-fields-and-collection-direction-51-14-and-51-15) are enabled by default. Both can be disabled independently. Start a fresh directory for the new contracts.

The saved Ultra synthetic reply cited only the ID of the tractability record as direct support for claim_1 and claim_2. Offline replay retained all five claims for review and left claims 4 and 5 in the summary. The old proposal lacked a direction. In a separately edited test reply, marking the inventory link as comparison and citing the actual property for claim_2 restored those two summary selections. A reversed direction was rejected while a matching one remained a proposal. Disabling both checks reproduced the previous request bodies. No live responses were generated for this comparison.

## 2026-12-30 Agent 2 selected inventory and extraction scope (51-12, 51-13)

[Selected inventory and batch boundaries](docs/AGENT2_COMPLETE_EVIDENCE.md#material-inventory-and-text-batch-scope-51-12-and-51-13) are enabled by default. Start a new directory or use both baseline switches for the previous contract. Python recomputes counts after feedback. Following cross-review, directory identity includes conditional prompts, and limitation checks reject partial words. Use a fresh directory when upgrading from `af75417` with either feature enabled. The prompt reserves result and conditions for source content, but prose in those fields is not mechanically verified. Unquoted extraction limitations and batch reading notes remain available for audit outside the synthesis prompt.

Offline replay of the saved Ultra sample gave four databases, five collections, five calls and five snapshots. Extraction saw one record and two units. The earlier batch-size caveat was absent from the new synthesis input. Replaying a fixed model answer does not test whether new prose will use the correct counts. No live calls were made.

## 2026-12-30 Agent 2 subject grounding (51-10, 51-11)

[Subject grounding](docs/AGENT2_COMPLETE_EVIDENCE.md#subject-grounding-51-10-and-51-11) is enabled by default. Use a fresh directory or select the former behavior with `--no-subject-grounding`. The new contract masks unconfirmed finding subjects for synthesis and checks direct support before summary selection and question assessment. Review reconstructs the checks. Existing results stay intact. Cross-review found two false rejections. Cited record IDs and specified native identity fields now count, and withholding a judgment after demotion preserves unrelated answers.

Offline replay of the two saved Ultra responses in `outputs/ultra-full-20261230/run_001` reproduced both original requests with the checks off. With checks on, extraction was identical and synthesis input changed. Injecting the same old synthesis reply retained all five claims for review and excluded claim_3 alone from the summary. The publication quotes lacked the attributed subject. This tests the guard against a fixed reply. Live behavior, counts in claim_1 and citation field sufficiency remain unverified by this test. A separate offline check on the old GLM full-high graph recognized its record ID but still withheld the inventory claim because its direct support also declared an unverified question subject. This conservative rule can withhold useful prose when the model assigns an incorrect role.

## 2026-12-30 Agent 2 readback and summary consistency (51-8, 51-9)

An exact repeat of a successful local read no longer blocks completion. Model-selected summary entries without a supported decision are excluded and logged individually. Claims and their evidence are retained. The strict claim validator is unchanged. Review replays it only for classified or question-assessed runs. See [Agent 2](docs/AGENT2_COMPLETE_EVIDENCE.md). A newly completed full run can now reach the existing single feedback round. Requests and directory identity are unchanged. Record the commit for comparisons and use separate output directories. Historical reports were left intact.

Offline replay of the 51-4 synthetic sample matched all three saved full-high requests. Both repeated ranges were already loaded, the run completed with one summary claim and review yielded two packets. Both full-low requests also matched. One needs_review selection was excluded, then validation caught the same input node both cited and marked unused. That run remains incomplete. The three separate final-call probes (low1, low2 and high) all completed when replayed with the saved 51-2 prefix. In low2, all four claims remained available and only the three supported selections reached the summary. These checks establish workflow behavior only.

Minimal live NIM probes returned the expected JSON with finish reason `stop` from Ultra 550B and GLM 5.3 Flash. The earlier Ultra 404 did not recur in this probe. No full live analysis was run and model selection is unchanged.

## 2026-12-30 GLM reasoning probes and offline capacity audit (51-4, 51-5)

Three replays of the saved 51-2 final synthetic readback request changed only `reasoning_effort`. Same messages, sampling parameters, hosted schema and 16,384 output cap. Local artifacts are in `outputs/51-4-glm-20261230`. Durations are seconds and counts are characters in the saved reasoning, not provider tokens.

| Effort | Seconds | Reasoning characters | Result |
| --- | ---: | ---: | --- |
| Original unset | 256.13 | 64,720 | length |
| low1 | 17.64 | 55 | stop, four validated claims, two further readbacks requested |
| low2 | 18.75 | 69 | stop, needs_review claim incorrectly selected for summary |
| high | 28.44 | 2,015 | stop, four validated claims, two further readbacks requested |

Fresh scoped runs on the same single synthetic publication used an injected byte estimate. Later inputs depend on prior replies. Both runs were incomplete. Low failed summary support. High passed citation checks but requested the same title and abstract ranges after the permitted reread. The workflow kept both pending. No research sources were queried. This sample cannot establish model quality, a preferred effort or a safe reasoning budget.

The [offline GLM audit](docs/MODEL_CONFIGURATION.md#glm-53-flash-offline-audit-51-4-and-51-5) checks a local tokenizer against the official revision and SHA256. Metadata verified, asset not downloaded. Tests use a toy tokenizer. Provider usage and actual GLM token counts remain unknown. No production model, prompt or capacity changes.

## 2026-12-30 Agent 2 availability and reversible selection (51-2 and 51-3)

NIM listed Ultra but a minimal plain completion also returned HTTP 404 with an account-specific function lookup error. The failure therefore occurs even without a hosted schema. It does not establish a global outage or a specific entitlement change.

[Agent 2 selection](docs/MODEL_CONFIGURATION.md#agent-2-selection-51-3) defaults to Ultra. `NIM_AGENT2_MODEL=lightning` is experimental, thinking off, no automatic substitution. Switch directories with the model and restore Ultra to resume original runs. The Planner setting is independent. Lightning parsed extraction on two scoped synthetic trials but neither finished. One synthesis repeated a JSON key. The other first cited a record but failed node coverage after readback. See local outputs/51-2-lightning-20261230 and outputs/51-2-synthetic-20261230. Citation and JSON validation remain strict.

A separate GLM 5.3 Flash probe passed minimal hosted JSON, extraction and first synthesis. The readback synthesis ended with `length` at a configured limit of 16,384, leaving the run incomplete (outputs/51-2-glm-20261230). The probe used an injected UTF-8 byte estimator, without a verified GLM tokenizer. GLM remains a Planner option only. No replacement has passed full Agent 2 acceptance. No research sources were queried.

## 2026-12-30 Model availability and failure handling (51, 57, 58)

One synthetic streaming request per configured role, capped at 512 output tokens. GLM 5.3 Flash Planner returned the expected JSON. Ultra 550B Agent 2 returned HTTP 404 for the hosted schema request. No fallback or source call. This checks availability at the time of the probe only. Live Agent 2 acceptance remains pending.

[Agent 2](docs/AGENT2_COMPLETE_EVIDENCE.md#extraction-recovery-and-synthesis-pressure-2026-12-28-46-and-50) stops fresh extraction calls after three consecutive local failures and continues reading checkpoints. [Invalid feedback proposals](docs/AUTOMATIC_FOLLOWUP.md#proposal-isolation-58) are recorded individually without losing valid claims or sibling requests. The existing one-round limit and strict claim checks remain. Tested offline.

## 2026-12-29 Question feedback and final report (49-10 to 12)

Full Agent 2 runs with `--question-feedback` [link remaining gaps to selected requests](docs/AGENT2_COMPLETE_EVIDENCE.md#question-feedback-and-final-report-49-10-to-12). Shared lookups run once in the existing feedback round. The final `report.json` includes retrieval state, answer, consistency, claims, outstanding gap and lookup outcomes by question under `material_status.question_report`. Review replays link and report checks. Use a fresh analysis directory for `question_feedback_v1`. The option remains off by default. Offline verification does not establish semantic relevance or live model quality.

## 2026-12-28 Question assessments (49-07 to 09)

Full Agent 2 runs with `--question-coverage` now [assess each question](docs/AGENT2_COMPLETE_EVIDENCE.md#question-assessments-49-07-to-09) in root synthesis. Answer completeness and evidence consistency are separate. Python checks the question set, gaps, claim links and source records again at review. Capacity fallback and invalid links leave the assessment unavailable. No new lookup trigger or assessment call. The flag stays off by default. Use a fresh directory for `question_assessments_v1`. Earlier reports remain reviewable. Offline mocks check structure only. Live answer quality and actual capacity remain unverified.

## 2026-12-28 Question delivery (49-01 to 06)

[Hosted Planner](docs/AGENT1_HANDOFF.md#optional-question-mapping-49-01-to-06) and [full Agent 2 context](docs/AGENT2_COMPLETE_EVIDENCE.md#question-coverage-handoff-49-01-to-06) independently accept `--question-coverage` (default off). Planner subquestions retain verbatim spans and many-to-many step links. Mapped repairs can update references and the handoff lists unlinked steps. Python indexes retrieval status and origin gaps separately. Older plans use the whole question. This stage leaves answer and consistency judgments to synthesis. Offline tests only.

## 2026-12-28 Offline capacity audit (47-01 to 05)

[Audit](docs/AGENT2_COMPLETE_EVIDENCE.md#offline-calibration-47-01-to-05) on Q6 (saved 2026-12-01) kept identical ordered text and positions for 2,339 units in ten scenarios. Hosted off/current 21/58 batches. Off with 2,048 reserved 24. Classified with empty arrays 26, one evidence label 52, one setting label 50, 80-character label excerpts 54, zero/4,096 reasoning allowance 53/68, two findings 111. On fixed current boundaries two findings exceed the budget in 52/58 batches. Of 2,339 units, 1,858 were shorter than 160 characters. Detailed offline breakdown in local outputs/47-audit-20261228/q6.json.

60 historical extraction artifacts included 51 documented mocks, three errors without transport metadata and six transport-backed replies (three each for Ultra and Lightning). Only one of the three Ultra replies had a parsed artifact. No classified live Ultra sample or provider usage. No runtime parameters changed.

## 2026-12-28 Extraction recovery and hierarchical capacity (46, 50)

[Agent 2](docs/AGENT2_COMPLETE_EVIDENCE.md#extraction-recovery-and-synthesis-pressure-2026-12-28-46-and-50) continues independent extraction after local reply failures, stops on service errors and withholds synthesis after failed extraction. Same-directory retries reuse verified exact batches for split records, including mixed-length batches. The pointer instruction changes classified prompt identity. Start a fresh directory for older classified runs. No automatic retry or extra source lookup.

[Offline tests](tests/test_batch_recovery.py) cover both wire modes and a three-level classified synthesis. With 22 synthetic papers, the last request measured 8,218 estimated tokens with node-local references versus 9,274 with all 22 identical checks expanded (pinned tokenizer). The stress fixture uses a character counter to force splitting. A tighter 24-paper case still stopped on insufficient progress. No live model quality or capacity claim.

## 2026-12-27 Classification capacity and Q6 replay (45-7-11 and 12)

Agent 2 classified runs use `claim_labels_v2` in a fresh directory. Multi-label output examples, finding citations and reasoning headroom affect packing. Default off. See [capacity assumptions](docs/AGENT2_COMPLETE_EVIDENCE.md#classification-capacity-2026-12-27-45-7-11-and-12).

Offline replay of saved Q6 (2026-12-01), pinned tokenizer. Hosted extraction planning on all 2,339 text units preserved ordered units and offsets exactly. Off/on batches were 21/58, input estimates 391,515/516,393 and illustrative output estimates 277,227/687,173 excluding reasoning. No full-run inference.

For the 40 Europe PMC records alone, a mock returned one finding per text unit (first 100 characters), with one explicit clinical/human example when enabled. Both modes passed review replay. Counts below are estimates and mock calls, not billed usage.

| Mode | Classification | Extract + synthesis | Input | JSON output | Mock findings |
|---|---|---:|---:|---:|---:|
| Hosted | off | 2 + 3 | 355246 | 26480 | 78 |
| Hosted | on | 3 + 3 | 362878 | 44509 | 78 |
| Ordinary | off | 2 + 3 | 342258 | 25958 | 78 |
| Ordinary | on | 3 + 3 | 348038 | 43998 | 78 |

Native mapping gave 24 original, 8 review, 8 undetermined. A first-pass title/abstract spot check of every fourth paper starting at the first found six compatible assignments and four undetermined (three apparent original studies and one lacking an abstract). This was a model-assisted inspection, not independent human adjudication. No saved classified inference was available to establish semantic accuracy or finding recall. Keep classification experimental.

## 2026-12-27 Citation-scoped classifications in Agent 2 synthesis (45-7-08 through 10)

Enabled runs use [claim_labels_v1](docs/AGENT2_COMPLETE_EVIDENCE.md#classification-in-synthesis-2026-12-27) in a fresh directory. Python propagates classifications on cited record/subject pairs. The existing 17A support decision considers study design and setting. Review checks the source cards and replays the claim links. Offline tests cover multi-level synthesis, disk resume and incremental feedback. The default remains off. No live model or scientific acceptance.

## 2026-12-27 Optional finding labels in Agent 2 extraction (45-7-04 through 07)

The existing classification switch now enables [quoted finding labels](docs/AGENT2_COMPLETE_EVIDENCE.md#finding-classification-during-extraction-2026-12-27-45-7-04-through-07) in both output modes. Use a new directory for enabled runs. Invalid labels are isolated, overlapping copies merge at the same positions, and synthesis still receives plain findings. Changed extraction prompts and capacity estimates can affect batching and answers. Offline checks cover traceability and isolation only. No live semantics or hosted grammar acceptance claimed.

## 2026-12-27 Opt-in Agent 2 native study classification (45-7-01 through 03)

`agent2 --research-classification` adds source-backed study types to local record cards. Default off. Extraction and synthesis requests stay unchanged. The enabled contract has a separate input hash for resume and review. See [classification fields and switch](docs/AGENT2_COMPLETE_EVIDENCE.md#native-study-classification-2026-12-27). Finding labels are vocabulary only at this stage.

## 2026-12-27 Plan lookup provenance and synthesis isolation (45-12, 45-15)

[Unresolved lookups](docs/AUTOMATIC_FOLLOWUP.md#python-delivery-2026-12-27) retain the originating base step IDs and any direct question locator. [Offline delivery tests](tests/test_python_delivery.py) inspect the actual mock synthesis payload for errors, missing records and unavailable material. Gaps remain availability metadata, outside evidence nodes. Retrieval and retry limits are unchanged.

## 2026-12-27 Appendix eligibility and unresolved Plan lookups (45-9, 45-10)

`execute-plan --run` now uses base execution success for the requested Organizer or explicit comparison, as `run_query` does. An incomplete follow-up still yields a nonzero command exit. [Plan lookup gaps](docs/AUTOMATIC_FOLLOWUP.md#python-delivery-2026-12-27) are recorded even without a collection contract. Full Agent 2 synthesis uses execution-derived availability metadata. No extra retrieval or change to the evidence inventory.

## 2026-12-27 Python material delivery and optional Organizer (45-1 through 45-6)

Previously the Organizer owned preparation, Plan-gap dispatch, the effective material pair and final status. Skipping it left Agent 2 without a preparation. [Delivery](execution_organization.py) now commits verified native material before any Plan follow-up, then switches the pair together. [Agent 2](agent2_material.py) rebuilds the inventory without constructing Organizer prompts. Its additional feedback round is independent.

See [run layout](docs/ARCHITECTURE.md#run-directory-layout-11) for the status fields, comparison exception and legacy switch. Offline [delivery tests](tests/test_python_delivery.py) exercise ordinary saved Plans, failure isolation and interruption. No live model/source validation or new Q6 benchmark.

## 2026-12-27 Reversible hosted Planner selection (07)

The [hosted Planner](docs/MODEL_CONFIGURATION.md) accepts `NIM_PLANNER_MODEL=glm-flash` for NVIDIA-hosted GLM 5.3 Flash. Set `ultra` or omit the setting to restore the previous 550B model on the next launch. Other roles stay independent. No automatic fallback. Ultra returned HTTP 404 in this account. Lightning did not pass the synthetic Agent 2 citation checks and was not adopted.

GLM passed executable checks for direct pair evidence, cross-indication phase selection and ChEMBL on-demand records. The ChEMBL plan also selected Open Targets for drug retrieval. The phase plan needed a retry after a length cutoff. Only planning was exercised, without executing these queries. Corrected UTF-8 test artifacts are local under `outputs/live-07-alternatives-20261227/glm-utf8/`. Discard earlier Planner attempts with garbled input.

## 2026-12-26 Candidate phases (19), report writes (33) and experiment groups (23)

- [Candidate phase selection](docs/PLAN_TOOL_EXECUTION.md#candidate-phase-selection) adds `max_candidate_phase` for filtering and ranking over retrieved Open Targets candidate rows across indications. Original labels, missing values and source scope remain auditable. No indication-specific inference or approval ranking. The planner prompt fixture was updated. Live validation is still pending.
- [Report writes](docs/ARCHITECTURE.md) replace each CLI JSON report, plan and staged planner checkpoint atomically. A report and plan are separate writes.
- [Experiment groups](docs/EXPERIMENT_GROUPS.md) give `run-query` and `agent2` optional isolated trial directories and settings/result records. Labels do not turn ablations on or off.

## 2026-12-26 Incremental feedback (15), pair-evidence size failures (22) and review agreement

- [Agent 2 feedback](docs/AUTOMATIC_FOLLOWUP.md) reuses completed, unchanged extractions within the same run and synthesizes all cards again. The one-round limit is unchanged.
- [Pair evidence](docs/PLAN_TOOL_EXECUTION.md) continues remaining planned datasources after a size limit. The step stays partially failed. Saved runs without the new policy marker retain their original replay semantics. Offline tests only. Oversized collections remain unavailable.
- The project owner accepted [review rules 18, 20 and 21](docs/DECISIONS_REQUIRED.md#accepted-review-rules-18-20-21). Clinical filtering and ranking (19) remain separate.

## 2026-12-26 Opposing evidence (16) and team review drafts (18, 20, 21)

[Agent 2](docs/AGENT2_COMPLETE_EVIDENCE.md) now groups opposing citations within the same claim and subject. Synthesis carries the comparability assessment and rationale into later levels. Use a fresh analysis directory. Offline mocks only. [Clinical stage, approval and interpretation proposals](docs/DECISIONS_REQUIRED.md#accepted-review-rules-18-20-21) require research-team review and do not change clinical filtering or ranking.

## 2026-12-26 Inline semantic support and one Agent 2 feedback round (13, 14, 17A)

Full saved Agent 2 runs may now spend source quota on a distinct Agent 1 round and NIM quota on one full reanalysis when new records arrive. Existing Agent 1 Plan follow-up unchanged. [Dispatch and outcomes](docs/AUTOMATIC_FOLLOWUP.md) and [claim checks](docs/AGENT2_COMPLETE_EVIDENCE.md). Claim support is assessed during synthesis without another reviewer call. Use a fresh output directory. This supersedes the pending activation decision below. Offline mocks only, live behavior and scientific quality unverified.

## 2026-12-26 Proposal handoff and claim review (13, 14, 17)

[Agent 1 feedback](docs/AUTOMATIC_FOLLOWUP.md) resolves a selected proposal to native source candidates and saves an augmented snapshot separately. [Agent 2 review](docs/AGENT2_COMPLETE_EVIDENCE.md) traces final and retained claims and records reviewer decisions separately from mechanical completion. Existing commands unchanged. Offline mocks only. Activation policy and reviewer choice remain open.

## 2026-12-26 Evidence handoff and acceptance review (01–04, 12)

[Acceptance criteria](docs/ACCEPTANCE_CRITERIA.md) now separate execution, citation tracing and proposed scientific review for both agents. Q6 adds a synthetic saved-run check for incompatible expression units, zero versus null and unqueried safety sources. The cross-source audit identifies gaps requiring human review, including disease-specific stage and semantic support. Keep Organizer labels outside Agent 2 pending evidence of reviewer benefit. No runtime changes, live calls or scientific sign-off.

## 2026-12-25 Legacy agent1/chat Open Targets paths ported to 26.12; runtime introspection retired (req:25, migration slice S5, D3 port)

- `query_opentargets.get_datasource_evidence_records` (`agent1`, `evidence`, `chat` via `get_disease_target_evidence`) sends `PAIR_EVIDENCE_QUERY` (fixed selection, `[Datasource!]!`, page number) on a new legacy tool pager `_page_rows` (no run ledger; `LEGACY_TOOL_PAGE_SIZE` 500 or `max_records` when smaller). Signature, `max_records` bound and returned keys unchanged; `evidence_fields` = top-level selected fields, `collection_warnings` always empty. Fails closed: malformed page, changed count, rows past the count, empty or short page before the count, disease/target/datasource identity, repeated or missing evidence id -> `OpenTargetsError`; Code 62 propagates as `OpenTargetsQuerySizeError`; datasource outside `EVIDENCE_DATASOURCES` -> `ValueError` before any call.
- Shared page checks: `query_opentargets.check_page` (shape + count stability) and `check_page_rows` (rows vs count), used by `PlanExecutor._page_native` (same order and messages, `PaginationError`; `total_count` still recorded between the two, so saved failed collections replay identically) and `_page_rows`. A second pager remains because the executor's records calls and collections per page; `query_opentargets` cannot import `plan_execution` (it imports `query_opentargets`).
- Scope unchanged: the 26.09 call omitted `enableIndirect`, legacy default true (`platform-api` v26.9.0 `Objects.scala` `evidences`: `getOrElse(true)`, id + descendants); 26.12 `evidences` is always disease + descendants. `get_disease_target_evidence` limitations now state it; no relation filter on this path.
- Row fields: the legacy consumers read `id score clinicalStage clinicalReportId drugFromSource diseaseFromSourceMappedId targetFromSourceId literature trialWhyStopped trialStopReasonCategories directionOnTarget directionOnTrait` (`expert_review`, `evidence_preparation`, `evidence_followup`): all selected and in the 26.12 snapshot; `clinicalStage` keeps the `PHASE_*`/`APPROVAL` strings (recorded 26.12 rows, probe 07: `PHASE_4`). `pubMedCentralIds` readers (`evidence_selection`, `automatic_followup`) stay optional for saved runs.
- `get_known_drugs_associated_with_target` (chat) pages to the native count on `_page_rows` (was: one page of 500, fail closed when longer).
- Retired: `TYPE_INTROSPECTION_QUERY`, `_introspect_type`, `_selection_for_type`, `_named_type`, `_flatten_selection_names`, the nested-to-scalar selection retry, `LEGACY_TOOL_DRUG_PAGE_SIZE` (-> `LEGACY_TOOL_PAGE_SIZE`); in `tests/test_opentargets_schema.py` `LEGACY_SHAPED` and the `__type` meta-field. New test: no GraphQL operation text in tracked product code outside `query_opentargets` `*_QUERY` constants (fails on 21a075b: the old f-string query).
- Commands reaching Open Targets, every query a validated constant: `agent1`, `evidence`, `chat` (search, exact pair, evidences, associations, drugs), `discover-targets` (search, associations), `plan`/`agent1-planned` (`resolve_entity`, associations), executor commands (S1-S4). `agent2-legacy` makes no Open Targets call.
- Review fixes (Codex review of 331368e): `test_every_query_sent_is_a_validated_constant` checks the query argument at every call site (an anonymous, interpolated or edited query passed the text scan); the scope limitation says a row may record no disease; a page that is not an object raises the pager's own error, not `AttributeError`.
- Evidence: `tests/test_opentargets_evidence_details.py` on recorded probe 07 rows (synthetic counts/edits marked), drug tests paged over probe 10 rows; each new check broken once by a mutation run (`.tmp`, all caught). Docs: [PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md#pair-evidence-records) pair evidence rewritten for 26.12. No live call.

## 2026-12-25 Agent 2 references name their data release; re-verification by recorded contract audited (req:25, migration slice S4)

- Re-verification: only pair evidence recomputes requests and pages from saved calls, and S3 already dispatches it on recorded markers (`execution_coverage._pair_evidence_contract` / `_pair_evidence_pages`). Associations, baseline expression, known drugs and identity/search are contract-neutral, no branch added: organization and coverage read native rows by the same field paths in both releases (`execution_organization._native_rows`, `execution_coverage.coverage_index`) and truncation from the recorded collection structure (`execution_coverage.paged_collections`: `pages`/`rows_used` when recorded, saved 26.09 baseline/drug calls per call as written); filter/rank audits re-read cited values by pointer (`filter_assessment.selection_audits`); search and resolution calls yield no records. Covered by the S2 26.12 baseline/drug `prepare_execution` tests and the saved-run suites.
- `Agent2MaterialReader.select`: `references[sid].data_release` copied from the record's own call (reaches Agent 2 cards with the reference). Call without a release (saved 26.09 Open Targets, ChEMBL, ClinicalTrials.gov, Europe PMC) -> key absent = not recorded, never inferred: absent rather than null, so saved-run views and the Agent 2 output-dir identity digested from them (`agent2_workflow` `material_view`, card cache keys) stay unchanged and existing output dirs resume. No preparation, record id or manifest field changes. [AGENT2_COMPLETE_EVIDENCE](docs/AGENT2_COMPLETE_EVIDENCE.md): evidence ids do not join across releases.
- Release mixing: no writer adds Open Targets calls to a saved run. `automatic_followup.execute_followups` is the only one that appends calls (organize, `resume_organization`, legacy resume) and its tools are ClinicalTrials.gov + Europe PMC only; `PlanExecutor.run` always starts a new ledger; `--resume-report` resumes the planner. PM decision: structural pin instead of an unreachable guard (`test_run_isolation.test_no_seam_adds_open_targets_calls_to_a_saved_run`; an Open Targets follow-up tool fails it and must bring the release refusal).
- Review fixes (Codex review of f339e99): (1) `agent1_workflow.execute_run` refuses a run that already holds an execution, before any call (it replaced the sealed `execution.json` under the same run id; no CLI route did this); (2) `operation_registry.RETIRED_FIELDS`: a saved Plan requiring `/pubMedCentralIds` keeps that requirement on re-organize, new Plans still may not name it; (3) the 26.09 replay uses its own `LEGACY_EVIDENCE_PAGE_SIZE` (500, the size of every 26.09 executor), not the current registry's.
- Evidence: `test_on_demand_material` 26.12 references carry `26.12` (fails without the change), saved 26.09 fixtures and ChEMBL references carry no key. Full suite: 1646 passed, 1 skipped. `outputs/` census (Agent2MaterialReader over every `summary.json` with a question, now incl. `arch-quick-fixes-live`: 122 files): 101 ok / 21 fail (excl. it: 100 / 21 of 121), per-file outcome, record count, record-id digest and whole `select()` view digest identical on `main` bd8ea24 and this branch. Offline only, no live call.

## 2026-12-25 Open Targets pair evidence on 26.12: one collection per datasource, direct filtered by row disease (req:25, migration slice S3, D1 fail closed)

- `query_opentargets.PAIR_EVIDENCE_QUERY` on 26.12: `$datasourceIds: [Datasource!]!`, `page: {index: $pageIndex, size: $pageSize}` (page number), no `enableIndirect`/`size`/`cursor`, `pubMedCentralIds` and `warningMessage` no longer selected; `PAIR_EVIDENCE_SCHEMA_RELEASE` retired. New `EVIDENCE_DATASOURCES` = the release's 20 `Datasource` enum values (snapshot order, test-checked). `_graphql` raises `OpenTargetsQuerySizeError` on `Code: 62.` + `Max query size exceeded` (server fails a scope over ~24k evidence ids whatever the page size, probes 14/15).
- `PlanExecutor._evidence_pages`: one collection per requested datasource, exactly one datasource per request (sibling `evidences` fields share one failing DataLoader batch, probe 05); `datasource_ids` omitted / `[]` = every release datasource, one collection each (was: all datasources in one collection). Collections run on the S2 pager (`_collect` / `_page_native(select=)`, `row_offsets` recorded), `count_scope` `disease_and_descendants`: the source always includes ontology descendants (probe 06: AD/APP eva 450 = 415 direct + 35 descendant rows), so `relation: direct` is filtered after retrieval by row disease, non-direct rows counted in `excluded_relation_counts`, bounded limit (default 25 per collection) counted in requested-relation rows; `direct_and_indirect` keeps the page prefix with relation labels. Size error -> collection `failed`, `failure_reason` `source_query_size_limit`, later datasources `not_queried`, no narrower fallback (D1). Result drops `schema_release`.
- `execution_capabilities`: a `datasource_ids` value outside `EVIDENCE_DATASOURCES` is a finding before any call (the source rejects the whole request, probe 08).
- Re-verification: `execution_coverage._pair_evidence_pages` dispatches on the calls' recorded `api_contract`: none = saved 26.09 cursor runs (`_legacy_pair_evidence_pages`, body unchanged), `API_CONTRACT` = replay of `PlanExecutor._evidence_pages` over the saved calls with exact equality of collections, rows and failed/partial state, anything else -> `EditedCopyError`. `execution_organization` takes verified-page pointers from the records (increasing offsets < row count).
- Planner prompt changed (maintainer decision (a), 2026-12-25): `tests/fixtures/planner_prompt_golden.json` re-pinned, 15 digests (`runtime_contract`, catalog-bearing system messages of full / grouped / full_rewrite / execution, execution user messages). Changed text: `EvidenceQuerySpecV2` docstring (schema in prompt) `datasource_ids` "[] = every datasource in one collection" -> "the pinned release's Datasource enum, checked before any call; [] = every datasource of the release, one collection each", relation "(Open Targets enableIndirect)" -> "The source always returns both; direct is filtered by row disease after retrieval"; registry `retrieve_pair_evidence` capability: field `/pubMedCentralIds` removed, limitation "score-descending, cursor-paged per requested datasource (or all)" -> one collection per requested datasource (omitted = every release datasource), page-indexed, score desc then evidence id, source scope disease + descendants, direct filtered here, limit counted in requested-relation rows, a collection over ~24k evidence ids fails (`source_query_size_limit`) without fallback. **Open item: the live planner check this change requires is not done**: the NIM planner model returns 404; owed when it is reachable.
- Evidence: `tests/test_pair_evidence.py` rewritten on a fake 26.12 server (page index, always-indirect rows, Code 62, enum error; incl. direct filter honouring bounded 25, prefix, size error -> failed + `not_queried`, unknown datasource before any call); fixtures `tests/fixtures/opentargets_2612/evidences_*.json` = probes 06, 07, 08, 14 (copies); `test_on_demand_material`, schema test (no legacy-shaped query left, enum check), registry expectation updated. Saved 26.09 runs frozen before the port (6afa3c1): `tests/test_pair_evidence_legacy_runs.py` + `tests/fixtures/pair_evidence_2609/` (bounded default direct, complete two datasources indirect, failed second page; written by the f32553b cursor executor, calls rewritten to the saved 26.09 shape) still re-verify and organize. Full suite: 1611 passed, 1 skipped. `outputs/` census (Agent2MaterialReader over every `summary.json` with a question, `arch-quick-fixes-live` excluded): 100 ok / 21 fail of 121, per-file outcome, record count and record-id digest identical on `main` 92f5ba4 and this branch.
- Branch also carries the S2 review fixes f32553b (S2 section below, "Review fixes").
- Review fixes (Codex review of f346fe7; each with a test that fails on f346fe7): (1) the 26.12 replay binds the pair to the step's upstream-verified entities (`PlanExecutor._evidence_pair` over Plan entities + ancestors' saved results, `execution_coverage._evidence_pair`), never to the saved collection: another run's descendant-disease step + calls pasted in no longer verify (`test_replay_binds_the_pair_to_upstream_resolution_not_the_saved_collection`). (2) every replayed call is compared with the contract it claims: query text + variables, `source_url` = `ot.ENDPOINT`, `data_release`, `api_contract`, response `meta` = the pinned release (`ot.meta_release`); the legacy path takes only calls with no later marker (no `data_release`/`api_contract`, `execution_coverage.LEGACY_ENDPOINT`, no response `meta`, not the 26.12 query text), mixed -> `EditedCopyError` (`test_replay_checks_every_marker_of_the_claimed_contract`, `test_legacy_call_carrying_a_later_contract_marker_is_refused`); the tests' fake 26.12 server now sends probe 13's meta. (3) `native_pages` refuses any Open Targets call of a pair-evidence step (or carrying `PAIR_EVIDENCE_QUERY`) that no verified collection accounts for: clearing `evidence_collections` no longer drops evidence silently (`test_every_pair_evidence_call_needs_a_verified_collection`). (4) a complete collection with no requested-relation row (direct, every row a descendant) is coverage `empty_result` like an empty source (total_count stays native); 26.12 pair-evidence coverage entries carry the collection's `excluded_relation_counts`; default Plan completion `met` in both cases (`test_direct_collection_without_a_direct_row_is_empty_result_and_met`). (5) `_page_native`: `select` runs before the limit check, so excluded rows are counted on every fetched page and only a selected row past the limit is a limit hit; limit 2 over direct/child/direct/child is `complete`, excluded 2 (was `limit_reached`, excluded 1) (`test_excluded_last_row_neither_truncates_nor_escapes_counting`). (6) replay equality is JSON-type strict (`_same`: `False` != `0`, `2` != `2.0`) for collections, index rows and request variables (`test_replay_compares_json_types_strictly`). Also: a replay mismatch raised inside the executor's failure path (`_page_native` reads `report['calls'][-1]`) was turned into a replayed failure; the replay now re-raises its first `EditedCopyError`. `_legacy_pair_evidence_pages` byte-unchanged; frozen 26.09 fixtures verify. Full suite: 1636 passed, 1 skipped. `outputs/` census (same scope): 100 ok / 21 fail of 121, identical to `main` 92f5ba4 (no census run carries pair evidence: the 26.09 proof is the frozen fixtures). Live calls: no product or test call; an ad-hoc debug script run outside `tests/` (no conftest guard) made up to 2 UniProt lookup attempts, outcome not recorded.
- Live calls: none by the code or tests of this slice. During fixture generation the previous S3 worker made about 3 accidental live UniProt calls (script run without the offline guard; count as reported, no log).
- Not yet ported: `get_datasource_evidence_records` (legacy `agent1`/`evidence`/`chat`, D3). Docs ([PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md#pair-evidence-records)) trail in S5.

## 2026-12-25 One Open Targets page-number pager: associations, baseline expression, known drugs (req:25, migration slice S2)

- `PlanExecutor._paged_collection` / `_page_native`: one pager for every 26.12 paged collection, `page: {index, size}` with index = page number, size `operation_registry.OPEN_TARGETS_PAGE_SIZE` 500 (was `ASSOCIATION_PAGE_SIZE`; baseline used a literal 500). Fails closed, never guesses: invalid or oversized page, count changed between pages, rows past the count, repeated row identity (association target id, drug row `id`, whole baseline row: no native id), empty page or (complete) short page before the count -> `PaginationError`; the collection is `failed`, fetched pages stay in `partial_result` + call ledger. Associations moved onto it unchanged in behaviour (message "Repeated row ..." instead of "Repeated target ...").
- Baseline expression: `BASELINE_EXPRESSION_QUERY` on 26.12 (`specificityScore`/`distributionScore`, `$pageIndex` = page number; legacy index was a row offset, so APP's 1474 rows would have asked for row 250000). `expression_collections` gain `pages`/`rows_used`/`pagination_state` like associations; a failure after a fetched page is now a `PartialStepError` (ranking only over a complete step). Removed from the schema test's legacy list: it validates.
- Known drugs: `KNOWN_DRUGS_QUERY` selects row `id`, explicit sort `[MAX_CLINICAL_STAGE desc, CLINICAL_REPORT_COUNT desc, DRUG_NAME asc]` (`KNOWN_DRUGS_SORT`) and pages to the native count (26.12 default page 10 truncated KRAS 15 -> 10). New `drug_collections` (read by `execution_coverage.paged_collections`); `target_material` holds one packet per page call with the collection's `truncated`, so coverage, organization truncation, `target_inventory` lower bound and selection-audit sources work per page as before. Legacy chat tool `get_known_drugs_associated_with_target` (D3 pending) requests one page of 500 and raises `OpenTargetsError` when the count exceeds it, never a truncated answer.
- Registry: drug capability scope stays `bounded` with no row limit (executor fetches every page), PM decision: the runtime contract is rendered into the pinned planner prompt and the live planner check is not possible now (model 404); the flip to `complete` is deferred to a slice with an authorized live planner check. Limitations name every-page fetching + sort.
- Saved 26.09 runs: read by their recorded shape. Drug calls without a collection (one call = whole list) and baseline collections without `pages` stay per call in coverage/organization; their `rowOffset` variables are never reinterpreted.
- Evidence: `tests/test_agent1_new_bindings.py` baseline 3 pages (500/500/474) to count 1474 from probe 09's row shape; short page, count change 1474 -> 1475, row target mismatch, repeated page, empty page -> failed with partial pages; drugs 15 rows over 2 pages of 10 (probe 10 rows + 5 synthetic, page size patched to 10) -> 2 packets, coverage `collected`, `known_drug_count` 15 not a lower bound; count change 15 -> 16, short page, row without id -> failed, packets truncated. Chat tool fail-closed on probe 10. Fixtures `tests/fixtures/opentargets_2612/{baseline,drugs}.json` = probes 09, 10 (unmodified). Full suite green; `outputs/` census (Agent2MaterialReader over every `summary.json` with a question, `arch-quick-fixes-live` excluded): 100 ok / 21 fail of 121, per-file outcome, record count and record-id digest identical on `main` 92f5ba4 and this branch. Offline only, no live call.
- Docs: [PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md#collection-contract) pager + drug lines.
- Review fixes: the pager takes the Open Targets contract by source (`operation_registry.source_collection`), not the step's first one (`retrieve_target_drugs` with `sources: [chembl, open_targets]` raised `TypeError` on chembl's `page_size` None). Every fetched page is checked whole also past a bounded limit (identity, repeats, short page vs count): a repeated row past the limit fails, a short page at the limit is `source_short_page`, never `limit_reached`/met. Legacy chat drug tool applies the pager's page checks (target identity, count type, rows vs count both ways, row id present and unique). Schema validator rejects non-constant variable defaults (`$id: String = $id`, nested `$i` in list/object defaults). Drug sort: no sort key is unique (`ClinicalTargetSortField` = stage, report count, drug name; `drugName` nullable), so order at a tie is the server's, not claimed deterministic; the query selects `clinicalReportCount`/`drugName` and `drug_collections[].sort_ties` counts adjacent equal-key rows; completeness rests on unique row ids + count. Each fix has a test that fails without it (13 tests).

## 2026-12-25 Open Targets pinned to the 26.12 release; every response names its release (req:25, migration slice S1, D2 pinned)

- `query_opentargets.ENDPOINT` = `https://api.2612.platform.opentargets.org/graphql` (per-release address of the new `platform-api-nextgen` API, migration post 2026-12-03), was the legacy `.../api/v4/graphql` (26.09 data, served until 2027-01-31). `ENDPOINT_DATA_RELEASE` retired -> `DATA_RELEASE` 26.12 + `DATA_NAMESPACE` `platform2612` + `API_CONTRACT` `opentargets/platform-api-nextgen v26.12.0`. Release bump = one commit (constants + `tests/fixtures/opentargets_<release>/`).
- Every query constant selects `META_SELECTION`; `_graphql` raises `OpenTargetsError` ("data release mismatch") when `meta.dataVersion` (year.month[.revision]) or `meta.dataNamespace` differs from the pin or is absent -> a release flip fails closed, never mixes. `meta` stays in each `raw_response`, so a saved call names its own release.
- `PlanExecutor._call` records `data_release` + `api_contract` on every Open Targets call; `stage_artifacts.ExecutionCall` takes both as optional fields (saved runs without them stay valid: not recorded, never inferred).
- Search: `$entityNames: [EntityType!]` and explicit `page: {index: 0, size: SEARCH_PAGE_SIZE}` (25): the 26.12 default page is 10, the candidate pool stays the legacy 25. Inline tractability / proteinIds queries became `TRACTABILITY_QUERY` / `PROTEIN_IDS_QUERY`; `KNOWN_DRUGS_QUERY` selects `target.id` itself (the `str.replace` in `_target_material` is gone).
- Not yet ported (later slices; until then these fail or truncate on the pinned endpoint): `PAIR_EVIDENCE_QUERY` and `BASELINE_EXPRESSION_QUERY` (legacy schema -> GraphQL error, visible), known drugs (26.12 default page 10 -> `truncated` set in `_target_material`; the chat tool shows only 10), `get_datasource_evidence_records` (legacy `agent1`/`evidence`/`chat`, `size` argument gone). Saved 26.09 runs are read as before.
- Evidence: new `tests/test_opentargets_schema.py` validates every `*_QUERY` constant against the 26.12 introspection snapshot (fields, arguments, required arguments, literal and variable types incl. nullability/defaults, input fields, enum values, unused/undefined variables; each rule broken once); the two legacy-shaped queries are pinned to their exact error sets. Release check: mismatch / revision / missing meta cases through the real `_graphql`. Fixtures `tests/fixtures/opentargets_2612/{introspection,search,identity,associations,meta}.json` = probes 01-04, 13 (2026-12-25, unmodified). Executor: calls record release + contract and load back; a release flip fails the first call with no successful Open Targets call after it; free-text search sends page 25 and `EntityType`. `outputs/` census (Agent2MaterialReader over every `summary.json` with a question, `arch-quick-fixes-live` excluded): 100 ok / 21 fail of 121 on `main` 92f5ba4 and on this branch, per-file outcome, record count and record-id digest identical. Offline only, no live call.
- Docs: [PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md#pair-evidence-records) endpoint line.
- Review fixes: the release check compares `meta.dataVersion` per component against `DATA_VERSION` (year `26`, month `12`, revision explicitly `""`; `DATA_RELEASE` is now its label): before, empty/missing components were dropped before joining, so `26`/`""`/`12` and a missing revision passed as `26.12`. The schema validator checks each variable's default literal against the variable's own type (`$i: Int = "bad"` was accepted); the default-in-non-null test now uses `Target.ensemblId` (no default of its own) and pins the no-default rejection.

## 2026-12-25 CLI `agent2` runs the complete-evidence workflow; interpreter moves to `agent2-legacy` (req:15, D2=b, D1=c)

- `python agent.py agent2 --summary <run>/summary.json --output-dir DIR [--output-mode hosted_json_schema|ordinary_json]` -> `Agent2EvidenceWorkflow(NimAgent2Adapter(nim_client(('agent2',), key), output_mode=...)).run_saved(summary, DIR)`, no scope. `--output-mode` default = `model_roles` `agent2` role (`hosted_json_schema`); `ordinary_json` keeps the message-only ablation runnable from the CLI. Missing `NVIDIA_API_KEY` -> `ValueError` before any work, as `run-query`. Prints `status; DIR; run_NNN/report.json`, exits 1 unless `completed_selected_scope` (sibling convention). Output-dir resume / identity refusal stay the workflow's.
- Legacy interpreter (`TargetEvidenceInterpreterAgent`, lazy import) unchanged as `agent2-legacy --evidence FILE [--output FILE]`. Old `agent2 --evidence` / `--output` -> argparse error (exit 2) naming `agent2-legacy`: hidden options with exact match, so they fire before the required-option check and are not taken as ambiguous `--output-*` prefixes.
- Evidence: `tests/test_agent_cli.py` (paths + default mode reach `run_saved`; `ordinary_json` reaches the real adapter's role and contract; `incomplete` -> exit 1; three old-form argv orders -> pointer; `agent2-legacy` output bytes and Agent 1 input check; `--help` still loads no legacy module). Offline only, no model or source call.
- Docs: [README](README.md#run-agent-2-on-a-saved-run), [AGENT2_COMPLETE_EVIDENCE](docs/AGENT2_COMPLETE_EVIDENCE.md) entry point (its Python example now imports from `agent2_workflow`, was `agent2`), ARCHITECTURE legacy-CLI name.

## 2026-12-25 Run layout 1.1 docs; diagnosis writes through run_records (R2 slice S5)

- Docs describe layout 1.1 as the current design: [ARCHITECTURE](docs/ARCHITECTURE.md) artifact table (`RunManifest` 1.1, `OrganizationReport` 1.1, legacy models read-only / bare-file only), run directory section (manifest, seal / ckpt / commit, file table, attempt families and pair switch, `run_query` phases, atomic helper), reading (1.1 manifest vs legacy pair rule), legacy conversion on touch, bare-file legacy forms, interrupt testing (`tests/test_run_interrupts.py` property, `tests/test_interrupt_matrix.py` for the live legacy writers, `tests/test_legacy_runs.py`); the matrix-through-`_run_query` and in-place-only wording is gone. [AGENT2_COMPLETE_EVIDENCE](docs/AGENT2_COMPLETE_EVIDENCE.md): entry point = `summary.json`, 1.1 `material` pair or legacy pair rule. README and AGENT1_HANDOFF unchanged (README already names the 1.1 and bare-file forms; AGENT1_HANDOFF names no run file or changed CLI form). `tests/test_legacy_runs.py` docstring: legacy reader fixtures + conversion + interrupt-test seeds.
- `compact_error_diagnosis` / `diagnosis_stream` write `diagnosis/` only through run_records, same names and bytes: `write_text` for `reasoning.txt`, `content.txt`, `started` (empty) and `runner.py.snapshot.txt` (exact source bytes, `newline=''`; was `shutil.copyfile`); new `run_records.make_directory` (exclusive mkdir, was `mkdir(exist_ok=False)`); new `run_records.journal` (append handle, no temp) for `progress.jsonl`, `events.jsonl` and `worker.log` (the last two were opened `'w'`; the directory is fresh, so same bytes). Journals stay non-atomic on purpose: a whole-file replace per streamed line is quadratic, a torn last line is skipped by `last_progress` / `_extract`. The bypass guard (`tests/interrupt_flows.guarded`) counts calls made inside these two helpers (by code object on the stack) as helper work, never a stop point.
- Evidence: `tests/test_compact_error_diagnosis.py::test_diagnosis_inside_a_layout_1_1_run_writes_only_through_run_records` (blocked 1.1 `run_query`, real `diagnose_failure` / `supervise` / worker in-process, model client mocked, under the guard: no bypass, 15 files, snapshot bytes equal); fails on the previous diagnosis code (`Bypass: os.mkdir ... diagnosis`). Full suite offline (see commit).
- Decided (maintainer, 2026-12-25): `diagnosis/` stays the one exempt subdirectory of a 1.1 run; its files (`.txt`, `.jsonl`, `.log`, `started`) are free-form post-mortem, never Agent 2 material, never named by `files` / `material` / `working`. No code change needed: the run file grammar (`stage_artifacts.run_file_name`) requires a `.json` / `.md` suffix, so `diagnosis` can never be sealed, checkpointed or linked as a run file. Renaming into flat 1.1 names was rejected: new suffixes or JSON wrapping, changed `proposal_file` links and subprocess contract, and saved runs would need a second reader.
- Design record R2 vs as built (docs follow the code): Q2 b, not R2's (a): `execute-plan --plan P --run DIR` (not `--output DIR`), bare-file forms keep the legacy in-place writers; Q4 b, not R2 §5's per-phase switch: a re-organize's pair switches at the attempt's end; `tests/test_interrupt_matrix.py`, `as_main_wrote`, `save_organization`'s unversioned branch and `upgrade_organization` stay (R2 §2.4 / §7.2 delete them) because the legacy writers live; manifest status adds `completed`; binding files are sealed before the first commit (R2 §3.1: after); 1.1 resume reverifies the copied first pass (byte-equal preparation + `reverify_first_pass`) and follows `resumed_from`; legacy resume copies groups only and checks the preparation field-wise (`verify_saved_preparation`), not R2's groups + status + coverage; helper temps are `~` + 8 random characters (`mkstemp`), not `*.pending`, and a kill's orphan is never reused; the bypass guard patches the os / io write primitives, not `Path.write_text` / `open`; diagnosis reads working names first, then `files`, and writes `diagnosis/` (R2 silent).

## 2026-12-25 Layout 1.1 resume reverifies the copied first pass

- `execution_organization._check_resumed_pair` (S2a, `resume_organization` of a 1.1 working attempt) now also runs `reverify_first_pass` (the S4 legacy-resume rule) after the byte-equal preparation check: groups must correspond one-to-one, in order, to the prepared groups and each saved verification must equal `verify_evidence_result` recomputed now; otherwise refused with "re-organize", nothing written. Before, a working checkpoint with empty or wrong group ids or an altered verification resumed as if valid (same gap Codex found in S4 finding 3).
- Evidence: `tests/test_automatic_followup.py::test_layout_1_1_resume_refuses_copied_groups_that_do_not_hold` (3 cases, all fail without the change). Open (not changed): byte equality refuses every 1.1 resume once `prepare_execution` output changes between code versions.

## 2026-12-24 Legacy runs converted to layout 1.1 on touch (R2 slice S4, decision Q3 a)

- `run_layout.RunDirectory.open` (the writers' handle: `organize-evidence --run`, `resume_organization`) converts an unversioned / 1.0 run first: seal `summary.legacy.json` = the old summary bytes (`run_records.write_text(newline='')`), then commit the first manifest from `stage_artifacts.legacy_manifest`: identity (unversioned: the base execution's question), status, binding, `requirement_findings`, delivery scope, the planner / execution stages a 1.1 stage model accepts as recorded (others, `original_error`, `diagnosis` stay in `files.converted_from` only); `files.execution` = base execution (`delivery.execution_file`, else `execution.json`); `material` = the pair the legacy pair rule reads (an E pair stays E), else `{base, null}`. The 1.1 reader must load the manifest before the commit. The base execution must bind to the converted manifest as the 1.1 reader binds its material execution (`_check_execution_binding`: run id, question, clarification, scope): an organizer error commits `{base, ...}` as the pair. Refused, nothing written: no base execution, a base execution not bound to the run, a file conversion reads or names outside the run directory (pair, base, the legacy rule's organization; a moved legacy run's absolute links), an existing `summary.legacy.json` with other bytes or not a regular file. A stop between seal and commit leaves the legacy summary effective; the next open reuses the byte-equal seal. Reading never converts; legacy files stay as written; attempts start at `organization.1`.
- Resume: a converted run with no 1.1 attempt continues the organization checkpoint the legacy pair rule reads (`stage_artifacts.legacy_checkpoint`) through `execution_organization.legacy_organization_first_pass` (groups only; `initial_*` generation, unfinished first pass or no groups -> refused, re-organize). The checkpoint's preparation must equal the base execution's recompute on every field Agent 2 reads (`verify_saved_preparation`, moved from `agent2_material._verify_saved_copy` to `execution_organization`: the import-layer test forbids the reverse import; byte equality failed every captured legacy run, organizer prompt / schema changed since 861c5a1). Then every copied group must hold against that recompute (`execution_organization.reverify_first_pass`, fail closed): groups correspond one-to-one, in order, to the prepared groups; each saved verification equals `verify_evidence_result` over its result now, bar `generated_at` (re-parses the saved response under its saved contract, rebuilds the references, compares with `structured_output`) -> a claim citing context evidence the recompute lacks is refused, never dropped or rewritten. The checkpoint, its source execution and first-pass preparation must be files of the run (`stage_artifacts.legacy_checkpoint`). Any refusal: re-organize, nothing written. The attempt seals the recompute as its own first-pass preparation, `resumed_from` = the legacy checkpoint name; `_first_pass_attempt` stops at a `resumed_from` whose content is no 1.1 attempt report (by content: a legacy checkpoint may be named `organization.9.json`), so a resumed attempt can be resumed again.
- CLI: `organize-evidence --run DIR` on a legacy run converts (opened after the NIM client exists) instead of refusing; README updated. Bare-file forms unchanged (Q2 b).
- Tests: `tests/test_legacy_runs.py` conversion keeps Agent 2's outcome and record set on every S0 fixture (E stays the mismatch), legacy bytes and files unchanged, second open writes nothing; refusals; stop-after-seal reuse; legacy resume twice (attempt 1 resumed from `organization.json`, attempt 2 from attempt 1; also with the checkpoint named `organization.9.json`); review fixes: copied groups that do not hold (context evidence E4, changed reference value, no / wrong group ids), files outside the run (first-pass preparation, organization), base execution of another question or run, `{base, null}` fallback, unversioned question, stage omission, reader refusal before commit, `summary.legacy.json` as a link. `tests/test_run_interrupts.py`: 6 converted rows (S0 seeds error-summary-base, error-summary-first-pass, summary-followup-complete, error-summary-followup, error-summary-followup-timeout-retry, preparation-unlinked) hard-stopped across the conversion writes, P4 `(LB)+(B0)+(F1)+` etc. (L = legacy summary effective, 0 = the converted legacy pair).
- `outputs/` census (read-only, 116 summaries with a question, live-run dirs excluded): 95 ok / 21 fail, per-file outcome, record count and record-id digest identical to `main` ff65c00. Conversion dry run (`legacy_manifest`, no write): 82 convertible, 19 unloadable legacy summaries (predate the linked-run handoff), 15 without a base execution; none refused for an outside file.

## 2026-12-24 Layout 1.1 hard-stop property test (R2 slice S3)

- `tests/test_run_interrupts.py`: R2 §7.1 property on 13 rows (flow x follow-up clock x PMID 456 behaviour) through the real `run_query`, `organize-evidence --run`, `resume_organization` and `execute-plan --run --organize` (flows initial, a, b, c, d, d-timeout, d-not_found, execute-plan; mocks as the legacy matrix plus the real planner on `runtime_payload`). Per row the uninterrupted phase is measured first (helper write count W 8-23, commit list 2-6, never frozen), then hard-stopped at both sides of every write (temp written not replaced / after replace): P1 `summary.json` absent or equal to the last completed commit, P2 every effective file sealed, gated and bound to the run, P3 Agent 2 loads it (partial iff no preparation, both directions; else record set `939d0bc7` base or `5b7d6ed5` follow-up, literals), P4 outcome tokens = record set + the organizer attempt whose pair the manifest names, following R2 §5 + Q4 b (initial / execute-plan `N+P+(B1)+(F1)+`, a and b `(B1)+(F2)+`, c and d `(F1)+(F2)+`, d-timeout / d-not_found `(B1)+(B2)+`). P2 validates `planner.report.json` through `PlannerRunReport` and binds its question. A mutation forcing per-phase pair commits on an organized run fails P4 (c: `F..B..F`).
- Follow-up clock: the last phase continues the setup's ticking clock (1.1: `setup_flow` returns its ticks, `run_flow(start=)`; legacy: `seed_ticks` = 1 s past the seed's latest follow-up timestamp, as 861c5a1's one-process flow), each rerun of an attempt replays the same offset. Before, both attempts restarted at tick 0 and wrote byte-identical follow-up executions, so ticking rows tested nothing fixed rows did not; now asserted (1.1: all follow-up timestamps distinct when ticking, all EPOCH when fixed; legacy: writer's follow-up later than the seed's). Legacy expectations unchanged (c-ticking / d-ticking start 1 s later, same outcomes).
- Hook and bypass guard (`tests/interrupt_flows.guarded`): stop points on `run_records.write_text`'s temp replace; helper temps are the names `run_records`' own `tempfile.mkstemp` returned (tracked), not a `~` prefix: a plain write to `~x` + `os.replace` onto `summary.json` is a Bypass; every other write, rename, remove, mkdir, link or truncate inside the run directory raises `Bypass` (scoped patches of the os / io primitives; an audit hook cost ~13 s of suite time and cannot be removed). The guard found the planner checkpoint (`natural_language_planner.save_checkpoint`, `planner.report.json`) written by plain `Path.write_text`: now `run_records.write_text`, so a stop keeps the last complete checkpoint.
- Legacy matrix (`tests/test_interrupt_matrix.py`, writers kept by Q2 b): rows dropped in S2b restored on new S0 seeds captured from 861c5a1's writer, expectations unchanged: b-fixed, b-ticking <- `error-summary-first-pass` (b-fixed-0-head; b-ticking-0-head identical bar timestamps), d-ticking-not_found <- `error-summary-followup-not-found-retry`; both cases added to `tests/test_legacy_runs.py` (outcome B). initial-fixed, initial-ticking: the legacy `run_query` writer is gone; its 1.1 successor is pinned by the property (initial rows). `as_main_wrote` stays (legacy rows). Not pinned, as before: bare `execute-plan --output F [--organize]`.
- Open: `compact_error_diagnosis` writes `diagnosis/` inside the run directory with plain writes (`write_text`, `shutil.copyfile`, `open('x')`, `diagnosis_stream` appends), outside the 1.1 name grammar and the helper; the property flows mock `diagnose_failure`, so the guard does not see it (S5 / manager).
- Review mutations (Codex S3 review), each passed the previous test and fails now: follow-up clock restarted per attempt (1.1 c/d-ticking rows, legacy matrix row check); reader preparation cleared with records kept (P3); attempt 2's final material switch suppressed (P4: c-fixed / c-ticking / d-ticking-not_found stay `F1`); planner report `{"status":"passed"}` (P2); summary written as plain `~foo` + `os.replace` (Bypass).
- `save_checkpoint`'s atomic replace gives `planner.report.json` a new file identity per checkpoint, so an external hard link to it keeps the old content; no product code or test hard-links it (no `os.link` / `hardlink_to` in the repo).
- Evidence: full suite offline (see commit).

## 2026-12-24 Agent 2 quote matching ignores whitespace-run differences

- Failure: live hosted probe 3 (Q6 batch 1, dispositions wire): structure valid (60/60 dispositions, 4 findings, 5 absence notes), 10 of 11 quotes exact; one failed "Quote is not an exact substring" because the source had `\n` where the quote had `\n\n` (unit T60_0).
- `validate_extraction` now locates quotes with `agent2_evidence.quote_positions`: the quote's words (split on whitespace) must appear in order with exactly the same characters, each whitespace run matching any non-empty whitespace run; leading/trailing whitespace ignored. The stored span `quote` is the source slice `text[start:end]`, never the model's text, so the later `original[start:end] == quote` check in `agent2_workflow` holds. Changed, dropped or reordered characters and a joined word (`a b` vs `ab`) still fail; overlapping matches are all kept. Prompt and contract unchanged (it still asks for exact substrings): saved dirs stay compatible and keep their cached spans. A previously valid quote can gain spans where the same words recur with other whitespace (`a a` in `a a\na`: `(0,3)` before, `(0,3)` + `(2,5)` now), by the keep-every-match rule; on synthetic highly repetitive text this can push a card past synthesis capacity (`CapacityError`, not seen on real data).
- Evidence: offline tests in `tests/test_agent2_phases123.py`. No live call. Docs: [Agent 2](docs/AGENT2_COMPLETE_EVIDENCE.md).

## 2026-12-24 Agent 2 hosted extraction dispositions wire

- Failure: live hosted probe (Q6 batch 1, 60 units, `main` 93c18d0): valid JSON, all keys real unit IDs, but `validate_extraction` failed "dispositions must cover exactly this batch once": every unit in `accounts` and 11 again in `irrelevant`. Three disjoint maps cannot be made disjoint and complete by the hosted grammar.
- Hosted extraction now replies as `agent2_evidence.ExtractionWire`: one `dispositions` object listing every batch unit ID as a required property (`additionalProperties: false`), value `{status: read | irrelevant | unprocessed, account}`; `findings` / `quotes` / `absent` unchanged. The hosted extract message shows this wire schema and describes `dispositions`. Python decodes it to `Extraction` (`ExtractionWire.decode`) before the unchanged `validate_extraction`; `parsed.json` keeps the decoded `Extraction`, `raw_result.json` the wire text. Capacity output example uses the wire shape in hosted mode.
- Hosted contract `protocol` -> `hosted_batch_schema_strict_json_links_v2`: v1 hosted dirs are refused as incompatible. Ordinary request and contract bytes unchanged (frozen sha256 test). Synthesis wire unchanged: its "cited or `not_used` exactly once" rule spans claim links and is not the same disjoint-maps shape; still enforced by `validate_claims`.
- Evidence: offline tests in `tests/test_agent2_complete_evidence.py` (wire requires every unit once under one status and admits no foreign key or three-map reply; decode maps statuses; hosted call saves decoded `Extraction` + raw wire text). No live call. Open: rerun the Q6 hosted probe (needs maintainer authorization). Docs: [Agent 2](docs/AGENT2_COMPLETE_EVIDENCE.md).

## 2026-12-24 run-query, execute-plan and organize-evidence write run layout 1.1 (R2 slice S2b)

- `agent1_workflow.run_query` writes one `run_layout.RunDirectory` (decision Q1 M1: `summary.json` is the 1.1 run manifest): `--output-dir` must be new or empty. Phases `begin_run` (binding files `research_clarification` / `human_confirmed_context` sealed before the first commit, so a diagnosis and the first commit name them), planner (calls `planner_call_*` sealed, planner report checkpointed as `working`, sealed by the phase-end commit), `execute_run` (execution.json checkpointed, its end commits the base execution and the source-only pair, also when incomplete), `organize_run` (organizer attempt commits its own pair, S2a). A hard stop leaves the last commit effective.
- Errors: `_diagnose` commits `workflow_error` / blocked status, `original_error` and the diagnosis link with the run's last committed manifest; `compact_error_diagnosis` reads the run's files from the manifest (1.1: working else files; legacy: fixed names) and writes `diagnosis/` with run-relative links.
- CLI: `organize-evidence --run DIR` = new organizer attempt (a legacy run is refused with the in-place form in the message); `execute-plan --plan P --run DIR [--organize]` = new 1.1 run. Bare-file forms `organize-evidence --execution F --output F` and `execute-plan --output F [--organize]` keep the legacy in-place format (decision Q2 b). Legacy-run conversion is S4 (Q3 a).
- `stage_artifacts.save_summary` deleted (no product writer of the legacy summary is left); tests build legacy summaries with `tests/legacy_summary.write_legacy_summary` (validated by `load_summary`) or the S0 fixtures (`tests/test_legacy_runs.materialize`). Legacy reading unchanged.
- `tests/test_interrupt_matrix.py`: rows of writers still in product kept, setup seeded from S0 fixtures instead of `run_query` (a-fixed, a-ticking <- `error-summary-base`; c-fixed, c-ticking <- `summary-followup-complete`; d-fixed, d-ticking <- `error-summary-followup`; d-ticking-timeout <- `error-summary-followup-timeout-retry`; a ticking row reuses the fixed-clock seed, the clock acts only on the legacy writer's follow-up), expectations unchanged. Dropped (no S0 seed for their setup state): initial-fixed, initial-ticking (legacy `run_query` writer gone; 1.1 hard stops in `tests/test_agent1_workflow.py`), b-fixed, b-ticking (no seed with a completed first pass and no follow-up execution), d-ticking-not_found (no not_found seed): the live legacy writers `organize-evidence --execution` and `finish_followup` lost these 19 hard-stop pins (S3 input).
- Review fixes: `execute-plan --run` trims the saved Plan's `original_question` at entry (as the planner trims its own), so manifest, sealed `plan.json` and execution agree and Agent 2 loads the run (reader unchanged). Without `--organize` the manifest ends `completed` (the execution report's own status, as bare `execute-plan` records; new 1.1 `ManifestStatus` value), never `running`. The organizer attempt's commits carry the run's `elapsed_seconds` (`organize_execution(run, client, run_started=...)`): nothing is committed after its final commit (R2 §3.1 step 5), so a later write failure cannot turn a committed success into `workflow_error`. `resume_organization` follows `resumed_from` to the attempt that ran the first pass, so a resumed attempt interrupted again can be resumed. `docs/ARCHITECTURE.md` still describes the matrix as driven through `_run_query` (S5 owns docs).
- `tests/test_stage_artifacts.py`: `run_query` tests assert the 1.1 manifest; relative-output, junction and link-alias tests cover 1.1 runs and legacy runs (bare-file writer, S0 fixture).
- Evidence: full suite offline (see commit). `outputs/` census (Agent2MaterialReader over every saved `summary.json` with a question, live-run directories excluded): 95 ok / 21 fail on `main` and on this branch, per-file outcome, record count and record-id digest identical (116 files).

## 2026-12-24 Agent 2 hosted structured output (batch-keyed wire schema)

- Failure: live Q6 extraction in `ordinary_json` dropped one `}` -> JSONDecodeError, run halted. Manually run probe (same request, hosted `response_format` with the plain `Extraction` schema, thinking on): schema-valid JSON in 594 s, but `validate_extraction` failed because finding `quotes` used invented keys instead of batch unit IDs.
- `NimAgent2Adapter(output_mode=...)`: default `HOSTED_JSON_SCHEMA` (`agent2` role default), `ORDINARY_JSON` kept runnable for the ablation. Hosted requests carry `response_format` `json_schema` `agent2_<stage>` = `agent2_nim.wire_schema`: unit-keyed `accounts` / `irrelevant` / `unprocessed` / `quotes` and node-keyed `not_used` / `evidence_requests` references list exactly the batch IDs with `additionalProperties: false`, and `link_id` is an enum of the batch's `citation_links`. No `propertyNames` / `not`. Local validation unchanged and still runs.
- `stream_nim_completion` gains `output_mode` (per-call override, recorded in `model_role`) and `schema_name`; organizer requests byte-identical. The schema is part of `request.json`, the capacity count and the dir identity; `raw_result.json` records the sent `response_format`. The contract's `protocol` and `model_role.output_mode` differ by mode -> hosted and ordinary runs never share a dir. Ordinary request and contract bytes equal the previous ones, so earlier ordinary dirs resume only with `output_mode=ORDINARY_JSON`.
- Evidence: offline tests in `tests/test_agent2_complete_evidence.py` check four things: the wire schema excludes a foreign key; a hosted request sends and records `response_format`; ordinary mode sends none and matches frozen pre-change sha256s; mode is part of dir identity. No live call. Open: a live hosted run on Q6 (needs maintainer authorization). Docs: [Agent 2](docs/AGENT2_COMPLETE_EVIDENCE.md), [model configuration](docs/MODEL_CONFIGURATION.md).

## 2026-12-24 Agent 1 stage 4 offline acceptance

Added 17 saved-artifact cases in `tests/test_expert_acceptance.py` covering Q1-Q5, alternate inputs, partial collection, conflicting citations and condition provenance. [Acceptance criteria](docs/ACCEPTANCE_CRITERIA.md) separates offline checks from authorized live runs and biomedical review. No runtime or scoring changes.

## 2026-12-24 Agent 1 stage 4 historical Q1-Q5 acceptance

Offline replay at `efa8091` of the five November 2026 workflow summaries used for the December 2 biomedical review. All five loaded through `Agent2MaterialReader(summary_path).select()`. Counts below describe those saved runs only. Replaying them checks the reader and available derivations. Fresh retrieval, live Planner and Organizer behavior, and scientific review remain unverified.

| Case | Saved materials | Finding and limit |
|---|---:|---|
| Q1 | 10 | Discovery returned 10 of 7,656 associations. These cannot establish a complete list of therapeutic targets. |
| Q2 | 173 | Discovery returned 10 of 7,656 associations and the ChEMBL collection returned 20 of 126 records. Drug links alone cannot establish efficacy for the queried indication. |
| Q3 | 1 | The saved source scores cover the parent gene CLDN18. Isoform identity resolution alone cannot support a CLDN18.2 study-type breakdown. |
| Q4 | 20 | `selection_audits` rechecked 40 values for 10 candidates. The original score > 0.7 AND pocket flag yielded 0 included, 10 excluded, 0 unknown. Discovery covered only 10 of 7,656. |
| Q5 | 12 | The run stratified source evidence layers. It lacks the per-study classifications needed to compare research-type distributions. |

## 2026-12-24 Agent 1 stage 3 selection provenance and research comparisons

- Numeric target filters distinguish strict and inclusive lower bounds. Existing scores, weights, ranking rules and defaults are unchanged.
- Each successful filter and rank step saves `selection_audit`. Covered conditions carry `requirement_predicate` on the finding for the first applying step, with question or clarification origin. The selection audit records predicate outcomes, missing values, tie decisions and source locations. The preparation ledger checks saved results against a recomputation and reads cited values from raw responses. Agent 2 receives scoped rows with their original execution pointers. Older executions without an audit retain their previous delivery shape.
- An explicit `compare_evidence_types` step requests an Organizer comparison of first-pass upstream studies. See `target_comparisons` in the organization report for per-target denominators, evidence types, shared publication IDs and comparability limits. Follow-up material is reported separately. Classification remains model interpretation in Agent 1.
- Offline tests use mocked calls. The changed Planner prompt still needs an authorized live check. See [Plan execution](docs/PLAN_TOOL_EXECUTION.md), [organization](docs/EXECUTION_ORGANIZATION.md) and [Agent 2](docs/AGENT2_COMPLETE_EVIDENCE.md).

## 2026-12-23 Agent 2 extraction absence notes

- Failure: the authorized live Agent 2 run on saved Q6 (3014 records) halted at extraction call 1, `findings.1.quotes` too_short: the model reported what the batch lacks for the question as quote-less findings, the contract had no other place for it. Per-unit `accounts` does not fit (unit -> read status; an absence belongs to no unit).
- `Extraction.absent: list[str]` (each non-empty, default empty) + extract instruction: every finding quotes its text; what the units do not contain goes in `absent`, never as a quote-less finding; it describes only this batch. `TextFinding.quotes` (min_length=1) and quote verification unchanged.
- Kept on the extract call row (`calls[i].absent` in `report.json` / `model_calls.json`) for audit; never a finding, span, card, claim or citation, never sent to synthesis (one batch's absence is not the material's; synthesis sees every node and the unprocessed records).
- Reuse: the extraction contract digest changed -> every saved Agent 2 dir is refused as incompatible before any call or write (write a new output dir); old `report.json` files still load.
- Evidence: offline tests in `tests/test_agent2_complete_evidence.py` (absence notes accepted and kept out of evidence, quote-less finding still rejected, pre-absence dirs refused); each fails on the previous code. No live call.
- Old-scheme migration removed (maintainer-approved): `MAIN_SCHEME_BUILDS`, `_main_scheme_hash` and `migrated_from` handling are gone (all its builds predate `Extraction.absent` -> unreachable for real dirs); a code-file-hash dir is refused as incompatible (earlier identity scheme) before any call or write, like any other mismatch; old `report.json` files still load ([AGENT2_COMPLETE_EVIDENCE](docs/AGENT2_COMPLETE_EVIDENCE.md)).

## 2026-12-23 Organizer writes run layout 1.1 (R2 slice S2a)

- `execution_organization.organize_execution(run, client)` (a `run_layout.RunDirectory`): new attempt r on the manifest's base execution `files.execution`; family `organization.<r>.preparation.json`, `.followup.execution.json`, `.followup.preparation.json`, `.supplement.<k>.preparation.json`, `.answer.md` (assessed filters; moved from `run_query` for 1.1) sealed; `organization.<r>.json` (`OrganizationReport` 1.1, bare links, no `material_delivery`) checkpointed as `working.organization`, sealed by the final commit (`files.organization`, `files.answer`, `stages.organization` attempt / groups / elapsed / `followup_status`, run `status`). No `upgrade_organization`, no delivery copy on this path.
- Pair switch (decision Q4 b, R2 text): a run with no committed preparation commits each pair as written (base, then follow-up; no E window); otherwise the pair switches at the attempt's end: final commit, or a caught error (committed, then re-raised); a hard stop leaves the previous attempt's pair. Behaviour change vs legacy: a finished re-organize becomes Agent 2's pair.
- `resume_organization(run, client)`: the 1.1 follow-up retry. The committed working attempt p must have a finished first pass; a new attempt r copies its first-pass report (`resumed_from` p) with the first-pass status recomputed from its groups (p's checkpoint may hold the follow-up's lowered status) and runs the follow-up; p is never written again. Before any commit, p's checkpoint must link the base execution and p's own first-pass preparation, byte-equal to its recompute bar `generated_at` (the checkpoint is a working file: a wrong link committed by a caught error would replace Agent 2's pair). Otherwise refused with "re-organize".
- One organizer core for both layouts: the legacy writer (`organize_execution(execution, client, output_path, execution_path=...)`; the first parameter keeps the name `execution` for keyword callers, a run passed in it selects 1.1), `finish_followup(...)`) keeps today's files, links and write order. Callers: bare-file commands (decision Q2 b), `run_query` until S2b, legacy-run retries (Q3: conversion is S4). Research behaviour unchanged: test runs both layouts on the same mocks and compares reports and file contents.
- `local_material.gap_availability_report(..., directory)`: supplement links resolved against the run directory (1.1), as recorded for legacy.
- Not deleted: `save_organization`'s unversioned branch and `upgrade_organization` are still used by legacy-run retries; `native_material_delivery` is still used by the legacy writer.
- Evidence: full suite offline (see commit); `tests/test_legacy_runs.py` unchanged and passing; new 1.1 tests in `tests/test_execution_organization.py`, `tests/test_automatic_followup.py` (hard stop before / after every write leaves the last completed commit and a loadable Agent 2 view, for initial and re-organize; caught error + resume), `tests/test_evaluated_empty_result.py`, `tests/test_plan_local_material.py`. `outputs/` census per file identical to `main` 0baed1a.

## 2026-12-23 Agent 2 reads pre-contract saved preparations again

- Regression: since 7e92fa0 (collection-level page truncation, filter `input_population`) `Agent2MaterialReader` rejected 6 saved runs whose copy was written by the earlier writer (Q4: `assessed_filters` gained `input_population: not_recorded`; Q6: multi-page expression collections no longer per-call truncated, coverage `partial` -> `collected`). Census over `outputs/**/summary.json` with a question was 89/27 loaded/failed; now 95/21, only those 6 changed.
- Pre-contract marker: `execution_coverage.collection_contract_recorded` = some `manifest.plan_steps[i]` has the `collection` key (current writers save `plan.model_dump()`, null included); execution 1.0 / preparation 0.1 do not separate the writers.
- `prepare_execution(execution, pre_contract=True)` = exact recompute of the earlier writer: `paged_collections` empty (per-call truncation and coverage), `assessed_filters` omits an unrecorded `input_population`. Refused for executions carrying the contract.
- Reader: strict verification first, unchanged; only when it fails on a pre-contract execution, one legacy recompute is verified whole and then served (Plan status computed on it by the same `plan_status`). Otherwise the strict error is raised. Writers, Plan status and current recomputes unchanged.
- Evidence: frozen pre-contract pairs from the pre-contract writer in `tests/fixtures/pre_contract_runs/` (`tests/test_agent2_material.py`: equality, flags, warnings, coverage, tamper and mixed-copy rejection, refusal on contract executions, current re-preparations unchanged).

## 2026-12-23 Execution-native evidence, stage two: pair evidence, ChEMBL on-demand, verified pages in organization

Scope: branch `t3/execution-native-evidence`, commits 37ef9ed..49b7184 plus the handoff commit that wires verified pages into organization. Run layout commits in the same range have their own section below.

- Pair evidence (4bec24f, d38f611, 5071276): Plan operation `retrieve_datasource_evidence` -> Open Targets `disease.evidences` rows for one upstream-verified disease + target, cursor-paged, bounded (default 25) or complete; `evidence_query` per-datasource collections, `relation` `direct` (default, `enableIndirect:false` sent) or `direct_and_indirect`; per-row `relation` `direct` / `indirect` / `undetermined`, indirect never counted as direct. Pagination contradictions fail the collection; fetched pages stay in `partial_result`. Contract: [PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md#pair-evidence-records).
- ChEMBL on-demand (4532a46, bef0b32, 0de928d, 0979dd4, f8c4168): Plan `chembl_query.records` (activities / assays / drug_indications) on `retrieve_target_drugs` + source chembl; one first page per kind, IDs only from returned mechanism / activity pages, indications by parent molecule ID only; a missing ChEMBL target mapping makes no mechanism call and leaves kinds `no_source_ids`. Omitted = mechanisms only (ablation baseline). Contract: [PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md#chembl-on-demand-records), [SOURCE_TOOL_CAPABILITIES](docs/SOURCE_TOOL_CAPABILITIES.md).
- Research-content classification (08e35fc, 7471b44): Organizer proposes study type + evidence types per record, each label citing a native evidence ID + verbatim quote; Python checks traceability only, unsupported labels -> `undetermined`. `query_context.research_classification_contract=None` keeps the legacy organizer (ablation). Labels are model interpretation saved in Agent 1's organization output; `Agent2MaterialReader` never reads organization content, so they do not reach Agent 2 as source facts (trust boundary unchanged, [AGENT2_COMPLETE_EVIDENCE](docs/AGENT2_COMPLETE_EVIDENCE.md)). Delivering them to Agent 2 would need a separate, labelled-as-model-output channel: maintainer decision, not done.
- Verified native pages (1051e7d, 5640212): `execution_coverage.native_pages(execution)` re-derives each pair-evidence / on-demand page from the saved raw call with `plan_execution`'s own checks; step copies are only compared (`EditedCopyError`).
- Handoff (this commit): `execution_organization.prepare_execution` takes those calls' records only from `native_pages`: failed / invalid / `past_end` page -> no record (coverage keeps `source_error` / `partial`), a failed page keeps its validated prefix, bounded pair evidence only `rows_used` rows; `record_id` = native identity field (`activity_id` 0 -> `'0'`, never `molecule_chembl_id`); new `query_context.native_record_identities` (material kind, subject, native IDs; pair evidence requested vs row disease, relation request, relation, basis). `verify_execution_preparation` recomputes and compares records per call, IDs and identities. `Agent2MaterialReader` verifies the key against the recompute and adds `native_identity` to `materials[sid]` and `references[sid]` of those records. Contract: [PLAN_TOOL_EXECUTION](docs/PLAN_TOOL_EXECUTION.md#verified-native-pages-in-organization).
- Tests: `tests/test_on_demand_material.py` drives the formal path (no `_native_rows` patch): complete, bounded, failed, invalid-prefix, relation, ChEMBL IDs incl. 0, page outside requested IDs, transport failure, re-verification edits, and saved layout 1.1 runs read by `Agent2MaterialReader` (traceable raw rows, bounded scope, ChEMBL IDs, saved identity edit rejected). Full suite offline (see commit).
- Limits: no live check of any of this stage (Open Targets evidence endpoint, ChEMBL activity/assay/indication pages, hosted Organizer with classification); all fixtures are mocked. Open Targets queries use the legacy 26.09 endpoint, served until 2027-01-31 only. `select(disease_id=...)` still does not filter per record: an indirect pair-evidence row is labelled by `native_identity.relation`, not excluded. ChEMBL on-demand fetches one page per kind (`truncated` + `next_offset` kept, no further paging). No new CLI, score or source.

## 2026-12-23 Run layout 1.1 core and manifest reader (R2 slice S1)

- New `run_layout.RunDirectory` (create / open / `next_attempt` / `seal` / `ckpt` / `commit`): write-once run files + `summary.json` as the one mutable pointer (decision Q1 = M1: the summary is the manifest). Only working files are replaced: `ckpt` writes the manifest's `working` names or a new name it created since the last commit; every other name on disk or linked (sealed files current or superseded, `summary.json`, orphans) is refused, also after reopen, and `seal` refuses any taken name; taken on disk = the file system's own lookup of the name (`os.path.lexists`), never a spelling comparison. Built only by `create` / `open` (direct construction raises `TypeError`): the directory is resolved to an absolute path once, so a later `chdir` never retargets the run, and the baseline is the manifest on disk. `commit` gates the manifest, keeps run id + question and the highest organizer attempt recorded (`stages.organization.attempt` or an `organization.<r>` link), refuses effective names not yet on disk and working names that are taken; the committed manifest is held and handed out as copies. `next_attempt` counts orphan `organization.<r>*` files plus that record, so an attempt number is never reused. All writes go through `run_records.write_text`.
- `stage_artifacts`: `RunManifest` 1.1 (`files`, `material` pair, `working`; every link a run file name `run_file_name`: lowercase `[a-z0-9]` start, `[a-z0-9._-]`, `.json` / `.md` suffix, no reserved device stem -> one name = one directory entry, so no Windows alias (case variant, trailing dot / space, 8.3 short name like `EXECUT~1.JSO`, stream) can be linked or written; admits every R2 layout name; working disjoint from effective files, no link to `summary.json`, explicit null = no pair) and `OrganizationReport` 1.1 (no `material_delivery`, bare provenance links incl. a present `resumed_from`, `followup.failed_supplements` a list of objects, `source_execution_file` required). The old models are renamed `LegacyRunSummary` / `LegacyOrganizationReport`, with unchanged rules. A linked preparation file must hold a JSON object in both layouts: only a missing link is a source-only partial (a linked `null` used to read as `material_unavailable`, now raises `ValueError`; no saved file under `outputs/` is affected).
- `load_linked_run` dispatches on `schema_version`: '1.1' goes to `_load_manifest_run` (pair = `material`, every named file must exist, `working` never read, organization loaded only to check run binding); anything else goes to `_load_legacy_run` (the previous body; the execution binding check is now shared as `_check_execution_binding`).
- Agent 2: on a 1.1 run the view's `material_delivery` is `execution_organization.material_delivery_metadata(...)` of the manifest's pair, with the same keys as a legacy view. `native_material_delivery` now builds its pointers and scope with that function and writes the same bytes as before.
- No writer switched yet (S2a/S2b): `run_query`, `organize_execution`, `finish_followup` and the CLI still write the legacy layout, so the only writer change is the renamed model names in `agent1_workflow` / `execution_organization`. Nothing deleted.
- Evidence: full suite offline (see commit), new `tests/test_run_layout.py`, plus 1.1 cases in `tests/test_stage_artifacts.py` / `tests/test_agent2_material.py`; `tests/test_legacy_runs.py` unchanged and passing. `outputs/` census per file identical to `main` (see commit).

## 2026-12-21 Plan collection contract and completion ledger (stage one)

- Review: reject pages exceeding the native total. Zero and false satisfy field presence. Mixed complete and limit-reached collections satisfy bounded coverage. Fixed windows report the actual limit and flag unsupported requests.
- Plan: `ResearchPlanStepV2.collection` (bounded / complete / exact, limit, required_fields) and `PlannedEntityV2.requested_level` (gene / isoform / variant); `runtime_contract_prompt` renders per-binding capabilities from `operation_registry.collection_capability`.
- Execution: `discover_targets` pages Open Targets associatedTargets by `pageIndex` (default first 10; `complete` = to the native count). Any page failure, network included, marks the collection `failed` with fetched pages in `partial_result`. Page calls take truncation from their collection, so a complete multi-page collection is not reported truncated.
- Filter / rank / stratify save `input_population` (complete native collection vs retrieved subset); `filter_assessment` widens its scope statement only for a complete population.
- `plan_material_status` rows add `collection_contract`, `collection_state`, `field_states`, `entity_scopes` and `completion` met/not_met with reasons; analysis steps get `source=None` rows. Parent-gene records never satisfy isoform/variant, even with a verified UniProt isoform binding.
- `required_fields` and follow-up candidates come from Plan `collection.required_fields` or the binding default (`plan_required_fields`); requirement basis strings are now `Plan_collection_required_fields` / `registered_binding_default` (a non-executable binding states none). `followup.plan_gaps` records unmet reasons and whether an exact lookup was dispatched.
- Question checks: all/every -> `collection_scope` covered only with declared `complete`; isoform/variant -> `molecular_level` violated until a target declares `requested_level`.
- Planner prompt bytes changed (runtime contract + schema); golden fixture regenerated offline. Not live-checked: a maintainer-authorized live planner run is still required (`tests/test_planner_prompt_golden.py`).
- Limits: Open Targets `pageIndex` = page number is assumed (not verified against the live API; duplicate / short-page checks turn a wrong assumption into an error, not silent loss). Text searches and drug lists stay first-page only (`complete` unsupported). Only one exact field lookup exists (`europe_pmc` `/abstractText`).

## 2026-12-20 Organizer wire schema without `propertyNames`

Hosted NIM rejected every organizer call since `bf5c25c` with `Grammar error: Unimplemented keys: ["propertyNames"]` (2026-12-17 Q6 packets, 2026-12-20 `outputs/arch-quick-fixes-live/q3`). The message comes from llguidance's JSON-schema compiler (`parser/src/json/schema.rs`, `IMPLEMENTED` list, main as of 2026-12-08): `propertyNames` and `not` are unimplemented and rejected; `$defs` are compiled only when a `$ref` reaches them. Every other keyword the wire sends (`type`, `properties`, `additionalProperties`, `required`, `minProperties`, `items`, `minItems`, `enum`, `const`, `anyOf`, `$ref`, `minLength`; annotations `title`, `description`, `default`) is implemented and appeared in the 2026-11-29 hosted success.

Change (`organizer_wire.py`): each selection object (`ClaimReferenceSet`, `GapReferenceSet`, `CoverageReferenceSet`, `NativeReferenceSet`, `ContentTypeSet`) now constrains only its shape on the wire (values `const: true`, `minProperties`). Its key domain is a plain enum def named by `KEY_DOMAINS` (`ClaimKey`, `GapKey`, ...) and by the set's `description`; no grammar keyword references it. `decode_selected_references` enforces the domain and names the offending keys (`Invalid finite selection: <Set> keys outside <Key>: [...]`) -> `invalid_response` in `nim_inference`, `failed` in source verification. `NativeEvidenceId`/`GapEvidenceId` (could carry `allOf`+`not`) no longer go on the wire. Model output format and decoded result are unchanged.

Live check (one authorized call, `outputs/organizer-wire-live/`, copy of `q3_basic_records_network_live_20261129` execution, 1 group, no follow-up network): HTTP 200, `finish_reason` stop, schema accepted. Response used evidence ID `E2` as a `content_types` key -> `invalid_response`, organization `incomplete`; `stage_artifacts.load_organization` loads it. The grammar used to forbid that key; Python enforcement now catches it, but the run does not validate. Follow-up (manager-approved): small fixed vocabularies are grammar-enumerated again: `ContentTypeSet` (4 keys) and `CoverageReferenceSet` (18-63 keys per saved Q6 group) list each allowed key under `properties` (`const: true`) with `additionalProperties: false` (`organizer_wire.ENUMERATED_SETS`). Evidence-ID sets (`KEY_DOMAINS`: claims, gaps, native annotations; 53-1699 IDs per saved Q6 group) stay shape-only on the wire. Python checks every set. Wire schema size on saved `q6_repaired_live_20261201_v2` groups: +152 to +827 chars (3-10%); the schema is also embedded in the prompt. Second live call (`outputs/organizer-wire-live-2/`, same setup): 1 request, HTTP 200, `finish_reason` stop, organization `references_validated`, all nine automated checks passed, verification `needs_review`, follow-up `not_needed` (0 network calls); `load_organization` loads it.

## 2026-12-20 Architecture review 2 quick fixes

- Atomic writes: every stage artifact, preparation (initial, follow-up, supplement) and Agent 2 file goes through `run_records.write_text` (exclusively created same-dir temp `~<8 random>` + `os.replace`, bytes as before); a stop mid-write leaves the previous file whole, a sibling file is never touched, the temp is opened by extended-length path so any target a plain write could open stays writable (Windows MAX_PATH, short names included), and concurrent writers of one path each publish whole JSON. The interrupt flows count a write when its target holds the new content.
- Organizer input deterministic: `local_material.model_records` projected record fields in set order, so `model_inputs` bytes followed `PYTHONHASHSEED`; fields now keep the source record's order. New runs' organizer request bytes differ from saved runs'; the Agent 2 reader's recompute never compares `model_inputs`, so saved runs read as before.
- Agent 2 output-dir identity = digest of the verified view + run context it reads, question, scope, model contract and the extraction/synthesis requests as sent (instruction text, schema, subject catalog, identities, question context); hashes of 8 code files and of source file bytes dropped ([AGENT2_COMPLETE_EVIDENCE](docs/AGENT2_COMPLETE_EVIDENCE.md)). Dirs written under the code-file-hash scheme by a build in `agent2_workflow.MAIN_SCHEME_BUILDS` (main 861c5a1..4e59f1c) resume when that build would have resumed them: the manifest is rewritten with `migrated_from`, cards are reused after the usual card and quote checks, missing cards are extracted again; saved `request.json` logs are not read. Equal hashes mean reusable extraction work only, not identical synthesis: modules outside the 8 files also shape synthesis input (`local_material.plan_status`: a31bbc3 vs 4e59f1c give 3 vs 4 Plan rows under one hash), as under that scheme on `main`; synthesis and context cards are rebuilt every run. Dirs of any other build are refused before any write or model call, as under that scheme. A present but malformed `manifest.json` (`{}`, `null`, a list, no text `input_hash`, non-text `migrated_from`) is refused before any write or model call, never overwritten as absent. `run_records.write_text` removes its temp also when closing the `mkstemp` descriptor fails. If `main` changes one of the 8 hashed files before this branch lands, that build joins the table only after its requests are checked equal. Verified isoform subjects are sorted, so Agent 2 prompts no longer follow `PYTHONHASHSEED`.
- `agent.py` imports each command's modules in its handler: legacy generations (LangChain, agent1/agent2, v1 planners) load only when their command runs (maintainer decision: keep all commands, lazy imports).

Evidence: full suite offline 1018 passed on the first four fixes before merging `main` 78bfc52, 1046 passed after the merge and the review fixes, 1051 after review round 4 (before merging `main` 4e59f1c), 1075 after the 8a5c139 re-review fixes; cross-seed preparation digests equal for all 241 saved executions (seeds 0/1) and the fixture (0-5); Agent 2 view digests equal across seeds 0-2 on 24 saved runs; `outputs/` load census (loaded/failed, excluding `outputs/arch-quick-fixes-live`) equal to `main` before and after: summary 95/21, execution 244/1, organization 258/0, Agent 2 report 48/0; the live dir adds one loaded summary, execution and organization. Live check (one hosted organizer call, saved execution of `q3_basic_records_network_live_20261129` copied to `outputs/arch-quick-fixes-live/q3`): rejected by the service (`propertyNames`; since fixed on `main`, section "Organizer wire schema without `propertyNames`"); the organization still saves as `1.0`, loads, and the Agent 2 reader loads the run.

## 2026-12-20 Architecture review 2 (at 861c5a1)

Whole-project review after G4 landed (typed stage artifacts; content hashes removed, integrity = run binding + recompute); local agent notes, not tracked. Findings fixed above: non-atomic artifact writes, hash-seed-dependent organizer input, Agent 2 dir identity hashing code files, eager legacy imports in the CLI. Open, for the maintainer: derived data in three homes (summary/organization/preparation) and the pair rule that chooses between them; the interrupt matrix as a frozen 6206aad oracle; one model serving two artifact versions; v1 code on the current import path (G1); status/architecture doc drift.

## 2026-12-20 Typed stage artifacts and the linked-run handoff (G4)

`stage_artifacts.py` (imports only `run_records`) owns per artifact the Pydantic model, `load_*`/`save_*` and the version gate: `ExecutionReport` (`1.0`, unchanged), `OrganizationReport`, `RunSummary`, `Agent2Report` (new `1.0`; unversioned files = prior version `0`, read through explicit identity adapters; a summary without `run_id` is rejected). Writers keep building JSON documents and save through the gate (validated, written unchanged); `prepare_execution` delegates its version check to `check_execution`; `same_json` moved to `run_records`. `load_linked_run(summary)` is the documented Agent 1 -> Agent 2 entry: run ids, question and question context are checked and the (execution, preparation) pair is picked by 6206aad's rule; `Agent2MaterialReader` builds on it and keeps its recompute-based native-value check. Integrity within a run = run/question binding + that recompute of the preparation from its execution. Contract: [ARCHITECTURE](docs/ARCHITECTURE.md#stage-artifacts-and-the-agent-1---agent-2-handoff).

Behaviour changes: new `summary.json`, `organization.json` and Agent 2 `report.json` carry `schema_version` `1.0`; a save that does not match its model fails instead of writing; a material delivery with keys outside `native_material_delivery` is rejected (was: filtered); `organize-evidence` loads the execution through the gate. `stage_artifacts.py` joins the Agent 2 implementation files that guard resume (it defines the linked-run checks and the report schema); with the edited `agent2_material.py`/`agent2_workflow.py`, earlier Agent 2 output directories refuse resume (`incompatible ...`), the expected guard.

Evidence (offline, every saved summary/execution/organization/Agent 2 report under `outputs/`, classified by content): load results before (summary: `Agent2MaterialReader`; execution: `prepare_execution`; organization, Agent 2 report: JSON object) vs after (gate + `same_json(document(), raw)` + `load_linked_run` + `Agent2MaterialReader`; execution + `prepare_execution`): summary 95 loaded / 21 failed, execution 244 / 1, organization 258 / 0, Agent 2 report 48 / 0, identical, 0 regressions. The never-loading files now fail clearly: 19 summaries without `run_id` -> `ArtifactVersionError` (was `KeyError`); 1 execution (2026-11-08 writer) with successful calls lacking `source_url` -> load error naming the call (was `KeyError` in `prepare_execution`); 2 summaries keep their existing integrity errors. Tests: `tests/test_stage_artifacts.py` round-trips real writer output for running, complete, source-only, failed (original error kept, interrupted organization `running`) and follow-up runs, prior/unsupported versions and linked-run mismatches; `tests/test_import_layers.py` checks `stage_artifacts` imports only leaf utilities.

Codex review rounds (findings 1-27), what holds now: only an absent `schema_version` is unversioned (explicit `null` rejected); current summary/organization keys and stage entries hold no `null` except organization `source_execution_file` and delivery `execution_file` (organized without a saved execution path); unversioned summaries load without `question` and delivery step ids/scope (main's shape), other prior shapes fail with a version-explained `ArtifactVersionError`; every saved delivery and every embedded clarification/confirmation `run_id` and question is checked; the summary question is compared as the planner plans it (`str.strip()`), so a padded question loads as on 6206aad (finding 28). The summary path is resolved as 6206aad did; linked paths are anchored on the directory of the artifact that names them, never the process cwd or `realpath`, and the Organizer records `prepared_input_file` absolute, so a run written with a relative output path or through a junction loads from any cwd. A `finish_followup` retry on a checkpoint saved by main calls `upgrade_organization` once, before any write: an unversioned report that validates as `1.0` becomes current, any other stays legacy for the retry (written unversioned, as main). Pair selection is 6206aad's `Agent2MaterialReader` rule (summary `material_delivery`, else the organization's; its `execution_file`, else the summary base; its `preparation_file`, else `prepared_input_file`), redesigned at the fourth fix to pair selection; earlier selection code (follow-up base inference, append-only extension check, delivery pairing checks) is removed. Per-file content binding is removed (manager decision, findings 23-24): files are rewritten in place before the artifact that links them is re-saved, so any recorded content check rejected normal mid-retry states 6206aad read. Writers save in main's order; a failed diagnosis rewrite of `summary.json` is best effort again (`OSError` keeps the saved status, finding 25). `1.0` stays the current version: no file written by the interim content-binding code exists under `outputs/`.

Evidence: `tests/test_interrupt_matrix.py`, flows initial run; first-Organizer-call error + `organize-evidence` in place; `execute_followups` error after save 3 + `finish_followup`; in-place re-organization of a finished follow-up run; caught error after save 5 + `finish_followup` (also with the same PMID timeout or not-found on both attempts) x fixed/ticking follow-up clock x hard stop after each file write = 122 states, driven through the real `agent1_workflow._run_query` with mocked planner, executor, Organizer and tools, each loaded from HEAD-written and 6206aad-shaped files. Expected outcomes are 6206aad's reader on states written by 6206aad's own writer; the same reader on HEAD-written states and HEAD's reader give the same outcome in every cell. Census: identical counts, 0 regressions.

## 2026-12-19 Evidence-stage import cycle removed (G5)

The Agent 1 evidence stage had one import cycle of 6 modules (`evidence_preparation`, `evidence_selection`, `execution_coverage`, `local_material`, `automatic_followup`, `filter_assessment`) held by function-local imports (64 repo-wide). Now: no repository import cycle, function-local repo imports 15 (none in the evidence stage; the rest are lazy CLI/Agent 2/inference loads). Layers and the enforcing test: `docs/ARCHITECTURE.md` module map, `tests/test_import_layers.py`.

Moves (no behaviour change): shared models, `resolve_json_pointer`, `parse_organized_group_json`, record inventories (`_inventory`/`_scalar_counts` -> `record_field_inventory`/`record_scalar_counts`) and `field_value_state` -> `evidence_models.py`; `assemble_organizer_selection` (from `evidence_selection`) and `run_prepared_group` (from the script `run_nim_evidence.py`, which keeps `main`) -> `evidence_organizer.py`; `planned_candidates` -> `automatic_followup.py`; `read`/`save`/`digest`/`redact`/`error_record`/`HEADERS` -> `run_records.py` (`diagnosis_stream.py` keeps the diagnosis subprocess); `compact_error_diagnosis._parse_proposal` -> `strict_json.parse_json_object`. No compatibility re-exports were added; a moved name stays reachable from an old module only where that module imports it for its own use (e.g. `local_material.planned_candidates`). Tracked callers and docs cite the new home; tests now patch `evidence_organizer.stream_nim_completion`. Import guard review fixes: scan covers root packages (`tools/`), relative, self and literal dynamic imports; module-scope conditional imports count as module-level; `TYPE_CHECKING` imports are excluded from the runtime-cycle check only. Transport retry layers untouched.

Agent 2 implementation hashes list `strict_json.py` instead of `compact_error_diagnosis.py` (Agent 2 used only the parser from it); this and the edited `agent2_workflow.py`/`agent2_nim.py`/`agent2_material.py` change the fingerprint, so earlier Agent 2 output directories refuse resume (`incompatible ...`), the intended version guard.

Evidence: offline replay over all saved `outputs/` (776 files, 3219 products: per-group `selection_input`, `required_fields`, `wire_coverage`, `basic_record_inventory`, `prepare_execution`, `verify_evidence_result`, `gap_availability_report`, `verify_execution_preparation`), before vs after with `PYTHONHASHSEED=0`: 0 differences, same 38 recorded exceptions. Without a fixed seed, `prepare_execution` model-input bytes differ between two runs of the same code: `evidence_packet` native-layout field order follows string-set iteration (pre-existing, unchanged here).

## 2026-12-19 One operation registry (G2)

`operation_registry.py` is the one home of the plan-operation vocabulary metadata: canonical names, reviewed aliases, semantics, contracts (moved verbatim from `planner_acceptance.py`), executable source bindings + executor handler ids (was `execution_capabilities` RESOLVE/PAIR/TRIAL/LITERATURE/SOURCES), planner groups and compact-boundary flags (was `natural_language_planner.OPERATION_GROUPS`/`COMPACT_BOUNDARY_OPERATIONS`), `RANKING_METRICS` (was `METRICS`), filter fields (was `target_evidence_inventory`), the `association_score` metric alias, each operation's repair area and `METRIC_REQUIREMENTS` (was `operation_rules._METRIC_REQUIREMENTS`). The three metric tables stay separate rules. Derived from it: runtime validation sets, executor dispatch, planner catalogs, the runtime-contract field lists (rendered from `NUMERIC_FILTER_FIELDS`/`RANKING_METRICS`), `build_repair_scope` step selection (registered `repair_area`; the name-prefix rule applies only to unregistered names: `proposed_new_operation` or an unnormalized seeded `initial_plan`) and the Europe PMC abstract contract in `local_material` (`operations_with_source('europe_pmc')`). Not derived: operation-specific behaviour still names operations in code (executor branches inside shared handler functions, `runtime_findings` checks, runtime-contract prose, `local_material` field selections). The registry imports none of its consumers; `execution_capabilities`, `operation_rules`, `plan_requirements`, `plan_execution`, `target_evidence_inventory`, `compact_error_diagnosis` no longer import `planner_acceptance`, which keeps only the hidden rubric. Planners still import it for rubric evaluation.

`PlanExecutor._execute_step` dispatches through `HANDLERS` (7 handler ids -> 6 step functions; `exact_pair` and `discover_targets` share `_disease_target_association`) instead of set-membership branches; per-handler bodies are unchanged code motion. Behaviour change: an operation without a handler now raises `operation has no executable binding` before candidate lookup or any source call; before, it fell through to text search. No accepted plan reached that path (preflight `runtime_findings` already rejects it; the 4 non-registry steps in 162 saved execution reports are `automatic_followup` PMID lookups, which do not go through `_execute_step`).

Evidence: `tests/test_planner_prompt_golden.py` pins SHA256 of 28 planner prompts (full/grouped catalog, runtime contract, metric catalog, repair catalog, dependency repair, and every system/user message of full, grouped, execution-mode and full-rewrite runs through the real Direct agents) captured before the change; byte-identical after. `tests/test_operation_registry.py`: purity, no rubric import, alias uniqueness, executable subset, handler ids used == `HANDLERS` keys and the one shared function, every (operation, source) binding runs its own expected first call or result on one fixed input scenario (swapping a handler in memory fails it: `discover_targets_per_disease` -> `resolve`, `rank_targets` -> `text_search`, `HANDLERS['target_inventory']` -> text search, each tried), registered repair areas, rejection before retrieval, distinct metric rules, diagnosis `O:`/`C:` excerpts resolve in `operation_registry.py` with hash and lines. Diagnosis materials now quote `operation_registry.py` (path and SHA256 differ from older runs; excerpt text identical). Consequence: an Agent 2 output directory written before this change refuses resume (the diagnosis-source hash is part of its version guard); rerun into a new directory.

## 2026-12-19 Batch few-shot comparison retired

Maintainer decision (G1 inventory group A6): `compare_few_shot.py`, its two CLI-guard tests and its README section are removed. Single runs keep `PLANNER_FEW_SHOT_MODE=off|synthetic_v1` and `planner_examples.py`; only the paired batch comparison (alternating modes, development cases, timeout stop) is gone. Saved comparison reports under `outputs/plans/` remain as plain JSON; no loader read them.

## 2026-12-19 Hosted NIM model roles bound explicitly (offline)

`model_roles.py` holds every hosted NIM role (`planner`, `organizer`, `agent2`, `semantic_checker`, `diagnoser`): model, endpoint, generation parameters, output mode, max attempts, SDK timeout and retries. `stream_nim_completion(client, role, messages, response_schema=None)` takes the role by name instead of choosing planner vs organizer by `response_schema is None`; role and schema must agree. Agent 2 has its own entry (same values as the planner today), so a planner model change no longer moves Agent 2; the retained semantic checker likewise. `model_roles.nim_client` replaces the five OpenAI constructions (`agent.py` x2, `run_nim_evidence.main`, `NimAgent2Adapter`, `diagnosis_stream.worker`, which hard-coded the URL while `compact_error_diagnosis` recorded its own copy). The LangChain `model_factory` path is untouched.

Evidence (offline, mock clients, `PYTHONHASHSEED=0`, fixture clocks normalized): for each role the mock-sent request, the saved request files (Agent 2 `request.json`/`capacity.json`/`client_invocation.json` raw SHA256, diagnosis `request.json` SHA256), client constructor arguments at all five sites and request counts under a service 503 (organizer 2, others 1) are byte-identical before and after. Saved results differ only by the added `model_role` record (name, output mode, max attempts, SDK retries, timeout; in stream results, diagnosis `manifest.json`, Agent 2 model contract) and by the diagnosis `runner_sha256`, since the runner source changed. Readers of saved runs are unchanged and use key lookups, so older results without `model_role` still load. Agent 2 output directories made before 2026-12-19 refuse resume as `incompatible`, as after any `agent2_nim.py` edit (its source hash is in the manifest fingerprint). Contract note: SDK retries are now forced to 0 for every role on an injected client with nonzero `max_retries`; newly affected are planner and semantic checker (organizer and Agent 2 already did this); production clients were already built with 0.

## 2026-12-19 Nemotron tokenizer as a declared dependency

`tokenizers==0.23.3` is in `requirements.txt`; `python agent.py setup-tokenizer` (`nemotron_tokenizer.py`) downloads `tokenizer.json` from the commit-pinned Hugging Face URL into the git-ignored `model_assets/nemotron_tokenizer/` and refuses it on SHA256 mismatch. `NimAgent2Adapter` no longer loads an unpacked wheel from `tmp/clarified_tokenizer_wheel` via `sys.path`. Contract change (manager decision 2026-12-19): with no injected counter, a missing package, missing file or hash mismatch fails at adapter construction naming the setup command, instead of an incomplete run with every batch `capacity_blocked`. An injected counter that returns no estimate still reports capacity `unknown` and stops. Counter basis string and token counts are unchanged (same pinned file), so the Agent 2 model contract is unchanged. One live download was run to prove the command (SHA256 matched, 17 077 484 B); tests stay offline.

## 2026-12-18 Agent2 inputs recomputed from the execution (offline)

`Agent2MaterialReader` now reads only `prepare_execution(execution)` and requires the saved preparation (the cited copy, compared as raw JSON before Pydantic coercion) to equal that recompute on every field Agent 2 reads; this replaces its per-field checks and the reader's `verify_execution_preparation` call. Closes four gaps where a saved-preparation edit reached synthesis: source collection counts / truncation / warnings, group `target_id` / `disease_id` (erased filter exclusion), an omitted `executed_filters` (erased exclusion) and `execution_calls` when the delivery has no basic-record index (hid a Plan step). Omitted keys pass only when the recompute is empty. `verify_execution_preparation` compares `native_target_scopes`, `executed_filters` and `execution_coverage` even when the key is omitted (missing = empty), like `assessed_filters`. Reader cost: recompute takes at most 1.9 s per run (3016 records).

Impact on saved runs (read-only over local `outputs/`, 72 runs with a preparation): 70 of 71 previously readable runs give identical `select()` views. One run is newly rejected: `gtc_human_confirmed_q2_20261109/q2_initial`. Its saved preparation omits `native_target_scopes`, though the execution yields 163 bindings, so Agent 2 had been seeing those records as target-unbound. Rerunning organization on that execution would make it readable again. Agent 2 output directories made before this change refuse reuse (`incompatible`) because the reader's implementation hash changed. Interface: `docs/AGENT2_COMPLETE_EVIDENCE.md` (reader trust boundary).

## 2026-12-18 Agent2 material reader integrity (offline)

`Agent2MaterialReader` consumes derived context only from the verified execution/preparation pair. Assessed filters come from the verified preparation, Plan material status is recomputed with `local_material.plan_status`; `organization.json` copies (`status`, `assessed_filters`, `plan_material_status`) no longer reach Agent 2 and `organization_status` left `material_status`. `verify_execution_preparation` compares type-strictly (`execution_organization.same_json`), checks execution `schema_version`, and requires clarification / human-confirmed context to match the execution; a missing run id is a mismatch. Assessed filters are compared even when the preparation omits them (omitted + nonempty execution assessment = rejected; omitted + empty stays readable); a preparation without the coverage index is rejected before Plan status is recomputed; the delivery forwards only `native_material_delivery` metadata fields. Collection counts/warnings, group targets, omitted `executed_filters` and unindexed `execution_calls` remain unverified (follow-up).

Impact on saved runs (read-only over local `outputs/`, 72 runs with summary + organization + preparation): no run newly rejected (1 already rejected before: missing execution file); assessed filters and Python results unchanged in all 71 readable runs; 61 older runs whose organization file predates `plan_material_status` now receive the recomputed Plan status instead of none. Agent 2 output directories made before this change refuse reuse (`incompatible`) because reader/workflow implementation hashes changed. Interface: `docs/AGENT2_COMPLETE_EVIDENCE.md` (reader trust boundary).

## 2026-12-13 Agent2 phases 1–3 (offline implementation)

Staged Agent2 now separates read-irrelevant, read-without-findings, extracted,
unprocessed, failed and actual record-level citation states. Europe PMC uses
exact native narrative paths, keeping journal titles as metadata. Irrelevance
reasons and unit states survive compatible extraction-card reuse.

Synthesis uses scoped research claims and batched not-used dispositions instead
of long per-node assessments. Python verifies complete batch disposition and
actual citations; Plan/source statuses are Python availability metadata. Derived
citations must select concrete child claims, not all batch dependencies. Scope
checks follow verified native identity/parent-isoform bindings and propagate exact
record-subject pairs, limitations and contrary/qualified uses across levels.
Unknowns remain unconfirmed; kind=unknown cannot override a known catalog identity.
Unconfirmed child interpretations cannot become confirmed support by renaming.

Only offline/socket-blocked fixtures and saved Q2/Q3/Q5/Q6 checks were authorized.
No model/source calls, Agent1 changes, legacy CLI changes, new scoring, source
dispatch or model-parameter changes. The batching algorithm is unchanged;
capacity proxies and cache contracts reflect the new claim representation.
Evidence and scope diff: `outputs/agent2_phases123_20261213/`; current interface:
`docs/AGENT2_COMPLETE_EVIDENCE.md`. Offline contracts do not establish hosted
model compliance or biomedical acceptance.

## 2026-12-13 Agent2 input and response budgeting (offline)

Extraction and synthesis now check an illustrative per-batch JSON response
against max_tokens in addition to the existing input plus reserve check.
Run-local field numbers and original offsets identify text units in text_plan.json.
See docs/AGENT2_COMPLETE_EVIDENCE.md for estimation assumptions.

Socket-blocked tests: 665 passed. Saved Q2–Q6 mock workflows completed
in outputs/agent2_budget_20261213/saved_cases_verified/verification.json.
The independent batch_audit.json checks original spans, per-batch coverage
and mock response lengths. Q6 retained 3,014 records and 2,379 text units.
Mock calls rose from 30 to 49 (20 extraction, 29 synthesis). Longest mock
responses measured 10,955 and 6,318 tokens respectively. The estimates do
not include model reasoning. Hosted limits, real responses and biomedical
quality remain unverified. No external requests or changes to Agent1.

## 2026-12-03 Agent2 complete-evidence staged workflow (offline)

After the coordinator's second review, `Agent2EvidenceWorkflow.run_saved` now
reads all selected saved materials, builds native Python cards and status nodes,
extracts positioned research text in capacity batches, and performs traceable
hierarchical synthesis. One local-original readback round is supported; further
needs remain explicit. EvidenceRequests are proposals only, never dispatched.
Python retains original values, scopes, phase/indication links, units and saved
rankings. All materials retain extraction/synthesis states; failed or oversized
items cannot silently become a complete analysis. DOI/PMID/NCT links do not
merge versions or establish independent study counts.

New analysis entries default to the existing NIM Nemotron550B ordinary-message
JSON path, with strict parsing/reference checks and SDK retries zero. Agent1 and
the legacy Agent2 interpreter/CLI are unchanged. Full serialized request estimates
use the existing frozen tokenizer and 16384 output reserve; 262144 is a conservative
project working bound, not measured hosted capacity. Missing capacity and
non-shrinking hierarchy inputs remain incomplete. Completed-card reuse checks
source/version/question/scope/model/extraction contract and cached content hashes.

Final socket-blocked `pytest tests`: 662 passed (23 new workflow contract cases
plus the prior 639). Saved Q2-Q6 full-material mechanical audits and incremental
before/after/diff are in `outputs/agent2_complete_evidence_20261203/`.
All responses in these audits are mocks: nonempty assessments and source/quote
validation do not establish biomedical consideration, scientific support or
research-answer completeness. No live model/source API was called and Q6 live
testing remains paused. Actual hosted capacity, model extraction/synthesis
quality and research-team standards remain unverified. See
`docs/AGENT2_COMPLETE_EVIDENCE.md` for the current entry and limits.

Full Q6 native role inspection corrected a generic-string extraction mistake:
addresses and bibliographic metadata remain Python-native values, while saved
research narratives (including trial results/limitations/arms/interventions)
enter extraction. Text units fell from 26331 to 2379 without deleting native
fields. Unknown roles stay explicit/unprocessed; this is not relevance filtering.

## 2026-12-03 Agent2 initial implementation after two-stage planning review

The saved initial plan and coordinator's second scope review are recorded in
`docs/AGENT2_INITIAL_PLAN_20261203.md` (section 9). The prototype adds a local
source-checked material reader and a structured model analysis method using the
existing Agent2 model factory. It is not only a reader. Its execution has been
tested with injected model mocks, not a live LLM. Legacy Agent2 CLI/input behavior
is unchanged; no new CLI or model setting was added.

TargetDrugLinkCard keeps model interpretation separate from Python-supplied
source/derived-result pointers and original workflow status. EvidenceRequest is
a research proposal only, always proposed_not_executed; local candidate presence
does not establish free-text research sufficiency or dispatch Agent1 retrieval.
Unknown target bindings, gene/isoform background, excluded scopes, source failures,
null/false/zero and truncation remain explicit. Existing Python expression groups
and ranking positions are copied, never recomputed by the model. No scientific
threshold, confidence score or mandatory ADMET/quality checklist was introduced.

Saved Q2-Q6 fixtures independently check native source pointers and the analysis
mock path. Q6 has no new model/source test. Real-model capacity and analysis
quality, research-team standards and automatic EvidenceRequest execution remain
unverified/unimplemented. Details: `docs/AGENT2_INITIAL.md`; artifacts and scope
checks: `outputs/agent2_initial_20261203/`.
Final explicit `pytest tests` run: 639 passed (18 new Agent2 contract cases plus
the existing regression suite). Saved-case verification was also socket-blocked;
actual model/source calls remained zero. All matching saved native pointers and
original source hashes were checked without regenerating evidence.

## 2026-12-03 Q6 saved-packet resume remains service-blocked

After the user's request to resume Q6 repair, the first exact saved literature
packet was verified again with the unchanged production version, model, schema,
messages, parameters and SDK. One logical call made its two permitted client
requests (320.641s total). Both received HTTP200 and partial content before an
iterate service_unavailable/code503 error. This is a streamed provider error
report, not an HTTP503 response or proof of its internal cause.

Per the existing stop policy, the second packet, fresh full Q6 and Diagnoser
were not called. No new research source calls or production edits were made.
Prior successful exact PMID lookups are explicitly cached historical results;
missing abstracts remain unavailable. The 48 frozen source hashes are unchanged.
Per-attempt raw events, requests, safe headers, errors and partials remain separate
and match the saved result. Evidence: `outputs/q6_service_resume_20261203_v2/`.
Finite retry execution is verified; provider recovery, Q6 completion and biomedical
acceptance are not. Further identical blind retries were not performed.

## 2026-12-02 Q6 explicit service-unavailable retry and gap delivery scope

Organizer now permits at most two client requests for one logical completion,
only for create HTTP503 or an iterate error body with service_unavailable/code503.
Requests are identical; partials/usage/errors are retained per attempt and never
joined. SDK retries are zero for actual Organizer clients. Generic APIError,
length, format/reference failures and close-only errors do not qualify. Planner,
Diagnoser, model choices and generation parameters are unchanged.

Europe PMC HTTP503 and its existing ReadTimeout retry share a total of two
requests per page/lookup. Other source status policies are unchanged. A short
Retry-After is honored (at most five seconds); longer hints defer retry rather
than waiting indefinitely. No new user option or timeout increase.

organization.gap_availability labels original model statements as unverified
packet commentary. Its compact comparison uses exact Plan target sets and
existing source/field availability, preserves joint/unknown scope, and excludes
other targets. Available material is not declared sufficient. Original flags
and references remain unchanged; only the existing Plan/material ledger can
dispatch follow-up. No new Reviewer or scientific inference is introduced.

Evidence and live-stage status: `outputs/q6_service_retry_20261202/`. Q6 precedes
expert presentation work; no review poster/materials have been created here.
Local results: `outputs/q6_service_retry_probe_20261202_v2/`. Both exact PMID
queries succeeded but still lacked abstracts; one actually recovered after a
ReadTimeout (2 logical calls / 3 client requests). The first saved literature
packet returned service_unavailable503 on both controlled attempts (1 logical /
2 requests, 313.906s). Partials and errors remain separate. Per stop policy the
second packet and fresh full Q6 were not run. Retry execution is verified, not
external-service recovery or Q6/biomedical acceptance.

## 2026-12-01 ReadTimeout retry extended across research sources

Open Targets, ChEMBL, ClinicalTrials.gov search/exact lookup, Europe PMC
search/exact lookup/full text, and UniProt now share the same bounded read-timeout
behavior: the first requests.ReadTimeout repeats only the identical request once.
Timeouts, queries, cursors, bodies and response validation are unchanged. A second
timeout stops; successful pages/steps and model APIs are not repeated.

The small source_http utility keeps retry behavior consistent and records safe
attempt metadata. PlanExecutor captures it beside native raw_response, keeping
logical calls distinct from client HTTP attempts. Lookup envelopes and UniProt
retain their own attempts, including failed continuation pages. Source-native
GraphQL/ChEMBL payloads are not decorated with audit fields.

Open Targets already had transport retries for status/connect/protocol errors.
Those remain unchanged. Its Retry.increment now hands only ReadTimeoutError to
the visible single-retry path, avoiding a layered read retry. The existing other
transport retries mean request-invocation counts are not always wire-attempt
counts; available urllib3 retry history is retained separately.

Evidence: `outputs/all_sources_readtimeout_retry_20261201/`. Offline verification
only; no real source/model requests or full Q6 run in this change. Earlier
Europe-PMC-only notes below describe the prior implementation, now superseded.

## 2026-12-01 Europe PMC search gets one ReadTimeout retry

`query_europepmc.search_publications` now retries the same page once only after
its first requests.ReadTimeout. Original query/core/pageSize/cursor/order and
timeout=30 are unchanged. A second timeout stops with the real final error;
HTTP errors, other network errors and invalid payloads never trigger this retry.
Successful pages, whole source steps and the full workflow are not repeated.
Exact PMID/full-text lookups, other sources and model APIs are unchanged.

The existing requests.get path uses a fresh Session with adapter retry total=0;
the new loop does not stack with an existing transport retry. Each search raw
response retains `http_attempts` (original parameters, UTC start, elapsed time,
status and redacted exception chain) and `http_get_attempt_count`. The executor
still records one logical tool call; attempts are not new evidence records.
Evidence: `outputs/europepmc_readtimeout_retry_20261201/`. Offline only; no live
source/model calls or complete Q6 rerun were made in this change.

## 2026-12-01 Q6 interface repairs; local probe passed, full run source-blocked

Diagnoser accepts one complete plain/fenced JSON object, rejects duplicate keys
and extra/truncated content, and still saves proposals for human review only.
Completion create/iterate/close failures retain redacted error details, partial
content and safe transport metadata; a close failure cannot replace the original
error. This improves diagnosis, not an unproven provider failure.

Compact Organizer gaps select a study subject while Python supplies its native
locator links. Redundant study locator choices are excluded from gap choices;
claims and non-locator context keep their existing scope. The native conflict
validator remains authoritative. The known conflict alone now supplies a narrow
locator context to Diagnoser, never a full response/source dump.

Supplementary material inherits its existing source/Plan requirement through
origin locators, and each supplement saves field availability. A successful exact
PMID request without an abstract stays not_provided_by_source, not resolved.
Existing Plan/material ledger, not arbitrary model gap prose, controls dispatch.

Evidence: `outputs/q6_engineering_repair_20261201/`. Offline tests and saved Q6
replays pass; eight Python expression groups remain model-free. After the initial
approval rejection, the user directly authorized one saved-packet probe and one
fresh Q6. Results: `outputs/q6_repaired_live_20261201_v2/`. The probe passed source
references in 17.125s, but emitted no gaps, so nonempty gap binding is untested.
The fresh run stopped at execution in 338.750s: FAK Europe PMC read timeout;
Organizer/followup were not reached. Diagnoser's actual fenced JSON now parsed
to pending_human_review without adoption. Native raw/normal expression remain
saved; partial source delivery is not completed Organizer delivery. Original
artifacts, Planner, operation table/rules, models and Agent2 are unchanged.
Biomedical acceptance and provider-error recovery remain unproven; do not call
Q6 repaired end to end yet. No whole-question retry was performed.

## 2026-11-29 Python basic-record inventory and single-Q2 verification

`material_delivery` retains its existing complete source/preparation entry and
now indexes every native basic record by stable snapshot ID, native call/pointer,
raw-field pointer, actual Plan/source step, native target and original group/filter
scope. The raw values are referenced rather than duplicated; Organizer-selected
IDs do not control basic-record delivery. Unmatched Plan requirements stay
unknown. Supplementary origins are retained so approved follow-up records can
trace back to their Plan or explicit manifest locator. Source text extraction,
wire repair, Planner, operation rules and Agent2 implementation are unchanged.

The existing Europe PMC first-round user contract is bibliography, abstracts and
full-text links (20 relevance-ordered records, no automatic year restriction).
The adapter already requests core records. Missing-abstract follow-up now uses
only the actual literature operation family, rather than any retrieve_* operation.
An explicit native row hasAbstract=N with no abstract is recorded not_available;
missing marker is not N. A same-source/native-PMID complete cache is reused, and
an already attempted exact lookup does not loop. This is an existing source
contract, not a requirement for Plan prose to contain abstractText. Other unknown
requirements are not inferred. Successful not_found and unavailable statuses
remain explicit in Plan availability. No new tools, searches or retries.

Saved ACVR1 010 proves six native drug basic records with Plan/source pointers and
zero follow-up candidates; model's selected subset is untouched. Offline evidence
and version freeze: `outputs/basic_record_integration_20261129/`. One fresh full
Q2 test is authorized separately; its final outcome is recorded in its new run
artifacts, not inferred from offline record completeness or references_validated.


## 2026-11-27 Plan-required retrieved material is an independent delivery

Per direct user decision, material retrieved for the Plan must remain retained
and deliverable regardless of Organizer selection. Existing execution/preparation
files already retain full raw responses/native records; no new large material
copy or all-record model prompt is added. `organization.material_delivery` and
`summary.delivery.material_delivery` now explicitly point to the complete saved
`source_records`, their `query_context` (Plan, source subjects, filters and
isoform-background scopes), and collection states. Organizer-selected claims
remain separate annotations/inventory, not a filter on this material delivery.

The entry exists before Organizer calls. Source-execution failure still delivers
its saved raw execution; Organizer exceptions retain the available material
entry without promoting the original failure status. Authorized follow-up raw
execution is linked immediately after saving, and its complete preparation
becomes the authoritative material entry when available. Original files/groups
are unchanged; a newer complete ledger includes earlier records rather than
being concatenated as duplicate evidence. Even rejected supplements retain the
retrieved material. Missing/failed/truncated/excluded/background states remain
as recorded and do not imply qualified evidence or scientific sufficiency.

Saved Q2 case 010 verifies all six Plan-returned drug objects are accessible
through material delivery while the Organizer's one-drug selection stays
unchanged. This fixes handoff availability, not that model's selection quality
or Q2 scientific completeness. Saved Q6 retains 3,014 records; delivery metadata
is 714 bytes, existing model inputs unchanged. All verification was offline,
with no model or source requests and no question rerun.

The existing `agent2.py` still accepts `DiseaseTargetEvidence` through its old
entry; it is not connected to `run-query` delivery. This change implements the
Agent 1 handoff entry, not an Agent 2 loader/run or a finalized Stage1 framework.
Evidence: `outputs/plan_material_delivery_20261127/`.


## 2026-11-27 Organizer unique-key wire selection repair

The model wire response now encodes selected question/evidence links as unique
JSON keys (`claims: {Q1: {E1: true}}`). Every ID from the original packet remains
selectable, including selecting all IDs; no arbitrary count limit was added.
Omission is set nonmembership, not source absence or a default false value.
Python restores the existing delivered claim/source-form inventory. Raw model
text remains saved; the source verifier independently decodes it from the
original prepared catalog. Duplicate JSON keys are rejected before normal JSON
parsing can discard them. Existing annotation/gap, source identity and empty
result validation remain. Planner/Diagnoser, models and retrieval rules did not
change. Historical expanded-input/results retain their original contract.

Engineering evidence identifies unconstrained repeated-ID selection as the
failure mechanism. Inlining schema refs changed behavior but did not repair it;
a complete boolean matrix also produced empty deliveries and was rejected.
No claim is made that a model-weight or NVIDIA decoder defect is diagnosed.
Unique-key set regression on five original length failures, two complete but
repetitive cases and one normal case: 8/8 complete JSON/reference checks, no
repeated claim selections. Seven select their complete available catalogs;
010 selects 7/20. Catalogs are not a scientific gold standard. In 010, five of
six native drug identity/mechanism objects were omitted, so question-material
coverage remains incomplete; its review flags also need content review. Nothing
was automatically selected to conceal these omissions. Q2 is not accepted as a
complete research answer, and biomedical review remains outstanding.

Actual production-path offline replay matches all eight live wire requests'
schemas/instructions and normalized deliveries. Socket-blocked tests pass;
raw duplicate-key, unknown-ID/value, and unchanged empty-result rejection are
covered. Saved Q6 was checked offline for wire size only; no Q6 model call.
This repair phase made 29 local model calls (21 exploratory/rejected-candidate,
8 final-candidate regression), zero source calls and zero full-question runs.
Final eight attempts total 56.982 seconds; all 29 total 547.637 seconds, excluding
investigation/analysis time. Usage was not returned and stays null.
Evidence: `outputs/lightning_schema_repair_20261127/report.md`,
`api_call_ledger.json`, `production_path_verification.json`, `changes.diff`.


## 2026-11-26 Organizer replaced with non-thinking Lightning

Per user request to replace GLM for the evidence-selection/structured-output
step, Organizer now uses `nvidia/nemotron-3.5-lightning-30b-a3b` with explicit
`enable_thinking=false`. Existing packet schemas, temperature/top_p, output
budget, streaming and Python source/reference checks remain unchanged. Planner
and Diagnoser configurations are unchanged. No workflow rerun or external model/
research-source request was made for this replacement. Offline mock checks
verify the request setting and preserve rejection of malformed output, bad
references, interrupted streams and unsupported schemas. Real hosted schema
compatibility, latency and biomedical selection quality remain untested.
Evidence: `outputs/organizer_lightning_replacement_20261126/`.


## 2026-11-25 Organizer server-side JSON Schema integration

Per user request, Organizer now passes each prepared response schema to the
hosted API using `response_format.type=json_schema`, including the packet's
native evidence/coverage enums. Organizer uses `z-ai/glm-5.3-flash` because the
NVIDIA Nemotron Ultra model card lists structured output as unsupported.
Planner remains Nemotron; Diagnoser retains its separately configured GLM.
No operation/rules or source acceptance checks were relaxed. API rejection,
malformed JSON and interrupted streams still fail without a plain-text fallback.
Offline evidence: `outputs/organizer_structured_output_20261125/`.
No live model/source requests or Q1 reruns were performed for this integration.

## 2026-11-25 Diagnoser replaced with GLM-5.3-Flash

Per direct user request, Diagnoser now uses `z-ai/glm-5.3-flash` on the existing
NVIDIA hosted endpoint; Planner/Organizer and research rules are unchanged.
One same-input replay of saved Q1 compact errors completed: HTTP 200, stop,
valid JSON with known citation IDs, 144.328 seconds, decision `neither` for the
recorded JSON-format error. No table/rule defect was demonstrated; deeper cause
remains unknown without the original malformed response. Proposal not adopted.
One model call, zero source/Planner/Organizer calls; original Q1 remains failed.
This does not establish long-term service stability or clear Q1 Plan scope gaps.
Evidence: `outputs/q1_glm_diagnosis_once_20261125/report.md`.

## 2026-11-25 Plan-scoped material gaps and named-target UniProt inventory

Implemented the 11/23 meeting decision, continuing the 11/24 work after the
implementation chat reached its usage limit. Source responses remain saved in
execution/preparation files before organization. Python records Plan/source
availability and field states independently of Organizer success. Automatic
follow-up dispatch now uses explicit question locators and missing abstracts
from Plan-requested literature retrieval, not new research needs invented by
Organizer prose. Other unmapped missing fields, failed/empty sources and
unexecuted steps remain recorded; no broader query or infinite retry is inferred.
The existing one-round append-only supplement behavior remains.

Organizer packets carry local selectable field IDs and compact run-wide
availability; omitted fields mean outside the view, not absent from the source.
Normal-tissue expression is delivered by Python as source-linked measurements
and the existing Plan-requested relative ranking. No LLM reorganization of those
numeric records and no toxicity/high-expression inference. Text/trial evidence
continues through Organizer and its existing validation.

UniProt basic protein identity and alternative-product lists are fetched only
for targets explicitly mentioned in the question (deduplicated within the run),
not discovered candidates. Raw pages, native IDs, timestamps and missing/error
states are retained separately in execution.uniprot_calls / uniprot_targets.
Only native-confirmed isoform-parent mappings allow parent-gene background
retrieval; original mentions and background scope remain visible. This does not
answer isoform-specific efficacy questions or implement Agent2 deep retrieval.

Offline verification artifacts: outputs/plan_local_material_20261124/.
Final socket-blocked regression: 579 passed in 15.43 seconds.
Saved Q6: all 3,014 source records unchanged; 8 Python expression groups and
4 model-input-only packets, 65,038–90,779 locally counted content tokens each,
within the unchanged 262,144 bound with 16,384 output reserve. No model or
research-source API calls. Live UniProt alias availability and model quality
remain untested; mock isoform aliases are not proof of live CLDN18.2 resolution.

## 2026-11-23 Append-only follow-up reconnected

Supersedes the pause below per explicit user direction. Original organized
groups and citations remain unchanged and are saved before follow-up. Only
new-to-origin material is organized in independent supplemental packets, with
their own preparation/catalog and original group/flag links. Verified packets
are appended under `supplements`; rejected packets are retained as failures for
Diagnoser, not adopted or used to overwrite original accepted content.
Existing limits and one-round stopping remain. Gap resolution and old/new
comparison are `not_assessed`; all original flags remain. No scoring, conflict
adjudication or automatic proposal adoption was added. No live API calls.
Offline evidence: `outputs/append_followup_20261123/`.

## 2026-11-22 Automatic follow-up paused pending scoring criteria

Per user direction, `organize_execution` retains its initial results and reports
`followup.status=disabled`. No automatic supplemental source calls, cache material
attachment, or second Organizer pass occurs. Initial reference verification,
missing-data/truncation warnings, delivery and failure diagnosis remain active.
The standalone follow-up implementation is retained but disconnected; no new
configuration or scoring mechanism was added. No live workflow was rerun.

Focused offline checks passed (76): initial gaps and cached-material gaps do not
trigger reorganization, initial errors still fail validation, and the existing
workflow/diagnosis boundary remains tested. Existing standalone follow-up tests
explicitly invoke the retained implementation; they do not enable it in workflow.

## 2026-11-15 Text retrieval scope contract

Text retrieval uses AND for the entity references of each step in both
ClinicalTrials.gov and Europe PMC. Per-source topic behavior is explicit.
Native batch scope and existing page limits are preserved. 514 offline tests
passed. No model or real source queries. See `docs/TEXT_SEARCH_SCOPE_20261115.md`
and `outputs/text_search_scope_20261115/` for evidence.

## 2026-11-14 First-generation input audit

Review closeout: preserve usage actually returned by streaming, including
usage-only chunks, with no added request parameters. 13 focused offline
tests passed. Frozen per-case rubric is separate from all 27 requests.
Development (21) and retained (6) have explicit separate entry points.
External generation and source testing paused by user direction.

Reviewed actual saved Planner and Organizer requests separately. Aligned
generation prose with existing source, filter, aggregation and native
reference contracts. Prepared nine matched inputs for each of three
conditions, with examples isolated to experiments. 506 offline tests passed.
No model or source calls. Reviewer materials retained without integration.
See `docs/GENERATION_INPUT_AUDIT_20261114.md` and
`outputs/generation_input_audit_20261114/` for prompt diffs and snapshots.

## 2026-11-14 Reviewer feasibility materials

Phase 3 review fixes independently rechecked (59 focused tests passed).
Prepared nine fixed fixtures across five question families for offline
Reviewer feasibility design. Reviewer-facing files and engineering draft
labels/provenance are physically separated. Calibration and retained
partitions keep variants in the same family. No model selected, API called
or production integration. See `docs/REVIEWER_FEASIBILITY_DESIGN_20261114.md`
and `outputs/reviewer_feasibility_20261114/`.

## 2026-11-14 Phase 3 question requirement and scope checks

Review corrections: require a recognizable affirmative request before imposing
expression, comparison or molecular requirements. Bind explicit filters to
the requested disease and its input branch. Check ranking in that branch,
and keep inseparable scopes uncertain. The original 494-test run did not cover
these review counterexamples. Full regression after corrections: 506 passed
in 10.51s. See `tests.review_fixes.xml` and `review_fixes/manifest.json` in the
artifact directory below. Q4/Q6 saved cases remain in the regression suite.

Added offline checks over executable Plan fields for explicitly recognized
question clauses and confirmed scope. Saved Q4 prose-only filters and Q6
expression omission reproduced against the prior baseline. Current Planner
and Executor carry requirement findings and block known violations. Repair
retains previously covered clauses. Unrecognized intent and biomedical
sufficiency remain for review.

494 tests passed in 11.64s. Before/after snapshots and results are under
`outputs/gtc_requirement_audit_20261114/`. No API calls or new live results.
See `docs/GTC_PHASE3_REQUIREMENT_AUDIT_20261114.md` for scope and evidence.

## 2026-11-13 GTC history and operation contract audit

Audited the six historical questions and follow-ups, all 64 canonical operations
(24 executable, 40 unbound), Planner checks and Organizer contracts. Corrected
outdated executor and source-adapter descriptions in the historical backlog.
Aligned exact-pair entity refs and cardinality, exact-pair ranking, Open Targets
drug-count requirements for filtering, literal search inputs and candidate scope,
legacy content-annotation IDs and explicit follow-up request retention.
Existing operation IDs and historical acceptance equivalences remain supported.

482 offline tests passed in 13.41s. Saved Q4 replay retains the original invalid
response and scope flag, without redundant cache reorganization. The measured
Q4 run remains incomplete at 1087.856 seconds. No model/source APIs or poster edits.
Before/after source SHA-256 manifests, snapshots, regression and replay are in
`outputs/gtc_contract_audit_20261113/`. See
`docs/GTC_PHASE1_PHASE2_CONTRACT_AUDIT_20261113.md` for gaps and pending decisions.

## 2026-11-11 Q4 fresh run finished incomplete; offline parity fixes verified

Direct user consent authorized one complete fresh Q4 with existing credentials,
NIM and necessary source APIs. Run 8cc67479-05e5-463f-98f2-5e76a75b097b:
1087.856s / 18分07.9秒, incomplete, frozen version b550c044202e... .
13 NIM requests (2 Planner,11 organizer),12 Open Targets calls; usage absent.
Top10/7656 source candidates:10evaluated/0qualified/0unknown/10excluded;
bounded result only. One CDKN2A metadata content annotation failed validation.
Poster row saved with incomplete status; no poster edits.

Post-run offline only: native annotation schema now matches existing validator;
present truncated collection scope flag retained without redundant cache reorg.
Missing/null/unknown/failed/foreign/explicit material request counterexamples
preserved.480tests passed/10.92s; actual10saved-response replay remains incomplete,
original bad response still rejected,0 real calls,0 cache reorganization.
New source version356af680d90a... has not been live-tested; no second fresh run.
Q6/Q3/Q5/Qwen remain stopped. Reports:
docs/GTC_Q4_FINAL_FRESH_20261110.md and docs/GTC_Q4_POSTRUN_PARITY_20261110.md.
Artifacts:outputs/gtc_q4_empty_result_fix_20261110/fresh_q4/ and
outputs/gtc_q4_postrun_parity_20261110/ . Historical blocked state below is superseded.

## 2026-11-10 Q4 empty-result contract fixed; new full timing run blocked

Only Q4 active; Q6/Q3/Q5/Qwen stopped. Generic source_material_v4 now accepts
empty claims/flags only with a source-reproduced evaluated filter outcome or
verified excluded background. Predicate, evaluated/qualified/unknown/excluded
counts, source call URLs, result pointers and retrieved-only scope preserved.
Unknown required values, source failure, forged zero and nonempty results retain
original obligations. Typed predicate fields already present/evaluated do not
trigger cache reorganization merely for zero matches; original flags retained.
Packet Q1 is the local questions-map key for the original question, not external
test-number confusion. No need to manufacture a source_subject_ref annotation.

Saved-native10-group offline replay:10evaluated/0qualified/0unknown, empty
claims/flags accepted, no followup.9new counterexamples; full478tests/12.83s.
Final source SHA b550c044202e... . Legacy outputs/contracts preserved.
Final answer renderer uses readable predicates/counts/provenance and bounded
claims; background cannot become qualified results. No model/source calls here.

Prepared one new full fresh Q4 runner with perf_counter timing from preconfirmed
question passed into Planner to final answer/checkpoint saved, including in-run
wait/repair/followup. Records UTC/Taipei start/end, seconds/mm:ss, status/version/
model/calls and one poster row; no code/test/auth wait mixed in. Same-root stop
is this explicitly instructed run observer, not a new global policy.

Normal review rejected BEFORE process start: general pursuing-Q4/timing consent
not accepted as explicit exact fresh-payload/NIM+external-destination approval.
No bypass/retry. New full run0,model0,source0; poster time N/A, status not started.
Do not use single-group49.739s or concatenate runs. Await direct approval in this
testing chat for the new complete workflow. Report:
docs/GTC_Q4_EMPTY_RESULT_FIX_20261110.md; artifacts:
outputs/gtc_q4_empty_result_fix_20261110/ (poster_row.json is pending/N/A).

## 2026-11-10 exact Q4 payload consent accepted; single-group reference pass

Direct human annotation consent for the exact saved Q4 input/NIM destination
passed normal review. Ran only one historic KRAS failure group,49.739s,
finish_reason stop/references_validated; all automated checks pass, source
verification needs_review. Exact approved message hash matches; production c559df
unchanged. Excluded/background and qualified_count0 preserved. content_annotations
is empty, so actual source_subject_ref use is NOT demonstrated. Model put the
valid empty result into missing_material review_flag; empty-set semantics still
needs review. Not a complete fresh Q4 pass, no retry/other groups/followup.
Service returned no usage. Stage now has16source+1metadataGET+1inference=18
explicit API requests,3web lookup tool calls separate. Q6 inference remains0.

Offline same-current-encoding comparison per initial organizer request:
Q1 median36,924/max111,137; Q2 median37,737/max111,903; Q4 single18,970;
Q6 prepared12 packets median212,038.5/max724,185. Q6 max about6.5x Q1/Q2 max,
38.2x this Q4 group. Q6 output reserve16,384 gives740,569 before framing.
Different materials/scopes, not a controlled complexity benchmark. No extra API
for comparison; no automatic next phase. Report:
docs/GTC_Q4_SINGLE_GROUP_AND_INPUT_COMPARISON_20261110.md; followup artifacts
in outputs/gtc_phase1_q4_q6_20261110/ (earlier rejection/status retained).

## 2026-11-10 first30min stage closed; Q4 blocked, Q6 inputs measured

User authorized only phase1: one saved Q4 group, hosted capacity metadata/docs,
Q6 input/source-only inventory. Closed after about11min, before30min deadline;
no auto-advance to complete workflows or later stages. Production SHA c559df...
unchanged (469-test frozen version), no production edits.

Q4 exact historical KRAS failure group prepared with current v3 packet: 18,970
content tokens,55,782 serialized bytes, excluded/background, qualified set empty.
Normal review rejected before process start, citing missing explicit consent for
this exact saved-evidence payload and NIM destination despite general phase
approval. No bypass/retry/inference. Original prompt/output/sources and actual
new input are reviewable in q4_payload_ready/. Single-group result unknown.

Hosted official page advertises1M, but account-readable GET /v1/models HTTP200
returns only id/object/created/owned_by, no context configuration. Actual account
limit remains unknown; no large request/padding/validation POST probe.

Bounded Q6 source-only preparation:16 source requests(12OT,2EuropePMC,2CTGov),
11.951s, native FAK/PTK2 and SHP2/PTPN11 aliases/IDs verified. FAK baseline1474
rows; first20 per target/source safety keyword candidates(80 rows), all safety
queries truncated. No safety relevance/inhibitor-risk interpretation or fulltext.
PTPN11 saved1460-row component kept in its own run; not relabelled fresh.
Measured all12 prepared requests:4 savedPTPN11 +4FAK expression +4safety.
Largest new request724,185 input +16,384 reserve=740,569 before unknown framing.
All below advertised1M arithmetically; actual capacity/whole same-run context
and material sufficiency unconfirmed. Do not sum groups as one request.

Total explicit APIs17 including1metadataGET;3official web lookup tool calls
separate (underlying web HTTP count unknown). Inference/Planner/followup/full
workflows0. Report: docs/GTC_PHASE1_Q4_Q6_20261110.md; artifacts:
outputs/gtc_phase1_q4_q6_20261110/. Q3/Q5,Qwen,poster untouched.

## 2026-11-10 lossless organizer packet and discovered-target scope fixed offline

Latest instruction is NO LIVE TESTS: model/source/documentation/capacity network
probes and fresh workflows paused. This phase has zero external calls/downloads.
Q6 self-contained references_v1 tables preserve every native record/value,
provenance and absence state. Share run/call metadata and schema EvidenceId enum;
catalog/scalar counts/rankings reference values in the SAME model packet. Keep
all-run coverage fully visible once plus explicit alias; no batching/pruning.
Exact 1343-row packet: 2,128,292 -> 640,264 content tokens (-69.9%); serialized
messages 4,878,867 -> 976,155 bytes. All original fields/refs/coverage/ranking
roundtrip identically. With 16,384 output reserve: at least656,648 tokens plus
chat framing. Hosted limit/model behavior unconfirmed; safety material/FAK and
whole Q6 workflow remain unvalidated. This is not full-question readiness.

Q4 proof: old molecular schema offered only null/disease e1, no explicit native
discovered-target ref; null WAS legal, so saved disease binding is also a model
error. Added run-scoped source_subject_ref namespace from native execution IDs,
separate from Planner entities, with target/run/evidence/isoform constraints.
New source_material_v3 selection/reassembly/verification agree. Legacy expanded
preparations/v2 outputs retain old contract; all8 saved old verification statuses
unchanged (6 failed,2 needs_review), JSON Extra data still rejected.

Empty Q4 selection remains empty; all20 audit records/10 groups retained and
tagged excluded/background. Per disease-target memberships stay separate.
No change to model invocation/empty-set delivery or automatic stopping policy.
469 tests /9.20s,16 new cases; final SHA c559df747606... . Six production files,
no new dependency/source/model stage. Q3/Q5 isoform,Qwen,poster/history untouched.
Report: docs/GTC_LOSSLESS_PACKET_FIX_20261110.md; artifacts:
outputs/gtc_lossless_packet_fix_20261110/ (final replay: verified_replay/).

## 2026-11-10 Q4 direct consent accepted; single fresh run stopped in organization

User directly approved Q4 external data/credential/cost use in THIS testing chat.
Normal escalation accepted; the two earlier rejections started no process.
Executed exactly one fresh run on SHA 916d21d2f179... (453 tests / 8.12s).
Planner passed first attempt in 114.295s; all 5 execution steps completed,
12 Open Targets calls in 4.704s. Native PDAC identity verified. Correct strict
association >0.7 AND inclusive predicted-or-co-crystal flag, evidence classes
separate. Retrieved 10/7656 (truncated), max score .529198; qualified/unknown
counts both zero. Rank remained empty. This is a bounded valid empty result,
not an exhaustive database conclusion.

Organization did not complete: 8 saved group responses, 2 references_validated,
6 invalid (5 repeated target-content annotation bound to disease entity, 1 JSON
Extra data). Stop decision was late; same error recurred before the exact exec
session was interrupted. No further groups, followup or prompt/API reruns.
9 saved completed NIM responses including Planner; at most one additional
in-flight organizer request interrupted without response/usage (attempt bound10).
Saved organizer responses total331.156s; exact total wall not written on interrupt.
Original running checkpoints preserved; q4_fresh/interruption.json is final
effective stopped_repeated_organizer_failures state. Frozen source hashes match.

Report: docs/GTC_Q4_FRESH_20261110.md; fresh_verification.json in
outputs/gtc_q4_inclusive_20261110/. Q6 diagnostic and lossless candidates only,
no Q6 API or transport implementation. Safety material still required. Q3/Q5,
Qwen, poster and historical criteria/scores unchanged.

## 2026-11-10 packet bloat diagnosed; inclusive Q4 fixed, review still rejects

Q6 exact local-tokenizer decomposition: 2,128,292 content tokens contains only
513,100 raw-record tokens (24.1%). Largest blocks: catalog 598,221; raw 513,100;
per-record metadata 317,971; ranking 185,912; scalar counts 178,579. Schema repeats
the same 6705-ID enum three times; full-run coverage is serialized twice.
The current packet is oversized, but this does not prove native evidence is
intrinsically too large or batching is necessary. Lossless reference/metadata
sharing candidates documented; no Q6 production transport changes, sampling,
pruning, new batching, model/source calls or downloads in that diagnostic.
Report: docs/GTC_PACKET_DIAGNOSTIC_20261110.md.

Q4 truth table exposed experimental-only exclusion by predicted-only predicate.
Minimal generic correction adds small_molecule_pocket_evidence: native SM
High-/Med-Quality Pocket OR Structure with Ligand true. Prediction/experimental
flags and source pointers stay separate; strict association >0.7 unchanged.
12 new cases, full suite 453 passed / 8.12s; frozen SHA 916d21d2f179... .
Saved top10 remains empty after strict association filter; not a fresh answer.

Verified direct human consent "可以同意第四題" by reading orchestrator chat,
including the preceding external-data/cost approval question. Normal escalation
was resubmitted with evidence and rejected again before process start: reviewer
classifies other-chat consent as tool output rather than a trusted user message
in this execution transcript. No bypass, fresh process, model or source calls.
Direct human authorization in THIS testing chat is still needed for normal
approval review. Q3/Q5/Q6/Qwen not run, poster/history unchanged.
Report: docs/GTC_Q4_INCLUSIVE_20261110.md; artifacts:
outputs/gtc_q4_inclusive_20261110/ and outputs/gtc_packet_diagnostic_20261110/.

## 2026-11-10 clarified pocket / relative expression implemented; fresh work blocked

Saved original Q4/Q6 plus relayed explicit user Q/A as separate run-scoped
clarifications. Q4 now supports native SM High-/Med-Quality Pocket true with
strict association >0.7 AND; experimental Structure with Ligand remains separate.
Only retrieved top10 are filtered, with false/null/unknown and truncation retained.
Saved native component replay: 10 candidates, valid empty result, no threshold
relaxation. This is not a fresh Q4 answer.

Q6 uses native donor median ranking separately by target/source/datatype/unit,
native source target, annotation/cell-type and QC scope. Zero/ties/missing values
retain their meanings; no high cutoff, pooling, specificity substitution or harm
inference. 1460 saved rows / 357 comparable scopes pass offline provenance.
Official tokenizer precheck finds a 1343-record organizer input of 2,128,292
content tokens, exceeding even documented extended maximum 1,048,576. Q6 stopped
before fresh work; safety material remains required and uncollected for this run.
No batching framework, source pruning or expression-only completion claim added.

Q3/Q5 saved Plans audited per operation; native DB joins retain necessary IDs,
literal publication/trial topics need no canonical target ID. No new proven
contract contradiction found, no prompt/API reruns, no isoform replacement or
full-comparison success claim. Existing prerequisite repair-scope fix preserved.

441 tests / 8.13s, 12 new cases. Frozen source SHA 0bec1370f0fb... unchanged.
Q4 one-time fresh runner is prepared but auto-review rejected credentialed
network execution before process start, citing missing direct trusted user
authorization for external data/cost side effects. Await direct user approval;
do not bypass review. All new original workflows/model/research-source calls 0.
Report: docs/GTC_CLARIFIED_Q4_Q6_20261110.md; artifacts:
outputs/gtc_clarified_q4_q6_20261110/. Historical criteria/scores, poster and Qwen
unchanged; temporary official-tokenizer download is separate from research calls.

## 2026-11-10 prerequisite repair scope fixed offline

Replayed the saved Q3 initial Plan and failed patch without changing either.
Historical scope rejects the resolver and datasource consumer; pre-fix current
catalog still rejects the required resolver. Generic input_repairs now derives
bounded provider/consumer permissions from operation declarations and entity
scope. The saved patch is accepted unchanged; a separate offline dependency
patch connects the publication consumer to the same disease resolver and passes
structural rules. This does not resolve CLDN18.2 identity, unnecessary DB joins,
or establish a complete original-question success.

18 new regression cases; full suite 429 passed / 8.15s. Zero model/source calls
and zero fresh original workflows. Final source SHA 0ca715eaff75...; original
frozen results retained. Q4 pocket and Q6 abundance semantics unchanged.
Report: docs/GTC_PREREQUISITE_SCOPE_FIX_20261110.md; artifacts:
outputs/gtc_prerequisite_scope_fix_20261110/. Poster handled separately.

## 2026-11-10 minimal bindings implemented; components pass, original flows blocked

Implemented deterministic strict-gt numeric filter/AND with unknown/provenance
and downstream selection preservation; generic 20-result Europe PMC publication
retrieval without requiring a gene ID; existing-organizer content annotations
separating overlapping content from provenance and entity scope; native Open
Targets baselineExpression acquisition/preparation/coverage with separate units.
No independent model judge, new external provider, gene-to-isoform substitution
or Q4 whole-database scan. Withdrawn earlier claim that Q4's 'list' requires full
pagination; existing first-10 bound is retained and explicit.

Official docs identify High-/Med-Quality Pocket as DrugEBIlity computational
assessments/predicted pockets. Physical-known pocket predicate remains unbound.
Native baseline expression includes healthy RNA/protein data and native units;
high specificity is not high abundance, no high-abundance cutoff invented.
These conditions block new Q4/Q6 original runs; source/filter components only.

Source smoke found a precise baseline pagination defect: index 1 shifts one row
(499/500 overlap), not one page. Preserved pre-fix code/raw responses, switched
this endpoint to cumulative rowOffset, offline tested and retested only that
component. 1460 PTPN11 native rows / 4 assay-source-unit groups pass provenance;
generic publication smoke returned 20/327 records. Final real-response offline
replay passes, with no extra APIs.

Exactly one frozen fresh original Q3 and Q5 each with their own human PDAC
context: Q3 225.204s, 3 NIM/4 source calls; Q5 54.002s, 1 NIM/4 source calls.
Both blocked_at_execution, zero actual publication search / organizer / followup
calls. Q3 still attempts unresolved isoform DB join and omits native disease
upstream for literature; Q5 combines target resolution, so CLDN18.2 failure
blocks literature despite PDAC native ID/name success. No manual Plan fix or
partial delivery; stop further same-root API/prompt retries.

Frozen original-workflow version 779b4f99fb71... passed 408 tests. After live ended,
fixed observed catalog/preflight parity for datasource_scores and human-scope
native resolution, plus annotation entity binding. Final 6cd6b1a8c4fb... passes
411 tests / 8.57s and true-response offline replay; no original reruns on final
version. Totals: 23 source probes/wrappers + 4 NIM (web documentation research
separate); fresh-workflow wall sum 279.206s. No token usage estimate.

Report: docs/GTC_CAPABILITY_IMPLEMENTATION_20261110.md. Artifacts:
outputs/gtc_capability_implementation_20261110/. History/frozen 0/6 unchanged;
no complete new original-question pass, no live organizer classification proof,
poster/Qwen remain stopped.

## 2026-11-10 offline capability inventory; Q3/Q4/Q5 scope confirmed, no reruns

User explicitly confirmed each of Q3/Q4/Q5's Chinese disease mentions means
PDAC / MONDO_0005184, preserving CLDN18.2 and all original conditions. Saved
separate prospective contexts (run_id null), relayed confirmation/date records;
no failure outputs overwritten, source identity must still be freshly verified
in any future authorized run. Original verbatim user Q/A/timestamp was not
provided, so records identify the relay and local recording time explicitly.

Offline only: zero model/source API calls, production changes or new tests.
Found a saved isoform-specific PDAC IHC abstract (PMID 42946432); generic Europe
PMC transport exists, but runtime only binds safety/negative searches. Current
target resolver is gene-level; entity schema accepts CLDN18.2 text but lacks
isoform scope/mapping semantics. Gene evidence must remain separate. One abstract
does not supply canonical isoform mapping or comparative evidence distribution;
saved metadata flags the full text as subscription-only, not retrieved.

Saved native SM tractability includes High-/Med-Quality Pocket and Structure
with Ligand flags. Definitions/structural IDs/coordinates are absent; no physical
pocket acceptance predicate proposed as already justified. Numeric gt 0.7 filter
has a minimal existing-architecture plan, not implemented; complete Q4 additionally
needs pagination/intersection and semantically sufficient pocket evidence.
Saved Target schema has baselineExpression(page), so Q6 is missing operation,
native child-schema/unit proof and preparation/coverage mapping, not proof that
Open Targets has no expression data. Do not infer units or use literature hits
as completed expression retrieval. Q5 ChEMBL timeout remains a separate external
technical incident, not a user-scope decision.

Short decision table: docs/GTC_OFFLINE_CAPABILITY_PLAN_20261110.md. Contexts and
offline evidence: outputs/gtc_remaining_offline_capability_review_20261109/.
No new workflows until capability/method decisions; original scientific history
unchanged, poster/Qwen remain stopped.

## 2026-11-09 original Q3-Q6: all four fresh tests executed, workflows incomplete

User explicitly authorized the remaining four original questions. Ran exactly
one fresh workflow each, same frozen source manifest f64d9997fb24... as human-
confirmed Q2, with no human context passed to any of Q3-Q6. New run/messages/
directories per question; code hashes unchanged before/after every question and
at batch end. Original questions and frozen scientific criteria unchanged.

Per-question workflow wall time sum 435.118 s (~7m15s), 7 NIM and 26 source
wrappers (25 successful Open Targets, one ChEMBL ReadTimeout). Q3/Q4/Q5 each
passed Planner on first attempt, then blocked_at_execution: Q3 57.152s/8 sources,
Q4 75.139s/4 sources, Q5 119.482s/14 sources. Q3 and Q5 cannot verify CLDN18.2
from CLDN18 gene identity; disease scope unresolved/ambiguous without new human
confirmation. Q5 verifies KRAS identity and tractability, but independent drug
step also errors on a 30s ChEMBL timeout; raw request/error retained, no response
body to save. Q4 additionally leaves >0.7/intersection as prose, with no runtime
filter, and describes all targets despite top-10 executor bounds. These remain
necessary parameter/capability gaps even if disease scope is later confirmed.

Q6 183.345s/4 NIM, blocked_at_planner: normal-tissue expression operation is
unimplemented; deletion/replacement attempts rejected (2 and 4), empty patch
rejected (3). Zero sources. All four have zero organizer/followup calls: not
organizer failures, no partial branch delivery, no full research answers.

No production changes, new unit-test runs, prompt/rule/API reruns, disease/isoform
substitutions, Qwen or poster. Human items collected once in report: independent
disease scope for Q3-Q5, isoform-specific evidence for Q3/Q5, executable threshold/
pocket conditions for Q4, expression capability for Q6. A name confirmation alone
does not implement missing capabilities. Historical 0/6/frozen quality preserved.

Report includes current six-question table across selected fresh runs: Q1 uses
older V0 / 6e67e7fd8290... without later human context; Q2 V1 with explicit A;
Q3-Q6 V1 without A. This is not a single controlled six-question comparison or
new aggregate quality score. Report: docs/GTC_REMAINING_FOUR_20261109.md.
Artifacts: outputs/gtc_remaining_q3_q6_20261109/.

## 2026-11-09 human-confirmed original Q2: bounded full workflow completed

User explicitly answered A to confirm the entire original Q2, including the
Chinese cancer mention, means PDAC / MONDO_0005184. Added minimal generic
question/run-scoped human entity context after finding no existing usable
interface. Original question and approval Q/A remain separate; same Planner
generates Plan, Python checks/binds only confirmed literal mentions, and source
still freshly verifies native ID/name. No disease dictionary, fixed biomedical
prompt example, manual Plan, branch deletion or cross-question evidence reuse.

Offline regression: 395 passed / 7.71 s (10 new cases). Exactly one fresh
original-Q2 workflow completed references_validated in 1352.990 s (22m33s):
1 Planner call (171.934 s), all 6 execution steps successful / 34 source wrappers
(32 Open Targets + 2 ChEMBL, 86.418 s), 11 initial organizer calls plus 3 same-run
cache-driven reorganizations. Total 15 NIM / 34 source wrappers; one followup
round finished with 5 already_collected requests, 3 unmapped and zero new source
calls. No internal Planner repair or second workflow. Frozen code hashes match.

Source identity response is freshly MONDO_0005184 / pancreatic ductal
adenocarcinoma. All 183 prepared records belong to the new run and source
integrity/reference reconstruction passed, with zero automated/source check
failures. No observed major scope-binding/native-ID/isolation/source-alignment
error in this bounded run; full semantic/scientific correctness is not certified.
All 11 research verification statuses remain needs_review. Initial flags 8,
final flags 3; disappearance of five after cache reuse does not resolve the
retained clinical-stage/empty-result uncertainties because no source data was
added. Initial groups/decisions and unmapped requests remain preserved.

This is a human-confirmed independent engineering workflow test, not a blind
six-question rerating or automatic cross-language success. Original frozen
scientific criteria/history remain unchanged. No partial-delivery workaround,
poster, Qwen, other five questions or extra API batches. Report:
docs/GTC_HUMAN_CONFIRMED_Q2_20261109.md. Artifacts:
outputs/gtc_human_confirmed_q2_20261109/.

## 2026-11-09 cross-language search candidates: scope unresolved, stopped

After explicit renewed authorization for a concrete method, added per-entity
search_candidates (text/generation_basis) from the same Planner output, separate
from literal mention and unverified ID/canonical_name. Executor records candidate
generation, native identity proof, definition/hierarchy and scope_status
separately, without changing run_query's all-steps-success gate. Attribution
correction: the final scope gate only compares literal_names against source
_identity_alias_terms for normalized exact matches. Description/parents/ancestors
are saved but do not participate in semantic scope judgment.

Offline regression: 385 passed / 7.77 s (10 new cases). One minimal identity-only
live question generated candidates in one Planner call. Initial source lookup
hit a GraphQL parents sub-selection error; fixed that technical contract and
replayed the unchanged saved Plan once with no model call. Totals: 1 NIM,
11 source wrappers including schema precheck, zero organizer / fresh original Q2.

Source verified English MONDO_0021040 pancreatic neoplasm, whose definition
includes benign or malignant neoplasms. It did not establish equivalence to the
Chinese cancer mention. The direct runtime rejection was the absence of an exact
original-Chinese name/alias, not automatic recognition of the benign/malignant
scope difference; that difference is a post-run human review risk supported by
the saved definition. Even a fully correct English candidate still necessarily
gets needs_review when the source lacks the original-Chinese exact alias. Search
candidates have therefore not established a cross-language acceptance basis;
this is not purely a model failure or something candidate regeneration alone
can solve. The 385 tests verify implementation paths and rejection behavior,
not a solution to cross-language resolution. Original Chinese remains unresolved / needs_review;
execution incomplete. No false Chinese identity promotion was observed, but the
complete specified engineering workflow is not accepted. This method's rule/API
loop is stopped at that recurring scope blocker. No partial delivery workaround,
poster, Qwen or six-question batch; historical scientific criteria/0 remain
unchanged. Report: docs/GTC_CROSSLANGUAGE_CANDIDATES_20261109.md.

## 2026-11-09 stopped repeated language-identity repair/testing loop

Per the user's instruction to stop when similar unresolved problems keep
recurring, this repair/live-test loop is **stopped**. Keep all validated generic
changes and historical artifacts. No further prompt/rule changes, API batches,
partial-delivery implementation, question rewriting or forced removal of the
Chinese branch. Poster, Qwen and fresh six-question batches remain stopped.

Current state: literal-name preservation, association-scope references and PDAC
native identity verification progressed; the valid PDAC branch acquired its
source material. Chinese cross-language identity remains unresolved, the full Q2
workflow is incomplete, and organizer was not executed. Partial organization is
only a separately discussed delivery option; it would not resolve Chinese
identity or increase the count of complete successes.

Resume only after deciding a concrete, verifiable new method and its capability
scope, rather than another prompt variation and retry. This closeout adds no
code change, test or model/source request. See the stop note in
docs/GTC_ENTITY_HANDOFF_FIX_20261109.md.

## 2026-11-09 literal entity handoff fix and one fresh Q2 result

Four-state appendix: docs/GTC_DECISION_APPENDIX_20261109.md. Original confirmed
full passes remain 0, which does not mean six proved quality failures; unrun
organization is not an organizer failure.

After renewed authorization, replaced overbroad bilingual/entity merging prompt
with shared contiguous-alias versus distinct-scope policy. Grounding repair can
split literal entities and rebind only affected entity_refs/descriptions; wrong
entities remain removable, other step fields remain protected. Python supplies
literal occurrence context; no new QueryManifest/offset schema, disease dictionary
or biomedical few-shot. Saved old scope rejected the needed split; new scope
accepts it offline. Full regression **375 passed / 10.63 s**, including eight
synthetic handoff/permission cases, not claims of model ability.

One fresh original Q2: 102.653 s, 1 Planner/NIM, 36 source wrapper calls. The
initial Plan preserves Chinese and PDAC separately, correctly binds association
to PDAC, and source-verifies PDAC via exact native alias. Six of seven steps
complete, including PDAC acquisition/inventory/ranking. Independent Chinese
resolution still fails; global execution incomplete triggers run_query's existing
early return before organization. No organizer or second workflow was run.
This is progress in handoff/verified source acquisition, not full Q2 success.
Whether to deliver explicitly incomplete partial organization is a separate
behavior/use decision, proposed but not implemented. Poster/Qwen remain paused.

Report: docs/GTC_ENTITY_HANDOFF_FIX_20261109.md. Artifacts:
outputs/gtc_entity_handoff_fix_20261109/.

## 2026-11-09 isolation audit and same-standard PDAC review

Audited the saved six fresh runs: six distinct execution run IDs, no other full
question in each first Planner payload, no cross-question snapshot intersection,
and Q1 organization/context/cache source IDs remain in its own run. Only Q1
reached organization in that batch; this is not evidence of six complete live
organization tests. Same-query target groups may share their run's cached data;
different questions may not. Shared SDK client and schema-only introspection
cache do not carry evidence between these runs.

Same-standard PDAC comparison: 11/8 fresh, six-batch Q1 fresh and coverage-only
reorganization all resolved MONDO_0005184 and had references_validated status.
All 35 saved native responses are byte-equivalent under canonical JSON hashing;
the first two have identical hashes for all ten originally recorded core source
files and the same model parameters. 11/8 used case acceptance feedback; later
fresh Q1 did not; coverage_q1 is not a new fresh run. There is no evidence that
the same PDAC resolver regressed. Bounded target material stays supported;
packet-local invisibility must not be overclaimed as a proved global factual
falsehood, nor normal truncation/queried-empty automatically scored as failure.
Per-criterion gap scope/proof and original-question acceptance remain separate.
Historical 0/6 is retained, not interpreted as model quality zero.

Offline synthetic counterexamples exposed boundary validation gaps, not observed
historical contamination. Added run-envelope checks before followup/model input
and run-scoped cache matching. Normal two fresh synthetic queries sharing one
client stay isolated. Full suite **367 passed / 10.77 s**, after preserving the
pre-fix four failing rejection cases. No new model/source API calls, poster work
or six-question batch. Q2 handoff and Q3-Q6 known capability gaps remain; the
audit lists expected blockers before any further fresh API spend.

Report: docs/GTC_ISOLATION_PDAC_AUDIT_20261109.md. Evidence/diffs/source snapshot:
outputs/gtc_isolation_pdac_audit_20261109/.

## 2026-11-09 field-reference contract review and entity handoff trace

Coverage now exposes field IDs from existing native evidence units; Python maps
them to record-relative pointers. Legacy unresolvable positions without a known
field contract are unverified/invalid references, not evidence of absent fields.
Collection partial/queried-empty status remains independent; null, false, zero,
empty containers and proven absent fields are distinct observations.

Exact saved 11-flag replay: 7 missing_or_partial -> unverified field reference,
2 -> no returned records (reference unverified), 2 unspecified unchanged.
Zero collection/cache decision changes; original 29 cache candidates unchanged.
One saved TOP1 group live: 113.417 s, 1 NIM/0 new sources, valid field IDs resolve
to /datasourceScores and /action_type; both collections remain partial. Field
position passed, selection relevance and scientific completeness remain pending.
No extra cache reorganization or Q2 live run. Full suite **359 passed / 8.63 s**.

Saved Q2 trace proves model repair dropped the separate English mention; actual
normalization did not remove it. Existing separate entities can transport both
names (offline fixture: Chinese unresolved, PDAC verified, no synonym merge).
Reliable automatic candidate/scope linkage needs an explicit contract; source
span/search-candidate proposal delivered without changing Planner/Manifest or
lowering source identity checks. Original six full-quality result remains 0/6.
Details: docs/GTC_FIELD_HANDOFF_REVIEW_20261109.md; artifacts:
outputs/gtc_field_contract_20261109/.

## 2026-11-09 generic coverage and source-alias repairs

Added native execution coverage references distinguishing collected elsewhere,
partial/truncated, queried-empty, errors and unexecuted operations. Original gap
prose and typed decisions are retained; exact cached snapshots reuse the existing
one-round context/reorganization path. No keyword gap deletion or separate judge.
Q1 saved-execution reorganization: 572.503 s, 12 NIM, zero new source calls;
11 groups references validated, 29 snapshots reused in one group. Final 11 flags
classify as 9 partial and 2 queried-empty, with no observed prior TOP1/POLE/POLD1
cross-packet false gap in this batch. Native-record pointer selection still needs
review; this is not new end-to-end or full scientific acceptance.

Shared exact source-alias verification now serves standalone and V2 resolvers.
Official native identities confirm PDAC, SHP2 and FAK aliases; CLDN18.2 is not
silently mapped to CLDN18. Q2 PDAC resolver replay and Q6 SHP2/FAK resolver-only
replay pass with cached native responses. One fresh Q2 run still fails: repaired
Planner selected only the Chinese disease mention, source search returns zero
candidates; 77.952 s, 2 NIM, 1 source call, no organizer. No second batch started.

Full offline suite: **346 passed in 7.16 s**. Round total: 14 NIM and 17 new source
wrapper calls (16 official schema/alias probes + 1 Q2); no Q1 source refresh.
Per-batch source hashes stayed fixed. Original six-question full quality result
remains **0/6**. No general filters, tissue/isoform sources, Agent2 inference,
Qwen comparison or poster added. Existing free-text requirements cannot establish
first-Plan coverage; a minimal typed requirement/binding contract is proposed,
not implemented. Details: docs/GTC_GENERIC_REPAIRS_20261109.md.

## 2026-11-09 six-question hosted diagnostic and repair regression

Frozen six original questions and minimum delivery criteria before production
`run_query`; no per-question rubric/answers supplied to Planner. Initial connected
batch: generic first-pass Planner 2/6, organization delivery 1/6, complete
minimum-quality delivery **0/6**. Total 1096.052 s, 22 NIM calls (11 planning,
11 organization), 44 source wrapper calls, zero real supplementation. Connection-
restricted attempts are retained separately (24 APIConnectionError attempts).

Q1 returned native PDAC material and valid references but retained eight unmapped
flags including cross-packet false gaps. Q2/Q3/Q5 stopped at alias/Chinese/isoform
resolution; Q4/Q6 additionally exposed the same generic defect: repair removed
unimplemented filtering/tissue-expression requirements, then passed runtime checks.
Do not count those Plans as research-quality successes.

Added a scoped runtime repair regression check preserving unresolved operations
instead of deleting/substituting them to pass. Exact captured Q4/Q6 deletion
patches now fail in offline replay. Full offline suite **323 passed in 5.96 s**
(baseline 316 passed in 5.53 s). This does not validate arbitrary first-Plan
requirement coverage. Live Q4/Q6 retests and limits are recorded separately in
docs/GTC_SIX_DIAGNOSTIC_20261109.md; source snapshots and hashes are preserved.
Retest Q4: 43.919 s, 1 NIM/1 source call; first Plan still leaves filtering as
text-only post-processing, then resolution blocks. Retest Q6: 309.012 s, 4 NIM/
0 source calls; unavailable requirements retained, blocked at Planner. The new
check rejected a deletion on live attempt 3. Neither retest meets delivery quality.
Connected original+retest total: 1448.983 s, 27 NIM, 45 source wrapper calls.
No new filtering/tissue/isoform source capability, Agent2 inference, poster or
Qwen comparison was added. Cross-group false gaps remain unresolved.

Artifacts: outputs/gtc_six_diagnostic_20261109_network/ (original six),
outputs/gtc_six_diagnostic_20261109_repaired/ (affected-question retest and replay).

## 2026-11-08 executable hosted workflow: completed with unresolved source gaps

Implemented shared Planner/executor capability checks, native-ID evidence inventory,
distinct native Open Targets drug counts, and executable ranking. Undefined
tractability_score is rejected; native modality/label/value is retained. New
`agent.py run-query` connects hosted natural-language planning to execution,
organization and existing bounded follow-up. Plan-only research mode is unchanged.

Fresh original PDAC question: 2 Planner calls (one acceptance-guided repair),
6 successful steps, 35 database calls, 11 organized groups, 430.965 seconds total.
All groups passed reference checks; no manual Plan editing. This is not a
first-pass success or expert scientific approval. Five gaps remain unmapped:
Open Targets/ChEMBL truncation and missing target-drug material. No supplemental
network call occurred in this run. Earlier exact-PMID follow-up success remains
a separate fixture, not evidence that this PDAC run supplemented its gaps.

Artifacts: outputs/gtc_complete_workflow_20261108/. Details and CLI:
docs/GTC_EXECUTABLE_WORKFLOW.md. Offline suite: **316 passed in 5.88 seconds**.
Qwen comparison has not been executed. Historical failure below is preserved.

## 2026-11-08 fresh natural-language end-to-end test (failed at execution boundary)

User requested one full-architecture test and a Qwen comparison methodology.
Fresh hosted-NIM run of the original PDAC therapeutic-target question: Planner
passed schema, existing operation rules and case acceptance on its first call,
27.531 s (maximum four repair attempts allowed, none used). Generated Plan was
not manually edited. Executor preflight rejected stratify_target_evidence_layers
(unimplemented) and rank_targets secondary known_drug_count/tractability_score
(no executable native-score binding). **0 database calls; organization/follow-up
not run. End-to-end completion 0/1**, total 27.634 s. This is a catalog/executor
contract gap, not evidence that the complete architecture has passed.

Artifacts, original prompts/response/Plan/settings and source hashes:
outputs/architecture_e2e_20261108/. No production behavior was changed for the test.
Actual cost: one NIM call; Qwen was not started. Local settings read as qwen3:14b,
8192 context, 4096 generation limit, temperature 0. Model digest/quantization and
hardware must be captured before a formal new baseline run.

docs/GTC_QWEN_COMPARISON_PLAN.md proposes controlled current-code model comparison,
separate deployment comparison, stage-specific denominators, independent evidence
selection and cache/follow-up metrics, fixed snapshots and a small paired pilot.
Verified existing split is 12 development + 6 internal_holdout; historical old-code
Qwen results are not a causal model comparison. No new Qwen measurements claimed.

## 2026-11-08 conditional automatic follow-up connected

Existing organization CLI routes now continue through `automatic_followup.py`:
source-/question-grounded NCT, PMID, PMCID and cursor candidates -> organizer
selects optional followup_request_id -> Python checks all current-run records
and deduplicates -> exact lookup or one same-query page -> source-linked context
-> re-organize only affected groups. No guessed IDs, new free-form queries,
hidden retries, or second supplemental round. Unmapped/failed/exhausted gaps stay
visible. Cached material is reused rather than fetched again.

Preserves initial results, original source pointers, request-to-flag links,
supplemental raw calls, new snapshot IDs, final organization and verification.
Explicit not_found/unavailable/error remain distinct. Full-text XML passes through
the same source bridge, but live full-text success remains unverified.

Live cached NCT01767311 fixture -> missing PMID40042496 abstract -> real Europe PMC
lookup -> final native abstract/citation selection, zero remaining flags. Two NIM
calls (23.375 s, 9.000 s) plus one source lookup; no repeated trial request. This
tests the follow-up path, not fresh Planner generation or broad model quality.
Artifacts: outputs/automatic_followup_20261108/. Semantic review stays needs_review;
reference validity is not expert approval. See docs/AUTOMATIC_FOLLOWUP.md.
Full offline suite: **303 passed in 5.24 s**, including existing saved-response
compatibility and the new bounded follow-up integration cases.

## 2026-11-08 tool execution -> evidence organization connected

`execution_organization.py` converts four-source native execution responses into
the existing source_material_v2 organizer input, verifies copied values/URLs/
timestamps/call IDs/pointers, invokes hosted NIM once per group and runs existing
source verification. CLI: `execute-plan --organize` or `organize-evidence
--execution ... --output ...` for saved execution without re-fetching. Original
execution, prepared material, raw model results and verification remain traceable.

Native Open Targets target IDs now join association/drugs/tractability into one
organization packet; other source groups remain separate. Full prior PDAC data:
223 native records, 13 groups prepared offline (not 13 live model evaluations).
Live small PDAC–KRAS case: 4 source calls, three organizer iterations using 5 NIM
calls total. First call-level packets caused false cross-packet gaps; prompt-only
revision still left one. Final target-grouped v3: one call, 14.938 s, expected
source fields selected, zero gaps, reference checks pass. Semantic verification
still needs_review; do not call this expert approval or broad model robustness.
Artifacts: `outputs/plan_organization_20261108/`, especially organization_v3.json
and four_sources_v3.preparation.json. See docs/EXECUTION_ORGANIZATION.md.
Final offline suite: **288 passed in 5.51 s**; existing saved-output compatibility
also passes. No API keys or model defaults changed.

Remaining: global gap reconciliation / automatic supplementation, unsupported
Plan analysis operations, and broad multi-source model quality validation.

## 2026-11-08 Plan -> tools execution bindings

Added `plan_execution.py` and `agent.py execute-plan --plan ... --output ...`.
Supported V2 operations now resolve identities, discover targets, query exact
pairs/scores, retrieve target drugs/tractability, search trials/literature, and
rank retrieved association scores. Four-source mappings use verified upstream
IDs, native UniProt/ChEMBL component mappings and bounded source search calls.
Each call saves arguments, source URL, raw response and timestamps; downstream
errors block dependent steps without inventing empty evidence. Unsupported source,
operation, filter, aggregation or ranking fails before network calls.

Full suite: **277 passed in 5.06 s**, including 17 new executor tests and PAI-1
exact-ID regression. Final CLI live fixture: **6/6 steps, 37 calls, 20.43 s**,
no model requests. PDAC resolves to MONDO_0005184; 10 targets, native drug and
tractability records, ChEMBL 20/126 mechanism records (mapping also truncated),
ClinicalTrials.gov 20/704, Europe PMC safety-topic candidate documents 20/21599.
Artifacts: `outputs/plan_execution_20261108/plan.json`, `execution_v2.json`;
first-run output retained. Fixture is manually authored, not a Planner benchmark.

This completes the supported source-execution layer, not arbitrary operation-table
semantics or the GTC end-to-end flow. Free-text stratification/custom filters and
ranking remain unsupported; existing full PDAC v4 still cannot execute unchanged.
Organizer input conversion and automatic gap-to-follow-up orchestration remain
separate work. Exact NCT/PMID/full text are still separate follow-up adapters.
See `docs/PLAN_TOOL_EXECUTION.md` for bindings and limitations.

## 2026-11-08 ClinicalTrials.gov / Europe PMC callable source tools

User requested both sources support their relevant operation needs. Confirmed
first-page 20/source/operation, Europe PMC metadata+abstract+full-text links,
relevance first with no default year restriction; full text only when needed.
Implemented bounded search and exact PMID lookup in query_europepmc.py, optional
PMCID XML retrieval, and bounded search in query_clinicaltrials.py. Registered
search/exact/full-text wrappers in DISEASE_TARGET_TOOLS for the existing worker.
Planner remains tool-free; V2 execution/compiler and organizer integration remain
pending. One page per adapter call; cumulative operation budgets require the
pending executor, not merely tool registration.

Offline suite: **260 passed in 5.42 s**. Live study search returned 20/792 and a
continuation token; NCT01767311 exact lookup succeeded. Literature search returned
20/16725 and a cursor; PMID33865446 core lookup succeeded. Two publicly marked OA
full-text requests (PMC8053280, PMC13539521) returned HTTP 500; both errors saved,
full-text live success remains unverified. No model calls or automatic pagination.
Initial live launch was blocked by approval-review usage limit; user continuation
then succeeded through normal approval. See docs/SOURCE_TOOL_CAPABILITIES.md and
outputs/source_tools_20261108/ for contracts, operation boundaries and evidence.

## 2026-11-08 GTC scope corrected by user

GTC must demonstrate natural language -> Plan -> automatic tools -> organization
-> necessary automatic follow-up -> updated final delivery, within Agent 1.
Do not substitute the previously narrowed organizer-only scope. Current component
tests are not end-to-end results. Poster production stays deferred. Detailed
acceptance boundary is recorded at the top of docs/GTC_SUBMISSION_DRAFT.md.
Implementation remains incomplete: V2 execution mapping and organizer-to-follow-up
integration are missing; source adapters must actually supply declared operation
outputs. Follow-up is conditional and respects the existing one-round policy.

## 2026-11-07 study-subject linkage repair and live revision batch

Active organizer contract is now `source_material_v2`. Python builds NCT study
subjects from native Open Targets/registry locator fields, narrowing by explicit
study IDs in the original question. A unique subject is inherited by gaps;
multiple subjects require subject_ref. Python attaches existing locator IDs,
independently of whether missing_material repeats the NCT. Explicit conflicting
study locator selections are rejected. A requested but uncollected study retains
an empty locator list, never inheriting another study. No automatic retrieval is
added; this is NCT study linkage, not a general entity resolver. Historical v1
responses remain validated under their original contract.

Changed evidence_selection/preparation, run_nim_evidence and verification; updated
architecture/preparation documentation. Offline suite **242 passed in 5.40 s**,
including all three real empty-link failures, mixed studies, unknown/conflicting
subjects and absent sources. Original responses are not changed.

Six new frozen NIM calls under `outputs/gtc_pilot_subjects_v2_20261107`:
direct applicable gap links **3/3**, versus baseline 0/3; required references 6/6;
requested outcome exact in 3/3 result-bearing runs; all copied values match
snapshots in 6/6. Strict minimal-set agreement 5/6. Median stream latency 25.867 s,
range 13.437–70.359 s. No hidden retries or retrieval calls. Code hashes remained
unchanged during the batch. See engineering_review.json for raw/assembled links.

The requested linkage defect passes this scoped check. Full protocol does not:
results_2 overselected metadata and described the absence of the result in Open
Targets as a gap even though the registry result was supplied and selected.
This remaining packet-vs-source completeness issue is separate from provenance
linkage. Existing Open Targets field-collection warnings remain needs_review.
Baseline artifacts are unchanged. No poster work started.

## 2026-11-07 GTC scope freeze and six-call evidence-organizer pilot

Current priority is GTC submission only. User requested completing the scope
and fixed evaluation first, deferring poster/material production. Documented
scope and protocol in `docs/GTC_EVALUATION_PROTOCOL.md`; final pilot report in
`docs/GTC_PILOT_RESULTS.md`. No production implementation changes in this batch.

Two frozen views of NCT01767311, three repetitions each, six NIM calls, no SDK
retry or retrieval. Inputs, hashes, responses and reviews are saved under
`outputs/gtc_pilot_20261107`. All six complete and preserve requested references;
all three result-bearing runs select and exactly retain Month 12 ADCOMS. Strict
minimal-set agreement is 4/6 (two runs add contextual source units). Missing-result
descriptions are correct in 3/3 reference-only runs, but direct gap source links
fail in 3/3: model IDs empty and no explicit identifier in the gap prose.
The deterministic explicit-ID fallback consequently adds no links.

Median API stream latency 20.688 s, range 11.703–34.047 s. Engineering review
compares all selected values to saved raw snapshots. Existing collection warnings
remain. Evaluation complete, overall protocol not passed. This is a repeated
development case, not general accuracy or NVIDIA-vs-other-model performance.
No poster work started. Do not describe source-link fallback as generally solved;
the earlier successful replay used an explicitly named NCT absent in this batch.

## 2026-11-07 focused follow-up: responsibility boundary only

Completed the first architecture-review action only. The current natural-language
Planner prompt and `stratify_target_evidence_layers` description now assign
Agent 1 source-grounded evidence organization and Agent 2 scientific sufficiency,
strength, efficacy and causality assessment. Evidence dimensions may overlap;
combining drug and tractability records does not justify a highest-support tier.
Positive/negative/inconclusive labels must be explicitly source-reported;
otherwise retain native observations without a scientific verdict. Source-based
sorting remains allowed under existing data/operation requirements.

Preserved operation names, `target_translation_layer`, output schemas, validator
decisions and tool behavior. Updated `docs/ARCHITECTURE.md` and the prompt/catalog
regression check. Full offline suite: **236 passed in 5.89 seconds**. No NIM call
or retrieval was made; model compliance with this latest wording is unverified.
The v4 Plan remains failed. Tool-contract alignment, acceptance redesign and
feedback-driven live repair tests are still pending, outside this focused change.

Latest implementation update: 2026-11-07, Agent 1 source-material handoff
(details in the dated entry below).

Last framework confirmation: 2026-09-15

## Canonical source directory

The shared canonical source is:

```text
https://github.com/bao-kai/ncku-drug-discovery-agent1
```

The current local checkout is `D:\NCKU_Drug_Discovery`. Source code, tests,
and documentation must be updated through this repository. `outputs/` contains
generated artifacts, not a second source tree. Older copies are historical only.
## Confirmed scope

Only Agent 1 and Agent 2 are in the current project scope. Later mechanism and
decision agents are deferred.

### Agent 1: Evidence Acquisition Agent

Agent 1 is the only agent allowed to use external data-retrieval tools. It:

- supports a specified disease and target;
- supports disease-only target exploration;
- ranks automatic target discovery by the Open Targets overall association
  score and selects the top 10 targets;
- uses Open Targets, Europe PMC, ClinicalTrials.gov, and ChEMBL;
- retrieves a controlled ChEMBL summary during the initial collection;
- performs deeper ChEMBL or other evidence retrieval when Agent 2 submits a
  structured evidence request;
- validates identifiers, provenance, pagination, truncation, and schemas;
- preserves raw evidence separately from derived summaries; and
- produces the Stage 1 evidence package consumed by Agent 2.

The previous Evidence Interpreter is part of Agent 1 and is renamed the
`Evidence Synthesizer`. It is not Agent 1B and must not occupy the Agent 2 role.
The Evidence Synthesizer may be implemented as an internal sub-agent. It has no
external retrieval tools and may only interpret evidence already retrieved and
validated by Agent 1. Its model-generated interpretation must remain separate
from database facts and raw evidence.

Agent 1 internal responsibilities are:

```text
Research Planner
-> Tool Runner
-> Evidence Validator
-> Evidence Synthesizer
```

### Agent 2: Target-Drug Evidence Analysis Agent

Agent 2 has no external retrieval tools. It:

- accepts only schema-valid Agent 1 evidence packages;
- analyzes disease-target-drug evidence;
- organizes mechanisms of action, activity, potency, selectivity evidence,
  molecular properties, clinical maturity, and available ADMET evidence;
- distinguishes database facts, derived comparisons, unknowns, and model
  interpretations;
- submits a structured `EvidenceRequest` to Agent 1 when required evidence is
  missing; and
- produces a `TargetDrugLinkCard` without inventing evidence or scores.

## Confirmed top-10 definition

"Top 10" means the top 10 candidate targets in disease-only exploration,
ranked initially by the Open Targets overall association score. It does not
mean limiting every target to only 10 underlying evidence records.

## ChEMBL responsibility

ChEMBL is a data source used through Agent 1. Agent 2 never queries ChEMBL
directly.

The collection strategy is:

```text
Initial Agent 1 run: controlled ChEMBL summary
Agent 2 review: identify missing evidence
Agent 2 -> Agent 1: structured EvidenceRequest
Agent 1: focused deep retrieval
Agent 2: final TargetDrugLinkCard
```

## Shared development rules

1. Check this file and the current schemas before changing Agent 1 or Agent 2.
2. Do not modify the older `work` project copy.
3. Keep database facts and LLM interpretation in separate fields.
4. Preserve raw identifiers, source references, retrieval time, and limitations.
5. Do not reinterpret Open Targets scores as probabilities or clinical success
   rates.
6. Do not add a project-defined confidence score until the research team defines
   its calculation.
7. Prefer backward-compatible schema additions; use a new schema version for
   semantic or structural breaking changes.
8. Update this status file when an agreed framework decision changes.
9. Agent 1 outputs must preserve complete raw records and also provide a
   deterministic expert-review view so domain experts can decide the future
   database classification without reading an unstructured raw JSON dump.

## Next design work

- Define tool input/output contracts for the four Agent 1 data sources.
- Define `Stage1EvidencePackage` for specified-target and top-10 discovery modes.
- Define Agent 2 `EvidenceRequest`.
- Define `TargetDrugLinkCard`.
- Define bounded collection and Agent 1/Agent 2 handoff stopping conditions.

## Implemented disease-only discovery

Agent 1 now provides a deterministic `discover-targets` CLI mode. It resolves
the disease, requests the selected number of associated targets, sorts by Open
Targets overall association score, and emits schema-valid candidate target
records with datasource scores and provenance. The v1 default is the confirmed
top 10. This discovery step intentionally does not download underlying evidence
records and does not use Ollama.

## Implemented Agent 1 Research Planner framework

Agent 1 now has a Qwen/Ollama `Research Planner` with no retrieval tools. The
`plan` command deterministically resolves disease/target identities first,
then produces a schema-validated plan. Disease-only planning uses the current
top-10 discovery result and creates one subplan per target. Open Targets,
Europe PMC, ClinicalTrials.gov, and ChEMBL are all available; the Planner
selects the sources needed for the question using only registered tool names.
LLM changes to verified IDs, mismatches between selected and planned sources,
invalid tool mappings, and terms incorrectly labeled as
verified are rejected; the model receives at most two repair attempts.

The existing `discover-targets` and `agent1` commands remain deterministic and
do not require an LLM. `agent1-planned` is a separate entry point. Until
per-source collection policies are established through data-volume testing,
it validates and saves the plan, then stops with
`collection_policy_not_configured` without evidence retrieval.

Free-text entity resolution no longer permits the Research Planner to silently
select a non-exact first search hit. Ambiguous disease or target text stops
before Qwen and returns candidate IDs; the user can explicitly select with
`--disease-id` or `--target-id`. Verified entity records are reattached by
Python after planning, so the LLM cannot clear or alter query text, IDs,
canonical names, symbols, synonyms, or provenance.

## Implemented Query Manifest contract

`Agent1ResearchPlan` schema version 1.1 now contains a mandatory pre-retrieval
`QueryManifest`. It records the original question, one of the six required final
query categories, verified entities, query path, target expansion strategy,
evidence requirements, selected sources, filters, ranking instructions, and the
Planner's selection reason. The current implemented inputs use `single_hop` for
disease-only discovery and `evidence_directed` for a specified disease-target
pair. Disease-only plans retain both `select_then_expand` and
`expand_all_top10`; Qwen chooses and explains the strategy. Python rejects
changes to verified disease/target identities, invalid paths, or incompatible
strategies before any retrieval can begin.

## Planner acceptance phase 1

All 18 natural-language research questions supplied by the research team are
now formal Planner acceptance cases. Phase 1 evaluates the generated plan only
and must not execute retrieval. Each case declares the expected entities,
research intent, required operations and dependencies, candidate data sources,
filters, ranking, aggregation, and safeguards. The six query characteristics
are descriptive metadata for indexing and coverage; they do not substitute for
the plan graph and are not the Planner's training target.

`QueryManifestV2` is the plan-first acceptance contract for these complex
questions. It represents unresolved or verified entities, ordered plan steps,
dependencies, source assignments, outputs, filters, ranking, aggregation,
completion criteria, and safeguards. The deterministic acceptance evaluator
checks plan semantics without calling Open Targets, Europe PMC,
ClinicalTrials.gov, ChEMBL, Ollama, or any other retrieval service.

The `plan-query` CLI is now the phase-1 natural-language entry point. It sends
the complete question to a tool-free Planner and validates the response as
`QueryManifestV2`; it does not resolve entity IDs or call research databases.
Unverified entities remain explicitly unresolved for a later execution phase.
Offline Planner and acceptance tests pass. The first live qwen3:14b structured
output completed in about five minutes and produced a schema-valid file, but it
failed the semantic acceptance case: the model invented a disease ID and
verification status, used incompatible operation names, and omitted required
ranking and safeguards. Plan-only validation removes any model-supplied
identity authority by clearing IDs/canonical names and forcing
`resolution_status=unresolved`.

Acceptance is now blind on the first attempt: the selected case is compiled
into a hidden rubric containing required capabilities, forbidden conditions,
optional paths, and reviewed operation equivalences, but that rubric is never
serialized into the Planner prompt. Only the user's question and generic
planning rules are visible. After hidden scoring, a repair attempt receives
only the concrete missing items and incorrect claims from its own prior Plan;
the complete expected Plan and research intent remain hidden. At most two
repairs are allowed.

Every attempt records wall time, schema validity, semantic gaps, corrected
unverified identity claims, repair feedback, available backend token/duration
metadata, and proof that evidence collection remained disabled. The CLI saves
this as a sibling `.report.json` file and saves a Plan only when hidden
acceptance passes. The earlier 25-minute guided run remains historical evidence
of model latency, not a blind capability result. No live model batch has been
run under the new blind protocol yet.

The first blind live run (`pdac_known_targets`, 2026-08-25) completed three
schema-valid attempts in 1455.53 seconds and failed hidden semantic acceptance.
Attempt 1 lacked recognized target discovery/ranking capabilities, both required
safeguards, and the association-score ranking key. Attempt 2 improved source and
safeguard coverage but lost the recognized disease-resolution capability and
still lacked the ranking key. Attempt 3 regressed toward the first attempt.
No retrieval tool ran and no Plan file was accepted. The diagnostic report did
not retain each rejected candidate Plan, so this result cannot yet distinguish
a genuinely missing research step from an unregistered but semantically
equivalent operation name. Rejected candidate retention is required before the
next blind run.

The pre-rerun repair work is now complete. Every rejected attempt retains its
normalized candidate Plan and raw structured payload, plus actual and
unrecognized operation names. All blind prompts include the same general Agent
1 operation catalog; the catalog does not identify which operations a specific
question should use. Ranking keys use a controlled equivalence map.

Repair attempts now receive the prior candidate Plan, concrete missing and
incorrect items, and an explicit preserve list for capabilities that already
passed. The evaluator records regressions when a later attempt loses a
previously accepted capability. Unknown operation names remain visible for
review instead of silently disappearing or automatically being treated as
equivalent. These changes passed the full offline suite; no new live model run
or retrieval was performed during the repair.

The approved `blind_v2` rerun completed on 2026-08-27 in 753.37 seconds (three
schema-valid attempts, zero retrieval). Candidate retention showed that attempts
2 and 3 did contain disease resolution, disease-target discovery, target
ranking, correct dependencies, and both required safeguards. Hidden acceptance
still failed for two evaluator representation gaps: `discover_targets_per_disease`
was present in the general catalog but not registered as equivalent to
`discover_targets`, and the model encoded `overall_association_score` as the
value of `ranking.sort_by` while the evaluator checked only ranking dictionary
keys. This is a confirmed false negative, not evidence that the Planner lacked
the research strategy. Total time improved by about 48% from blind_v1, and no
accepted capability regressed during repair.

The confirmed false-negative gaps are fixed: `discover_targets_per_disease` is
now a reviewed equivalent of `discover_targets`; ranking validation recognizes
canonical fields supplied through `sort_by`, `rank_by`, or `order_by`; and
Python overwrites model-generated `generated_at` values with the current UTC
runtime time. Offline replay of blind_v2 attempt 2 now passes every hidden
rubric field with zero missing items and zero retrieval. The original report is
preserved unchanged as historical evidence; no additional Qwen run was needed.

The subsequent `blind_v3` end-to-end run on 2026-08-27 was manually stopped
after more than 40 minutes. Ollama remained in `Stopping...` for over ten
minutes while the waiting Python process accumulated no additional CPU time,
indicating a stalled response-finalization/unload path rather than productive
thinking. No Plan or report file was written, no retrieval ran, and blind_v1/v2
artifacts were unchanged. Before retrying, the runner needs a per-attempt
timeout and incremental diagnostic checkpoint so a stalled later repair cannot
discard completed earlier attempts.

The timeout/checkpoint safeguard is now implemented. Defaults are 720 seconds
per model attempt and 1800 seconds per question, chosen from observed healthy
attempts (up to about 697 seconds) and healthy three-attempt runs (about 24
minutes). A hard wall-clock timeout stops further repair attempts, returns a
diagnostic failure, and never starts retrieval. The sibling report is written
after every completed attempt and again at final status, retaining candidate
Plans even if a later model call stalls. Environment overrides are documented
in `.env.example`.

The guarded `blind_v4` rerun completed successfully on 2026-08-27 in 945.30
seconds. Attempt 1 took 664.26 seconds and independently selected disease
resolution plus per-disease target discovery; it lacked target ranking, the
discovery-to-ranking dependency, both required safeguards, and the association
score ranking field. Attempt 2 received only its prior Plan and diagnostics,
preserved both accepted capabilities, added `rank_targets`, and passed every
hidden rubric field in 281.04 seconds with no regression. Python wrote the
current UTC `generated_at`. The final Plan and report were saved, and retrieval
remained zero. This is the first successful end-to-end blind acceptance result
for `pdac_known_targets` under the corrected protocol.

On 2026-08-29, three unchanged-program stability runs all completed normally
but failed final acceptance after two repairs. Every repair added the required
ranking operation, dependency, safeguards, and `overall_association_score`, but
used `ranking.criteria` or `ranking.sort`, which the evaluator did not
consistently recognize. This isolated a Plan-contract mismatch rather than a
missing research concept. `QueryManifestV2` now defines ranking with
`primary_metric`, `direction`, and `secondary_metrics`. Legacy `sort_by`,
`rank_by`, `order_by`, and ordered `sort` forms are normalized; `criteria` is
rejected as ambiguous and must be repaired. The Planner prompt and deterministic
evaluator use the same contract.

On 2026-08-30, the 18 acceptance cases were reviewed as a capability matrix
rather than six training classes. Twelve cases are marked `development` and six
capability-balanced cases are marked `internal_holdout`. The reviewed rules now
separate disease association from drug/tractability evidence, bound no-drug
claims by source and date, treat shared-disease scores as comparison rather
than synthetic ranking, require classify/count before mechanism ranking, and
flag regulatory and specialized expression confirmation gaps. The authoritative
human-readable map is `PLANNER_CAPABILITY_MATRIX_V1.md`. This changed acceptance
specifications only; it did not change the Planner prompt or run the model.

The first blind development run under the reviewed two-layer target rubric
failed after 1144.53 seconds. Attempt 1 produced only disease resolution and
associated-target discovery; it omitted drug evidence, tractability, evidence
stratification, ranking, ChEMBL, and the required safeguards. Attempt 2 hit the
720-second limit before returning a candidate. This was a genuine planning gap,
not an evaluator alias problem. The general Planner policy now defines
"therapeutic target" as distinct disease-association and translational-support
evidence layers and prohibits prose sentences in identifier fields. It does not
include PDAC-specific steps or the hidden case rubric.

On 2026-09-02, the operation registry was redesigned after project review. One
authoritative `OPERATION_TABLE` now owns canonical operation IDs, reviewed
equivalents, Chinese capability boundaries, and approval state. Python
normalizes reviewed aliases to canonical operations. A capability absent from
the table must be emitted as `proposed_new_operation` with a proposed name and
reason; it blocks acceptance and execution until human review adds it to the
table. The former catalog, equivalence, and semantics views are derived from
this table rather than maintained independently.

Planner limits were widened to 1200 seconds per model attempt and 3600 seconds
per question. Ollama `keep_alive` defaults to 30 minutes. The previous daemon
thread deadline only stopped Python from waiting and could leave Ollama stuck
in `Stopping`; timeout cleanup now requests `ollama stop`, polls for model
removal for up to 90 seconds, and records generation timeout, stop request,
Stopping detection, cleanup success, cleanup error, or stopping timeout in the
attempt report. The server is not automatically killed or restarted.

The operation-table prompt now supports a reversible experiment controlled by
`PLANNER_OPERATION_CATALOG_MODE`. `grouped_compact` retains every canonical ID
and reviewed equivalent, groups them by capability, and expands only eight
confusion-prone boundaries; `full` restores all 64 expanded descriptions. The
compact view is 5374 characters versus 7057 for full (23.8% shorter). In the
first real compact run, attempt 1 finished in 475.95 seconds versus 645.08
seconds for the preceding full-table run, but still produced only disease
resolution and target discovery. Attempt 2 hit 1200 seconds. Ollama remained in
`Stopping` throughout the 90-second cleanup grace period, so the report
correctly recorded `ollama_stopping_timeout=true`; the model disappeared later.
The compact experiment improved latency for one first attempt but did not yet
improve Plan completeness.

On 2026-09-03, the default operation-catalog mode was restored to `full` to
prioritize planning quality. A separate, reversible `plan-query-staged` route
was added instead of replacing `plan-query`. Its first model stage creates
atomic research needs without operation names. Python then searches the entire
authoritative `OPERATION_TABLE` and gives the second model at most five
candidate operations per need. The second model may select only a supplied
canonical candidate; otherwise it must propose a new operation and execution
is held for human review. Python owns `original_question`, compiles
`QueryManifestV2`, and performs the existing hidden semantic acceptance. Both
stages remain Plan-only and report zero retrieval tools. Intermediate strategy
and mapping checkpoints are saved before the next expensive stage.

Automated coverage now includes candidate retrieval, rejection of candidates
outside the shortlist, the human-review path for new operations, exact question
preservation, JSON mapping input, checkpoint output, and hidden acceptance.
The full suite passes 67 tests; the only warning is the pre-existing inability
to write pytest's optional cache directory.

The first real staged run used the `pdac_known_targets` development case. Both
model stages completed without timeout: strategy took 387.06 seconds, operation
mapping took 231.72 seconds, and total runtime was 618.81 seconds. No retrieval
tool ran. The hidden acceptance failed because the strategy omitted explicit
disease resolution, target-drug evidence, and final target ranking; it also
declared required inputs without graph dependencies and omitted the required
score/safeguard/aggregation semantics. The mapper correctly selected only
shortlisted canonical operations, but cannot repair research needs that Stage 1
never created. This result supports keeping staged planning as an experiment
and adding a generic strategy-quality gate before operation mapping, rather
than replacing the existing planner now.

## 2026-09-04 few-shot experiment

Superseding the proposed additional strategy gate: keep the full-table single
Planner and test two synthetic demonstrations first. `planner_examples.py`
contains exact-pair/source-ranking and shared-target/filter-ranking plans with
brief rationales. They are experimental drafts, not expert-approved standards.
No acceptance case is embedded or reassigned; no weights are trained.
`PLANNER_FEW_SHOT_MODE=off|synthetic_v1` controls a reversible prompt addition;
the default remains off. Reports record the selected mode. `compare_few_shot.py`
uses development cases only, two repetitions in alternating mode order and
first attempts only (no repair), with timeout-triggered batch termination.

The initial real baseline at context 4096 was explicitly aborted and excluded:
Ollama logged a 3737-token prompt and a context shift after approximately 355
generated tokens (2045 discarded). Cleanup succeeded without Stopping timeout.
This is an observed context-retention confound, not proof that every earlier
planning failure had the same cause. Both arms of the new comparison use
16384 context tokens without changing the saved profile or model thinking.
Real comparison artifacts: `outputs/plans/few_shot_comparison_ctx16k_v1`.
Do not infer a few-shot improvement until matched runs and semantic review
are complete. No retrieval is enabled.
Automated regression: 73 tests passed (optional pytest cache disabled).
The batch has ended under its timeout guard: 3/8 runs attempted, two completed
Plans and one timeout; five not started. PDAC baseline failed at 698.02 seconds;
few-shot failed at 674.35 seconds. Few-shot added stratification and safeguards
but omitted upstream drug/tractability retrieval and ranking, and invented an
unrequested >0.3 score threshold. KRAS baseline exceeded 1200 seconds; stopping
remained incomplete through the 90-second grace period (total 1290.58 seconds).
The stop guard correctly prevented further requests. No server kill/restart
was performed. The first-attempt label excludes hidden-rubric repairs, but not
the underlying structured-output agent's possible format retries. The server
log showed multiple underlying requests during the KRAS attempt. Only one
matched pair exists, so stability/generalization and speed benefits are not
established. Detailed semantic review is in the comparison folder's REVIEW.md.
Subsequent API verification showed the model had unloaded; this does not change
the recorded cleanup timeout. The terminated batch was not auto-restarted.

### 2026-09-05 model-call diagnostics

Planner reports are upgraded additively to schema 1.1. Every real Planner
attempt now attaches a thread-safe callback recorder and stores each underlying
chat-model call separately: actual input messages, raw response, timing, status,
parent/run IDs and error details. This exposes structured-output retries that
were previously visible only as multiple Ollama server requests. When the outer
deadline elapses, an unfinished call is marked `timed_out`; completed calls are
retained before the checkpoint is written. Injected test agents do not capture
by default, but the behavior can be enabled explicitly. The diagnostic path
does not alter prompts, operation selection, acceptance rules, thinking,
timeouts or retrieval policy. Raw traces remain local and may contain the full
user question. Automated regression: 75 tests passed.

The real no-example KRAS diagnostic reproduced the timeout and identified the
retry chain. Five underlying calls occurred inside one outer attempt: four
completed in 269.66, 190.81, 291.81 and 228.98 seconds; the fifth was timed out
at 309.54 seconds. Calls 1-4 failed because `characteristics`/`generated_at`
were missing, `characteristics.primary` was missing, `primary` was an object
rather than an allowed string, and resolution output names were used as entity
references. No candidate reached semantic acceptance. The confirmed immediate
cause is structured-output correction retries, not hidden-acceptance repair.
The last candidate also omitted explicit mechanism retrieval and invented an
inhibitor-only filter and minimum-three-drugs criterion. Detailed findings are
in `outputs/plans/kras_model_call_diagnostic_v1/DIAGNOSIS.md`. No contract fix
has been applied yet.

The approved minimal contract edit was subsequently implemented: runtime
defaults `generated_at`, and the Planner prompt explicitly defines the
`characteristics` shape and the entity_refs/depends_on/outputs boundary. All 77
automated tests pass. The real KRAS rerun still timed out. It produced three
underlying calls (307.41 s, 371.22 s, then timed out at 612.00 s), versus five
in the preceding diagnostic. `generated_at` and `characteristics` errors were
eliminated, but the model repeatedly used prior output names as `entity_refs`.
Its later candidate added explicit mechanism retrieval yet also used drug-list
outputs as entity refs, misclassified KRAS variants as mechanism entities, and
introduced unsupported completion/extra-scope claims. No Plan reached
hidden acceptance and no retrieval ran. See
`outputs/plans/kras_contract_fix_v1/RESULT.md`. The prompt-only reference fix is
not sufficient; no further schema/normalization change has been made.

Safe reference normalization was then approved and implemented. During
`QueryManifestV2` validation, an unknown `entity_refs` value is removed only
when it is uniquely produced by a directly depended-on prior step; `depends_on`
preserves the data-flow edge and the correction is written to the attempt
report. Arbitrary, indirect or ambiguous unknown refs remain errors. Python
does not insert operations or infer replacement entities. Automated regression:
81 tests passed.

The real no-example KRAS rerun completed in one underlying call (289.63 s),
passed schema validation, and reached hidden semantic acceptance without a
timeout. Four direct output refs were safely removed and recorded. Semantic
acceptance still failed: KRAS variants were typed as mechanisms rather than
targets, three safeguards were absent, and the target-variant filter and
group-by-variant aggregation were missing. All required operations,
dependencies and sources were present. No retrieval ran. See
`outputs/plans/kras_reference_normalization_v1/RESULT.md`. This separates the
resolved serialization blocker from the remaining Plan-quality work.

The controlled few-shot comparison then resumed. Six valid first Plans were
evaluated: two KRAS pairs and one PDAC pair. All used one underlying call and
passed schema validation; none passed semantic acceptance. KRAS few-shot
consistently corrected entity types and two general safeguards, reducing rubric
gaps from 6-7 to 3, but always missed variant-specific safeguard/filter/
grouping. One run added unrequested ranking; the other did not. PDAC few-shot
added stratification/ranking labels but omitted upstream drug and tractability
retrieval, split one bilingual disease mention into two entities, and used
unsupported filters/ranking. Mean KRAS times were 298.29 s off versus 334.37 s
few-shot; the single PDAC pair was 392.43 s off versus 311.87 s few-shot, so no
speed conclusion is supported. The default remains off. Full analysis:
`outputs/plans/FEW_SHOT_EVALUATION_AFTER_CONTRACT_FIX_V1.md`.

## Implemented exact disease-target pair retrieval

Specified disease-target evidence collection now resolves the disease and
target identifiers first and filters Open Targets `associatedTargets` directly
with the verified Ensembl target ID. It no longer searches only the first 100
disease-associated targets, so a valid lower-ranked pair such as pancreatic
cancer and SERPINE1 (PAI-1) is not incorrectly reported as missing merely
because it falls outside that rank window. Exact-pair results do not claim a
rank within the disease target list.

### 2026-09-06 general operation-quality rules

The approved first version of the general operation rule table is implemented
in `operation_rules.py` and runs after `QueryManifestV2` schema validation but
before a Plan can be accepted. It contains five blocking/repair rules and three
warning-only rules. Blocking rules cover missing upstream inputs, incompatible
operation/entity types, analysis steps substituting source declarations for
retrieval, incomplete therapeutic-target evidence stratification, and missing
capability-specific safeguards. Warning rules conservatively flag explicit
aliases split into multiple entities, lost explicit variant comparison groups,
and numeric thresholds not present in the original question. Each finding is
stored in the attempt report and blocking findings become precise repair
feedback. No rule contains an answer to a specific acceptance case, no Plan is
silently research-rewritten, and warnings alone do not block acceptance.

This change did not modify the Planner prompt, enable few-shot examples, call a
real model, or retrieve evidence. Automated regression: 91 tests passed.

The first real-model check after this change used `pdac_known_targets`, the
full operation catalog, no few-shot examples, and Plan-only mode. The model
returned no structured candidate within the 1200-second attempt limit, so
neither schema validation, the new general rules, nor hidden semantic
acceptance could run. One underlying model call was recorded as timed out. The
runner requested `ollama stop`, detected `Stopping`, and recorded that unloading
did not complete within the configured 90-second grace period; total elapsed
time was 1290.90 seconds. A subsequent `ollama ps` check showed no loaded model.
No repair attempt or evidence retrieval ran. Diagnostics:
`outputs/plans/pdac_operation_rules_v1.report.json`.

At the user's request, the same real-model check was repeated with the per-attempt
limit widened from 1200 to 2100 seconds (35 minutes); the `.env` setting now
retains that reversible value. All other conditions remained unchanged. The
single underlying model call again returned no structured candidate and used
the full 2100-second limit. Stop was requested, `Stopping` was detected, and
the 90-second cleanup grace period also elapsed, for 2190.88 seconds total.
A subsequent `ollama ps` check showed no loaded model. Schema validation,
general operation rules, hidden acceptance, repair, and evidence retrieval did
not run because there was no candidate Plan. Diagnostics:
`outputs/plans/pdac_operation_rules_35m_v1.report.json`.

Ollama server-log diagnosis identified the cause. The actual request occupied
3883 of the configured 4096 context tokens before generation. After roughly 203
generated tokens, Ollama began repeated context shifts that discarded 2045
tokens at a time. With no `num_predict` bound, the second run generated about
14,256 tokens at roughly 6.58 tokens/second until the outer deadline. Thus the
model was actively generating rather than computationally frozen, but it was
progressively losing the original instructions and schema. This makes longer
wall-clock limits alone ineffective.

The immediate local fix keeps the full operation table and thinking, overrides
the development context to 8192, and adds a 4096-token `num_predict` limit to
`ChatOllama`. The 2100-second outer timeout remains. Runtime inspection confirms
`qwen3:14b`, `num_ctx=8192`, and `num_predict=4096`. No real-model rerun has yet
been performed after this fix. Automated regression: 94 tests passed.

The first real-model rerun with `num_ctx=8192` and `num_predict=4096` completed
and produced an accepted Plan instead of context-shifting indefinitely. Total
elapsed time was 1547.19 seconds across three outer attempts. Attempt 1 was
schema-valid but failed semantic and general-rule checks. Attempt 2 passed the
hidden semantic rubric but was blocked by general operation rules. Attempt 3
passed both. Underlying model-call counts were 1, 2, and 1 respectively; all
completed without an outer timeout. No evidence retrieval ran. Plan and report:
`outputs/plans/pdac_ctx8192_predict4096_v1.json` and its `.report.json`.

The accepted Plan is not yet judged fully research-safe. It retains an
unrequested `min_evidence_score=0.5`, correctly surfaced by the warning-only
`constraints_require_authority` rule. It also places `tractability_score` as a
secondary ranking metric in the discovery step before tractability evidence is
retrieved; this dependency defect is not currently detected by the rule table.
These are quality gaps in the acceptance/rule specification, not schema or
generation failures.

The reviewed general rule `analysis_metric_requires_available_evidence` is now
implemented as a hard error. It inspects known metrics in filters, ranking and
aggregation, maps each reviewed metric to its required evidence capability, and
requires that capability from the current operation or any transitive upstream
dependency. It does not guess the meaning of unknown custom metrics, avoiding
false blocking until those metrics are reviewed. Re-evaluating the accepted
PDAC Plan now correctly blocks `discover_targets_per_disease` because it uses
`tractability_score` before `retrieve_tractability`; the independent 0.5
authority finding remains warning-only. The rule table now contains six
blocking/repair rules and three warnings. Automated regression: 97 tests passed.

The next real-model PDAC rerun completed in 2242.70 seconds across three outer
attempts and seven underlying model calls. The final candidate passed the hidden
rubric and all current general rules. It removed the unsupported 0.5 threshold
and uses `tractability_score` only in the final ranking after the upstream
tractability retrieval, so the newly protected dependency is correct. No
context-shift loop, outer timeout, or evidence retrieval occurred. Artifacts:
`outputs/plans/pdac_metric_dependency_rule_v1.json` and its `.report.json`.

Manual review found a separate general integrity gap. The model declared
`pdac_associated_targets` as a top-level target entity even though it is a
generated collection/output name, not an entity explicitly mentioned by the
user. Downstream steps then used it in `entity_refs` rather than relying solely
on `depends_on`. Because the fabricated reference was predeclared, the existing
unknown-reference validator did not reject it. The Plan is mechanically
accepted but is not yet judged fully correct; a grounded-entity rule is still
needed.

The hard rule `declared_entities_must_be_question_grounded` is now implemented.
It accepts literal mentions, abbreviations and parenthetical aliases present in
the question after conservative text normalization, while rejecting entities
whose mention is absent or whose reference/mention duplicates a step output.
The prior `pdac_associated_targets` Plan is correctly blocked. The rule table
now has seven blocking/repair rules and three warnings. Automated regression:
100 tests passed.

The subsequent real PDAC rerun ended after 1722.36 seconds and three outer
attempts without an accepted Plan. All candidates were schema-valid, and none
recreated the fabricated collection entity; the third candidate contained only
the explicitly mentioned PDAC disease and passed all current general rules.
Hidden semantic acceptance still failed because the model inserted
`aggregate_category_distribution` between stratification and ranking without
creating the required target-translation-layer aggregation, and ranking was not
directly dependent on stratification. Manual review found this was not merely a
strict direct-edge false negative: the category-distribution operation did not
substitute for evidence-layer stratification, and the Plan also ranked by an
unretrieved `drug_approval_status`. The unsupported 0.5 threshold remained as a
warning. No evidence retrieval or timeout occurred. Diagnostics:
`outputs/plans/pdac_grounded_entities_rule_v1.report.json`.

The operation rules were extended after reviewing that failed candidate. The
existing metric-evidence rule now maps `drug_approval_status`, `approval_status`
and `approved_indication_count` to `approval_evidence`, provided by
`retrieve_approved_indications`. A new hard rule,
`operation_must_honor_capability_contract`, requires reviewed transformation
operations to provide a non-empty aggregation definition and prevents one
operation from claiming a reserved output belonging to another. It deliberately
does not require a case-specific aggregation key: for example,
`stratify_target_evidence_layers` may use any semantically clear key, while
`aggregate_category_distribution` may not claim the reviewed
`target_translation_layer` output as its own.

Offline replay of the real failed Plan now produces three separate blocking
findings: missing aggregation structure on stratification,
category aggregation impersonating that output, and ranking by
`drug_approval_status` without approval evidence. The independent unsupported
0.5 threshold remains a warning. The rule table now has eight blocking/repair
rules and three warnings. Automated regression: 105 tests passed.

The real-model PDAC rerun after generalizing the capability contract finished
without an accepted Plan after 3542.51 seconds. Attempt 1 was schema-valid but
failed both hidden acceptance and general rules. Attempt 2 was schema-valid and
passed the complete hidden acceptance rubric, but the general rules correctly
blocked fabricated collection entities, sources attached to analysis steps, and
a stratification step without an aggregation definition. Attempt 3 received
the repair feedback but exceeded the 2100-second per-attempt limit before
returning structured output. The timeout path requested `ollama stop`, detected
`Stopping`, and stopped waiting after the 90-second cleanup grace period. A
subsequent `ollama ps` showed no loaded model, so there is no persistent stuck
process. No evidence retrieval ran. Diagnostics:
`outputs/plans/pdac_generalized_capability_rules_v1.report.json`.

The repair flow now defaults to bounded local patches after the first
schema-valid candidate. The repair model returns only entity removals/upserts,
step removals/upserts, an optional complete final step order, or explicit
top-level field replacements. Python merges the patch atomically into the prior
Plan and reruns the full schema, operation rules, and hidden acceptance; a patch
cannot bypass any validator. If no schema-valid candidate exists, full Plan
generation remains necessary. `PLANNER_REPAIR_MODE=full_rewrite` restores the
former behavior for reversible comparison. Diagnostics now record the run's
repair mode and whether each attempt generated a full Plan or local patch.
The patch flow was subsequently hardened before real-model testing. Python now
derives a per-attempt repair scope from hidden-acceptance and operation-rule
findings, and rejects changes to unflagged entities, steps, and top-level fields.
Only a candidate that preserves all previously accepted capabilities and
strictly reduces the blocking-issue count is promoted as the next repair base;
non-improving candidates remain visible in diagnostics but repair rolls back to
the better Plan. Patch/schema failures are accumulated with the base Plan's
unresolved feedback instead of replacing it. Patch prompts use a relevant
operation-table subset consisting of operations already in the Plan plus those
explicitly named by diagnostics; first-pass planning still uses the configured
full catalog. Diagnostics record the authorized scope and whether a candidate
was promoted. Automated regression: 113 tests passed, including adding all
missing operations through a scoped patch and completing the hidden acceptance
case. No real-model run has yet been performed with the hardened patch path.

The first real-model run of the hardened patch flow used the PDAC known-targets
acceptance case and ended after 2392.62 seconds without a final Plan. Attempt 1
returned a schema-valid full Plan in 239.05 seconds. Attempt 2 correctly entered
`local_patch`, but the structured-output middleware made 24 underlying calls
and hit the 2100-second limit. Cleanup requested an Ollama stop, detected
`Stopping`, completed within the grace period, and left no model loaded. No
evidence retrieval ran.

These were not 24 independent research repairs. The model produced a substantial
patch on its first call, but copied the parent Plan's `schema_version=2.0` while
`QueryManifestPatch` required `1.0`, and omitted the patch's redundant required
`original_question`. The middleware repeatedly tried to repair those same two
validation errors instead of returning control to the outer loop. Offline
normalization of only those metadata fields showed that the first patch passed
the complete hidden semantic rubric. It still had two genuine blocking issues:
the original discovery step retained premature `tractability_score`, and
`missing_not_negative` remained absent. The patch content therefore improved
substantially; the immediate blocker is the patch response contract and
unbounded internal structured-output retries, not the repair-scope guard.
Diagnostics: `outputs/plans/pdac_local_patch_repair_v1.report.json`.

The confirmed patch-contract failure is now fixed. `QueryManifestPatch` no
longer asks the model to reproduce `schema_version` or `original_question` (and
never exposes parent `manifest_id` or `generated_at`); Python already preserves
all parent-Plan metadata. The patch agent now uses a LangChain `ToolStrategy`
with `handle_errors=False`, so a malformed structured response returns to the
bounded outer repair loop after one model call instead of triggering unbounded
internal retries. Offline replay proves the first raw patch from the failed real
run now parses unchanged, remains within its authorized scope, and passes the
complete hidden acceptance rubric. Its two remaining blocking rule findings are
preserved for the next outer patch: premature `tractability_score` on discovery
and the missing `missing_not_negative` safeguard. Automated regression: 115
tests passed. A new real-model run has not yet been performed after this fix.

The next PDAC real-model run tested the metadata-free patch contract and
`handle_errors=False`. It still ended without a final Plan, but completed all
three outer attempts in 1919.43 seconds rather than waiting for the total
deadline. Attempt 1 produced a schema-valid full Plan in 286.95 seconds.
Attempts 2 and 3 were local patches lasting 728.85 and 903.62 seconds. No
attempt timed out, stopping cleanup was unnecessary, and no retrieval ran.

The metadata failure is resolved, but the one-call expectation is not: the two
patch attempts made five and six underlying calls. Inspection shows these were
not Pydantic validation-error retries controlled by `ToolStrategy.handle_errors`.
Qwen repeatedly returned ordinary JSON/thinking text without completing the
artificial structured-output tool call, so the general agent execution loop
continued. Both outer patches then failed whole-Plan validation because
generated upstream collections such as `pdac_targets` were placed in downstream
`entity_refs`. This is semantically a data-flow reference, not a top-level
entity. Offline removal of non-declared output references from attempt 3 made it
pass the complete hidden acceptance rubric; the only remaining blocking rule
was the original discovery step's premature `tractability_score`, with the
unsupported 0.5 threshold remaining warning-only. The next architectural fixes
should therefore use a direct one-shot structured model invocation for patch
generation (not an agent loop) and generalize safe output-reference cleanup from
direct dependencies to transitive upstream dependencies. Diagnostics:
`outputs/plans/pdac_patch_no_internal_retry_v1.report.json`.

The direct patch architecture and transitive output-reference normalization are
now implemented and validated by a successful real-model PDAC run. Patch
generation bypasses the agent executor: one direct chat-model call returns text,
Python extracts one JSON object after any thinking content, and validates it
locally. Each of the three outer attempts made exactly one underlying model
call. Attempt 1 produced a schema-valid full Plan in 290.30 seconds but failed
hidden acceptance and safeguards. Attempt 2 produced a local patch in 621.61
seconds, passed hidden acceptance, and was promoted; general rules still blocked
sources on the stratification analysis step and missing `missing_not_negative`.
Attempt 3 produced one local patch in 163.26 seconds and passed schema, hidden
acceptance, and all blocking general rules. Total duration was 1075.18 seconds
(about 17.9 minutes), with no timeout, cleanup, or evidence retrieval.

Safe reference normalization removed only undeclared names proven to be unique
outputs of direct or transitive upstream steps; arbitrary, downstream,
unrelated, and ambiguous references remain errors. Manual review found two
items not currently blocked: discovery uses `association_type=therapeutic`,
whose datasource support and research meaning need review, and final ranking
uses the unregistered custom metric `drug_evidence_count`. These should be
assessed for generality before adding rules. Automated regression: 117 tests
passed. Artifacts: `outputs/plans/pdac_direct_patch_transitive_refs_v1.json` and
its `.report.json`.

Operation semantics have now been consolidated into the authoritative operation
table. Each reviewed operation can declare its kind, allowed entity types,
required and provided upstream capabilities, required safeguards, supported
filters, aggregation requirement, and reserved outputs. General validation reads
these contracts rather than maintaining separate operation-name registries. The
previous case-specific stratification rule was therefore removed, while exact
pair retrieval now explicitly requires both resolved disease and resolved target.
Unsupported filter keys and unregistered ranking metrics are blocked for review,
covering the previously observed `association_type=therapeutic` and
`drug_evidence_count` issues without adding one rule per symptom. The Planner's
full catalog prompt exposes the same compact contracts. Automated regression:
119 tests passed (one harmless pytest cache permission warning).

The subsequent real-model PDAC run did not produce a final Plan. Its single
outer attempt reached the 2100-second limit after 2174.52 seconds; stopping was
detected and cleanup succeeded, and no evidence retrieval ran. The operation
contracts were not the direct validation failure. Within that one outer attempt,
the structured-output middleware completed three model calls (269.81, 821.15,
and 625.50 seconds). Each candidate used the prior step's output name
`resolved_disease_1` in `depends_on`; the schema requires the prior step ID
`resolve_disease_1`. Pydantic rejected the same non-prior dependency three times,
so the attempt exhausted its deadline. This demonstrates that the widened time
limit and stopping cleanup work, but the full-Plan path still permits costly
internal structured-output retries and the prompt does not make the distinction
between step IDs and output names explicit enough. Diagnostic artifact:
`outputs/plans/pdac_operation_contract_table_v1.report.json`.

The repeated dependency failure is now fixed at both the prompt and execution
layers. The prompt explicitly distinguishes `step_id`, `depends_on`, and
`outputs`, with a concrete correct/incorrect example. Full-Plan generation no
longer uses the agent structured-output retry loop; like patch generation, it
makes one direct model call, extracts one JSON object, and lets Python validate
it. Python also performs one narrowly safe normalization: an output name used
in `depends_on` is replaced by its producer `step_id` only when that producer is
unique and appears earlier. Unknown, ambiguous, and future references are still
rejected. Automated regression: 121 tests passed (one harmless pytest cache
permission warning). The next real-model run has not yet been started.

A formal offline Planner regression catalog has been added to accelerate rule
development without additional model calls. Its first version contains eight
minimal historical failures: missing resolution dependency, datasource attached
to analysis, missing-is-unknown safeguard omission, premature tractability
ranking, unsupported `association_type` filter, unregistered
`drug_evidence_count`, generated collection declared as an entity, and entity
type/resolution mismatch. Four accepted alternatives guard against overfitting:
the complete reference Plan, evidence stratification without optional ranking,
an equivalent aggregation shape, and ranking with genuinely available upstream
metrics. Every case records the responsible layer so case-specific scientific
expectations are not promoted into global rules. The catalog's 13 checks passed;
the complete suite now passes 134 tests in 1.60 seconds, with only the existing
harmless pytest cache permission warning. No LLM or evidence retrieval was used.

The first representative real-model test of the phased rollout used
`pdac_known_targets`. It failed after three outer attempts and 1673.51 seconds,
but confirmed the new bounded full-Plan architecture: attempts 1-3 each made
exactly one model call, with no hidden structured-output retries. Attempt 1
produced a schema-valid and repairable Plan in 608.42 seconds; all required
operation semantics were present, while stratification lacked target-drug input
and aggregation, analysis steps carried sources, and ranking used an unregistered
metric. Attempt 2 returned an invalid patch because its `step_order` named final
steps it had not actually added. Attempt 3 added target-drug retrieval and fixed
stratification, leaving only the rank step's datasource and unregistered
`disease_association_strength` metric. No evidence retrieval ran. The existing
offline suite already covers incomplete patch `step_order`, so no new global
rule was added. Tests 2 and 3 of the representative batch were intentionally not
started to avoid repeating the unresolved repair-allocation problem. Artifacts:
`outputs/plans/phase2_pdac_known_targets_v1.report.json`; no final Plan was
written.

Repair allocation has now been revised based on that representative failure.
Python sends one coherent feedback batch at a time, prioritizing upstream
structure/dependencies, then filtering, then ranking, and narrows patch authority
to the selected batch. A stale incomplete `step_order` no longer discards a
patch that only updates existing steps: the base order is preserved. It remains
a hard error when topology actually changes, or when no step edit accompanies
the incomplete order. Because three repair groups can follow the initial Plan,
the `plan-query` CLI now defaults to four total attempts, accepts one through
five via `--max-attempts`, and retains the existing total wall-clock deadline.
The core planner API keeps its three-attempt default for compatibility unless a
caller explicitly requests more. Automated regression: 137 tests passed in
1.51 seconds with only the existing harmless cache warning. No new scientific
rule was added and no further real-model test has yet run.

## Flow review after resumed v7 (implementation only; not tested)

The later v7 report failed after 1272.38 seconds. Its final patch declared the
requested stratification-to-ranking dependency, but the retained list order put
ranking before stratification. This was an ordering compilation problem rather
than evidence of an incorrect dependency direction. Earlier v4 passed the then
current evaluator but contained a placeholder aggregation; do not treat that
artifact as research-quality approval. v5 and v6 also failed; their reports
preserve the history. The most recent previous test count was 146, before the
following changes, and is not validation of these changes.

At the user's explicit request, the current changes were inspected as source
only. No tests, model invocations, or retrieval were executed in this review.
Patch merge now performs stable topological ordering of declared dependencies,
rejecting unknown references and cycles without inventing edges. Partial-step
wire schema now matches omitted-field preservation; changed objects/lists replace
their field in full. Metric names and evidence prerequisites are exposed from
the same registry used by validation. Operation matching uses exact tokens;
dependency repair targets the downstream operation and does not authorize new
copies of already-present operations. Normalization records are retained.

Resumed reports now store the source and seed Plan, count actual Patch calls,
and do not claim blind first-attempt success. CLI resumption refuses to overwrite
its source report and can retain a seed when no resumed candidate was promoted.
The empty-method check no longer rejects an otherwise specified method merely
because an optional nested list is empty. This check still does not prove the
scientific adequacy of a nonempty aggregation. Research-quality review, full
integration verification, and broader acceptance cases remain outstanding.

## Dependency-only repair prompt revision (automated tests complete)

The previously untested flow changes now pass the full automated suite: 146
pre-existing tests passed. A resumed real-model v8 run then failed safely after
two local Patch attempts and 953.12 seconds. Both attempts edited
`stratify_target_evidence_layers_1` even though the authorized downstream edit
target was `rank_targets_1`, and both tried the reverse dependency direction.
The scope guard rejected both patches; no final Plan or evidence retrieval was
produced. The run did not time out or become stuck in stopping. Diagnostic:
`outputs/plans/phase2_pdac_known_targets_resumed_v8.report.json`.

Dependency-only repair prompting has now been narrowed without adding a
scientific rule. Python resolves one missing operation edge to exact upstream
and downstream step IDs, supplies the current and required final dependency
lists, names forbidden reverse edits, and sends only the dependency graph plus
the editable step. Operation and metric catalogs are omitted when they cannot
help that repair. A retry explicitly names any step ID rejected in the prior
attempt. Two identical invalid local-Patch failures now stop early and are
recorded as `repeated_repair_failure` instead of consuming all remaining calls.
Four regression tests cover direction resolution, reduced context, adaptive
retry feedback, and repeated-failure termination. The complete suite now passes
150 tests in 1.73 seconds, with only the existing harmless pytest cache warning.
The revised dependency prompt has not yet been tested with the real model.

## 2026-11-06 structured evidence and single-study supplemental lookup

At the user's request, the first real-data structured-output/follow-up case is
implemented. `evidence_followup.py` defines an experimental `0.1` envelope for
source snapshots, directly copied source-field facts (`claims`), collection gaps
(`review_flags`), and an exact-ID supplemental request. Snapshot/field references
are validated against the raw source values. This is the deterministic factual
baseline, not the model-based grouped organizer or a finalized scientific
taxonomy. No numerical confidence is generated.

`query_clinicaltrials.py` and `tools/clinicaltrials_tools.py` fetch one study by
NCT ID, preserve its complete raw response and provenance, check response ID,
and distinguish error/not-found/partial/successful collection. They are not
automatically registered in the Planner or Supervisor. Existing JSON contracts
and tools are unchanged; V2 execution, NIM, Parquet/DuckDB, and pruning remain
unimplemented by this change.

The live case uses saved Alzheimer/APP evidence
`6631aff5404c8963172da6ef343edcd5617b8c41` and `NCT04241068`. Supplemental
retrieval returned `TERMINATED`, `Sponsor's Decision`, and last posted update
`2025-02-21`. Detailed safety/efficacy causes remain unsupported by that text.
The separately saved artifact
`outputs/evidence_followup/APP_NCT04241068_20261106.json` contains two raw
snapshots, eight facts, one resolved collection gap, and one completed request.
Completed denotes requested field availability, not scientific sufficiency.
The original evidence file is unchanged. Fourteen new offline regression checks
bring the full suite to 164 passed in 1.53 seconds. The initial full run had
nine temporary-directory setup errors; rerunning with a fresh workspace-local
temporary directory resolved all of them. No LLM was invoked. Details and data
contracts: `docs/EVIDENCE_FOLLOWUP_CASE.md`.

## 2026-11-06 evidence organization: ready for model, no API invocation

While NVIDIA account verification is blocked, the authorized offline preparation
is complete in `evidence_preparation.py`. It consumes saved Agent1RunOutput JSON
and an optional already-collected EvidenceFollowupCase. Every raw record and
null field is preserved with source provenance. Records are grouped by source,
datasource, disease, target, and drug label (case/whitespace normalization only,
no synonym or chemical-identity inference). Explicit source disease/target IDs
take precedence over the enclosing query context. Field presence is counted
without converting collection gaps into negative scientific evidence.

Saved supplemental snapshots must match their original records and run. Original
and supplemental records remain distinct, with bidirectional context links.
Each group receives complete system/user messages, a provisional claims and
review_flags response schema, exact snapshot/JSON-Pointer references, and its
serialized message byte count. The response-contract checker validates structure
and reference existence/scope; it does not establish scientific entailment. No
scientific taxonomy or numerical confidence has been approved by this change.

Actual offline preparation of the APP run plus saved NCT04241068 supplement
produced 144 snapshots (143 Open Targets + 1 ClinicalTrials.gov), 24 groups and
24 model inputs. Largest serialized messages: 223715 bytes; this is not a token
count or endpoint compatibility guarantee. Output:
`outputs/evidence_preparation/APP_ready_for_model_20261106.json`.
Persisted payloads were checked against their raw snapshots and source-field
references. The original APP evidence SHA-256 remains unchanged.

Thirteen added offline tests cover row/field preservation, grouping, source
matching, failed supplementation, JSON Pointers, response reference scope, and
CLI behavior without importing model code. Full suite: 177 passed in 3.20 seconds
using a fresh workspace-local pytest temporary directory. No external retrieval
or model call was made. No dependency or existing CLI behavior was changed.
Instructions: `docs/EVIDENCE_PREPARATION.md`.

Remaining: NVIDIA account/API access, actual model organization and semantic
verification, model-result persistence/Parquet/DuckDB, and the separate V2 tool
execution compiler. This milestone is explicitly `ready_for_model` with
`model_invoked=false`, not completed synthesis or an Agent 2 handoff package.

## 2026-11-06 NVIDIA NIM runner implemented; awaiting key entry/live execution

The user reports a second NVIDIA account can obtain an API key. At the user's
request, `run_nim_evidence.py` now connects the first prepared APP evidence group
to the hosted `nvidia/nemotron-3-ultra-550b-a55b` endpoint using the official-style
OpenAI-compatible SDK. `.env` and `.env.example` contain an empty NVIDIA_API_KEY
entry; no real key was requested, printed, or inserted by the agent. Existing
Ollama/Planner provider settings are unchanged.

The runner retains the supplied example's generation parameters (temperature=1,
top_p=0.95, max_tokens=16384, thinking enabled, streaming enabled), makes one
selected-group request with SDK retries disabled, separates streamed reasoning
from the final answer, validates JSON and source references, and saves output
or failure diagnostics to `outputs/evidence_organization/APP_nim_group_1.json`.
`references_validated` denotes structural/reference validity only. Incomplete
generation and invalid answers are not promoted to structured evidence. The
1200-second network-operation timeout is not a total streaming wall-clock limit.

Added `openai>=1.0.0` to requirements and installed SDK 3.46.0 plus dependencies
in the D-drive project venv. Nine new simulated-stream tests bring the suite to
186 passed in 3.81 seconds. An additional real-SDK/local-MockTransport exercise
confirmed request serialization and SSE parsing without any external request.
`pip check` reports no broken requirements. No real NVIDIA model call or live
model-quality test has run. Usage is documented in `docs/EVIDENCE_PREPARATION.md`;
the user can fill the `.env` key and run `.venv\\Scripts\\python.exe run_nim_evidence.py`.

## 2026-11-06 live NIM evidence tests and source-support reports

The user filled the API key and authorized testing. An initial sandbox attempt
failed with APIConnectionError; the same authorized request succeeded with
network-enabled execution. No credentials were displayed or saved in diagnostics.
Three actual model responses are preserved: LECANEMAB v1 (160.579s), LECANEMAB v2
(378.094s), and saved NCT04241068 supplementation v2 (331.672s). No new database
retrieval was made. All responses passed JSON and raw-field-reference existence
checks; none passed the subsequent complete source-support review.

`evidence_verification.py` now produces per-item reports with exact model wording,
referenced raw values, provenance, collection warnings/count checks and explicit
named source-support decisions. Missing decisions remain needs_review. Python
recomputes group statistics rather than trusting cached summaries. This is not
an automatic semantic judge or domain-expert/biomedical-truth certification.

The first response contained wrong counts, a populated literature field cited as
missing, populated direction fields listed as missing, and collection metadata
wrongly cited as raw data. EvidencePreparation now supplies scalar-value counts;
generic prompting assigns statistics to Python, limits claims to source
observations, and narrows missing-data flags. The original preparation and model
response remain preserved. New input: `APP_ready_for_model_v2_20261106.json`.
Default NIM runner reads v2 and writes an initial .verification.json after each
response, keeping unreviewed semantics pending.

Named engineering reviews are stored beside each frozen response as .reviews.json
and .verification.json. LECANEMAB v1: 1 supported, 6 unsupported, 3 needs_review;
LECANEMAB v2: 7 supported, 1 unsupported, 3 needs_review. V2 counts improved, but
the model still restated statistics and cited null warningMessage for a warning
only present in collection metadata. This remaining citation-scope gap is not
hidden by new case-specific rules.

The supplementation response: 14 supported, 2 unsupported, 4 needs_review. It
retained TERMINATED versus nonspecific Sponsor's Decision, but mistranslated TEAE
as causally treatment-related and generalized a 5% threshold to all adverse-event
data despite 299 seriousEvents entries, including rare events. These defects
were found by explicit source review, not automatically detected by Python.
Different response item sets and development-only source reviews do not establish
overall accuracy, model superiority or generalization.

Original APP evidence is unchanged. Current documented limits: raw-only citation
format cannot directly cite collection metadata; prompt compliance is imperfect;
semantic/terminology/condition review is not automated or expert-certified.
Parquet/DuckDB and V2 tool execution remain separate unfinished work. See
`docs/EVIDENCE_VERIFICATION.md` for results and report semantics.

Final validation for this change: 198 tests passed in 8.42 seconds, including
raw-statistics tampering and an integration check that automated source failure
returns a nonzero CLI exit even when model JSON/references are valid. A zero exit
denotes completed/reference-valid generation, not approval of pending semantics.
No additional real model call followed these reporting/exit-code checks.

## 2026-11-06 option A: separate model initial check plus source comparison

The user selected A. `evidence_semantic_checker.py` now issues one separate NIM
check against final candidate items and complete supplied source/context data,
without the organizer's reasoning or reference-review answers. It validates
exact once-only item coverage, reasons, group and source references, and binds
the review to candidate_sha256. The same Nemotron weights are used with separate
messages, not assumed to provide independent errors. No automatic rewrite,
pruning, hidden retries, or new quality threshold was introduced.

ModelEvidenceReference now supports raw_record and collection_metadata scopes.
Metadata citations resolve the exact run/datasource of an allowed source anchor;
ambiguous/missing collections fail instead of being guessed. Existing saved
responses retain raw-record meaning. V3 preparation preserves prior artifacts:
`outputs/evidence_preparation/APP_ready_for_model_v3_20261106.json`.

`nim_inference.py` shares the existing streamed request implementation between
organization and checking. The default runner now performs organization then
one initial check after automated source checks, saves .semantic.json and an
explicit model_initial .verification.json, and keeps source_comparison_pending
true even when every model verdict says supported. Failed/incomplete checker
responses cannot approve unreviewed items. Raw organization output and its
pending baseline report are saved before the extra call.

Two actual checker calls completed: LECANEMAB v1 in 448.235s and NCT04241068 v2
in 279.984s. Both passed output-contract/reference checks. LECANEMAB identified
2 of 6 known unsupported items (UNKNOWN and score counts), missing 4 including
qualification/citation/missing-data errors. The clinical case labeled all 20
items supported and missed both confirmed TEAE-causality and event-threshold
scope errors. Its reasoning acknowledged rare seriousEvents without rejecting
the original claim that such information was missing. Initial-check reports
were not substituted for the original source-comparison judgments.

The known-error development total was 2 identified / 8 targeted errors; this is
not a population accuracy estimate, blinded benchmark, or expert gold standard.
The implemented check is advisory and not reliable enough to approve semantics.
No further model calls or expansion to all 24 groups were made after these two
tests. Per-item comparisons and summary:
`outputs/evidence_organization/semantic_checker_evaluation_20261106.json`.

Full suite: 212 passed in 4.26s. Tests cover metadata scope, no answer/reasoning
leakage, coverage/duplicate/cross-group checks, candidate binding, failure
handling, two-call runner integration, and preserving pending source comparison
despite all-supported model output. No dependency or API-key change was needed.
Remaining quality gap is model false approval, not API connectivity or JSON.
Details: `docs/SEMANTIC_CHECKER.md`.

## 2026-11-06 remove the extra model check from the default workflow

At the user's explicit request, `run_nim_evidence.py` no longer imports or calls
the semantic-check model. The default path makes one organization request,
performs Python checks, and saves the result plus a pending source-comparison
report. No enable/disable setting was added. The experimental checker and its
historical outputs remain preserved; metadata reference scopes and deterministic
verification remain intact.

An existing integration test now asserts exactly one SDK request and no new
.semantic.json output. Unreviewed semantics keep source_comparison_pending=true
instead of implying completion merely because the active method is source
comparison. Complete offline suite: 212 passed in 4.43s. No live API request was
made for this removal. The proposed finer-grained comparison design has not
been implemented; the user requested an explanation of its purpose and limits.

## 2026-11-06 source-linked evidence selection

The normal organizer now accepts a research question and returns group-local
evidence IDs plus interpretations. Python assembles exact source fields, matching
snapshot counts, original trial outcomes with denominators and conditions, and
source links. Missing-field IDs are checked against the scoped field state.
Verification reassembles the output. Historical prose reports remain readable.
One hosted organizer request per group; no model reviewer.

Two live runs used explicit pilot questions and the existing saved APP evidence.
Lecanemab took 51.328 s (44 selected units, 471 referenced source values);
NCT04241068 took 112.079 s (11 units, 11 referenced source values). All selected
values matched their source records or collection metadata. OT counts were
also checked against matching rows. The model selected all seven Lecanemab
stages and the five primary core-period trial outcomes, but its interpretations
still exceeded the evidence, including ongoing-trial wording, publication support,
the scope of the adverse-event threshold, and exclusion of safety-related
reasons for stopping. Both failed targeted engineering wording review. Questions
differed from the historical runs, so this is a regression comparison, not a
controlled accuracy or speed benchmark. The reserved third case was not run.

Per-case results and targeted reviews are in
`outputs/evidence_organization/{lecanemab,NCT04241068}_source_selection_v1{,.verification,.source_comparison}.json`.
Current prepared input: `outputs/evidence_preparation/APP_ready_for_selection_20261106.json`.
Offline suite: 215 passed. Clinical sufficiency and generalization remain open.

## 2026-11-06 interpretation prompt replay on the same two cases

Changed the organizer's interpretation instructions only. The two live results
matched their previous question, source run, group, model and generation settings.
Each used one NIM request. Both responses were rejected; neither produced
structured_output. The following observations refer to the saved raw responses:

- Lecanemab (105.953 s): selected all seven stages and did not describe the
  trials as ongoing. The first missing-field list wrongly included 46 populated
  units, including E68 (evidenceDate = 2026-01-01). Still recited counts and
  linked direction labels into an unsupported mechanism.
- NCT04241068 (177.375 s): selected the five core-period primary outcomes but
  invented group_id core_treatment_period_safety_results. Still extended a
  frequency threshold across event types and ruled out a safety-related stop
  from the sponsor category and participant withdrawals.

Raw responses and Python checks are saved under
`outputs/evidence_organization/{lecanemab,NCT04241068}_interpretation_pilot_2{,.verification}.json`.
No retry, second reviewer or holdout request. Offline suite: 215 passed.
One sample per prompt and case does not establish a difference in model accuracy.

## 2026-11-06 evidence linked by research subquestion

The normal organizer now returns question spans and group-local evidence IDs for
direct observations and unresolved questions. Python binds the request to its group
and assembles native fields, field states, counts and provenance. Model-written
scientific conclusions do not enter the formal claims. Historical results retain
their original reader. Current prepared input: `APP_ready_for_question_evidence_20261106.json`.

Two offline examples use hand-assigned subsets of the previous raw selections.
These demonstrated the output format and exposed a missing trial design citation.
Acceptance criteria were written in `docs/EVIDENCE_SELECTION_PILOT.md` before live inference.
One NIM request per case, same question, snapshots, model and generation settings:

- Lecanemab, 80.609 s: all seven stages and target/direction annotations selected;
  collection warning was relevant, but review_flags also included unrelated empty
  fields (e.g. cases with qualifying variants). Failed relevance review.
- NCT04241068, 147.281 s: all five core-period outcomes including denominators and
  observation windows, plus design and registered stop reason. The causal question
  received identical direct and pending links. The underlying stop rationale was
  not flagged as unresolved. Failed coverage/placement review.

Both assembled successfully. All 300 and 13 selected source-value references
respectively matched the snapshots/collection metadata. Third case not invoked.
Offline samples, live outputs and per-item reviews are under `outputs/evidence_organization`
with suffixes `_question_evidence_offline.json`, `_question_evidence_v1.json` and
`_question_evidence_v1.source_comparison.json`. Offline suite: 216 passed.

## 2026-11-06 clarify the remaining question in a review flag

Added optional `review_flags[].unresolved_question` while retaining the exact
input span and evidence IDs. A stop-reason regression checks that a narrower
question can be assembled, rejects that field in direct claims, and re-verifies
the saved previous response. Offline suite: 217 passed.

One hosted NCT04241068 replay used the same research question, group, source
run, model and settings. It finished in 23.25 s with stop but appended a lone
closing Markdown fence to the JSON. The production parser rejected the full
response, and structured_output is null. No retry or parser change.
For diagnosis only, decoding the complete JSON object before that suffix
validated five claims and two flags against the group. The stop flag cited the
registry reason, its limitations text and the Open Targets reason/category,
and asked whether the safety results explain the sponsor decision. It did not
rule out a safety motive. Both questions were English with declarative preambles;
the causality flag also omitted the design unit. The trial has not passed full
acceptance. Saved response and check: `outputs/evidence_organization/NCT04241068_unresolved_question_pilot{,.verification}.json`.

## 2026-11-06 three repair rounds on the saved stop-reason case

Three hosted requests, one per repair round. Same research question, snapshots,
group, model and generation settings. No hidden retry or holdout inference.
The parser now accepts a lone closing fence on its own line after one complete
JSON object. Regression checks reject extra prose, multiple objects, arrays,
incomplete JSON and repeated fences. Offline replay of the original raw response
assembled five claims and two flags. Each round is saved separately under
`outputs/evidence_organization/NCT04241068_repair_round_{1,2,3}.json`.

| Round | Change | Live outcome against the case rubric |
| --- | --- | --- |
| 1 (26.156 s) | Parser, language of the question, attribution references | Valid assembly. Selected all five core outcomes and cited design and event definitions for causality. Stop fields present but the specific reason was not flagged. |
| 2 (30.032 s) | Distinguish a recorded decision/category from its underlying rationale | Valid assembly, both issues flagged in Chinese. Stop question speculated about motives. The full-period event module was also linked as a direct core-period result. |
| 3 (38.015 s) | Show native title/timeFrame in the catalog where available; constrain scope and speculative phrasing | Raw selection uses the five core outcomes for core results. Both flags present, but stop flag adds participant flow and focuses on safety causality. The model spliced nonadjacent words for its stop question_span. Strict validation rejected the official response. |

After round 3 the field description was clarified to quote a shorter contiguous
topic in coordinated questions. Offline diagnostic substitution of only the
offending span with the literal 停試原因 assembled five claims and two flags;
the saved live response remains rejected. This last instruction has not been
live-tested. Case acceptance and model stability remain open.

## 2026-11-06 question-ID binding and question-intent contrasts

The active organizer and verifier use question_evidence_v2. The evidence input
provides the original question without anchored Plan subquestions, so Python
maps Q1 to the entire original string. Multiple items may select Q1. The verifier
still reads historical span-based outputs. Offline replay of the previous failed
compound response with only the anchors replaced by Q1 assembled 5 claims and
2 flags. Offline suite: 219 passed.

Ten hosted calls across three iterations used the saved public trial or Lecanemab
group, one call per question per iteration, with no secondary model. All ten
bound the exact question and all selected source values matched their snapshots.
The initial trial safety question added an unsupported example. The second
iteration met the three trial intent criteria; the safety note still repeated
the source labels. On the second and third iterations the literature listing
returned all 48 distinct PMIDs, while the efficacy question failed both times.
The last run marked efficacy pending but put metadata and null fields in direct
claims and used an English gap question. It did not demonstrate generalizable
selection of evidence for efficacy. Only the literature pair was rerun with the
third prompt. The reserved Donanemab group was not used.

See `docs/EVIDENCE_SELECTION_PILOT.md` and `outputs/evidence_organization/qid_contrast_review.json`
for the predefined criteria and engineering review of each call.

## 2026-11-07 Agent 1 / Agent 2 responsibility correction and paired live test

The active contract is now `source_material_v1` / `MaterialHandoff`. Agent 1
selects retrieved references and native observations with their conditions,
preserves traceability, and names missing raw material. Agent 2 determines
scientific sufficiency, efficacy, strength and causality. Historical outputs are
still readable; their mixed interpretation rubrics are labelled historical.

Changes: `evidence_selection.py` defines `missing_material` and Python-derived
source formats (reference, reported_outcome_table, source_field), retaining the
exact source values. `evidence_preparation.py` supplies the allowed catalog IDs
as a per-request schema enum and places the catalog/question after raw input.
`run_nim_evidence.py` uses the new contract and prepared input, with one model
request and no extra model review. `evidence_verification.py` reviews published
assembled items after source-format separation. Architecture, preparation and
verification documentation and associated regression tests were updated.
No efficacy conclusion is required from the organizer, and emitting a gap does
not itself execute supplemental retrieval.

Live test: two views of the same NCT01767311 / Open Targets Lecanemab input,
one with references only and one with the complete native trial snapshot (15
outcome tables). The question requests references and core Month 12 ADCOMS.
NCT03887455 was first retrieved but had no outcome table; NCT01767311 supplied
the positive case. Two public registry requests and six hosted NIM requests
were made across three paired repair rounds, without hidden model retries.

| Round | Result and correction |
| --- | --- |
| 1 | References correct; positive selected the requested outcome plus 10 unrelated outcomes. Clarified study/variable/period matching and reuse of locators for gaps; moved catalog/question after raw input. |
| 2 | Both responses used a source snapshot UUID as a catalog ID and were rejected. Added the actual catalog-ID enum and clarified the identifier distinction. |
| 3 | Both used valid IDs. Reference-only correctly named missing results; positive selected only the requested outcome plus the same-study trial locator and six PMIDs. |

Offline comparison confirms the positive preserves all six group values,
dispersion, denominators, units, population and time frame exactly from the saved
native outcome. The original Agent 1 run SHA-256 is unchanged. Full offline
suite: **220 passed in 4.16 seconds**. Live artifacts are
`outputs/evidence_organization/material_{references,results}_{1,2,3}.json`.
Source comparison and round summary are saved in
`outputs/evidence_organization/material_pair_review_20261107.json` and
`material_{references,results}_3.source_comparison.json` in that directory.

Remaining limits: the reference-only gap still has empty `evidence_ids`, though
its trial locator and PMIDs are present in claims for the same Q1; direct
gap-to-locator linkage is not complete. Both verification reports also retain
`needs_review` for the existing Open Targets expanded-field fallback warning
(all 143 rows retained, but nested field completeness is not established).
The scoped positive selection passed engineering source comparison; this is
not full end-to-end acceptance or evidence of general model stability. No
automatic supplementation or Agent 2 scientific assessment was added.

## 2026-11-07 gap-to-source linkage repair

Completed the requested missing-source-link repair in `evidence_selection.py`.
Python supplements material-gap links by matching explicitly named NCT/PMC IDs
or labelled PMIDs against native locator fields in the current catalog. It
preserves and deduplicates model-selected links and attaches the source facts
and provenance. Shared question IDs, general numbers, drug names and identifier
prefixes are not sufficient matches. No new model call or supplemental retrieval
is introduced. The model's raw response is retained unchanged.

Offline replay of the saved third-round reference-only failure now links its
Month 12 ADCOMS gap to E29, the exact NCT01767311 clinicalReportId. Claims and
the positive paired output remain unchanged. Both replayed outputs pass all
automated checks and the item-level engineering source comparison. The inherited
Open Targets field-collection warning still keeps the overall reports at
`needs_review`; this repair does not resolve that upstream warning.

Validation: **232 tests passed in 4.10 seconds**. The initial targeted invocation
encountered two temporary-directory setup errors; the complete rerun used a new
D-drive temporary directory and passed. Regression cases cover the actual saved
failure, wrong/longer IDs, absent identifiers, multiple studies under Q1, numeric
non-identifiers, explicit PMIDs/PMC IDs, registry locators, deduplication,
unchanged model response and detection of tampered assembled links.

Artifacts: `outputs/evidence_organization/material_gap_link_review_20261107.json`
and `material_{references,results}_3.gap_link_replay{,.verification}.json` in the
same directory. These are explicitly labelled offline replays, not new NIM runs.
An unanchored gap still cannot be automatically linked by inference; automatic
supplementation and scientific sufficiency remain outside this repair.

## 2026-11-07 one-shot PDAC Plan using hosted NIM

At the user's request, ran the PDAC known-therapeutic-targets question once with
`nvidia/nemotron-3-ultra-550b-a55b`, using the existing DirectJsonPlanAgent prompt,
full operation table, metric catalog and QueryManifestV2 schema. Few-shot stayed
off. No retrieval ran, no automatic repair followed, and project default provider
settings were not changed. A previously started local Qwen run was cancelled;
Ollama logged task cancellation and all slots idle, with no completed local Plan.

The hosted run made one request and completed in 13.97 seconds. Schema validation
passed; all six required operations and their dependencies were present. Hidden
case acceptance failed on `target_translation_layer` aggregation: the candidate
only grouped by `translation_layer`. General rules rejected its unregistered
`translation_layer` filter in ranking. The raw candidate has not been repaired or
promoted to a final Plan. Matching the existing case changed only punctuation
in its question, preserving the user's exact input in the generated Plan.

Artifacts: `outputs/plans/pdac_known_targets_nim_once_20261107.candidate.json`,
`.report.json`, `.nim.json` and `.input.json` under the same basename.
The one-run harness is `tmp/run_pdac_nim_plan_once.py`. This result demonstrates
a schema-valid first draft, not full acceptance or general model reliability.

## 2026-11-07 general Planner contract clarification, three NIM checks

Updated the existing stratification operation description in
`planner_acceptance.py`: define the join, group-membership conditions, overlaps,
missing-data handling and disease/indication scope in
`aggregation.target_translation_layer`. This exposes the format the current
acceptance rubric already requires; no disease-specific answer, score cutoff,
operation, filter permission or extra retrieval stage was added. Instructions
distinguish a retrieved record from positive evidence and overlapping evidence
dimensions from scientific strength ordering. These instructions are not a
deterministic scientific-quality verifier.

`natural_language_planner.py` now clarifies the existing filter allowlist,
retention of candidates, upstream evidence needed for ranking, threshold
authority even inside prose, and preservation of explicitly supplied aliases.
`operation_rules.py` retains the same acceptance decisions but provides targeted
corrections: actual supported filters, or each unavailable metric and its
required upstream capability. It does not give irrelevant filter instructions
for a metric-only failure.

Three one-call NIM runs used the same PDAC question; no retrieval, hidden retry
or automatic repair was performed. Artifacts use
`outputs/plans/pdac_known_targets_nim_contract_v{2,3,4}_20261107` with input,
raw NIM response and report JSON. Failed runs retain candidate files.

| Run | Duration | Result |
| --- | --- | --- |
| v2 | 21.37 s | Passed current automatic checks. Manual review found that nonempty tractability evidence could be mistaken for positive support. Prompt clarified record presence vs reported values. |
| v3 | 44.79 s | Original aggregation/filter failures absent. Failed literal entity coverage and unavailable highest_clinical_stage metric. Manual review also found invented association/tractability thresholds. |
| v4 | 27.80 s | Hidden case rubric passed; general rules rejected highest_clinical_stage without clinical_stage_evidence. Explicit layering and empty filters fixed the original two failures; manual review still found an unsupported "highest translational support" label for combined drug/tractability evidence. |

No fourth call was made. Latest v4 is not a final accepted Plan. v2 automatic
success must not be interpreted as scientific-quality approval or stability.
The final targeted feedback improvement was verified offline, not by a further
model repair call. The local default provider remains unchanged; these tests
used the explicitly supplied hosted NIM adapter.

Offline verification: **236 tests passed in 4.21 seconds**. New minimal
regressions cover the original failure, identical filter handling under two
disease names, and metric-specific missing-data feedback. They do not establish
cross-disease model generalization. Full pipeline execution and broad model
quality remain unverified.

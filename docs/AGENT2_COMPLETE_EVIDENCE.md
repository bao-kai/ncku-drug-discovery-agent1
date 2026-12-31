# Agent2：保存證據的分批抽取與綜合

## Synthesis context (51-20 to 51-22)

Agent 2 reads the saved selection, forms record cards, extracts quoted findings from text and synthesizes claims from those findings and native facts. Python checks the declared links. A local readback can supply original text for another synthesis. A completed full run can send selected lookup requests to Agent 1 once. New records trigger reanalysis. The report keeps source references, claims, unused nodes and limitations for review.

The default `synthesis_context_v1` changes synthesis only. It asks the model to discuss cited records in the statement, reason and limitations, reserve `not_used` for wholly uncited nodes, and separate inventory comparisons from direct support. Unmapped identifiers leave identity unknown. Partial counts should state the list direction and leave unseen rows unknown. These are instructions. Python does not parse or reject prose on these grounds.

In `python_availability.collections`, the optional `direction` accompanies the fetched and total counts of its own call. Python uses the selected references' native list paths and omits the field when direction is unknown or mixed. For example, `disease_to_targets` with 1 of 10 means one returned target row for that disease. The remaining nine rows are unknown. These are call counts even for a narrower selection. One partial page alone does not establish a gap in the collection. The separate node-level `collection_directions` still governs proposal checks. `--no-direction-checks` disables those proposal checks while the collection field stays available. The synthesis switch compares the guidance and metadata together.

Use a fresh directory. Set `--no-synthesis-context` or `synthesis_context=False` to reproduce the previous instructions and collection payload. Other settings must also match to resume. Experiment metadata records the switch. Earlier reports remain reviewable.

## Direct support by record and subject (51-17 through 51-19)

The default workflow uses `link_checks: direct_links_v1`. Start a new output directory. Use `agent2 --no-link-checks` or `link_checks=False` to run the previous per-subject rule and resume matching directories. Turning off subject grounding also turns off this check. Experiment metadata records the effective setting. Saved reports are reviewed under their original contract.

- Python builds `material_status.record_links` from the selected records on each pass. `by_identity` maps native gene, drug and target IDs to local record IDs. `without_native_identity` lists records without those IDs, including records that may have study identifiers. Missing mappings leave relevance open. Review rebuilds this table. It stays out of the model input.
- Synthesis is asked to state one relation per claim and separate inventory comparisons from direct evidence. Counts come from the Python inventory. Python checks each declared subject separately for each directly supporting record. A quoted mention can ground another citation to the same record within the claim. If any such pair remains wholly unconfirmed, the claim becomes `needs_review` and leaves the summary. This also applies at merges, tracing the cited child claims by canonical subject.
- Review packets include the original `support_reason`, model and effective support decisions, `ungrounded_subjects`, `field_gaps` and each use's `scope_checks`. The graph retains the original reason. Parent prompts omit it for subject demotions, including in retained claims and inherited qualifications. Opposition, comparisons and limitations remain visible.
- Limits apply to the model's declared roles and `applies_to` links. Python cannot verify arbitrary wording or enforce one relation per sentence. Comparison-only claims remain possible. A parent promoting a qualified child link to direct evidence can still fail synthesis. Two separately declared aliases are checked separately within one claim. No extra semantic review call runs automatically.

## Citation fields and collection direction (51-14 and 51-15)

Both checks are enabled by default. Use a fresh analysis directory. To reproduce the previous behavior, set both `--no-field-checks` and `--no-direction-checks` or construct the workflow with `field_checks=False, direction_checks=False`. The controls are independent. Prior reports remain readable. Neither check adds model calls.

For direct support or contradiction, Python checks the cited fact fields on the same record, subject and role. A parent claim inherits unresolved field gaps for matching subjects, including verified aliases. Citing an identifier, showing a row in the prompt or citing another record does not by itself supply the required observation.

| Native record | Accepted property paths |
| --- | --- |
| Tractability | `/tractability` rows with a value |
| Expression | `/median` |
| Mechanism | `/mechanism_of_action` or `/action_type` |
| Disease-target association | `/score` or `/datasourceScores` rows with a score |

Zero and false count as observations. Missing values do not. Use comparison for an inventory or background for context. An inventory expressed as direct support can be withheld. A supported claim with `field_gaps` becomes `needs_review` in `validated_claims`. It stays available for inspection and leaves the summary. See `rejected_summary_claims` in the call log. An addressed question losing its last supported claim to this check is withheld with reason `insufficient_fields`. Other questions remain available.

Review reconstructs field checks and [collection directions](AUTOMATIC_FOLLOWUP.md#collection-direction-51-15) using the saved material. These rules check structural compatibility only. They cannot establish that free text accurately interprets a value, and they do not impose property requirements on other record kinds.

## Material inventory and text batch scope (51-12 and 51-13)

Both checks are on by default. Use a new analysis directory. The independent CLI controls `--no-material-inventory` and `--no-batch-scope` correspond to `material_inventory=False` and `batch_scope=False` in the workflow constructor. Disable both to reproduce the previous contract. Other options must also match for resume. No extra model stage is required. The directory fingerprint covers the conditional inventory and batch instructions. After the review fix, start a fresh directory for either enabled mode, including when upgrading from `af75417`. Existing saved reports remain readable.

### Selected inventory

Python computes `material_status.inventory` in the report and `inventory` in the material context. Review recomputes the report counts from the saved material. Each synthesis group gets the same selection totals under `python_availability.inventory`. Its adjacent `collections` list describes only calls referenced by that group. Use the inventory for counts even if generated prose differs.

- `database_count` counts distinct source names represented by selected snapshots.
- `collection_count` merges calls explicitly grouped by the saved pagination contract. Other calls count separately. `source_call_count` counts distinct represented calls, including pages. Totals from individual pages are never summed.
- `record_count` counts selected ledger snapshots. Repeated identifiers may occur across snapshots. Derived cards, metadata, readbacks and synthesis nodes add no records. This count cannot establish the number of independent studies.
- `by_database` gives the breakdown in the context and report. `collections_without_selected_records` counts saved collections in the current context with no represented snapshot. A scoped view excludes unrelated collections. Failed or empty searches do not establish absence. Consult Plan status and collection warnings for incomplete retrieval.

### Batch boundaries

Extraction receives only the local record and text unit counts in `text_batch` in place of the workflow totals. Structured records may need no text extraction. A missing text unit alone cannot establish a missing record. The original `absent` notes stay with their calls. Reading reasons and generated limitations remain on disk. The synthesis view keeps disposition statuses, omits their free-text reasons and passes a finding limitation only if it matches a phrase within one of that finding's source quotes, allowing whitespace differences and rejecting matches inside words. A paraphrased caveat can therefore be absent from the synthesis prompt. The cited spans remain available. This rule also applies to cached cards and feedback reuse. The extraction prompt directs the model to keep batch notes out of `result` and `conditions`. Those fields can contain paraphrases. Python does not check whether the model followed that instruction, so a batch note misplaced there can still reach synthesis.

## Subject grounding (51-10 and 51-11)

Agent 2 enables `subject_grounding_v1` by default. Use a new output directory. For the previous behavior, pass `agent2 --no-subject-grounding` or construct the workflow with `subject_grounding=False`. The previous mode can resume legacy directories. A mode change requires a separate directory and fresh extraction. Grouped experiments record the setting. The checks add no model stage.

- **Finding**. Cards and graph items retain the extracted text. Before synthesis, Python compares each supplied finding subject with the record's native identities and that finding's own source quotes. The graph item records `subject_basis`. A case-sensitive whole mention or verified alias in a quote counts as `quoted_mention`. An unconfirmed subject is sent as null. The question, generated result and other findings cannot establish a match. This check also runs when building nodes from reused cards.
- **Claim**. Python checks each declared subject against its own links. The cited record's own ID can identify that record as a study. Native identities and exact values in the cited fact's disease ID/name, trial ID, PMID, DOI or publication ID fields can ground a subject. Arbitrary matching field values cannot. A literal mention in the cited finding or readback also qualifies. Parent claims inherit mentions only through cited support for the same canonical subject. Python retains the existing strict rejection of incompatible native identities. A model-supported claim becomes `needs_review` if a subject has no links or all its direct support is unconfirmed. Its validated claim records `model_support_decision` and `ungrounded_subjects`. The claim stays available for review but loses summary eligibility and cannot alone establish an addressed question. Inspect `validated_claims` for the effective decision. The model's original decision remains in `result.claims`. Removed selections appear in `model_calls.json`.
- **Question isolation**. If a demotion removes the last supported claim for an addressed question, only that judgment is withheld. The original row stays under `question_review.withheld` for replay. The review status is `partially_assessed` when other judgments survive and `not_assessed` when none do. The per-question feedback report shows a null status and `ungrounded_subject` for that item. Other question validation errors still follow the existing block-level rules.
- **Limits**. Qualified comparisons, background and indirect evidence stay available. With `--no-link-checks`, a mixed inventory may retain a supported claim when some records identify the subject. Each unmatched link remains unconfirmed. A literal mention cannot establish the meaning, polarity or truth of the statement. The checks do not parse arbitrary prose for undeclared subjects. Source counts and field sufficiency are separate issues.

## Model selection (51-3)

[Agent 2 selection](MODEL_CONFIGURATION.md#agent-2-selection-51-3) applies to both model stages. Keep a separate analysis directory for experimental `NIM_AGENT2_MODEL=lightning`. Switching models does not bypass local coverage or citation validation. An HTTP success or a readable partial result alone does not demonstrate completed analysis.

## Question feedback and final report (49-10 to 12)

Use `agent2 --question-feedback` on a full run and open the final `report.json` printed by the CLI. The enabled contract is `question_feedback_v1`. Use a separate output directory. The original `--question-coverage` remains the assessment-only comparison. The new option includes assessment automatically. Older reports remain reviewable. The flag stays off by default and scoped requests are unchanged.

Each item in `material_status.question_report.items` carries the question ID and quote, linked Plan retrieval states, final answer status, evidence consistency, reason, remaining gap and claims with statements, support decisions and source records. The original question is at `original_question`. A missing root leaves judgments null with reason `no_root`. Treat provisional assessments as unfinished.

- The model can put `request_ids` on an incomplete assessment. Each must also be an explicit selected `evidence_requests` lookup in that root or its dependencies. Python records accepted IDs and rejection reasons in `root.question_review.request_links`. Missing or null links have `stated=false`. An empty list explicitly selects none. Malformed, duplicate, unknown and gapless links cannot discard valid judgments or trigger a call.
- Only the final root after local readback assigns gaps. Earlier explicit research requests still follow the existing dispatch rules. The [single feedback round](AUTOMATIC_FOLLOWUP.md#question-links-49-10-to-12) deduplicates shared lookups. New records cause one reanalysis. Without them the initial judgments stand. An unsuccessful reanalysis never silently substitutes the earlier answer.
- Each item's `lookups` maps the original request ID to its initial gap, native status, call ID, record IDs attributed to that call in the current material and the subset cited by that item's final claims. A successful lookup can leave a gap open. A failed lookup cannot establish absence. `request_links` describes the current pass, so it can be empty after reanalysis even when `lookups` contains history.
- `material_status.agent2_feedback` records the full round, including requests unrelated to any final question. Use its `reanalyzed` flag and snapshot path. Keep the feedback snapshot for review even if no new records were returned. Review checks link structure and reconstructs the report. Whether a selected request actually helps answer the question still requires semantic review.

## Question assessments (49-07 to 09)

With `--question-coverage` on a full run, only the final group of each synthesis pass receives the question mapping. The existing root request includes it when the estimated input and output fit. Extraction, intermediate groups and scoped runs keep their original requests. A readback can replace the initial answers. Inspect the last root in `report.json`. An incomplete run marks that review provisional. No root means no assessment.

- `root.result.question_assessments` gives one row per question ID with a reason, remaining gap and root claim IDs. The pre-analysis context keeps its null judgment fields.
- `addressed` requires a supported claim and a null gap. `partly_addressed` requires a supported or needs_review claim and a gap. `not_addressed` requires a gap and cannot cite a supported claim.
- `evidence_consistency` is independent. An answer can explain a conflict fully. A linked claim with comparable opposing roles on the same subject, including inherited qualifications, rules out `consistent` and is required for `conflicting`. Use `unclear` without citations or when comparability is unknown.
- `root.question_review.status = validated_links` means Python resolved each question's cited claims to source record IDs in `claim_sources`. Follow each claim's evidence through the graph for exact locations. Review reconstructs the mapping and replays the checks. Opposition follows the same canonical subject along each cited child claim. A separate citation mentioning that subject cannot transfer the conflict. These checks cannot establish that a claim answers the question or that its interpretation is correct.

If the enriched request exceeds capacity, the plain synthesis runs once. The review records `not_assessed` with reason `capacity` and the estimate. An invalid row, inconsistent judgment, missing ID or broken link leaves the entire assessment block `not_assessed` with reason `invalid`. Valid claims and explicit evidence requests survive. Invalid JSON and malformed claims still fail normal model parsing. Gaps never trigger lookups directly. A changed prompt can change model choices, including requests in the existing feedback round.

The original 49-07 to 09 contract was `question_assessments_v1`. Start a new output directory when upgrading from `subquestions_v1`, which can repeat extraction calls. Old reports remain reviewable without assessments.

## Question coverage handoff (49-01 to 06)

Use `agent2 --question-coverage` or `Agent2EvidenceWorkflow(adapter, question_coverage=True)` for full-run metadata in `material_context.json`. Use a fresh analysis directory when switching. Review reconstructs the context from the execution. Scoped analyses omit run-wide mappings. A plan without subquestions gets one whole-question entry linked to all original steps. An invalid saved mapping fails validation.

`unmapped_step_ids` lists steps not linked to any question, including newly added steps. The `question_coverage` block retains the question, mapping basis and items with half-open character ranges. Zero-based `plan_status_indices` resolve to `plan_material_status`, preserving separate source states, completion reasons and call IDs. `lookup_origin_indices` resolve to `plan_lookup_gaps` for identifiers seen in a linked step. They do not assign responsibility for a failed requirement. `question_lookup_indices` records direct original-question gaps globally. Follow call IDs to records and their processing ledger. No subquestion is treated as a citation or passed to the model at this stage.

`answer_status` and `evidence_consistency` remain null (unassessed). The separate vocabularies are addressed/partly_addressed/not_addressed and consistent/conflicting/unclear. No coverage scores or new feedback triggers.

## Offline calibration (47-01 to 05)

The standalone audit reads `NIM_AGENT2_MODEL` from the process environment only. Export `lightning` explicitly for Lightning, or use `ultra` to reproduce the historical Q6 baseline. Check the recorded model contract.

Run `python agent2_capacity_audit.py RUN/summary.json` with the pinned tokenizer. It prints a fresh full-selection hosted extraction plan for each scenario without invoking a client, consulting completed cards or writing into the source run. Each row separates input, illustrative JSON output and reasoning allowance. Compare unit hashes before interpreting differences. Long texts can be segmented differently with different budgets. An oversized unsplittable entry stops this audit instead of reporting a partial comparison. The fixed comparison reuses current classified boundaries and measures output only. The length breakdown estimates individual units in isolation, so totals include repeated JSON framing.

Compare each alternative against `current` except `off_reserve` against `off`. The off/on comparison changes schema and allowance together. Empty arrays model zero labels on both axes. The short quote scenario changes only label excerpts. Two findings repeats each illustrative finding and its labels for sizing. These are hypothetical budgets, never production constraints.

`history(Path('outputs'), documented_origins, counter)` reads saved extraction artifacts only. Map independently documented top-level run folders to their provenance. Other rows with HTTP status and request ID are marked `transport_recorded`, others unknown. Neither model name nor latency identifies a real invocation. Keep provider usage separate from retokenized saved text and historical estimates. A stop response may still have failed parsing. Count only like models, contracts and validated results together.

To reproduce the Q6 audit from the repository root, run `python agent2_capacity_audit.py outputs/q6_all_sources_retry_live_20261201/q6/workflow/summary.json --outputs outputs --origins docs/capacity_audit_origins.json`. The origin map lists the documented offline fixtures from the 2026-12-03 and 2026-12-13 entries in PROJECT_STATUS. Other folders need independent transport evidence. History reflects the files present at run time.

## Extraction recovery and synthesis pressure (2026-12-28, 46 and 50)

A malformed extraction reply, schema mismatch, invalid coverage or quotation, or a generation ending with `length` fails that batch. As of 2026-12-30 (57), three consecutive local failures stop new extraction calls for that pass. A validated fresh reply resets the counter even if it declares unprocessed units. A verified checkpoint neither increases nor resets it. Later checkpoints remain usable after the limit. Calls record `consecutive_local_failures`. If work was skipped, the report error gives the uncached batch count. Skipped units stay unprocessed. Service, authentication, transport and unexpected failures still stop immediately. Any failed extraction prevents synthesis and feedback for that pass. There is no automatic retry. A new run starts at zero and can encounter the same failures again.

Local readback still runs at most once per analysis pass. After that round, `pending_readbacks` excludes requests matching a `local_range_loaded` outcome on record ID, field path, start and end. The graph preserves the repeated request. Matching spans the pass, so a different synthesis group may have seen the text. A new range, a subrange or a repeat of a failed read remains pending. Unresolved loads and unprocessed records still block completion. Feedback reanalysis starts with its own outcomes.

During synthesis, [invalid research requests](AUTOMATIC_FOLLOWUP.md#proposal-isolation-58) are isolated from claims. Invalid JSON, duplicate keys, broken claim citations and invalid readback references still fail the stage.

Run again with the same inputs and output directory. Completed cards retain priority. For records spanning batches, `completed_batches/` stores validated replies without unprocessed units. Reuse requires the same manifest identity and exact ordered payload. Recheck the checkpoint digest, response schema, dispositions and quotations against the current text. Cards retain links to original call artifacts. Rebuild the original batch boundaries including completed cards, then skip fully reused groups. Replays appear as `reused` in the call ledger with their original artifact and absence notes and do not count as new invocations.

The classified synthesis instruction changed, so use a fresh classified output directory for pre-46/50 runs. Unclassified identities are unchanged. In classified synthesis prompts only, a retained scope check identical to a current claim check may use `same_scope_check_in_this_node`, a JSON Pointer relative to that model node. Full checks remain in the saved graph and review output. Capacity planning and sending use the same representation. Non-shrinking hierarchies still stop explicitly.

## Classification capacity (2026-12-27, 45-7-11 and 12)

With classification enabled, extraction planning models two labels per axis per finding. Synthesis planning includes every finding link alongside the first citation choice per leaf and keeps child claim links at higher levels. These examples neither limit the reply nor require labels. All planning and call checks use the same stage schema.

When thinking is enabled, classified calls reserve 2,048 tokens inside the 16,384 output budget. The batch must fit both the full input plus 16,384 and the illustrative JSON output plus this reasoning allowance within their respective bounds. In `capacity.json`, `output_estimate` covers JSON alone and `reasoning_reserve` records the extra allowance. This is a planning heuristic. Saved unclassified Q6 extraction reasoning varied (e.g. 573 and 1,754 tokens with the pinned counter). Hosted accounting and classified reasoning lengths are unverified. Short units with few labels may be overbudgeted and dense replies can still truncate.

The default keeps its previous estimates and requests. Use a fresh classified directory because group composition can change with v2. Existing v1 claim reports still receive classification replay during review. Differences across modes include grouping effects.

## Classification in synthesis (2026-12-27)

`--research-classification` now enables `claim_labels_v2`. Start in a new directory. Previous classified reports keep their original review path. The default omits labels and the additional instruction.

- Initial synthesis sees native `study_types` on record nodes and compact `finding_labels` on the corresponding finding items. Facts and text readbacks carry the record types only. Python derivations do not acquire study labels. Label support quotes and rejected candidates stay on the cards.
- Each validated claim stores classification under `evidence[].scope_checks[].classification`. The check identifies the source record, subject and current role. Each finding retains its zero-based index in that record card and its original citation role. Higher levels inherit only matching subject/record pairs from the selected child claim. Unlinked subjects receive no inherited classification. Follow the nested citations for intermediate roles.
- The 17A prompt asks for relevant differences in design, setting, evidence type and endpoint when judging support or contradiction. Unknown labels leave comparability open. Labels create no citation, weight, automatic support or extra lookup.
- Keep the run's `cards/R*.json` with the report. Review checks native types and finding label spans against the original material and replays the selected links. Cached cards are checked before reuse. Feedback rebuilds the graph over the new snapshot, reusing only eligible extractions. Mechanical checks cannot validate the model's interpretation.

## Finding classification during extraction (2026-12-27, 45-7-04 through 07)

The existing opt-in switch now enables both native study types and finding labels. The previous extraction-only contract was `finding_labels_v1`. The default continues to omit both. Earlier native-only analysis directories keep their original reports. The enabled extraction prompt, schema and batch sizes can change findings. No separate classification call is scheduled.

Both ordinary JSON and hosted structured output accept arrays `evidence_types` and `settings` per finding. Each item has `label`, `unit_id` and a short verbatim `quote`. Only a read unit in the same batch and record may supply support. A setting may use another sentence. The verifier preserves original offsets and every matching span under the existing whitespace rule. A label match establishes traceability only. Empty labels mean the batch did not establish a classification.

- The raw model reply records the original payload. `parsed.json` stores the parsed labels with defaults. On the record card, `findings[].classification` maps each axis and accepted label to native spans. `rejected` records the field, item index when applicable and reason. Omission (`missing_field`) differs from an explicit empty list. Other reasons are `expected_list`, `invalid_label_shape`, `unknown_label`, `outside_batch`, `unit_not_read`, `different_record` and `quote_not_found`. The merged list describes issues, not event counts. Invalid individual labels do not invalidate findings. Malformed JSON, invalid disposition coverage and invalid finding quotes retain the strict failure behavior.
- Exact duplicates share the same finding content and absolute positions. Their labels and support spans are combined. Different positions remain separate. Cached support is checked against the original text.
- The full classification object stays on the card. A label cannot supply a new citation or change a read unit into an extracted finding. The capacity example budgets two labels per axis per example finding, with up to 160 characters per illustrative quote. This is an estimate, not a quote limit or measured token usage.

## Native study classification (2026-12-27)

Enable with `python agent.py agent2 --summary RUN/summary.json --output-dir NEW_DIR --research-classification` or `Agent2EvidenceWorkflow(adapter, research_classification=True)`. Omit the flag to use the original workflow. Use separate output directories. Only enabled runs include the research classification contract in the analysis manifest and input hash. Switching modes cannot reuse the other cache. The normal Agent 2 command can still call hosted models and feedback sources. Identical requests do not guarantee identical model answers.

Enabled `cards/R*.json` files and their completed-card cache copies add `study_classification`. Derived P and C cards, reports and review packets omit it. Its `study_types` are ordered and unique. Each `native_values` entry has the original value and a JSON pointer relative to the selected material (`view.materials[snapshot_id]`). An `undetermined` record carries an `undetermined_reason`. The card remains available for normal analysis.

- Europe PMC uses `pubTypeList.pubType`. Explicit review, systematic review and meta-analysis types can coexist. They suppress the generic `research-article` inference. Explicit clinical trial publication types (Clinical Trial, phases I through IV, Randomized Controlled Trial and Controlled Clinical Trial) identify original research, even alongside secondary labels. Network Meta-Analysis maps to meta-analysis. Editorial, comment, letter, news, published erratum, retraction notice and clinical trial protocol tags suppress generic research-article. Generic Journal Article, other or preprint alone leave the type undetermined. A non-list publication type is retained without classification.
- A ClinicalTrials.gov protocol with an NCT identifier is a trial registration. Study design fields remain unchanged. Registration alone establishes no results.
- Open Targets and ChEMBL records are database records. The source discriminator is preserved. Unrecognized records stay undetermined.
- Finding vocabulary: `mutation` (variant observations), `rna` (RNA measurements), `protein` (protein measurements), `functional` (functional observations) and `clinical` (clinical observations). Settings distinguish `human`, `animal_in_vivo`, `ex_vivo`, `in_vitro` and `in_silico`. A registration alone cannot establish a clinical finding. Native types reach synthesis only as context for interpreting the original evidence.

## Unresolved Plan lookups (2026-12-27)

For full-run analysis, Agent 2 reconstructs `plan_lookup_gaps` from failed Plan-origin follow-up calls in the effective execution. It ignores editable summary claims. When present these gaps appear in `material_context.json` and synthesis `python_availability` as coverage limitations. They do not create scientific evidence or trigger retrieval. Scoped views omit these run-wide gaps. Agent 2 feedback proposals keep their separate outcomes.

Each gap in `python_availability.plan_lookup_gaps` carries [origin step IDs and the question flag](AUTOMATIC_FOLLOWUP.md#python-delivery-2026-12-27). The listed steps show where the identifier appeared. They do not establish which requirement triggered retrieval. Agent 2 reconstructs them from saved call locators even if the summary predates these fields. The resulting context changes the input hash for affected analyses. Use a new output directory for those runs.

## Incremental feedback analysis (2026-12-26)

Only the immediately preceding pass in the same feedback run supplies in-memory findings. The run, model contract and extraction request context must match, excluding aggregate workflow status. Each record must match on ID, starting field number, source reference (except preparation and execution file paths), raw material and group scope. Incomplete extractions are retried. The normal on-disk cache still requires its own snapshot key.

Fresh cards link to the augmented snapshot. Reused findings retain the original extraction artifact paths and unit dispositions. Check `reused_cards` for reused IDs and the feedback text plan for work scheduled in this pass. Coverage, synthesis and citations are evaluated again over all cards, so new evidence can change the answer.

## Opposing evidence within a claim (2026-12-26)

During synthesis Agent 2 describes comparability on each contrary citation with `comparison_scope` (comparable, different or unclear). Missing scope is treated as unclear. The existing support_reason explains conditions and counterevidence. No additional model call is made for this check. Use a new output directory after the synthesis contract change.

[validate_claims](../agent2_scope.py) groups support and contradict uses of the same subject within a single claim. Known aliases use their canonical ID, otherwise the declared ID is used. `opposing_evidence[subject].support` and `.contradict` are zero-based indices into that claim's evidence, not counts of studies. Follow the citation locators back to the original source records. Mixed roles on different subjects do not create a pair. Pairing records the model's stated roles and does not establish comparable conditions or scientific disagreement.

When a later synthesis cites that claim, its inherited qualifications keep the child node and claim IDs, both sets of indices, comparison scopes, support decision and rationale. Resolve the indices against the child, never against the parent. Contrary claims remain in the retained review list even if a later synthesis omits them. [Review packets](../agent2_review.py) preserve the roles, grouping and original evidence. A contradiction the model never identified is not independently discovered by Python. Review separate claims and evidence outside the selected records manually.

## Inline claim support and automatic feedback (2026-12-26)

Every synthesis response now includes a nonempty `support_reason` and a `support_decision` for each claim. The existing model compares wording, subject, indication, conditions, contrary evidence and qualifications within the same request. `supported` permits summary selection. `unsupported` and `needs_review` are retained for inspection. When the model selects either for the summary, Python removes just that selection before validation. The summary may be empty. The original reply stays in `raw_result.json`, the filtered selection goes to `parsed.json` and the graph, and `model_calls.json` records each excluded ID and decision under `rejected_summary_claims`. Unknown summary IDs, invalid citations and inconsistent node coverage still fail. Completion does not guarantee a supported conclusion. The strict `validate_claims` check runs during synthesis. For saved reports, `review_packets` replays that check for subject-grounded, classified or question-assessed runs. Legacy reports with none of these checks can miss a summary edited after generation. Python checks structure, identity and reference scope, not the truth of the judgment. No separate reviewer model runs. Older reports remain readable. The synthesis request changed, so start a new output directory.

Full saved runs can ask Agent 1 for one [automatic follow-up round](AUTOMATIC_FOLLOWUP.md#agent-2-proposal-handoff-2026-12-26). Local original-text readback remains distinct. `run(reader, ...)` is the single-analysis primitive. The optional review API below is independent of inline decisions.

## Citation support review and evidence requests (2026-12-26)

[review_packets(summary, report_path)](../agent2_review.py) reads the saved report in its original run_NNN directory, checks the analysis input against the Agent 1 summary, and follows each final or retained claim through its cited child claims to saved facts, original spans or readback text. It keeps limitations and distinguishes the declared role of each link. A retained claim is reviewed once by node and claim ID. The report and its manifest must stay together.

`assess_claims(summary, report_path, reviewer)` calls the supplied reviewer with the question, scope and claim packet plus the response schema. Return a claim decision and one decision per citation in input order. Each requires a reason. Apply the [acceptance criteria](ACCEPTANCE_CRITERIA.md) to the entire assertion and the specific role of each citation. Use supported for a justified statement or use, unsupported for a mismatch or overstatement, needs_review for ambiguity or insufficient context. A contrary source can be correctly cited as contradiction. An empty set of reviews provides no evidence of support. Keep the returned assessment separate from the report. It carries the report digest and does not change scientific acceptance.

Agent 2 still has no external retrieval tools. [Agent 1 proposal handoff](AUTOMATIC_FOLLOWUP.md#agent-2-proposal-handoff-2026-12-26) describes how a caller can resolve a pending evidence request to a source operation.

## Extraction absence notes (2026-12-23)

`Extraction` has a batch-level `absent: list[str]` (each note non-empty; default empty) beside `accounts` / `irrelevant` / `unprocessed` / `findings`. The extract instruction: every finding quotes the text it reports; what the supplied units do not contain for the question goes in `absent` as short notes, never as a finding without quotes; `absent` describes only this batch and is not evidence. Findings keep `quotes` min_length 1 and substring verification; a quote-less finding still fails the batch.

Quote verification (`agent2_evidence.quote_positions`, 2026-12-24): the prompt asks for exact substrings, but a quote matches when its words appear in the unit in order with identical characters and each whitespace run in the quote matches any non-empty whitespace run in the source (leading/trailing whitespace ignored). Every match, overlapping included, becomes a span whose `quote` is the source slice `text[start:end]`, never the model's text. Basis: live Q6 batch 1, one quote copied a source `\n` as `\n\n`.

`absent` is batch-level because an absence belongs to no unit (`accounts` maps a unit to its read account). Python stores the notes on that extract call's row (`calls[i].absent` in `report.json` and `model_calls.json`) for audit only. They never become findings, spans, card content, claims or citations, and synthesis never receives them: one batch's absence is not the material's, and synthesis already sees every node plus the unprocessed records. The output estimate (`_output_example`) does not include notes.

## Citation links and structured facts (2026-12-15)

Staged synthesis uses Python-built batch-local `citation_links` for native facts, extracted findings, readbacks and individual child claims. Model evidence contains only `link_id`, `applies_to` (zero-based positions in that claim's subjects) and `role`. Source entities remain provenance; Python does not add them to claim subjects. Unknown links, invalid slots and known parent/isoform mismatches fail validation. Native subject IDs and child claim IDs are resolved by Python, not redeclared by the model.

Cards store native values once in `native_entries`; `facts` index coherent fields or complete array rows, with exact source pointers and shared record context. False, zero, null, units and missing fields retain their native meaning. Findings retain exact quotes on original cards; normalized spans locate those quotes without copying them into every synthesis level. These structures do not compute new scores or establish biomedical support.

Canonical claims and provenance belong to graph nodes. Model-facing retained citations use node/claim locators plus concise statements, subjects, limitations, roles and scope checks; full provenance is not repeatedly included. Delivery materializes full retained claims in the existing root audit output. Selected child claims preserve per-record/per-subject links across levels, including contrary evidence and unconfirmed restrictions.

## 2026-12-13 前三階段契約更新

本輪僅封網離線驗證，沒有模型或來源實測。新的契約只適用分階段 `Agent2EvidenceWorkflow`；舊 CLI 與初版單 slice 介面不改。

- **處理狀態與引用分開**：抽取 `accounts` 表示已讀，`irrelevant` 表示已讀且判不相關（附理由），`unprocessed` 表示尚未完成處理。錯誤由 Python 記錄 failed；有引文發現者標 extracted，讀過但無發現者標 reviewed_no_findings。不相關而沒有發現仍可完成相關性判斷。這不是生醫完成。逐片段狀態與原因保留到 cache，紀錄層 `citation_status` 另依最終主張計算；紀錄被引用不代表每個文字片段都被引用。
- **Europe PMC 原生路徑**：只有根路徑 `/title`、`/abstractText` 與已保存全文欄位進文字抽取。`/journalInfo/journal/title` 等期刊 metadata 保留原生欄位，不當成論文敘述；未分類欄位保留且明示未處理。
- **Research claims**: each claim contains statement, subjects, local citation links/applicability slots, roles and limitations. `not_used` records unused input nodes with reasons; Python checks complete, nonoverlapping input disposition. `summary_claims` selects validated claims rather than an unrestricted free summary.
- **Plan／來源狀態**：由 Python 在 `python_availability` 與本機 `material_context.json` 傳遞，保留失敗、截斷與未提供等限制，不再要求模型逐筆研究 assessment。相關狀態卡及來源回查仍留存，但不混入研究引用節點。
- **Actual hierarchical citations**: local links select concrete child claims. Batch `record_ids` are processing dependencies; `cited_record_ids` are actual citations, propagated through validated record/subject pairs rather than a Cartesian product. Background, indirect and unconfirmed child claims cannot be renamed into confirmed direct support. Limitations and contrary evidence remain in claims and audit lineage; selecting one subject does not directly cite another subject's records.
- **結構化範圍核對**：只用已有 native target／drug IDs 及來源 verified isoform-parent 綁定；已知 catalog 身分優先於模型的 kind=unknown 宣告。父基因不得直接支持異構型，正確標示的背景、間接或比較可保留。真正未知回報 unconfirmed；沒有證據連結的已宣告對象標 unconfirmed_no_evidence_link。來源身分符合也不代表主張受到生醫支持，系統不分析自由文字猜映射或創造生醫門檻。

完整狀態、容量估值、cache 契約與分層引用同步更新；仍是一輪本機原文回查、研究補查只提案。模型設定、`_pack` 分組演算法、Agent1、來源／排序與舊 CLI 保持。規劃：[AGENT2_PHASES123_20261213.md](AGENT2_PHASES123_20261213.md)；本輪證據：`outputs/agent2_phases123_20261213/`。下方為既有流程背景；其中舊逐項 assessment 描述已由本節取代。

2026-12-03。本版提供單一 Agent2 的分階段 Python 入口，預設處理選定問題範圍內的全部保存紀錄。已作離線 mock 驗證；沒有新的模型／資料來源請求，沒有驗收生醫分析能力。Q6 實測仍暫停。

CLI (2026-12-25; maintainer decision D2=b, `agent2` repurposed): `python agent.py agent2 --summary path/to/run/summary.json --output-dir path/to/new_agent2_output [--output-mode hosted_json_schema|ordinary_json]`. The handler reads `NVIDIA_API_KEY` (`.env`), builds `NimAgent2Adapter(nim_client(('agent2',), key), output_mode=...)` (default = the `agent2` role's `hosted_json_schema`) and calls `run_saved` with no scope; output-dir resume and identity refusal are the workflow's. It prints `status; output dir; run_NNN/report.json` and exits 1 unless `status` is `completed_selected_scope`. The former interpreter `agent2 --evidence` is `agent2-legacy` (unchanged, D1=c); the old form stops with an argparse error naming it. Scoped runs stay Python-only:

```python
from agent2_workflow import Agent2EvidenceWorkflow

report = Agent2EvidenceWorkflow().run_saved(
    "path/to/workflow/summary.json",
    "path/to/new_agent2_output",
)
```

未提供 scope 時讀取該保存 run 的全部可用材料；`source`、`target_id`、`drug_id`、`disease_id`、`study_id`、`snapshot_ids` 沿既有 reader 的原生識別範圍。局部 scope 的完成不代表原題全資料完成。沒有有效 preparation 的來源 partial 保留入口與未完成狀態。

Entry point: the run's `summary.json`, read by `stage_artifacts.load_linked_run(summary_path)` (version gates, run ids, question, question context, the execution/preparation pair; [ARCHITECTURE](ARCHITECTURE.md#reading-a-run-the-agent-2-entry-point)). A layout 1.1 run's manifest names the pair as `material.execution` / `material.preparation` (`null` preparation = source-only partial) and Agent 2 follows no other link (`working` files and organization content are never read). A legacy run (unversioned / `1.0` summary) is read by the legacy pair rule ([ARCHITECTURE](ARCHITECTURE.md#legacy-runs-unversioned--10-summary)): the summary's `material_delivery`, else the organization's. Reading never converts a run.

Reader trust boundary (`Agent2MaterialReader`, 2026-12-18): the saved execution of that pair is the trust root. Agent 2 reads only `prepare_execution(execution)`, recomputed on every read; the saved preparation is the cited copy (`preparation_file` + `/source_records/<i>`, `/query_context/assessed_filters/<i>`). Under type-strict comparison (`same_json`: `False`, `0`, `0.0`, `-0.0` are distinct) of the raw saved JSON, before Pydantic parsing (which would coerce a numeric `retrieved_at`, `"2"` or `true` and drop extra keys), the saved copy must equal the recompute on every field Agent 2 reads: run id, research question, native records with provenance and order, source collections (counts, truncation, warnings), groups (all fields except `context_snapshot_ids`, which Agent 2 never reads), and `query_context` keys `manifest`, `execution_calls`, `native_target_scopes`, `executed_filters`, `assessed_filters`, `execution_coverage`, `uniprot_targets`, `human_confirmed_context`, `research_clarification`, `native_record_identities` (2026-12-23), `selection_audits` (2026-12-24). An omitted key passes only when the recompute lacks it or is empty (legacy shape); an omitted nonempty value is rejected. Pre-contract executions (2026-12-23; no `manifest.plan_steps[i]` has the `collection` key): when the strict comparison fails, one exact recompute of the earlier writer (`prepare_execution(execution, pre_contract=True)`: per-call truncation and coverage, no unrecorded filter `input_population`) must pass the same comparison whole and is then the served preparation; otherwise the strict error stands. The execution must be `schema_version` `1.0`; run ids missing = mismatch; a legacy delivery's basic-record index, when present, must equal the recomputed inventory (a 1.1 view carries none). Plan material status is recomputed by `local_material.plan_status`. A legacy delivery with keys outside `native_material_delivery` is rejected by the schema instead of filtered; `report.json` carries `schema_version` `1.0`. Integrity within a run = run/question binding (`load_linked_run`) + the recompute above. The organization report is never content: in a 1.1 run it is only checked for run binding, in a legacy run it only locates the delivery (metadata fields only); its `status`, `assessed_filters` and `plan_material_status` copies never reach Agent 2, and `material_status` carries no `organization_status`. Organizer-side `verify_execution_preparation` (also used for supplement deltas, which regroup) compares the target map, executed and assessed filters and coverage even when the key is omitted (missing = empty); it does not check manifest, call ledger, collections or groups.

Selection audits (2026-12-24, opt-in): only a `filter_targets` / `rank_targets` step whose saved result carries `selection_audit` (the `selection_audit.filter_audit` / `ranking_audit` output, written by the Executor) enters `query_context['selection_audits']` (`filter_assessment.selection_audit_ledger`); no such step -> key absent, preparation and reread unchanged (legacy runs, ablation). Ledger entry = compact: `step_id`, `operation`, `state`, `source_call_ids`, and for `audited` (stored audit type-strictly equal to its recomputation from saved upstream results, every cited value re-read from `raw_response`) `method`, `stored_audit: verified`, `value_checks`, counts, `input_population`, `audit_pointer` into the execution. Per-row data stays in the execution only (query_context reaches every model packet); `executed_filters` copies drop the `selection_audit` annex. `Agent2MaterialReader.select` adds one `python:selection_audit:<i>` result per ledger entry whose source calls meet the slice: `audited` -> audit header + only rows whose `target_id` is a native target of the selected records (and the requested `disease_id`), reference = `execution_file` + `audit_pointer` + `row_pointers`; Agent 2 cards use the original `row_pointers` even on a filtered slice, and ranking rows keep their full-order `position`; no in-scope row -> no result. `evaluation_error` / `not_evaluated` -> status entry only, no rows, `validation_scope` says not a valid audit. A tampered stored audit or raw value -> `evaluation_error`; an edited or omitted saved ledger copy -> reader `ValueError` (`selection_audits`).

Native record identity (2026-12-23): records of verified pair-evidence and ChEMBL on-demand pages (`execution_coverage.native_pages`, [PLAN_TOOL_EXECUTION](PLAN_TOOL_EXECUTION.md#verified-native-pages-in-organization)) carry `native_identity` in `select()` `materials[sid]` and `references[sid]`: native record ID and identity field; pair evidence also `requested_disease_id`, `row_disease_id`, `relation_request`, `relation` (`direct` / `indirect` / `undetermined`), `relation_basis`. It comes from the recomputed `query_context.native_record_identities`, never from Organizer output; a disease-scoped `select` does not drop indirect rows, Agent 2 reads `relation`. Organizer research-content labels stay in Agent 1's organization output and are not delivered.

Data release (2026-12-25): `select()` `references[sid]` carries `data_release`, copied from the record's own call (`execution.calls[i].data_release`, recorded on every Open Targets call since the 26.12 pin) and reaching Agent 2 cards with the reference. A call that recorded none (saved 26.09 Open Targets runs, ChEMBL, ClinicalTrials.gov, Europe PMC) -> key absent = not recorded, never inferred as 26.09; absent rather than null so the views of saved runs, and the Agent 2 output-dir identity digested from them (`material_view`), stay unchanged and output dirs of runs without a recorded release resume (one written before this field from a 26.12 run does not: start a new output dir). Open Targets evidence ids (and credible set ids) change between releases: an evidence-id join across two runs is valid only when both references name the same `data_release`; a missing release never matches. One run holds one release: the only writer that adds calls to a saved run (`automatic_followup.execute_followups`) has no Open Targets tool (test-pinned), and `agent1_workflow.execute_run` refuses a run that already holds an execution.

此方法可能呼叫外部模型；本次驗證全部注入 mock。新版預設為既有 NVIDIA NIM `nvidia/nemotron-3-ultra-550b-a55b`，使用現有環境憑證及既有 generation 參數。舊 `TargetEvidenceInterpreterAgent` 與 CLI 仍沿原 model factory，沒有改 Agent1 模型或研究規則。

## Python 與模型分工

Python 驗證原 run、來源紀錄、pointer、scope 與原生值，建立完整材料清單及基本卡；保留欄位意義、疾病／藥物／標的關聯、原生分期與單位、0/false/null。既存排序與篩選結果照保存值供應，不由模型重算。基本卡不是把整份來源回應改名塞入一格。

研究文字按完整紀錄分批抽取。單篇過長才按原欄位與字元位置切段，保留重疊、來源紀錄與原始 offset。引文必須是該段原文，不能混綁不同紀錄。原生結構化卡過大則按有定位的完整條目分部，重複必要藥物／標的／分期 scope；單一條目仍過大就明示未處理，不裁字丟列。

抽取依原生欄位角色分流，不按生醫相關性刪選。Europe PMC 的研究標題／摘要／已保存全文欄位與 ClinicalTrials 的研究敘述進文字抽取；後者包括 resultsSection 的 outcome／adverse-event 說明、結果限制／解釋，以及 intervention／arm 描述。地址、城市、郵編、機構、書目與原生分類值由 Python 保留；這不表示它們沒有研究意義。未知文字欄位保留基本卡、標為未分類且不稱文字分析完成。現階段基本卡仍把完整原生條目交給分批綜合，沒有行政資料相關性刪選；可用既有本機原文回查定位特定字串。

模型負責文字內容抽取與跨證據綜合；Python 保存各層 dependencies、實際引用 lineage、相反觀察、限制、未處理與研究需求。卡片放不進一批時按容量作分層比較，再重算完整下一層輸入。下一層必須實際縮小並能推進合併，否則停止且保存未完成結果，不無限摘要。全批處置檢查只是機械覆蓋，不能證明模型實質考慮了全部生醫內容。

最終綜合可要求本機原文字段／範圍回查，不把全 ledger 再送模型。首版最多一輪；再次要求或無法讀取者保留待處理並標未完成。研究性 `EvidenceRequest` 只保存 `proposed_not_executed` 與本機候選定位，不自動呼叫 Agent1 或新工具。本機有候選不表示研究問題已解決。

## 容量與輸出契約

Output mode (2026-12-24) is a per-run adapter parameter: `NimAgent2Adapter(output_mode=...)` (CLI `agent2 --output-mode`), default `model_roles.HOSTED_JSON_SCHEMA` (the `agent2` role default), `ORDINARY_JSON` kept for the ablation. Both modes send a JSON-instance instruction plus a plain pydantic schema text; for extraction, hosted mode shows and describes the hosted wire model (below) instead of `Extraction`, synthesis messages are the same in both modes. Hosted mode adds `response_format` `json_schema` (name `agent2_extract` / `agent2_synthesize`) holding `agent2_nim.wire_schema(stage, payload, schema)`: the plain schema with every ID-keyed object closed to this batch's IDs (listed `properties` + `additionalProperties: false`; hosted llguidance rejects `propertyNames` and `not`). Extraction replies on the hosted wire `ExtractionWire` (`Extraction.hosted_wire`, picked by `agent2_nim.hosted_model`): one `dispositions` object instead of the three maps, every batch unit ID a listed and required property (`additionalProperties: false`), each value `{status: read | irrelevant | unprocessed, account: non-empty string}`; `findings` and `absent` as in `Extraction`, each finding's `quotes` closed to the batch's unit IDs. The grammar thus enforces every unit exactly once under one status, which three disjoint maps cannot express (2026-12-24 live Q6 batch 1: all 60 units in `accounts`, 11 again in `irrelevant`). `ExtractionWire.decode()` maps `read` -> `accounts`, `irrelevant` -> `irrelevant`, `unprocessed` -> `unprocessed` and returns an `Extraction`, which `validate_extraction` checks unchanged; `parsed.json` holds the decoded `Extraction`, `raw_result.json` the wire text. A hosted reply in the three-map shape fails `ExtractionWire` validation. Synthesis has a related rule the grammar cannot enforce (each node cited or in `not_used` exactly once: citation is derived from claim links), left to `validate_claims`. Synthesis: `not_used[].references` and `evidence_requests[].references` list the batch's node IDs, `evidence[].link_id` is an enum of `citation_links` keys; with no link, `claims` and `summary_claims` must be `{}`. Left plain: claim and readback keys and `summary_claims` keys (model-chosen; subset-of-own-claims needs `propertyNames`), readback `record_id` (any record of the run, wider than the payload). The grammar is a front guard only: `validate_extraction`, `validate_claims` and the strict local parse still run unchanged. The schema sits in the request, so `request.json`, the capacity count and the dir identity include it; `raw_result.json` records the sent `response_format`. Contract `model_role.output_mode` and `protocol` (`hosted_batch_schema_strict_json_links_v2` since the dispositions wire, `_v1` before; vs unchanged `ordinary_messages_strict_json_links_v3`) carry the mode, so hosted and ordinary runs never share an output dir; ordinary request and contract bytes equal the pre-2026-12-24 ones. Live basis (2026-12-23, Q6 batch 1): ordinary mode dropped one `}` -> JSONDecodeError; hosted with the plain schema and thinking on returned schema-valid JSON whose `quotes` used invented keys, which the batch-keyed wire schema now excludes.

模型、端點與參數來自 `model_roles.py` 的獨立 `agent2` 角色（自 2026-12-19；值與 Planner 相同，但改動 Planner 不再連帶改變 Agent 2），抽取與綜合共用同一角色；模型契約與每次 `raw_result.json` 記錄 `model_role`。嚴格解析單一 plain/fenced JSON 物件；重複鍵、雜文、未知引用、錯引文或中斷保留為失敗，沒有自動修復或重試。

自 2026-12-13 起，抽取與各層綜合在分批及送出前都使用專案既有的 Nemotron tokenizer 做兩項檢查。自 2026-12-19 起，tokenizer 是宣告的依賴：`tokenizers==0.23.3` 列在 `requirements.txt`，`tokenizer.json` 由 `python agent.py setup-tokenizer` 從固定 commit 的 Hugging Face 網址下載到 git 忽略的 `model_assets/`，SHA256 不符即拒收（`nemotron_tokenizer.py`）。Ultra 與 Lightning 共用同一個檔案。未注入計數器時，缺少套件、缺少檔案或雜湊不符都在建立 `NimAgent2Adapter` 時失敗，錯誤訊息指出安裝指令，不再逐批記為 `capacity_blocked`。

1. 完整請求估值（含指令、schema 及託管模式的 `response_format`）加上 16,384 個輸出 tokens，須在專案工作界線 262,144 內。
2. 依本批內容估算的回覆須在 16,384 tokens 內。抽取按每段一則說明、一筆發現及該段完整引文估算；前三階段更新後，綜合示例按每節點一則有對象／引用用途／限制的主張估算，衍生節點另列子主張引用。實際允許共同主張及批次未採用理由。此範例只用來估算長度，不送給模型，也不要求每段必須有研究發現。超出時沿用分批或原文切段流程，單項仍放不下則明示未完成。

抽取 ID 的格式為 `T欄位序號_起始位置`，僅在同一次執行中使用。依 `text_plan.json` 回查紀錄、原始欄位與起訖位置。Python 按實際回覆逐項核對，缺項不會自動算成已處理。

每批 `capacity.json` 保存 `input_estimate`、`output_estimate` 與 `output_reserve`。輸出估值不含模型思考、額外發現及額外回查需求，與實際回覆長度可能不同。未驗證託管容量或訊息封裝成本。計數器存在但回傳不出估值（例如注入的計數器）時仍回報 unknown 並停止，模型回覆截斷仍視為失敗。

## 回查與限制

輸出保留 manifest、完整基本卡、逐筆／逐段狀態、各層綜合、來源 references、實際 request、raw response/partial、usage 原值與去敏錯誤。輸出目錄身分（`manifest.json` `input_hash`）= Agent 2 實際讀取的素材（驗證後 view + run context 的 digest）、問題、scope、模型契約，以及實際送出的抽取／綜合 request（指令全文、schema 與衍生輸入：subject catalog、identities、question context）；來源檔位元組與程式檔不計入，故不改變上述內容的程式修改或檔案重寫不使目錄失效。身分相同的目錄可續跑，已完成卡依完整 cache key、內容 hash 與原文位置再核對後重用；身分不同則在任何寫入或模型呼叫前拒絕，需改寫入新目錄。以舊方案（程式檔雜湊，manifest 無目前身分）建立的目錄不續跑也不轉換：在任何寫入或模型呼叫前以 incompatible（earlier identity scheme）拒絕。自 2026-12-23 `Extraction.absent` 起抽取契約改變，此前以目前方案寫成的目錄同樣被拒絕；兩者皆需寫入新目錄。Since the 2026-12-24 hosted default, a default run never resumes an `ordinary_json` dir; that dir resumes only under `output_mode=ORDINARY_JSON`.舊目錄的 `report.json` 等皆仍可讀。歷史執行目錄不覆寫。

DOI/PMID/NCT 只建立可確認的同來源識別碼關聯；保留每份報告與版本，不合併、不刪列，也不據此宣稱獨立研究數。父基因背景不變為異構型證據，未綁定仍未綁定。

`completed_selected_scope` 只表示本次所選材料的階段與結構／定位檢查完成。完整讀取、非空 assessment、引用存在或引文逐字吻合，都不能證明主張支持、生醫正確或研究資料充分。真模型容量、分析品質、研究團隊評分標準與原題可回答程度仍待驗證。

規劃與第二次審視：[AGENT2_COMPLETE_EVIDENCE_PLAN_20261203.md](AGENT2_COMPLETE_EVIDENCE_PLAN_20261203.md)。離線證據與差異保存在 `outputs/agent2_complete_evidence_20261203/`。初版單 slice 入口另見 [AGENT2_INITIAL.md](AGENT2_INITIAL.md)，不能以單 slice 結論代表完整綜合。

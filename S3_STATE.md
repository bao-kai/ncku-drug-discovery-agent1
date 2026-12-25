# S3 state (2026-12-25, WIP commit; delete this file in the final S3 commit)

## Done
- query_opentargets: `EVIDENCE_DATASOURCES` (20, snapshot order, test-checked), `PAIR_EVIDENCE_QUERY` 26.12 (`$datasourceIds:[Datasource!]!`, `page:{index:$pageIndex,size:$pageSize}`, no pubMedCentralIds/warningMessage), `PAIR_EVIDENCE_SCHEMA_RELEASE` removed, `OpenTargetsQuerySizeError` from `_graphql` on `Code: 62.` + `Max query size exceeded`.
- plan_execution: `_new_collection` / `_collect` / `_page_native(select=)` (returns native_end, limit_hit; `row_offsets` with select; `failed_call_id` in every collection); `_evidence_pages` (one collection per datasource, `count_scope`, `excluded_relation_counts`, `failure_reason`), `_evidence_identity` / `_evidence_relation` / `_evidence_entry`; `_evidence_row` kept for the legacy verifier only. Result drops `schema_release`.
- execution_coverage: `_pair_evidence_pages` dispatches on recorded `api_contract` ({None} legacy, {API_CONTRACT} new, else EditedCopyError); new branch = `_SavedEvidenceCalls` replays `PlanExecutor._evidence_pages` over saved calls, exact equality of collections + pair_evidence + failed/partial; legacy body unchanged (renamed `_legacy_pair_evidence_pages`, docstring only).
- execution_organization: verified-page pointers from records (increasing offsets < len(rows)).
- execution_capabilities: unknown datasource -> finding before any call. Registry: EVIDENCE_PAGE_SIZE dropped, limitation/fields/comment updated. schemas docstring updated.
- Tests: test_pair_evidence rewritten (fake 26.12 server, probe fixtures 06/07/08/14 as `tests/fixtures/opentargets_2612/evidences_*.json`), test_on_demand_material converted, legacy-runs test patches OPEN_TARGETS_PAGE_SIZE, schema LEGACY_SHAPED empty + enum test, registry expectation.
- Gate: 1610 passed, 1 skipped, 1 failed = tests/test_planner_prompt_golden.py.

## Blocker (PM decision)
Golden planner prompt changes: both the EvidenceQuerySpecV2 docstring (schema in prompt) and the registry pair_evidence capability (limitation/fields) are prompt bytes; reverting both restores the pin (checked). Options: re-pin the golden capture (prompt tells the planner the 26.12 truth), or keep old docstring/limitation text (stale: "[] = one collection", enableIndirect, cursor-paged, /pubMedCentralIds).

## Next
1. Apply PM decision; rerun gate.
2. PROJECT_STATUS.md dated 2026-12-25 S3 section (newest first, above S2).
3. Census: Agent2MaterialReader over outputs/**/summary.json with a question (exclude arch-quick-fixes-live), compare with main 92f5ba4 (S2: 100 ok / 21 fail of 121).
4. Final commit, delete this file.

## Traps
- No live calls; probe fixtures are copies. Worktree uses D:/NCKU_Drug_Discovery/.venv; gate needs `--basetemp=.tmp/opentargets-migration-s3/pt`.

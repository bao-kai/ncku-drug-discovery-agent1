# Agent 1 Improvement Backlog

This is a historical proposal list, not an authorized implementation queue. Current status: "Current state" in [PROJECT_STATUS](../PROJECT_STATUS.md); [the 2026-11-13 audit](GTC_PHASE1_PHASE2_CONTRACT_AUDIT_20261113.md) is itself a dated record.

## P0 — Collaboration baseline

- Keep this repository and `D:\NCKU_Drug_Discovery` as the canonical source.
- Never commit `.env`, `.venv`, installers, caches, or build dependencies.
- Remove user-specific absolute paths from reusable scripts.
- Split runtime and development dependencies and add a lock.
- Add CI for offline tests.

## P1 — Close the Plan-to-evidence loop

- Implemented: a bounded QueryManifestV2 executor with sources, prerequisites, trace and completion status. Operation-specific limits and support remain listed in the audit.
- Implemented in scope: native retrieval adapters for Open Targets, ChEMBL, Europe PMC and ClinicalTrials.gov. A uniform adapter interface was a proposal.
- Implemented in scope: bounded collection, call and workflow statuses. Broader source-specific policies remain proposals.
- Finalize `Stage1EvidencePackage`.
- Existing Agent 1 bounded supplemental retrieval works for supported requests. Agent 2 implementation remains a separate proposal.

## P2 — Evidence persistence

- Add Parquet and DuckDB.
- Preserve per-run snapshots.
- Provide a latest/deduplicated view without deleting history.
- Keep stable fields nullable; do not remove fields per row.
- Preserve source-native schemas linked by shared identifiers.
- Add versioned claim and review-flag taxonomies after approval.

## P3 — Planner reliability

- Route fixed patterns to deterministic manifests.
- Keep model calls bounded by Python.
- Repair upstream structure, then filtering, then ranking.
- Run a representative real-model test of the revised dependency prompt.
- Measure model digest, latency, attempts, tokens, timeouts, and regressions.

## P4 — Scientific validation

- Test known, low-ranked, missing, ambiguous, truncated, and partial-failure cases.
- Test multi-disease, drug-absence, trial-without-results, literature ambiguity, and ChEMBL mapping.
- Separate structural, execution, and scientific acceptance.
- Benchmark volume, storage, query latency, and reruns.

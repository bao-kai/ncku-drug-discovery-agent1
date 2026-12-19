# Current Problems and Recommended Solutions

Dated record, not maintained; current state: "Current state" in [PROJECT_STATUS](../PROJECT_STATUS.md). The evidence and compatibility audit of 2026-11-13: [GTC phase 1–2](GTC_PHASE1_PHASE2_CONTRACT_AUDIT_20261113.md). The proposals below are historical where explicitly marked and do not define the active scope.

## 1. Bounded plan execution is implemented

**Current state:** `PlanExecutor` runs the bound subset of QueryManifestV2 with preflight checks, native identity verification, source provenance and execution traces. Approved planning vocabulary is broader than the executable subset.

**Open:** Operations without adapters remain unavailable. See the audit for exact scope and limitations.

## 2. Source support is uneven

**Current state:** Open Targets is used for identity and multiple retrieval paths. ChEMBL has bounded component and mechanism retrieval. Europe PMC and ClinicalTrials.gov have bounded search and supplemental lookup adapters.

**Historical proposal:** A uniform adapter policy across sources. Search coverage and pagination still vary by operation.

## 3. Collection limits are not scientifically finalized

**Current state:** Existing paths record their bounded collection or page metadata. Coverage differs by adapter. A configured search window does not establish scientific completeness.

**Solution:** The research team defines record, page, byte, and time limits per source. Engineering encodes them as versioned policies.

**Important:** `no_records`, `partial_timeout`, and `partial_truncated` are different states. None automatically proves absence of evidence.

## 4. Real-model planning is slow and variable

**Observed:** Qwen/Ollama runs have ranged from minutes to stalled runs. Timeouts, checkpointing, cleanup, direct one-call generation, and local patches are implemented, but the latest dependency-only prompt still needs a representative real-model test.

**Solution:** Route fixed questions to deterministic manifests. Use the LLM only for genuinely multi-step planning. Repair only the failing portion, preserve accepted capabilities, and replay historical failures offline before another real-model run.

## 5. Planner acceptance is not scientific acceptance

**Current state:** Validators can prove schema, operation, dependency, filter, ranking, and safeguard compliance. They cannot prove biomedical adequacy.

**Solution:** Keep three gates: structural validation, execution validation, and domain-expert scientific review.

## 6. Output is still mostly standalone JSON

**Problem:** Cross-run analysis, deduplication, and selective agent queries are awkward.

**Solution:** Introduce Parquet plus DuckDB. Preserve immutable run snapshots, source-native schemas, run metadata, and a latest/deduplicated view. Store structured claims and review flags separately from raw evidence.

## 7. Dependencies are not fully reproducible

**Current state:** Most dependencies use minimum versions rather than exact versions. `pytest` is not in the runtime requirements.

**Solution:** Separate runtime and development dependencies, define supported Python versions, and generate a reviewed lock file. Record Ollama version and model digest for real-model results.

## 8. Some scripts and examples contain local absolute paths

**Problem:** Another computer may not use drive D or the same user directory.

**Solution:** Resolve paths relative to the repository or CLI arguments. Treat absolute-path examples as local examples, not required layout.

## 9. Public-repository data governance remains open

**Problem:** Raw records, model prompts, diagnostics, and external datasets may have source-specific licensing or privacy considerations.

**Solution:** The research team approves a publication policy before adding new raw datasets. Never commit API keys, `.env`, credentials, private prompts, or restricted records.

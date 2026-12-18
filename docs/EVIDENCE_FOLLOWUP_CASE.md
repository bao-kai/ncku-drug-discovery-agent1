# Single-study evidence organization and follow-up prototype

## Scope and status

This is the first real-data case for the Agent 1 structured-evidence design.
It organizes direct source-field facts and records a missing study-status field,
then follows an existing NCT ID through ClinicalTrials.gov API v2. It does not
yet implement model-based group interpretation, NIM, Parquet/DuckDB persistence,
pruning, or QueryManifestV2 execution. The existing Agent 1 JSON contract and
Planner tools remain unchanged. The new tool is not automatically exposed to
the Planner, Supervisor, or Agent 2.

The `0.1` format is a case prototype, not the final scientific claim/flag
taxonomy. There is no model-generated numerical confidence.

The subsequent offline group/input preparation is now implemented in
`evidence_preparation.py`; see `docs/EVIDENCE_PREPARATION.md`. It consumes this
saved case without repeating retrieval and stops before model invocation.

## Data shape

| Collection | Contents |
| --- | --- |
| `source_records` | Complete source-native records with snapshot ID, source record ID, source URL, retrieval time, and the original run ID where applicable. |
| `claims` | Direct source-field facts: subject ID, field-path predicate, exact value, snapshot/field reference, and `generated_by=python`. |
| `review_flags` | Collection gaps linked to a snapshot; a resolved gap references the supplemental snapshot without deleting its history. |
| `supplemental_requests` | Original snapshot link, exact NCT ID, requested fields, execution status, missing fields, error, and result snapshot link. |

A reference identifies both the source snapshot and the raw field path. This
avoids confusing an August Open Targets statement with a newly fetched registry
statement. Facts preserve the raw source wording; they are not scientific
support/refutation judgments. The original missing-status flag uses the intended
registry field path to name the information not collected in the Open Targets
snapshot; it does not claim that the registry lacks that field.

## Actual case

- Input: `outputs/agent1_APP_full_evidence.json`, Alzheimer disease / APP.
- Original run: `db81c97d-967a-4014-99aa-7a5c749d766b`.
- Evidence ID: `6631aff5404c8963172da6ef343edcd5617b8c41`.
- Drug: `aducanumab`; source phase: `PHASE_3`.
- Original clinical report ID: `nct04241068`.
- Original stop text: `Sponsor's Decision`.
- Original stop category: `Business_Administrative` (an Open Targets source
  category, not a new classification assigned by this project).
- Gap: study status is not present in this collected record.

The API request uses `https://clinicaltrials.gov/api/v2/studies/NCT04241068`.
It retrieves one study with a 30-second HTTP timeout and validates the returned
NCT ID. Not-found, request/response error, partial field availability, and
successful collection remain separate outcomes. Nothing interprets an error or
missing record as negative scientific evidence. Re-executing a completed
request is rejected; this case has no recursive or bulk supplementation.

The live run on 2026-11-06 returned:

| Requested raw field | Returned value |
| --- | --- |
| `protocolSection.statusModule.overallStatus` | `TERMINATED` |
| `protocolSection.statusModule.whyStopped` | `Sponsor's Decision` |
| `protocolSection.statusModule.lastUpdatePostDateStruct.date` | `2025-02-21` |

`completed` means all three requested fields were returned. It does not mean
that a detailed scientific explanation for stopping was found, that the study
was clinically successful, or that evidence is sufficient for downstream
analysis. The returned text still does not establish safety or efficacy failure.

Result: `outputs/evidence_followup/APP_NCT04241068_20261106.json`: two source
snapshots, eight source-field facts, one traceable gap, and one completed
supplemental request. The original JSON was unchanged (SHA-256
`b3d9fdd1cad2eabf4114d3a623828803a1b31ab75d0fba62f0fcf4bddbdc40d4`).

## Programmatic entry points

```python
from evidence_followup import build_followup_case, execute_trial_followup
from schemas import Agent1RunOutput

# Load the saved Agent 1 run using the existing schema.
run = Agent1RunOutput.model_validate_json(input_json)
case = build_followup_case(run, evidence_id)
result = execute_trial_followup(case, case.supplemental_requests[0].request_id)
output_json = result.model_dump_json(indent=2)
```

`query_clinicaltrials.get_clinical_trial()` and
`tools.clinicaltrials_tools.get_clinical_trial_tool` expose the exact-ID lookup.
They send only the public NCT ID to ClinicalTrials.gov, not the source evidence
package. Testing is offline with mocked responses in
`tests/test_evidence_followup.py`.

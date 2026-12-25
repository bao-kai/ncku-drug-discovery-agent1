# S4 state (run-manifest-s4)
- Done: merged 7f583eb; fixes 1-5 in execution_organization.py (reverify_first_pass = verify_evidence_result equality bar generated_at, group correspondence, content-based legacy checkpoint in _first_pass_attempt) and stage_artifacts.py (_run_file_of for every read/named file, base binding via _check_execution_binding).
- Next: tests per finding + guard tests in tests/test_legacy_runs.py; PROJECT_STATUS S4 update; gate + census; merge main.
- Trap: a replay via run_prepared_group ignores the saved research_classification_contract -> use verify_evidence_result.

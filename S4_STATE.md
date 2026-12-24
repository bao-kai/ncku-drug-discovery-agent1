# S4 state (run-manifest-s4: legacy conversion on touch)

Design (R2 §6, decided here):
- `RunDirectory.open` = writer handle; a legacy summary is converted first (`_convert_legacy`): seal `summary.legacy.json` = old bytes (reused when byte-equal after a stop), manifest from identity/binding/stages, `files.execution` = base, `material` = legacy pair if load_linked_run reads it else {base, null}, verified by the 1.1 reader before COMMIT. No base execution / file outside the run dir -> refused, nothing written.
- `resume_organization` on a converted run with no 1.1 attempt: legacy checkpoint via `legacy_organization_first_pass`, new attempt seals its own first-pass preparation, `resumed_from` = legacy checkpoint name; `_first_pass_attempt` stops at a non-attempt `resumed_from`.
- `run_records.write_text(newline=)` for exact old bytes.

Done: code + tests + README; gate 1475 passed (WIP commit).
Next: PROJECT_STATUS section, census (main vs branch), merge main, gate + census, final commit removing this note.
Traps: write_text is text mode (CRLF on Windows).

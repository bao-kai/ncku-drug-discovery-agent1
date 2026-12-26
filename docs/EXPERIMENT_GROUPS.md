# Experiment groups

Both hosted commands accept an optional `--experiment-group` label (letters, digits, underscores or hyphens). Use a common output root to collect trials. Each command still uses the normal source and model quotas. A label identifies a group only. It enables no ablation.

```powershell
python agent.py run-query --question "..." --experiment-group G1 --output-dir outputs/study
python agent.py agent2 --summary outputs/study/G1/run-query-<id>/output/summary.json --experiment-group G1 --output-dir outputs/study
```

Replace the example summary path with the actual path from the first command. To compare analyses on fixed evidence, pass the same saved summary explicitly to each Agent 2 group.

Each invocation creates a new `<root>/<group>/<command>-<id>/`. The usual workflow runs under its `output/`, so even repeated trials in one group start with independent caches. Within a trial the normal feedback round can still reuse completed extractions. Omitting the label preserves the usual output layout and cache behavior.

Read `experiment.json` in each trial directory to compare the group, command, question or input summary path, configured model roles and generation settings, workflow status and relative path to the summary or final report (including feedback). Configured roles may not all be called. An exception records its type with status `failed`. A hard stop may leave `running`, which does not establish completion.

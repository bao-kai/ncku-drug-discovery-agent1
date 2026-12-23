# Agent instructions (Codex + Claude Code)

Shared by both agents: Codex reads this file, Claude Code reads it through `CLAUDE.md` (`@AGENTS.md`). Edit only this file; `CLAUDE.md` holds nothing else.

## Project

- Python 3.12, venv at `.venv/`. Entry point: `python agent.py run-query --question "..." --output-dir outputs/<name>`.
- Read before changing Agent 1: `PROJECT_STATUS.md`, `docs/AGENT1_HANDOFF.md`, `docs/ARCHITECTURE.md`. Agent 2: `docs/AGENT2_COMPLETE_EVIDENCE.md`.
- `outputs/`, `tmp/`, `deliverables/`, `*.pptx`, `*.docx` are generated and git-ignored: never source of truth for code.

## Definition of done

- Run `.venv/Scripts/python.exe -m pytest tests -q -p no:cacheprovider` from the repository root. Pytest defaults to `tests/`. On this host, create `.tmp/<task>/` first and append `--basetemp=.tmp/<task>/pt` because the default temp directory raises WinError 5. See [Tests](README.md#tests). `tests/conftest.py` blocks every socket, so new tests must mock research/model HTTP.
- No live model (NVIDIA NIM, Ollama, Anthropic) or source API calls (Open Targets, ChEMBL, Europe PMC, ClinicalTrials.gov, UniProt) unless the manager authorizes that run: they cost quota and change saved evidence.
- No numerical confidence scores and no case-specific rules written to pass one acceptance example (`docs/AGENT1_HANDOFF.md`).
- A behaviour change updates `PROJECT_STATUS.md` (dated section, newest first) and the doc that owns the interface.
- A research-relevant feature (a stage, check or strategy that changes answers) stays runnable when replaced, so the thesis ablation study can compare runs with and without it; deleting one is the maintainer's decision, per feature.

## Collaboration protocol

- One task = one branch + one git worktree per agent; never two agents editing the same checkout. Branch names describe the task (`agent2-citation-scope`), never the agent name.
- Branch from `main` only after `main` holds the current work: uncommitted changes in the main checkout are invisible to a worktree.
- Before starting, claim the files you will change in the task brief or thread; a file another open task claims is off limits until it lands.
- Land by merging into `main` after the full test suite passes on the merged result; the other agent then merges `main` into its branch before its own landing.
- Commits: Conventional Commits `type(scope): subject`; no `Co-authored-by` or agent attribution lines.
- Handoff between agents goes in the commit message and `PROJECT_STATUS.md`, not in chat only: the other agent cannot see your session.
- Line endings: the repo mixes LF and CRLF; keep each file's existing ending (no whole-file re-endings in a diff).

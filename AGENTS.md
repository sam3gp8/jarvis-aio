# Agent Instructions

## Default workflow

Use every relevant skill in `.agents/skills/` and delegate to subagents whenever a task benefits from isolated context or parallel execution:

- **Explore / map codebase:** dispatch a `research` subagent.
- **Diagnose bugs / regressions:** use `diagnosing-bugs`.
- **Implement features / fixes:** use `tdd` (red → green vertical slices).
- **Review before opening a PR:** use `code-review` (parallel Standards + Spec subagents against `main`).
- **Write PR descriptions:** use `pr`.
- **Merge PRs:** automatically squash-merge PRs opened by you/the agent once CI checks pass (`gh pr checks <num> --watch`, then `gh pr merge <num> --squash --delete-branch`, or `--auto` when branch protection enforces checks). Never auto-merge PRs submitted by other users — review them and wait for explicit approval.
- **Edit skills, `AGENTS.md`, or `CLAUDE.md`:** use `writing-for-agents`.

## Agent skills

### Issue tracker

GitHub Issues on `sam3gp8/jarvis-aio` via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Canonical triage roles mapped to this repo's GitHub labels (`needs-triage`, `awaiting-response` for `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`GLOSSARY.md` and `docs/adr/` at the repo root, created lazily). See `docs/agents/domain.md`.

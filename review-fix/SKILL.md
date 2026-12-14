---
name: review-fix
description: "Run the native Codex reviewer over a working tree, branch diff, or open pull request; in fix mode, validate each finding, add regression tests, repair confirmed defects, run repository checks, and re-review until clean or stopped. Use for requests like \"review and fix\", \"run the reviewer on this branch\", or \"fix the findings on PR 42\". Requires the Codex CLI and its authenticated review command."
deployment:
  include:
  - openai
compatibility: >-
  Requires the Codex CLI with a working 'codex exec review' command. The --pr
  mode also requires the gh CLI, an open pull request, and a clean working
  tree.
---

# Review-Fix: native review with verified fixes

Invoke this skill with `$review-fix`.

The reviewer is always the native Codex reviewer (`codex exec review`). Never recreate its prompt, never simulate its findings, and never replace it with a custom reviewer agent or a hand-written review pass. This skill adds only validation, fixing, checking, and loop control around that reviewer.

## Flags

| Flag | Default | Meaning |
|---|---|---|
| `--effort LEVEL` | `xhigh` | Reasoning effort for every native review round. |
| `--fix` | off | Review-only by default; this flag enables the fix loop. |
| `--fix-effort LEVEL` | `xhigh` | Effort for delegated fix sessions. The reviewer effort is unchanged. |
| `--pr NUMBER_OR_URL` | none | Review the open pull request's head against its base. |
| `--base BRANCH` | none | Review the current branch against `BRANCH`. |
| `--uncommitted` | none | Review only uncommitted changes. |
| `--max-rounds N` | `5` | Maximum number of native review rounds. |

Effort levels: `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, `ultra`.

Scope selection: exactly one of `--uncommitted`, `--base`, or `--pr`. With no scope flag, review uncommitted changes when the working tree is dirty; otherwise review the current branch against the repository default branch. `--pr` requires a clean working tree and an open pull request.

## Workflow

### 1. Resolve the configuration

From the repository root, run:

```bash
uv run --script review-fix/scripts/review_fix.py resolve --scratch-dir _scratch/review-fix-<task-id> --out _scratch/review-fix-<task-id>/config.json
```

Add the selected flags, for example `--fix --pr 42` or `--base main --effort high`.

The config document carries the resolved scope, the exact `review_command`, the scratch directory, and the round limit. A non-zero exit means the flags or the repository state are invalid; report the error and stop. Do not continue with an unresolved scope.

### 2. Run one native review round

1. If the config has a non-null `checkout` value, run that exact command (it checks out the pull request head) and confirm it succeeded.
2. Run `review_command` from the config document exactly as given. It is the native reviewer invocation; do not edit it, add flags, or replace the command.
3. Capture the JSONL stream to a file, for example `_scratch/review-fix-<task-id>/review-<N>.jsonl`.
4. If the command fails, times out, or produces no usable review output, stop with a failure report. Never report an incomplete review as successful.

### 3. Extract and record the findings

Read the round's JSONL output. Extract every review finding as an object with `file`, `title`, `severity`, and `line` (line is optional). Write them to `_scratch/review-fix-<task-id>/findings-<N>.json` in the shape `{"findings": [...]}`. Do not invent findings and do not drop findings that arrived.

Then record the round:

```bash
uv run --script review-fix/scripts/review_fix.py record \
  --config _scratch/review-fix-<task-id>/config.json \
  --state _scratch/review-fix-<task-id>/state.json \
  --round <N> \
  --findings _scratch/review-fix-<task-id>/findings-<N>.json
```

The decision in the output controls the loop:

- `clean` — no findings. In review mode this is the end; in fix mode finish with the report.
- `continue` — findings exist and no finding survived a fix attempt. In review mode, stop after this round (review-only runs exactly one round). In fix mode, run the fix protocol (step 4), then review again.
- `repeat` — a finding reappeared after a fix attempt. Stop; report the repeated findings.
- `limit` — the round limit is reached. Stop; report the unresolved findings.

The record command exits `3` for `repeat` and `limit`; treat that as the stop signal, not as a harness error.

### 4. Fix protocol (fix mode only)

For each finding from the round:

1. **Validate independently.** Read the cited code and confirm the defect is real. A finding that does not reproduce is rejected; record the rejection with evidence. Never fix a rejected finding blindly.
2. **Add a regression test first** that fails because of the defect, using the repository's existing test conventions.
3. **Fix the confirmed defect** with the smallest complete change that follows repository conventions.
4. **Run the repository's checks.** Find them in `AGENTS.md`, `README`, `CONTRIBUTING`, package scripts, or CI configuration. Run the relevant checks; run the full suite before the final report.
5. When every finding is resolved or explicitly rejected and the checks pass, run the native reviewer again from step 2 with the next round number.

Delegated fix sessions (when used) run at `fix_effort`. The reviewer always runs at `reviewer_effort`.

### 5. Report

Render the final report:

```bash
uv run --script review-fix/scripts/review_fix.py report --state _scratch/review-fix-<task-id>/state.json
```

Present the report to the user. State plainly whether the run ended clean, stopped on repeated findings, stopped at the round limit, or failed. Never describe an incomplete or failed review as a clean result. In review mode, state that no repository changes were made. In fix mode, the fixes stay in the working tree; this skill does not commit or push.

## Boundaries

- The reviewer is native and inviolable: one `codex exec review` invocation per round, exactly as resolved.
- Findings come from the reviewer, not from this skill. The helper only fingerprints, compares, and records them.
- Stop conditions are enforced by the record step: clean review, repeated findings, execution failure, or the round limit.
- A `--pr` run checks out the pull request head; it never reviews a stale local branch.
- The skill never commits, pushes, or creates pull requests. It leaves fixes in the working tree for the user to review.

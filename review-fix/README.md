# Review Fix

Review Fix runs the native Codex reviewer over your changes, validates each finding, adds regression tests, repairs confirmed defects, and re-reviews until the reviewer reports a clean pass or the loop stops.
Use it with `$review-fix`.
The complete agent instructions are in [SKILL.md](SKILL.md).

## The problem

An agent asked to "review and fix" often invents its own review: a quick pass with a hand-written prompt, findings that never get validated, and fixes applied to problems that were never real. The result looks like a review but carries no evidence.

Review Fix keeps the review native. The Codex CLI's built-in reviewer (`codex exec review`) produces every finding. The skill adds only discipline around it: each finding is validated against the code before it is fixed, each confirmed defect gets a regression test first, and the reviewer runs again after the fixes. The loop stops on a clean review, a finding that survives a fix attempt, an execution failure, or the round limit. It never reports an incomplete review as successful.

## How it works

1. **Resolve.** The helper script validates the flags, derives the review scope (uncommitted changes, a branch diff, or an open pull request), and emits the exact native reviewer command.
2. **Review.** The agent runs the native reviewer exactly as resolved and captures its JSON output.
3. **Record.** Findings are recorded per round. A finding fingerprint covers the file, severity, and title, so line shifts do not hide a repeat.
4. **Fix (fix mode).** Each finding is validated independently. Confirmed defects get a regression test first, then the smallest complete fix, then the repository's checks.
5. **Re-review.** The native reviewer runs again. The loop stops on `clean`, `repeat` (a finding survived a fix), `limit` (round limit reached), or a failure.
6. **Report.** A Markdown report states the rounds, the outcome, and any unresolved findings.

Review-only mode (the default) runs exactly one review round and changes nothing.

## Use the skill

### Requirements

- The Codex CLI with a working `codex exec review` command (Codex CLI 0.177 or later).
- For `--pr`: the `gh` CLI, an open pull request, and a clean working tree.
- `uv` and Python 3.10 or later for the helper script.

Install the skill from the collection checkout:

```bash
./install-skills
```

The installer links `review-fix` for Codex only; other agent hosts skip it.

### Run a review

```text
Use $review-fix to review my uncommitted changes.
```

Or review a branch diff or pull request:

```text
Use $review-fix --base main to review this branch.
Use $review-fix --pr 42 to review that pull request.
```

### Run the fix loop

```text
Use $review-fix --fix --pr 42 to review and fix pull request 42.
```

The agent validates each finding, adds a regression test for every confirmed defect, fixes it, runs the repository checks, and invokes the native reviewer again. Fixes stay in the working tree; the skill never commits or pushes.

### Flags

| Flag | Default | Meaning |
|---|---|---|
| `--effort LEVEL` | `xhigh` | Reasoning effort for every review round. |
| `--fix` | off | Enable the fix loop. |
| `--fix-effort LEVEL` | `xhigh` | Effort for delegated fix sessions. |
| `--pr NUMBER_OR_URL` | none | Review an open pull request against its base. |
| `--base BRANCH` | none | Review the current branch against `BRANCH`. |
| `--uncommitted` | none | Review uncommitted changes only. |
| `--max-rounds N` | `5` | Maximum review rounds. |

With no scope flag, the skill reviews uncommitted changes when the working tree is dirty, otherwise the current branch against the repository default branch.

## The helper script

The deterministic parts live in [scripts/review_fix.py](scripts/review_fix.py). It is a single PEP 723 script with no third-party dependencies:

```bash
uv run --script scripts/review_fix.py resolve --help
```

- `resolve` validates flags, derives the scope, and emits the run configuration with the exact native review command.
- `record` appends one round of findings, fingerprints them, and decides the next step (`clean`, `continue`, `repeat`, or `limit`).
- `report` renders the final Markdown report from the state document.

The script never calls the reviewer and never edits code. It exists so the loop decisions stay deterministic and auditable while the review itself stays native.

## Tests

```bash
uv run --with pytest --with PyYAML==6.0.2 python -m pytest review-fix/tests
```

The tests cover flag validation, scope selection, native command assembly, cross-round repeat detection, stop decisions, state tracking, report rendering, and the CLI against real git repositories.

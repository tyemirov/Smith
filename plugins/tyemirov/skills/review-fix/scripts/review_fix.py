#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Deterministic helpers for the review-fix skill.

The reviewer is the native Codex reviewer (`codex exec review`). This script
never recreates review prompts and never replaces the reviewer. It resolves
flags and review scope, records per-round findings, detects findings that
survive a fix attempt, decides when the loop must stop, and renders the final
report. The executing agent performs validation, fixes, and repository checks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

EFFORTS = frozenset(
    {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}
)
DEFAULT_REVIEWER_EFFORT = "xhigh"
DEFAULT_FIX_EFFORT = "xhigh"
DEFAULT_MAX_ROUNDS = 5
SCRATCH_PREFIX = "_scratch/review-fix"
STOP_DECISIONS = ("clean", "repeat", "limit")


class ConfigError(Exception):
    """Raised for invalid flags, repository state, or findings input."""


def parse_pr_ref(ref) -> int:
    """Return the pull request number from a plain number or a full URL."""
    text = str(ref).strip()
    if re.fullmatch(r"\d+", text):
        return int(text)
    match = re.search(r"/pull/(\d+)(?:[/?#].*)?$", text)
    if match:
        return int(match.group(1))
    raise ConfigError(
        f"invalid pull request reference: {ref!r}; use a number or a full pull request URL"
    )


def _validate_effort(value, label: str) -> str:
    effort = str(value).strip()
    if effort not in EFFORTS:
        raise ConfigError(
            f"{label} must be one of: {', '.join(sorted(EFFORTS))}; got {value!r}"
        )
    return effort


def _scratch_dir(value):
    """Return the task-scoped scratch directory for one run.

    Each run owns its scratch directory so concurrent runs never overwrite
    each other's state documents.
    """
    if value is None:
        return SCRATCH_PREFIX
    text = str(value).strip()
    if not text:
        raise ConfigError("scratch dir must be a nonempty path")
    return text


def _parse_max_rounds(value) -> int:
    if value is None:
        return DEFAULT_MAX_ROUNDS
    if isinstance(value, bool):
        raise ConfigError(f"max-rounds must be an integer >= 1; got {value!r}")
    rounds = None
    if isinstance(value, int):
        rounds = value
    elif isinstance(value, str):
        try:
            rounds = int(value.strip())
        except ValueError:
            rounds = None
    if rounds is None or rounds < 1:
        raise ConfigError(f"max-rounds must be an integer >= 1; got {value!r}")
    return rounds


def fingerprint(finding: dict) -> str:
    """Return a stable identity for a finding across rounds.

    Line numbers move when code changes, so the fingerprint covers the file,
    severity, and normalized title only.
    """
    file = str(finding.get("file", "")).strip()
    title = " ".join(str(finding.get("title", "")).split()).lower()
    severity = finding.get("severity")
    severity = severity.strip().lower() if isinstance(severity, str) else ""
    return hashlib.sha256(f"{file}|{severity}|{title}".encode("utf-8")).hexdigest()


def validate_findings(findings) -> list:
    """Validate and normalize the findings list from one review round."""
    if not isinstance(findings, list):
        raise ConfigError("findings must be a list")
    cleaned = []
    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            raise ConfigError(f"finding {index} must be an object")
        file = finding.get("file")
        title = finding.get("title")
        if not isinstance(file, str) or not file.strip():
            raise ConfigError(f"finding {index} requires a nonempty 'file'")
        if not isinstance(title, str) or not title.strip():
            raise ConfigError(f"finding {index} requires a nonempty 'title'")
        severity = finding.get("severity")
        if severity is not None and not isinstance(severity, str):
            raise ConfigError(f"finding {index} requires a string 'severity'")
        severity = severity.strip() if isinstance(severity, str) else None
        if severity == "":
            severity = None
        line = finding.get("line")
        if line is not None and (
            isinstance(line, bool) or not isinstance(line, int) or line < 0
        ):
            raise ConfigError(f"finding {index} requires a nonnegative integer 'line'")
        cleaned.append(
            {
                "file": file.strip(),
                "title": title.strip(),
                "severity": severity,
                "line": line,
            }
        )
    return cleaned


def decide_next(rounds: list, findings: list, max_rounds: int) -> dict:
    """Decide the loop outcome for one recorded round.

    clean: the reviewer reported no findings.
    repeat: a finding reappeared in consecutive rounds after a fix attempt.
    limit: the round limit is reached; stop without re-reviewing.
    continue: run the fix protocol, then review again.
    """
    if not findings:
        return {"decision": "clean", "repeated": []}
    fingerprints = [fingerprint(finding) for finding in findings]
    if rounds:
        previous = set(rounds[-1].get("fingerprints", []))
        repeated = [item for item in fingerprints if item in previous]
        if repeated:
            return {"decision": "repeat", "repeated": repeated}
    if len(rounds) + 1 >= max_rounds:
        return {"decision": "limit", "repeated": []}
    return {"decision": "continue", "repeated": []}


def record_round(config: dict, state, round_number: int, findings: list):
    """Append one round to the state document and return (state, decision)."""
    max_rounds = config.get("max_rounds")
    if max_rounds is None:
        raise ConfigError("config is missing 'max_rounds'; run resolve first")
    if (
        isinstance(round_number, bool)
        or not isinstance(round_number, int)
        or round_number < 1
    ):
        raise ConfigError(f"round must be an integer >= 1; got {round_number!r}")
    cleaned = validate_findings(findings)
    if state is None:
        state = {
            "mode": config.get("mode", "review"),
            "scope": config.get("scope"),
            "reviewer_effort": config.get("reviewer_effort"),
            "fix_effort": config.get("fix_effort"),
            "max_rounds": max_rounds,
            "pr": config.get("pr"),
            "rounds": [],
            "final_decision": None,
        }
    rounds = list(state.get("rounds", []))
    expected = len(rounds) + 1
    if round_number != expected:
        raise ConfigError(
            f"round {round_number} is not the next round (expected {expected})"
        )
    decision = decide_next(rounds, cleaned, max_rounds)
    repeated_set = set(decision.get("repeated", []))
    entry = {
        "round": round_number,
        "findings": cleaned,
        "fingerprints": [fingerprint(finding) for finding in cleaned],
        "decision": decision["decision"],
        "repeated": decision.get("repeated", []),
        "repeated_findings": [
            finding for finding in cleaned if fingerprint(finding) in repeated_set
        ],
    }
    new_state = dict(state)
    new_state["rounds"] = rounds + [entry]
    if decision["decision"] in STOP_DECISIONS:
        new_state["final_decision"] = decision["decision"]
    return new_state, decision


def render_report(state: dict) -> str:
    """Render the final Markdown report from the state document."""
    mode = state.get("mode", "review")
    scope = state.get("scope") or {}
    if scope.get("kind") == "base":
        scope_text = f"base branch {scope.get('base')}"
    elif scope.get("kind") == "uncommitted":
        scope_text = "uncommitted changes"
    else:
        scope_text = "unresolved"
    lines = [
        "# Review-Fix Report",
        "",
        f"- Mode: {mode}",
        f"- Scope: {scope_text}",
        f"- Reviewer effort: {state.get('reviewer_effort')}",
        f"- Fixer effort: {state.get('fix_effort')}",
        f"- Max rounds: {state.get('max_rounds')}",
    ]
    pull_request = state.get("pr")
    if isinstance(pull_request, dict) and pull_request.get("url"):
        lines.append(
            f"- Pull request: #{pull_request.get('number')} {pull_request['url']}"
        )
    rounds = state.get("rounds", [])
    lines += [
        "",
        "## Rounds",
        "",
        "| Round | Findings | Decision |",
        "| --- | --- | --- |",
    ]
    for entry in rounds:
        lines.append(
            f"| {entry.get('round')} | {len(entry.get('findings', []))} | {entry.get('decision')} |"
        )
    lines += ["", "## Outcome", ""]
    final = state.get("final_decision")
    if mode == "review":
        last = rounds[-1] if rounds else {"findings": []}
        count = len(last.get("findings", []))
        lines.append(
            f"Review-only pass complete: {count} finding(s) in the final round. "
            "No repository changes were made."
        )
    elif final == "clean":
        lines.append("Clean review: the final round reported no findings.")
    elif final == "repeat":
        repeated = rounds[-1].get("repeated_findings", []) if rounds else []
        lines.append(
            f"Stopped: {len(repeated)} finding(s) repeated after a fix attempt. "
            "Investigate before reviewing again."
        )
        for finding in repeated:
            lines.append(f"- {finding.get('file')}: {finding.get('title')}")
    elif final == "limit":
        lines.append(
            f"Stopped at the round limit ({state.get('max_rounds')} rounds) "
            "with findings unresolved."
        )
    else:
        lines.append("No final decision recorded.")
    return "\n".join(lines) + "\n"


def git_facts(cwd: Path) -> dict:
    """Return dirty, branch, and default-branch facts for a repository."""

    def git(*args: str):
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)

    status = git("status", "--porcelain")
    if status.returncode != 0:
        raise ConfigError(
            f"git status failed: {status.stderr.strip() or status.returncode}"
        )
    branch = None
    branch_result = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch_result.returncode == 0:
        name = branch_result.stdout.strip()
        branch = None if name in ("", "HEAD") else name
    default_branch = None
    symref = git("symbolic-ref", "refs/remotes/origin/HEAD", "--short")
    if symref.returncode == 0:
        ref = symref.stdout.strip()
        if ref.startswith("origin/"):
            default_branch = ref[len("origin/") :] or None
    return {
        "dirty": bool(status.stdout.strip()),
        "branch": branch,
        "default_branch": default_branch,
    }


def fetch_pr(ref, cwd: Path) -> dict:
    """Return pull request facts from the gh CLI."""
    proc = subprocess.run(
        [
            "gh",
            "pr",
            "view",
            str(ref),
            "--json",
            "number,title,state,baseRefName,headRefName,url",
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise ConfigError(
            f"pull request lookup failed: {proc.stderr.strip() or proc.returncode}"
        )
    try:
        info = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise ConfigError("pull request lookup returned invalid JSON") from None
    if not isinstance(info, dict) or not isinstance(info.get("baseRefName"), str):
        raise ConfigError("pull request lookup returned invalid data")
    return info


def resolve_config(flags: dict, repo: dict, *, pr_fetch=None) -> dict:
    """Resolve skill flags and repository facts into the run configuration.

    `repo` carries `dirty`, `branch`, and `default_branch` facts. `pr_fetch`
    is an injected callable used only when `--pr` is set.
    """
    effort = _validate_effort(
        flags.get("effort") or DEFAULT_REVIEWER_EFFORT, "reviewer effort"
    )
    fix_effort = _validate_effort(
        flags.get("fix_effort") or DEFAULT_FIX_EFFORT, "fixer effort"
    )
    max_rounds = _parse_max_rounds(flags.get("max_rounds"))
    mode = "fix" if flags.get("fix") else "review"
    uncommitted = bool(flags.get("uncommitted"))
    base = flags.get("base")
    pr_ref = flags.get("pr")
    if uncommitted and base:
        raise ConfigError("--uncommitted cannot be combined with --base")
    if uncommitted and pr_ref:
        raise ConfigError("--uncommitted cannot be combined with --pr")

    dirty = bool(repo.get("dirty"))
    branch = repo.get("branch")
    pr_info = None
    checkout = None
    if uncommitted:
        if not dirty:
            raise ConfigError(
                "no uncommitted changes to review; create changes or drop --uncommitted"
            )
        scope = {"kind": "uncommitted"}
    elif pr_ref is not None:
        if dirty:
            raise ConfigError("commit or stash local changes before --pr")
        parsed = parse_pr_ref(pr_ref)
        if pr_fetch is None:
            raise ConfigError("--pr requires a pull request lookup")
        pr_info = pr_fetch(parsed)
        if not isinstance(pr_info, dict):
            raise ConfigError("pull request lookup returned invalid data")
        if str(pr_info.get("state", "")).upper() != "OPEN":
            raise ConfigError(f"pull request {parsed} is not open")
        base = base or pr_info.get("baseRefName")
        if not isinstance(base, str) or not base:
            raise ConfigError("pull request lookup returned an invalid base branch")
        scope = {"kind": "base", "base": base}
        head = pr_info.get("headRefName")
        checkout = None if branch == head else ["gh", "pr", "checkout", str(parsed)]
    elif base:
        scope = {"kind": "base", "base": base}
    else:
        if dirty:
            scope = {"kind": "uncommitted"}
        elif branch is None:
            raise ConfigError("detached HEAD; pass --base BRANCH or --uncommitted")
        else:
            default_branch = repo.get("default_branch")
            if not default_branch:
                raise ConfigError(
                    "cannot determine the default branch; pass --base BRANCH or run 'git remote set-head origin -a'"
                )
            if branch == default_branch:
                raise ConfigError(
                    "nothing to review: no uncommitted changes and the current branch is the default branch"
                )
            scope = {"kind": "base", "base": default_branch}

    if scope["kind"] == "base" and not dirty and branch == scope.get("base"):
        raise ConfigError(
            "nothing to review: no uncommitted changes and the base equals the current branch"
        )

    scope_args = (
        ["--uncommitted"]
        if scope["kind"] == "uncommitted"
        else ["--base", scope["base"]]
    )
    review_command = [
        "codex",
        "exec",
        "review",
        "--json",
        "--ephemeral",
        "-c",
        f"model_reasoning_effort={effort}",
        *scope_args,
    ]
    return {
        "mode": mode,
        "reviewer_effort": effort,
        "fix_effort": fix_effort,
        "max_rounds": max_rounds,
        "scope": scope,
        "scope_args": scope_args,
        "review_command": review_command,
        "pr": pr_info,
        "checkout": checkout,
        "scratch_dir": _scratch_dir(flags.get("scratch_dir")),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="review_fix.py",
        description="Deterministic helpers for the review-fix skill; the reviewer stays native.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    resolve = sub.add_parser(
        "resolve", help="Resolve flags and scope into a config document."
    )
    resolve.add_argument(
        "--effort", default=None, help="Reviewer reasoning effort (default: xhigh)."
    )
    resolve.add_argument("--fix", action="store_true", help="Enable fix mode.")
    resolve.add_argument(
        "--fix-effort",
        dest="fix_effort",
        default=None,
        help="Fixer session effort (default: xhigh).",
    )
    resolve.add_argument("--pr", default=None, help="Pull request number or URL.")
    resolve.add_argument(
        "--base", default=None, help="Base branch for the review scope."
    )
    resolve.add_argument(
        "--uncommitted", action="store_true", help="Review uncommitted changes."
    )
    resolve.add_argument(
        "--max-rounds",
        dest="max_rounds",
        default=None,
        help="Maximum review rounds (default: 5).",
    )
    resolve.add_argument(
        "--scratch-dir",
        dest="scratch_dir",
        default=None,
        help="Task-scoped scratch directory (default: _scratch/review-fix).",
    )
    resolve.add_argument(
        "--out", default=None, help="Write the config document to this path."
    )

    record = sub.add_parser(
        "record", help="Record one review round and decide the next step."
    )
    record.add_argument("--config", required=True, help="Config document from resolve.")
    record.add_argument("--state", required=True, help="State document path.")
    record.add_argument(
        "--round",
        dest="round_number",
        required=True,
        type=int,
        help="Review round number.",
    )
    record.add_argument(
        "--findings", required=True, help="Findings document for this round."
    )

    report = sub.add_parser(
        "report", help="Render the final report from the state document."
    )
    report.add_argument("--state", required=True, help="State document path.")
    return parser


def _cmd_resolve(args) -> int:
    if shutil.which("codex") is None:
        raise ConfigError(
            "codex CLI not found; install the Codex CLI to run native reviews"
        )
    cwd = Path.cwd()
    if args.pr and shutil.which("gh") is None:
        raise ConfigError("gh CLI not found; required for --pr")
    repo = git_facts(cwd)

    def pr_fetch(ref):
        return fetch_pr(ref, cwd)

    config = resolve_config(
        {
            "effort": args.effort,
            "fix": args.fix,
            "fix_effort": args.fix_effort,
            "pr": args.pr,
            "base": args.base,
            "uncommitted": args.uncommitted,
            "max_rounds": args.max_rounds,
            "scratch_dir": args.scratch_dir,
        },
        repo,
        pr_fetch=pr_fetch if args.pr else None,
    )
    text = json.dumps(config, indent=2) + "\n"
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


def _cmd_record(args) -> int:
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    payload = json.loads(Path(args.findings).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("findings"), list):
        raise ConfigError("findings file must contain a 'findings' list")
    state_path = Path(args.state)
    state = (
        json.loads(state_path.read_text(encoding="utf-8"))
        if state_path.exists()
        else None
    )
    new_state, decision = record_round(
        config, state, args.round_number, payload["findings"]
    )
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(new_state, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(decision, indent=2))
    return 0 if decision["decision"] in ("clean", "continue") else 3


def _cmd_report(args) -> int:
    state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    print(render_report(state), end="")
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "resolve":
            return _cmd_resolve(args)
        if args.command == "record":
            return _cmd_record(args)
        return _cmd_report(args)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"review_fix failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Contract tests for the review-fix helper script.

These tests express the required behavior of scripts/review_fix.py:
flag resolution, scope selection, native review command assembly,
cross-round repeat detection, stop decisions, state tracking, and
report rendering. They run before the implementation exists (TDD).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import review_fix  # noqa: E402
from review_fix import (  # noqa: E402
    ConfigError,
    decide_next,
    fingerprint,
    parse_pr_ref,
    record_round,
    render_report,
    resolve_config,
    validate_findings,
)


def flags(**overrides) -> dict:
    base = {
        "effort": None,
        "fix": False,
        "fix_effort": None,
        "pr": None,
        "base": None,
        "uncommitted": False,
        "max_rounds": None,
        "scratch_dir": None,
    }
    base.update(overrides)
    return base


def repo_facts(
    dirty: bool = False,
    branch: str | None = "feature",
    default_branch: str | None = "master",
) -> dict:
    return {"dirty": dirty, "branch": branch, "default_branch": default_branch}


OPEN_PR = {
    "number": 42,
    "title": "Add review-fix skill",
    "state": "OPEN",
    "baseRefName": "master",
    "headRefName": "feature/review-fix",
    "url": "https://github.com/tyemirov/Smith/pull/42",
}


def pr_fetch(info=OPEN_PR):
    def fetch(ref):
        return info

    return fetch


# ---------------------------------------------------------------------------
# parse_pr_ref
# ---------------------------------------------------------------------------


def test_parse_pr_ref_accepts_number():
    assert parse_pr_ref("42") == 42


def test_parse_pr_ref_accepts_full_url():
    assert parse_pr_ref("https://github.com/tyemirov/Smith/pull/42") == 42


def test_parse_pr_ref_accepts_url_with_trailing_path():
    assert parse_pr_ref("https://github.com/tyemirov/Smith/pull/42/files") == 42


def test_parse_pr_ref_rejects_garbage():
    with pytest.raises(ConfigError, match="invalid pull request reference"):
        parse_pr_ref("not-a-pr")


# ---------------------------------------------------------------------------
# resolve_config: defaults and validation
# ---------------------------------------------------------------------------


def test_resolve_defaults():
    config = resolve_config(flags(), repo_facts(dirty=True), pr_fetch=None)
    assert config["mode"] == "review"
    assert config["reviewer_effort"] == "xhigh"
    assert config["fix_effort"] == "xhigh"
    assert config["max_rounds"] == 5
    assert config["scratch_dir"] == "_scratch/review-fix"


def test_resolve_scratch_dir_is_task_scoped():
    config = resolve_config(
        flags(scratch_dir="_scratch/review-fix-x792"),
        repo_facts(dirty=True),
        pr_fetch=None,
    )
    assert config["scratch_dir"] == "_scratch/review-fix-x792"


def test_resolve_fix_mode_and_custom_efforts():
    config = resolve_config(
        flags(fix=True, effort="high", fix_effort="low", max_rounds="3"),
        repo_facts(dirty=True),
        pr_fetch=None,
    )
    assert config["mode"] == "fix"
    assert config["reviewer_effort"] == "high"
    assert config["fix_effort"] == "low"
    assert config["max_rounds"] == 3


def test_resolve_rejects_unknown_reviewer_effort():
    with pytest.raises(ConfigError, match="effort must be one of"):
        resolve_config(flags(effort="turbo"), repo_facts(dirty=True), pr_fetch=None)


def test_resolve_rejects_unknown_fix_effort():
    with pytest.raises(ConfigError, match="effort must be one of"):
        resolve_config(flags(fix_effort="turbo"), repo_facts(dirty=True), pr_fetch=None)


@pytest.mark.parametrize("value", ["0", "-1", "abc", ""])
def test_resolve_rejects_bad_max_rounds(value):
    with pytest.raises(ConfigError, match="max-rounds must be an integer >= 1"):
        resolve_config(flags(max_rounds=value), repo_facts(dirty=True), pr_fetch=None)


def test_resolve_rejects_uncommitted_with_base():
    with pytest.raises(ConfigError, match="cannot be combined"):
        resolve_config(
            flags(uncommitted=True, base="master"),
            repo_facts(dirty=True),
            pr_fetch=None,
        )


def test_resolve_rejects_uncommitted_with_pr():
    with pytest.raises(ConfigError, match="cannot be combined"):
        resolve_config(
            flags(uncommitted=True, pr="42"),
            repo_facts(dirty=True),
            pr_fetch=pr_fetch(),
        )


# ---------------------------------------------------------------------------
# resolve_config: scope selection
# ---------------------------------------------------------------------------


def test_resolve_uncommitted_flag_with_dirty_tree():
    config = resolve_config(
        flags(uncommitted=True), repo_facts(dirty=True), pr_fetch=None
    )
    assert config["scope"] == {"kind": "uncommitted"}
    assert config["scope_args"] == ["--uncommitted"]


def test_resolve_uncommitted_flag_with_clean_tree_fails():
    with pytest.raises(ConfigError, match="no uncommitted changes"):
        resolve_config(flags(uncommitted=True), repo_facts(dirty=False), pr_fetch=None)


def test_resolve_default_scope_dirty_tree_uses_uncommitted():
    config = resolve_config(flags(), repo_facts(dirty=True), pr_fetch=None)
    assert config["scope"] == {"kind": "uncommitted"}


def test_resolve_default_scope_clean_tree_uses_default_branch():
    config = resolve_config(flags(), repo_facts(dirty=False), pr_fetch=None)
    assert config["scope"] == {"kind": "base", "base": "master"}
    assert config["scope_args"] == ["--base", "master"]


def test_resolve_default_scope_on_default_branch_fails():
    with pytest.raises(ConfigError, match="nothing to review"):
        resolve_config(flags(), repo_facts(dirty=False, branch="master"), pr_fetch=None)


def test_resolve_default_scope_without_default_branch_fails():
    with pytest.raises(ConfigError, match="default branch"):
        resolve_config(
            flags(), repo_facts(dirty=False, default_branch=None), pr_fetch=None
        )


def test_resolve_default_scope_detached_head_fails():
    with pytest.raises(ConfigError, match="detached HEAD"):
        resolve_config(flags(), repo_facts(dirty=False, branch=None), pr_fetch=None)


def test_resolve_explicit_base_wins_over_dirty_tree():
    config = resolve_config(flags(base="main"), repo_facts(dirty=True), pr_fetch=None)
    assert config["scope"] == {"kind": "base", "base": "main"}


def test_resolve_base_equal_to_current_branch_clean_tree_fails():
    with pytest.raises(ConfigError, match="nothing to review"):
        resolve_config(
            flags(base="master"),
            repo_facts(dirty=False, branch="master"),
            pr_fetch=None,
        )


def test_resolve_base_equal_to_current_branch_dirty_tree_allowed():
    config = resolve_config(
        flags(base="master"), repo_facts(dirty=True, branch="master"), pr_fetch=None
    )
    assert config["scope"] == {"kind": "base", "base": "master"}


# ---------------------------------------------------------------------------
# resolve_config: --pr
# ---------------------------------------------------------------------------


def test_resolve_pr_uses_pr_base_and_checkout():
    config = resolve_config(
        flags(pr="42"),
        repo_facts(dirty=False, branch="other", default_branch="master"),
        pr_fetch=pr_fetch(),
    )
    assert config["scope"] == {"kind": "base", "base": "master"}
    assert config["pr"]["number"] == 42
    assert config["checkout"] == ["gh", "pr", "checkout", "42"]


def test_resolve_pr_on_head_branch_skips_checkout():
    config = resolve_config(
        flags(pr="42"),
        repo_facts(dirty=False, branch="feature/review-fix"),
        pr_fetch=pr_fetch(),
    )
    assert config["checkout"] is None


def test_resolve_pr_with_explicit_base_overrides_pr_base():
    info = dict(OPEN_PR, baseRefName="release")
    config = resolve_config(
        flags(pr="42", base="main"),
        repo_facts(dirty=False, branch="feature/review-fix"),
        pr_fetch=pr_fetch(info),
    )
    assert config["scope"] == {"kind": "base", "base": "main"}


def test_resolve_pr_url_form():
    config = resolve_config(
        flags(pr="https://github.com/tyemirov/Smith/pull/42"),
        repo_facts(dirty=False, branch="feature/review-fix"),
        pr_fetch=pr_fetch(),
    )
    assert config["scope"] == {"kind": "base", "base": "master"}


def test_resolve_pr_requires_clean_tree():
    with pytest.raises(ConfigError, match="commit or stash"):
        resolve_config(
            flags(pr="42"),
            repo_facts(dirty=True, branch="feature/review-fix"),
            pr_fetch=pr_fetch(),
        )


def test_resolve_pr_rejects_non_open_state():
    info = dict(OPEN_PR, state="MERGED")
    with pytest.raises(ConfigError, match="not open"):
        resolve_config(
            flags(pr="42"),
            repo_facts(dirty=False, branch="feature/review-fix"),
            pr_fetch=pr_fetch(info),
        )


def test_resolve_pr_missing_lookup_fails():
    with pytest.raises(ConfigError, match="pull request lookup"):
        resolve_config(
            flags(pr="42"),
            repo_facts(dirty=False, branch="feature/review-fix"),
            pr_fetch=lambda ref: (_ for _ in ()).throw(
                ConfigError("pull request lookup failed")
            ),
        )


def test_resolve_pr_without_fetcher_fails():
    with pytest.raises(ConfigError, match="pull request lookup"):
        resolve_config(flags(pr="42"), repo_facts(dirty=False), pr_fetch=None)


# ---------------------------------------------------------------------------
# resolve_config: native review command assembly
# ---------------------------------------------------------------------------


def test_resolve_review_command_is_native_with_one_scope():
    config = resolve_config(
        flags(effort="xhigh"), repo_facts(dirty=True), pr_fetch=None
    )
    command = config["review_command"]
    assert command[:3] == ["codex", "exec", "review"]
    assert "--json" in command
    assert "--ephemeral" in command
    assert "model_reasoning_effort=xhigh" in command
    scope_flags = [token for token in command if token in ("--uncommitted", "--base")]
    assert len(scope_flags) == 1


def test_resolve_review_command_uses_resolved_effort():
    config = resolve_config(
        flags(effort="medium"), repo_facts(dirty=True), pr_fetch=None
    )
    assert "model_reasoning_effort=medium" in config["review_command"]


# ---------------------------------------------------------------------------
# fingerprint and validate_findings
# ---------------------------------------------------------------------------


def test_fingerprint_ignores_line_and_text_case():
    a = fingerprint(
        {
            "file": "src/app.py",
            "line": 10,
            "title": "Off By One In Loop",
            "severity": "P1",
        }
    )
    b = fingerprint(
        {
            "file": "src/app.py",
            "line": 99,
            "title": "off by one in loop",
            "severity": "p1",
        }
    )
    assert a == b


def test_fingerprint_distinguishes_files_and_titles():
    base = {"file": "src/app.py", "title": "Missing bounds check", "severity": "P1"}
    assert fingerprint(base) != fingerprint(dict(base, file="src/other.py"))
    assert fingerprint(base) != fingerprint(dict(base, title="Missing input check"))


def test_validate_findings_cleans_entries():
    cleaned = validate_findings(
        [{"file": " src/app.py ", "title": " Bug ", "severity": " P1 ", "line": 3}]
    )
    assert cleaned == [
        {"file": "src/app.py", "title": "Bug", "severity": "P1", "line": 3}
    ]


@pytest.mark.parametrize(
    "finding", [{"title": "x"}, {"file": "a.py"}, {"file": " ", "title": "x"}, "nope"]
)
def test_validate_findings_rejects_bad_entries(finding):
    with pytest.raises(ConfigError):
        validate_findings([finding])


def test_validate_findings_rejects_non_list():
    with pytest.raises(ConfigError, match="findings must be a list"):
        validate_findings({"findings": []})


# ---------------------------------------------------------------------------
# decide_next
# ---------------------------------------------------------------------------


def round_entry(round_number: int, findings: list[dict]) -> dict:
    return {
        "round": round_number,
        "findings": findings,
        "fingerprints": [fingerprint(f) for f in findings],
        "decision": "continue",
        "repeated": [],
    }


FINDING_A = {
    "file": "src/app.py",
    "title": "Missing bounds check",
    "severity": "P1",
    "line": 10,
}
FINDING_B = {
    "file": "src/util.py",
    "title": "Unclosed file handle",
    "severity": "P2",
    "line": 4,
}


def test_decide_clean_when_no_findings():
    decision = decide_next([], [], max_rounds=5)
    assert decision["decision"] == "clean"


def test_decide_clean_takes_priority_over_limit():
    decision = decide_next([round_entry(1, [FINDING_A])], [], max_rounds=1)
    assert decision["decision"] == "clean"


def test_decide_continue_on_first_round_with_findings():
    decision = decide_next([], [FINDING_A], max_rounds=5)
    assert decision["decision"] == "continue"


def test_decide_repeat_when_fingerprint_survives():
    decision = decide_next([round_entry(1, [FINDING_A])], [FINDING_A], max_rounds=5)
    assert decision["decision"] == "repeat"
    assert decision["repeated"] == [fingerprint(FINDING_A)]


def test_decide_continue_when_findings_changed():
    decision = decide_next([round_entry(1, [FINDING_A])], [FINDING_B], max_rounds=5)
    assert decision["decision"] == "continue"


def test_decide_limit_at_round_limit():
    finding_c = {
        "file": "src/app.py",
        "title": "Unchecked return value",
        "severity": "P2",
        "line": 7,
    }
    finding_d = {
        "file": "src/util.py",
        "title": "Missing timeout",
        "severity": "P3",
        "line": 2,
    }
    rounds = [
        round_entry(1, [FINDING_A]),
        round_entry(2, [FINDING_B]),
        round_entry(3, [finding_c]),
        round_entry(4, [finding_d]),
    ]
    decision = decide_next(rounds, [FINDING_A], max_rounds=5)
    assert decision["decision"] == "limit"


def test_decide_limit_when_max_rounds_is_one():
    decision = decide_next([], [FINDING_A], max_rounds=1)
    assert decision["decision"] == "limit"


# ---------------------------------------------------------------------------
# record_round and state
# ---------------------------------------------------------------------------


CONFIG = {
    "mode": "fix",
    "reviewer_effort": "xhigh",
    "fix_effort": "xhigh",
    "max_rounds": 3,
    "scope": {"kind": "base", "base": "master"},
    "scope_args": ["--base", "master"],
    "review_command": [
        "codex",
        "exec",
        "review",
        "--json",
        "-c",
        "model_reasoning_effort=xhigh",
        "--base",
        "master",
    ],
    "pr": None,
    "checkout": None,
    "scratch_dir": "_scratch/review-fix",
}


def test_record_round_creates_state_and_appends():
    state, decision = record_round(CONFIG, None, 1, [FINDING_A])
    assert decision["decision"] == "continue"
    assert state["mode"] == "fix"
    assert state["final_decision"] is None
    assert len(state["rounds"]) == 1
    assert state["rounds"][0]["round"] == 1


def test_record_round_sets_final_decision_on_stop():
    state, _ = record_round(CONFIG, None, 1, [FINDING_A])
    state, decision = record_round(CONFIG, state, 2, [FINDING_A])
    assert decision["decision"] == "repeat"
    assert state["final_decision"] == "repeat"
    assert state["rounds"][1]["repeated_findings"] == [FINDING_A]


def test_record_round_rejects_out_of_order_round():
    with pytest.raises(ConfigError, match="not the next round"):
        record_round(CONFIG, None, 2, [FINDING_A])
    state, _ = record_round(CONFIG, None, 1, [FINDING_A])
    with pytest.raises(ConfigError, match="not the next round"):
        record_round(CONFIG, state, 3, [FINDING_A])


def test_record_round_rejects_bad_round_number():
    with pytest.raises(ConfigError, match="round must be an integer >= 1"):
        record_round(CONFIG, None, 0, [FINDING_A])


def test_record_round_requires_max_rounds_in_config():
    config = {key: value for key, value in CONFIG.items() if key != "max_rounds"}
    with pytest.raises(ConfigError, match="max_rounds"):
        record_round(config, None, 1, [FINDING_A])


# ---------------------------------------------------------------------------
# render_report
# ---------------------------------------------------------------------------


def test_render_report_includes_rounds_and_outcome():
    state, _ = record_round(CONFIG, None, 1, [FINDING_A])
    state, _ = record_round(CONFIG, state, 2, [])
    report = render_report(state)
    assert "Review-Fix Report" in report
    assert "base branch master" in report
    assert "| 1 | 1 | continue |" in report
    assert "Clean review" in report


def test_render_report_lists_repeated_findings():
    state, _ = record_round(CONFIG, None, 1, [FINDING_A])
    state, _ = record_round(CONFIG, state, 2, [FINDING_A])
    report = render_report(state)
    assert "repeated" in report.lower()
    assert "src/app.py" in report


def test_render_report_review_mode_outcome():
    config = dict(CONFIG, mode="review")
    state, _ = record_round(config, None, 1, [FINDING_A])
    report = render_report(state)
    assert "Review-only pass complete" in report


# ---------------------------------------------------------------------------
# git_facts and CLI integration (real git repositories)
# ---------------------------------------------------------------------------


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    )
    return result.stdout


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "master")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test")
    (repo / "app.py").write_text("print('ok')\n")
    git(repo, "add", "app.py")
    git(repo, "commit", "-qm", "initial")
    git(repo, "update-ref", "refs/remotes/origin/master", "HEAD")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
    return repo


def test_git_facts_clean_branch_and_default():
    import tempfile

    repo = make_repo(Path(tempfile.mkdtemp()))
    facts = review_fix.git_facts(repo)
    assert facts == {"dirty": False, "branch": "master", "default_branch": "master"}


def test_git_facts_detects_uncommitted_change():
    import tempfile

    repo = make_repo(Path(tempfile.mkdtemp()))
    (repo / "new.py").write_text("x = 1\n")
    facts = review_fix.git_facts(repo)
    assert facts["dirty"] is True


def test_cli_resolve_uncommitted_in_real_repo(monkeypatch, capsys):
    import tempfile

    monkeypatch.setattr(review_fix.shutil, "which", lambda name: f"/usr/bin/{name}")
    repo = make_repo(Path(tempfile.mkdtemp()))
    (repo / "new.py").write_text("x = 1\n")
    monkeypatch.chdir(repo)
    code = review_fix.main(["resolve"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["scope"] == {"kind": "uncommitted"}


def test_cli_resolve_base_scope_in_real_repo(monkeypatch, capsys):
    import tempfile

    monkeypatch.setattr(review_fix.shutil, "which", lambda name: f"/usr/bin/{name}")
    repo = make_repo(Path(tempfile.mkdtemp()))
    git(repo, "checkout", "-qb", "feature")
    monkeypatch.chdir(repo)
    code = review_fix.main(["resolve"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["scope"] == {"kind": "base", "base": "master"}


def test_cli_resolve_requires_codex(monkeypatch, capsys):
    import tempfile

    monkeypatch.setattr(review_fix.shutil, "which", lambda name: None)
    repo = make_repo(Path(tempfile.mkdtemp()))
    (repo / "new.py").write_text("x = 1\n")
    monkeypatch.chdir(repo)
    code = review_fix.main(["resolve"])
    assert code == 2
    assert "codex CLI not found" in capsys.readouterr().err


def test_cli_record_and_report_cycle(monkeypatch, capsys, tmp_path):
    config_path = tmp_path / "config.json"
    state_path = tmp_path / "state.json"
    findings_path = tmp_path / "findings.json"
    config_path.write_text(json.dumps(CONFIG))

    findings_path.write_text(json.dumps({"findings": [FINDING_A]}))
    code = review_fix.main(
        [
            "record",
            "--config",
            str(config_path),
            "--state",
            str(state_path),
            "--round",
            "1",
            "--findings",
            str(findings_path),
        ]
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "continue"

    code = review_fix.main(
        [
            "record",
            "--config",
            str(config_path),
            "--state",
            str(state_path),
            "--round",
            "2",
            "--findings",
            str(findings_path),
        ]
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out)["decision"] == "repeat"

    state = json.loads(state_path.read_text())
    assert state["final_decision"] == "repeat"

    code = review_fix.main(["report", "--state", str(state_path)])
    assert code == 0
    assert "Review-Fix Report" in capsys.readouterr().out


def test_cli_record_rejects_malformed_findings_file(monkeypatch, capsys, tmp_path):
    config_path = tmp_path / "config.json"
    findings_path = tmp_path / "findings.json"
    config_path.write_text(json.dumps(CONFIG))
    findings_path.write_text(json.dumps({"wrong": []}))
    code = review_fix.main(
        [
            "record",
            "--config",
            str(config_path),
            "--state",
            str(tmp_path / "state.json"),
            "--round",
            "1",
            "--findings",
            str(findings_path),
        ]
    )
    assert code == 2
    assert "findings" in capsys.readouterr().err


def test_cli_resolve_out_writes_config_file(monkeypatch, capsys, tmp_path):
    import tempfile

    monkeypatch.setattr(review_fix.shutil, "which", lambda name: f"/usr/bin/{name}")
    repo = make_repo(Path(tempfile.mkdtemp()))
    (repo / "new.py").write_text("x = 1\n")
    monkeypatch.chdir(repo)
    out = tmp_path / "config.json"
    code = review_fix.main(["resolve", "--out", str(out)])
    assert code == 0
    payload = json.loads(out.read_text())
    assert payload["scope"] == {"kind": "uncommitted"}

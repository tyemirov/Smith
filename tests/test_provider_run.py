"""Tests of the provider launcher with controlled host commands."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "agent-runtime/provider_run.py"
SCHEMA = {"type": "object", "properties": {"result": {"type": "string"}}, "required": ["result"], "additionalProperties": False}
CONTROLLED_COMMAND = '''#!/usr/bin/env python3
import json, os, subprocess, sys, time
from pathlib import Path
root, name = Path(os.environ["CONTROLLED"]), Path(sys.argv[0]).name
behavior = json.loads((root / "behavior.json").read_text())
if sys.argv[1:] == ["--version"]:
    print(name + " 9.9")
    sys.exit(behavior.get("version_exit", 0))
(root / "call.json").write_text(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd()}))
if behavior.get("sleep"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (root / "child.pid").write_text(str(child.pid))
    time.sleep(60)
sys.stdout.write(behavior.get("stdout", ""))
if "message" in behavior and "--output-last-message" in sys.argv:
    Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text(behavior["message"])
print("controlled detail", file=sys.stderr)
sys.exit(behavior.get("exit", 0))
'''


class Controlled:
    """A checkout, a workflow, and controlled host commands."""

    def __init__(self, root: Path) -> None:
        self.root, self.output, self.checkout = root, root / "output", root / "checkout"
        self.checkout.mkdir()
        (root / "bin").mkdir()
        for name in ("codex", "claude"):
            command = root / "bin" / name
            command.write_text(CONTROLLED_COMMAND)
            command.chmod(0o755)
        (root / "prompt.md").write_text("Review the change.\n")
        (root / "schema.json").write_text(json.dumps(SCHEMA))
        self.workflow({"id": "review", "role": "architect", "provider": "different"}, {"id": "write", "role": "worker"},
                      {"id": "named", "role": "explorer", "provider": "openai"})
        self.behave()

    def workflow(self, *steps: dict) -> None:
        common = {"execution": "conditional_subagent", "workspace": "primary", "scope": "Test."}
        (self.root / "workflow.yaml").write_text(json.dumps({
            "kind": "workflow", "governance": "mprlab-governor", "controller": {"responsibilities": ["Own the result."]},
            "steps": [{**common, **step} for step in steps],
        }))

    def behave(self, **values: object) -> None:
        (self.root / "behavior.json").write_text(json.dumps(values))

    def command(self, *arguments: str) -> tuple[list[str], dict[str, str]]:
        command = ["uv", "run", "--quiet", "--script", str(LAUNCHER), "--workflow", str(self.root / "workflow.yaml"),
                   "--prompt-file", str(self.root / "prompt.md"), "--output", str(self.output), "--checkout", str(self.checkout), *arguments]
        environment = {**os.environ, "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}", "CONTROLLED": str(self.root),
                       "PYTHONDONTWRITEBYTECODE": "1"}
        return command, environment

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        command, environment = self.command(*arguments)
        return subprocess.run(command, env=environment, capture_output=True, text=True, check=False)

    def result(self) -> dict:
        return json.loads((self.output / "result.json").read_text())

    def call(self) -> dict:
        return json.loads((self.root / "call.json").read_text())


@pytest.fixture
def controlled(tmp_path: Path) -> Controlled:
    return Controlled(tmp_path)


def claude_document(**values: object) -> str:
    return json.dumps({"is_error": False, "result": "Done.", "modelUsage": {"claude-test-1": {}}, **values})


def test_openai_read_role_uses_the_shared_model_binding(controlled: Controlled) -> None:
    controlled.behave(message="No findings.")
    completed = controlled.run("--step", "review", "--primary", "claude")
    assert completed.returncode == 0, completed.stderr
    call, result = controlled.call(), controlled.result()
    message = str(controlled.output.resolve() / "message.md")
    assert call["argv"] == ["exec", "--ephemeral", "--color", "never", "--output-last-message", message, "--sandbox", "read-only",
                            "--model", result["model"], "-c", f"model_reasoning_effort={result['reasoningEffort']}", "-"]
    assert (call["stdin"], call["cwd"]) == ("Review the change.\n", str(controlled.checkout.resolve()))
    assert Path(message).read_text() == "No findings."
    assert {key: result[key] for key in ("status", "blocker", "step", "role", "access", "provider", "commandVersion", "exitCode", "message")} == {
        "status": "completed", "blocker": None, "step": "review", "role": "architect", "access": "read", "provider": "openai",
        "commandVersion": "codex 9.9", "exitCode": 0, "message": "message.md",
    }
    assert "Review the change." not in json.dumps(result)


def test_claude_read_role_returns_the_structured_result_and_its_model(controlled: Controlled) -> None:
    controlled.behave(stdout=claude_document(structured_output={"result": "pass"}))
    completed = controlled.run("--step", "review", "--primary", "openai", "--schema", str(controlled.root / "schema.json"))
    assert completed.returncode == 0, completed.stderr
    argv = controlled.call()["argv"]
    assert argv[:-1] == ["-p", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config", "--tools", "Read,Glob,Grep", "--json-schema"]
    assert json.loads(argv[-1]) == SCHEMA
    assert json.loads((controlled.output / "message.json").read_text()) == {"result": "pass"}
    assert (controlled.result()["model"], controlled.result()["reasoningEffort"]) == ("claude-test-1", "inherit")


@pytest.mark.parametrize(("provider", "arguments"), [("openai", ["--approve-for-me"]), ("claude", ["--permission-mode", "auto"])])
def test_write_role_uses_the_provider_that_the_user_assigns(controlled: Controlled, provider: str, arguments: list[str]) -> None:
    controlled.behave(message="Done.", stdout=claude_document())
    completed = controlled.run("--step", "write", "--primary", "claude", "--provider", provider, "--timeout", "60")
    assert completed.returncode == 0, completed.stderr
    argv = controlled.call()["argv"]
    assert argv[argv.index(arguments[0]):][:len(arguments)] == arguments
    assert "read-only" not in argv and "--tools" not in argv
    assert controlled.result()["access"] == "write"


def test_codex_structured_output_uses_the_schema_file(controlled: Controlled) -> None:
    controlled.behave(message='{"result": "pass"}')
    assert controlled.run("--step", "named", "--primary", "openai", "--schema", str(controlled.root / "schema.json")).returncode == 0
    argv = controlled.call()["argv"]
    assert argv[argv.index("--output-schema") + 1] == str((controlled.root / "schema.json").resolve())


@pytest.mark.parametrize(("primary", "behavior", "schema", "blocker"), [
    ("claude", {"exit": 7, "message": "Done."}, False, "codex failed with exit code 7: controlled detail"),
    ("claude", {}, False, "codex returned no final message"),
    ("claude", {"message": " \n"}, False, "codex returned no final message"),
    ("claude", {"message": "text"}, True, "codex returned no structured result"),
    ("claude", {"message": "[]"}, True, "codex returned no structured result: not an object"),
    ("claude", {"version_exit": 3}, False, "codex --version failed with exit code 3"),
    ("openai", {"stdout": claude_document(is_error=True, result="Limit reached.")}, False, "claude reported an error: Limit reached."),
    ("openai", {"stdout": "text"}, False, "claude returned no valid result document"),
    ("openai", {"stdout": "{}"}, False, "claude returned no valid result document"),
    ("openai", {"stdout": claude_document()}, True, "claude returned no final message"),
])
def test_unusable_result_keeps_the_step_pending(controlled: Controlled, primary: str, behavior: dict, schema: bool, blocker: str) -> None:
    controlled.behave(**behavior)
    completed = controlled.run("--step", "review", "--primary", primary, *(["--schema", str(controlled.root / "schema.json")] if schema else []))
    assert completed.returncode == 1
    result = controlled.result()
    assert (result["status"], result["message"]) == ("pending", None)
    assert blocker in result["blocker"]


def test_absent_executable_keeps_the_step_pending_without_another_provider(controlled: Controlled, monkeypatch: pytest.MonkeyPatch) -> None:
    uv = subprocess.run(["which", "uv"], capture_output=True, text=True, check=True).stdout.strip()
    (controlled.root / "bin/uv").symlink_to(uv)
    (controlled.root / "bin/codex").unlink()
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert controlled.run("--step", "review", "--primary", "claude").returncode == 1
    assert controlled.result()["blocker"] == "cannot start codex --version: No such file or directory"
    assert not (controlled.root / "call.json").exists()


def require_stopped(pid: int) -> None:
    for _ in range(100):
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout.strip()
        if not state or state.startswith("Z"):
            return
        time.sleep(0.1)
    raise AssertionError(f"process {pid} still runs")


def test_timeout_stops_the_process_group(controlled: Controlled) -> None:
    controlled.behave(sleep=True)
    assert controlled.run("--step", "write", "--primary", "claude", "--provider", "openai", "--timeout", "2").returncode == 1
    assert controlled.result()["blocker"] == "codex did not end in 2 seconds"
    require_stopped(int((controlled.root / "child.pid").read_text()))


def test_interruption_records_a_pending_step(controlled: Controlled) -> None:
    controlled.behave(sleep=True)
    command, environment = controlled.command("--step", "review", "--primary", "claude")
    process = subprocess.Popen(command, env=environment, stdout=subprocess.DEVNULL, start_new_session=True)
    while not (controlled.root / "child.pid").exists():
        time.sleep(0.05)
    os.killpg(process.pid, signal.SIGTERM)
    process.wait()
    require_stopped(int((controlled.root / "child.pid").read_text()))
    assert controlled.result()["blocker"] == "the launcher was interrupted"


@pytest.mark.parametrize(("arguments", "message"), [
    (["--step", "absent", "--primary", "claude"], "no step absent"),
    (["--step", "review", "--primary", "claude", "--provider", "claude"], "requires provider different"),
    (["--step", "review", "--primary", "opencode"], "requires provider different"),
    (["--step", "named", "--primary", "claude", "--provider", "claude"], "requires provider openai"),
    (["--step", "write", "--primary", "claude", "--timeout", "5"], "from --provider"),
    (["--step", "write", "--primary", "claude", "--provider", "openai"], "write access requires it"),
    (["--step", "review", "--primary", "claude", "--timeout", "0"], "positive number"),
    (["--step", "review", "--primary", "claude", "--schema", "absent.json"], "absent.json"),
    (["--step", "review", "--primary", "claude", "--checkout", "absent"], "is not a directory"),
])
def test_invalid_use_starts_no_command(controlled: Controlled, arguments: list[str], message: str) -> None:
    completed = controlled.run(*arguments)
    assert completed.returncode == 2
    assert message in completed.stderr
    assert not controlled.output.exists() and not (controlled.root / "call.json").exists()


def test_a_used_output_directory_is_rejected(controlled: Controlled) -> None:
    controlled.behave(message="Done.")
    assert controlled.run("--step", "review", "--primary", "claude").returncode == 0
    before = controlled.result()
    assert controlled.run("--step", "review", "--primary", "claude").returncode == 2
    assert controlled.result() == before


def test_empty_prompt_is_rejected(controlled: Controlled) -> None:
    (controlled.root / "prompt.md").write_text(" \n")
    assert "prompt is empty" in controlled.run("--step", "review", "--primary", "claude").stderr


@pytest.mark.parametrize("provider", ["opencode", None, ["openai"]])
def test_workflow_rejects_an_unsupported_provider(controlled: Controlled, provider: object) -> None:
    controlled.workflow({"id": "review", "role": "architect", "provider": provider})
    assert "Invalid runtime" in controlled.run("--step", "review", "--primary", "claude").stderr


def test_plugin_copy_of_the_provider_files_matches_the_source() -> None:
    for path in ("agent_runtime.py", "provider_run.py", "agents/providers.yaml", "agents/install.toml", "references/providers.md"):
        assert (ROOT / "plugins/tyemirov/skills/agent-runtime" / path).read_bytes() == (ROOT / "agent-runtime" / path).read_bytes(), path

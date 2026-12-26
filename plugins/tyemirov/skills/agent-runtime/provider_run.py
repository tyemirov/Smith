# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML>=6,<7", "tomli-w>=1,<2"]
# ///
"""Run one workflow step on a provider through its non-interactive command.

The output directory receives the final message and one result record. Only a
record with the status `completed` satisfies the step. The launcher never
selects another provider after a failure and passes no credential.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

import agent_runtime
from agent_runtime import DIFFERENT_PROVIDER, HOSTS, PROVIDERS, UniqueLoader, mapping, string, strings

PACKAGE = Path(__file__).resolve().parent
CONTRACT_FILE = PACKAGE / "agents/runtime.yaml"
PROVIDERS_FILE = PACKAGE / "agents/providers.yaml"
STATUS_COMPLETED = "completed"
STATUS_PENDING = "pending"
RESULT_FILE = "result.json"
INHERIT = "inherit"
STOP_GRACE_SECONDS = 10
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP)


class StepPending(Exception):
    """A condition that keeps the step pending."""


@dataclass(frozen=True)
class Adapter:
    """The non-interactive command of one provider."""

    executable: str
    version: tuple[str, ...]
    command: tuple[str, ...]
    prompt_arguments: tuple[str, ...]
    access: dict[str, tuple[str, ...]]
    model: tuple[str, ...]
    reasoning_effort: tuple[str, ...]
    structured: tuple[str, ...]
    result: dict[str, str]


@dataclass(frozen=True)
class Request:
    """One validated execution of a workflow step."""

    step: str
    role: str
    access: str
    provider: str
    adapter: Adapter
    model: str
    reasoning_effort: str
    checkout: Path
    output: Path
    prompt: bytes
    schema: Path | None
    timeout: float | None


def load_adapters(path: Path = PROVIDERS_FILE) -> dict[str, Adapter]:
    """Load the provider adapters."""
    data = mapping(yaml.load(path.read_text(), Loader=UniqueLoader), {"kind", "governance", "providers"})
    if data["kind"] != "providers":
        raise ValueError("expected kind: providers")
    adapters: dict[str, Adapter] = {}
    for name, value in mapping(data["providers"], PROVIDERS).items():
        entry = mapping(value, {"executable", "version", "command", "prompt", "read", "write", "model", "reasoning_effort", "structured", "result"})
        prompt = mapping(entry["prompt"], {"transport", "arguments"})
        if prompt["transport"] != "stdin":
            raise ValueError("a prompt uses standard input, so the process list does not show it")
        result = entry["result"]
        if result != {"source": "file"}:
            result = {key: string(item) for key, item in mapping(result, {"source", "message", "structured", "error", "models"}).items()}
            if result["source"] != "json":
                raise ValueError("a result source is file or json")
        adapters[name] = Adapter(
            string(entry["executable"]), strings(entry["version"]), strings(entry["command"]),
            strings(prompt["arguments"]) if prompt["arguments"] else (),
            {access: strings(entry[access]) for access in ("read", "write")},
            strings(entry["model"]), strings(entry["reasoning_effort"]), strings(entry["structured"]), result,
        )
    return adapters


def select_provider(required: str | None, primary: str, requested: str | None) -> str:
    """Return the provider that satisfies the step and the request."""
    if required == DIFFERENT_PROVIDER:
        candidates = PROVIDERS - {primary}
    else:
        candidates = {required} if required else PROVIDERS
    if requested is not None:
        candidates &= {requested}
    if len(candidates) != 1:
        raise ValueError(f"the step requires provider {required or 'from --provider'}, the primary provider is {primary}, and --provider is {requested}")
    return next(iter(candidates))


def build_command(request: Request, message: Path) -> list[str]:
    adapter = request.adapter
    arguments = [*adapter.command, *adapter.access[request.access]]
    values = {"message": str(message), "model": request.model, "effort": request.reasoning_effort}
    if request.model != INHERIT:
        arguments += adapter.model
    if request.reasoning_effort != INHERIT:
        arguments += adapter.reasoning_effort
    if request.schema is not None:
        arguments += adapter.structured
        values |= {"schema": str(request.schema), "schema_text": json.dumps(json.loads(request.schema.read_text()))}
    return [adapter.executable, *(argument.format_map(values) for argument in (*arguments, *adapter.prompt_arguments))]


def command_version(request: Request) -> str:
    command = [request.adapter.executable, *request.adapter.version]
    try:
        result = subprocess.run(command, cwd=request.checkout, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    except OSError as error:
        raise StepPending(f"cannot start {shlex.join(command)}: {error.strerror}") from error
    if result.returncode != 0:
        raise StepPending(f"{shlex.join(command)} failed with exit code {result.returncode}: {result.stderr.strip()}")
    return result.stdout.strip()


def signal_group(process: subprocess.Popen[bytes], number: signal.Signals) -> bool:
    """Signal the process group and report whether it still exists."""
    try:
        os.killpg(process.pid, number)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def stop_group(process: subprocess.Popen[bytes]) -> None:
    """Stop the process group. TERM first lets a host stop its own children."""
    if signal_group(process, signal.SIGTERM):
        try:
            process.wait(STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        signal_group(process, signal.SIGKILL)
    process.wait()


def interrupt(number: int, _frame: object) -> None:
    raise KeyboardInterrupt(signal.Signals(number).name)


def run_process(request: Request, command: list[str], record: dict[str, Any]) -> None:
    """Run the command to its end, its timeout, or an interruption."""
    previous = {number: signal.signal(number, interrupt) for number in STOP_SIGNALS}
    started = time.monotonic()
    try:
        with (request.output / "stdout.log").open("wb") as stdout, (request.output / "stderr.log").open("wb") as stderr:
            prompt = request.output / "prompt.md"
            prompt.write_bytes(request.prompt)
            with prompt.open("rb") as stdin:
                try:
                    process = subprocess.Popen(command, cwd=request.checkout, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True)
                except OSError as error:
                    raise StepPending(f"cannot start {request.adapter.executable}: {error.strerror}") from error
            try:
                record["exitCode"] = process.wait(request.timeout)
            except subprocess.TimeoutExpired as error:
                raise StepPending(f"{request.adapter.executable} did not end in {request.timeout:g} seconds") from error
            except KeyboardInterrupt as error:
                raise StepPending("the launcher was interrupted") from error
            finally:
                stop_group(process)
    finally:
        record["durationSeconds"] = round(time.monotonic() - started, 3)
        for number, handler in previous.items():
            signal.signal(number, handler)
    if record["exitCode"] != 0:
        errors = (request.output / "stderr.log").read_text(errors="replace").strip().splitlines()
        raise StepPending(f"{request.adapter.executable} failed with exit code {record['exitCode']}: {errors[-1] if errors else 'no error output'}")


def final_message(request: Request, message: Path, record: dict[str, Any]) -> str:
    """Return the final message. An error flag or an empty message is no result."""
    fields = request.adapter.result
    if fields["source"] == "file":
        text = message.read_text() if message.is_file() else ""
    else:
        try:
            document = json.loads((request.output / "stdout.log").read_text())
            failed, text = document[fields["error"]], document[fields["message"]]
            record["model"] = ", ".join(document[fields["models"]]) or record["model"]
            structured = document.get(fields["structured"])
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise StepPending(f"{request.adapter.executable} returned no valid result document") from error
        if failed is not False:
            raise StepPending(f"{request.adapter.executable} reported an error: {text}")
        if request.schema is not None:
            text = json.dumps(structured) if structured is not None else ""
    if not isinstance(text, str) or not text.strip():
        raise StepPending(f"{request.adapter.executable} returned no final message")
    if request.schema is not None:
        try:
            if not isinstance(json.loads(text), dict):
                raise ValueError("not an object")
        except ValueError as error:
            raise StepPending(f"{request.adapter.executable} returned no structured result: {error}") from error
    return text


def execute(request: Request) -> dict[str, Any]:
    """Run the request and write its result. The record is the last file."""
    request.output.mkdir(parents=True, exist_ok=True)
    message = request.output / ("message.json" if request.schema else "message.md")
    record: dict[str, Any] = {
        "status": STATUS_PENDING, "blocker": None, "step": request.step, "role": request.role, "access": request.access,
        "provider": request.provider, "model": request.model, "reasoningEffort": request.reasoning_effort, "commandVersion": None,
        "command": None, "exitCode": None, "durationSeconds": None, "message": None,
    }
    try:
        record["commandVersion"] = command_version(request)
        record["command"] = build_command(request, message)
        run_process(request, record["command"], record)
        message.write_text(final_message(request, message, record))
        record |= {"status": STATUS_COMPLETED, "message": message.name}
    except StepPending as error:
        record["blocker"] = str(error)
    staged = request.output / f".{RESULT_FILE}"
    staged.write_text(json.dumps(record, indent=2) + "\n")
    staged.replace(request.output / RESULT_FILE)
    return record


def parse_arguments(arguments: list[str]) -> Request:
    parser = argparse.ArgumentParser(description="Run one workflow step on a provider.")
    parser.add_argument("--workflow", required=True, type=Path, help="agents/runtime.yaml of the task skill")
    parser.add_argument("--step", required=True)
    parser.add_argument("--primary", required=True, choices=sorted(HOSTS), help="host of the primary agent")
    parser.add_argument("--provider", choices=sorted(PROVIDERS), help="provider that the user or the task selects")
    parser.add_argument("--prompt-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="absent or empty directory for the result")
    parser.add_argument("--schema", type=Path, help="JSON schema of a structured final message")
    parser.add_argument("--timeout", type=float, help="seconds; required for a role with write access")
    parser.add_argument("--checkout", type=Path, default=Path("."))
    values = parser.parse_args(arguments)
    try:
        contract, workflow = agent_runtime.load(CONTRACT_FILE), agent_runtime.load(values.workflow)
        if not isinstance(workflow, agent_runtime.Workflow) or values.step not in workflow.steps:
            raise ValueError(f"the workflow has no step {values.step}")
        step = workflow.steps[values.step]
        provider = select_provider(step.provider, values.primary, values.provider)
        access = contract.roles[step.role].access
        if values.timeout is None and access == "write" or values.timeout is not None and values.timeout <= 0:
            raise ValueError("--timeout must be a positive number, and a role with write access requires it")
        if values.output.exists() and (not values.output.is_dir() or any(values.output.iterdir())):
            raise ValueError(f"{values.output} must be absent or an empty directory")
        prompt = values.prompt_file.read_bytes()
        if not prompt.strip():
            raise ValueError("the prompt is empty")
        if values.schema is not None and not isinstance(json.loads(values.schema.read_text()), dict):
            raise ValueError("the schema must be a JSON object")
        if not values.checkout.is_dir():
            raise ValueError(f"{values.checkout} is not a directory")
        binding = contract.hosts[provider].roles.get(step.role, agent_runtime.Binding(INHERIT, INHERIT))
        return Request(
            step.id, step.role, access, provider, load_adapters()[provider], binding.model, binding.reasoning_effort,
            values.checkout.resolve(), values.output.resolve(), prompt, values.schema and values.schema.resolve(), values.timeout,
        )
    except (OSError, ValueError, yaml.YAMLError) as error:
        parser.error(str(error))


def main(arguments: list[str]) -> int:
    record = execute(parse_arguments(arguments))
    print(json.dumps(record, indent=2))
    return 0 if record["status"] == STATUS_COMPLETED else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

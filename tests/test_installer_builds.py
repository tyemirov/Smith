"""Tests of declared binaries with a controlled build tool."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from test_installer_affinity import environment, invoke, skill

BUILD = '[build]\nbinary = "fixture"\ncommand = ["go", "build", "-o", "{binary}", "./cmd/fixture"]\nrevision = ["version"]\n'
CONTROLLED_GO = """#!/bin/sh
commit=$(git rev-parse HEAD) || exit 1
echo "$PWD $*" >> "$CONTROLLED_LOG"
printf '#!/bin/sh\\n[ "$1" = version ] && echo "commit %s"\\n' "$commit" > "$3"
chmod +x "$3"
"""


class Collection:
    """A skill with a declared binary in a Git checkout."""

    def __init__(self, root: Path, commands: tuple[str, ...], include: list[str]) -> None:
        self.root, self.checkout = root, root / "checkout"
        self.skill = skill(self.checkout / "skills", "fixture", {"include": include})
        (self.skill / "agents").mkdir()
        (self.skill / "agents/install.toml").write_text(BUILD)
        self.git("init", "--quiet")
        self.commit()
        self.environment = {**environment(root, commands), "CONTROLLED_LOG": str(root / "go.log")}
        go = root / "commands/go"
        go.write_text(CONTROLLED_GO)
        go.chmod(0o755)

    def git(self, *arguments: str) -> str:
        command = ["git", "-C", str(self.checkout), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *arguments]
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self) -> str:
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "--message", "Change")
        return self.git("rev-parse", "HEAD")

    def install(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return invoke(self.root, self.environment, "--source", str(self.checkout / "skills"), *arguments)

    def builds(self) -> list[str]:
        log = self.root / "go.log"
        return log.read_text().splitlines() if log.exists() else []

    def require_no_installation(self) -> None:
        for name in ("bin", "codex", "claude"):
            assert not (self.root / name).exists(), name


@pytest.mark.parametrize(("target", "link"), [("claude", "claude/commands/fixture.md"), ("codex", "codex/skills/fixture")])
def test_one_host_installs_the_skill_and_its_binary(tmp_path: Path, target: str, link: str) -> None:
    collection = Collection(tmp_path, (target,), ["openai", "claude"])
    result = collection.install()
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / link).is_symlink()
    assert collection.git("rev-parse", "HEAD") in subprocess.run([str(tmp_path / "bin/fixture"), "version"], capture_output=True, text=True, check=True).stdout
    assert [path.name for path in (tmp_path / "bin").iterdir()] == ["fixture"]
    assert not (tmp_path / "codex/config.toml").exists()
    assert (tmp_path / "codex").exists() == (target == "codex")
    assert collection.install("--check").returncode == 0


def test_two_hosts_build_the_binary_once(tmp_path: Path) -> None:
    collection = Collection(tmp_path, ("claude", "codex"), ["openai", "claude"])
    assert collection.install().returncode == 0
    (build,) = collection.builds()
    assert build.startswith(f"{collection.skill.resolve()} build -o ")


def test_unsupported_host_builds_nothing(tmp_path: Path) -> None:
    collection = Collection(tmp_path, ("claude",), ["openai"])
    assert collection.install().returncode == 0
    assert collection.builds() == []


def test_dry_run_shows_the_binary_and_the_skill(tmp_path: Path) -> None:
    collection = Collection(tmp_path, ("claude",), ["claude"])
    result = collection.install("--dry-run")
    assert result.returncode == 0, result.stderr
    assert f"[dry-run] Build (fixture) in {collection.skill.resolve()}: go build -o {(tmp_path / 'bin/fixture').resolve()}" in result.stdout
    assert "commands/fixture.md" in result.stdout
    assert collection.builds() == []
    collection.require_no_installation()


def test_check_reports_an_absent_and_an_outdated_binary(tmp_path: Path) -> None:
    collection = Collection(tmp_path, ("claude",), ["claude"])
    absent = collection.install("--check")
    assert absent.returncode == 1
    assert "Backend drift" in absent.stdout and "Skill drift" in absent.stdout
    collection.require_no_installation()
    assert collection.install().returncode == 0
    collection.commit()
    outdated = collection.install("--check")
    assert outdated.returncode == 1
    assert "Backend drift" in outdated.stdout and "Skill drift" not in outdated.stdout
    assert collection.install().returncode == 0
    assert collection.install("--check").returncode == 0


def test_absent_toolchain_writes_nothing(tmp_path: Path) -> None:
    collection = Collection(tmp_path, ("claude",), ["claude"])
    (tmp_path / "commands/go").unlink()
    result = collection.install()
    assert result.returncode == 1
    assert "Build tool not installed on PATH: go (fixture)" in result.stderr
    collection.require_no_installation()


@pytest.mark.parametrize("manifest", [
    BUILD.replace('["version"]', "[]"), BUILD.replace('["version"]', '"version"'), BUILD + 'other = "value"\n',
    BUILD + '[openai.mcp]\nname = "fixture"\nargs = []\n',
])
def test_invalid_declaration_writes_nothing(tmp_path: Path, manifest: str) -> None:
    collection = Collection(tmp_path, ("claude",), ["claude"])
    (collection.skill / "agents/install.toml").write_text(manifest)
    result = collection.install()
    assert result.returncode == 1
    assert "install.toml" in result.stderr
    collection.require_no_installation()

# Smith

Smith provides nine agent skills for Codex, Claude Code, and Antigravity CLI. Use them for code review, Git workflows, document regression checks, Gmail cleanup, file organization, and museum photo catalogs.

## Skills

| Skill | What it does and when to use it | Codex | Claude Code |
|---|---|---|---|
| [Email Cleanup](email-cleanup/README.md) | Review and sort a crowded Gmail mailbox while protecting important records and active conversations. | `tyemirov:Email Cleanup` | `/email-cleanup` |
| [Git Commit](gitcommit/README.md) | Validate repository changes, generate a commit message, and commit or push when the work is ready. | `tyemirov:Git Commit` | `/git-commit` |
| [Git Release](gitrelease/README.md) | Prepare and publish verified artifacts when a repository is ready for release. | `tyemirov:Git Release` | `/git-release` |
| [Museum Catalog (macOS only)](museum-catalog/SKILL.md) | Identify museum artworks, add concise metadata in Apple Photos, and separate family, artwork, and architecture photos. | `tyemirov:museum-catalog` | `/museum-catalog` |
| [Review Fix](review-fix/README.md) | Run the native Codex reviewer, validate findings, fix confirmed defects with regression tests, and re-review until clean or stopped. | `tyemirov:Review Fix` | Codex only |
| [Simp](simp/README.md) | Audit or simplify complex code while preserving current supported functionality. | `tyemirov:simp` | `/simp` |
| [Tidy Folder](tidy-folder/README.md) | Organize cluttered folders by subject or project so files are easier to find. | `tyemirov:Tidy Folder` | `/tidy-folder` |
| [Whip](whip/README.md) | Revise or restructure documents while preserving approved facts, decisions, and citations. | `tyemirov:whip` | `/whip` |
| [Agent Runtime](agent-runtime/README.md) | Supply shared roles and host configuration when skills need delegation or independent review. | `tyemirov:agent-runtime` | `/agent-runtime` |

## Compatibility and prerequisites

Each skill documents its own tools, access, and optional features.
The `compatibility` header declares specific environment requirements.
The `deployment` header selects agent hosts. It does not select an operating system.
These requirements come from the source. Platform execution evidence remains specific to each recorded test.

| Skill | Bundled implementation | Main requirements and conditional features |
|---|---|---|
| [Agent Runtime](agent-runtime/SKILL.md#compatibility-and-prerequisites) | Python renderer | Python 3.10+, PyYAML, tomli-w. Role execution needs host-supported delegation. |
| [Email Cleanup](email-cleanup/SKILL.md#compatibility-and-prerequisites) | Instructions | Authenticated Gmail connector and network. Label and Trash operations need mutation tools. |
| [Git Commit](gitcommit/SKILL.md#compatibility-and-prerequisites) | Instructions and role contract | Git, configured `gix` provider, repository checks. Examples use Bash. Push needs remote authentication. |
| [Git Release](gitrelease/SKILL.md#compatibility-and-prerequisites) | Bash and Python helpers | Bash 4.2+, Git, Make, `timeout`, `uv`, Python 3.10+. Container, Pages, and Go targets add tools. |
| [Museum Catalog](museum-catalog/SKILL.md#compatibility-and-prerequisites) | Python, JXA, and Swift helpers | macOS only. Photos automation, Python 3.10+, `uv`, `osascript`, `sips`. OCR adds Swift and Apple frameworks. |
| [Review Fix](review-fix/SKILL.md#compatibility-and-prerequisites) | Python helper | Codex CLI with `codex exec review`. `--pr` adds `gh`, an open pull request, and a clean tree. |
| [Simp](simp/SKILL.md#compatibility-and-prerequisites) | Instructions | Repository-specific tools. Apply mode needs an independent verifier. |
| [Tidy Folder](tidy-folder/SKILL.md#compatibility-and-prerequisites) | Python helpers | Python 3.10+, `uv`, declared scanner packages, and shebang execution. OCR, media, and vision add dependencies. `mdls` is macOS-specific. |
| [Whip](whip/SKILL.md#compatibility-and-prerequisites) | Python text checkers | Python 3.10+, `uv`. Substantial revisions need independent review. Native documents need editor or API access. |

## Codex Plugin Marketplace

This repository is a Codex plugin marketplace. GitHub discoverability comes
from the checked-in marketplace and plugin package layout:

- `./.agents/plugins/marketplace.json`
- `./plugins/tyemirov`

Install the Smith marketplace from GitHub:

```bash
codex plugin marketplace add tyemirov/Smith --ref master
codex plugin add tyemirov@agent-skills
```

The plugin display name is **Smith**. Its stable identifier and skill namespace are `tyemirov`.
This GitHub marketplace is separate from the universal public plugin directory.
Directory publication requires [submission and approval](https://developers.openai.com/plugins/deploy/submission).

The installed skills appear under the `tyemirov` plugin namespace:

- `tyemirov:Email Cleanup`
- `tyemirov:Git Commit`
- `tyemirov:Git Release`
- `tyemirov:museum-catalog`
- `tyemirov:simp`
- `tyemirov:Tidy Folder`
- `tyemirov:whip`
- `tyemirov:agent-runtime`

## Local Development

Regenerate the checked-in plugin bundle from the source skill directories:

```bash
./sync-plugins.sh
```

By default, this only updates repository files under `./plugins/` and
`./.agents/plugins/marketplace.json`. It does not register or install anything
in the local Codex configuration.

Use `./sync-plugins.sh --help` for options such as `--plugin-parent`,
`--marketplace-path`, `--marketplace-name`, and `--dry-run`.

## Local installation

The public repository contains the installer and required runtime dependency.
Use a POSIX environment for the collection installer. It uses `fcntl` file locks.
Install Git, `uv`, Python 3.11 or later, and the selected agent CLI before installation.
The installer declares its PyYAML and tomli-w dependencies in inline metadata.
`uv` can retrieve these packages when they are absent from its cache.
Clone the public repository once:

```bash
git clone https://github.com/tyemirov/Smith.git agentSkills
cd agentSkills
```

Install all skills, shared roles, and bundled Codex reviewers with one command:

```bash
./install-skills
```

The command requires no private repository access.
Keep this checkout available because installed skills link to its files.
Run the same command again to install new skills.
Existing unrelated skills and controller model settings remain unchanged.
A conflicting skill or edited role file stops installation before profile changes.

Use `--target codex` to select Codex explicitly.
Use `--skill whip` to select Whip and its reviewer.
For workflows such as `gitcommit`, the installer adds `agent-runtime` automatically.
Use `--check` to verify installed files without changes.

The installer detects supported agent commands through `PATH`.
It reads each skill's YAML affinity declaration before installation.
It installs only skills that permit the detected agent.
Use `--dry-run` to inspect the operations without changes.

A skill can declare a binary in `agents/install.toml`.
The installer builds it once when a selected target supports the skill, and writes it to `--bin-dir`.
An absent build tool stops installation before any change.
With `build.revision`, `--check` runs the installed binary with those arguments and compares the source commit in the output with the checkout.

Every skill must declare `deployment` in its `SKILL.md` YAML header.
The installer reads this custom field to select agents.

For all supported installed agents:

```yaml
deployment:
  include:
  - all
```

Use `"*"` in place of `all` for the same selection. Quote the asterisk in YAML.

For selected agents:

```yaml
deployment:
  include:
  - openai
  - muse
```

To exclude specific agents:

```yaml
deployment:
  exclude:
  - claude
```

The agent names are `openai`, `claude`, `opencode`, `antigravity`, and `muse`.
`openai` selects Codex. Its command name and CLI target remain `codex`.
`antigravity` selects Antigravity CLI, whose executable is `agy`.
Declare exactly one of `include` or `exclude` with a nonempty list of distinct names.
`include` accepts specific names or one `all` or `"*"` entry.
`exclude` accepts only specific names.
Missing declarations, unknown agents, and invalid fields stop installation before target changes.
Duplicate skill directory names across collections also stop installation.

The public `agent-runtime` package owns shared role assignments and host bindings.
Task `agents/runtime.yaml` files reference the installed `mprlab-governor` contract.
The public installer includes this dependency with selected workflows.
Use `--dry-run` for a preview and `--check` for a read-only drift check.

`sync-plugins.sh` builds the checked-in Codex plugin package.
It does not install skills or register a marketplace.

## Antigravity CLI

[Antigravity CLI](https://antigravity.google/docs/getting-started?tab=cli) runs through the `agy` executable.
The Antigravity App is a separate desktop application.
Install all permitted skills and shared roles for the CLI:

```bash
./install-skills --target antigravity
./install-skills --target antigravity --check
```

The installer requires `agy` on `PATH` and uses `~/.gemini/antigravity-cli/skills/` for CLI skills.
`--antigravity-home` or `ANTIGRAVITY_HOME` changes the `.gemini` root, not the skills subdirectory.
The desktop app uses `~/.gemini/config/skills/` for global skills.
Existing desktop skills and model settings remain unchanged.
The installer adds shared roles under `~/.gemini/config/agents/` and a marked section in `~/.gemini/GEMINI.md`.
These role and rule locations are shared across Antigravity surfaces.
See Google's [skills](https://antigravity.google/docs/skills), [subagents](https://antigravity.google/docs/subagents), and [rules](https://antigravity.google/docs/rules) documentation.

## Usage examples

### Museum visits in Apple Photos

**Platform: macOS only.**
Run this skill on the Mac with the local Photos library.
Use Museum Catalog to identify artwork from placards or visual comparisons.
The artwork title goes in Photos Title.
Artist, year, medium, and essential uncertainty go in the caption.
Family, artwork, and architecture photos have separate albums.

The primary subject determines the album.
`Family & People` requires visible faces with a person or group as the primary subject.
Artwork and architecture photos can contain background faces.

Keep visit records and personal photos in a private directory outside this repository.
The skill includes local Photos automation and Apple Vision OCR for macOS.
The assistant verifies artwork details and organizes albums.
The helper previews metadata changes before an explicit apply command.
See [Museum Catalog](museum-catalog/SKILL.md) for the workflow and helper commands.

### Whip document revisions

Whip preserves approved document content through baseline comparisons and independent review.
See [Whip](whip/README.md) for the method, examples, and reviewer setup.

Install all public skills and bundled Codex reviewers from this checkout:

```bash
./install-skills
```

The public installer preserves existing skill links, unrelated skills, and controller model settings.
It preserves identical reviewer files and stops before writes when reviewer contents conflict.
Use `--dry-run` for a preview and `--check` for verification.
The plugin bundle contains Whip, but its reviewer needs the setup described in the Whip README.

### Simp across hosts

Simp's complete directory can be linked into each host without changing its
workflow:

| Host | Invocation | Personal/global discovery path |
|---|---|---|
| Codex | `$simp audit repo` | `~/.agents/skills/simp/` |
| Claude Code | `/simp audit repo` | `~/.claude/skills/simp/` |
| OpenCode | `Use the simp skill to audit this repository.` | `~/.config/opencode/skills/simp/` |
| Antigravity CLI (`agy`) | `/simp audit repo` | `~/.gemini/antigravity-cli/skills/simp/` |
| Antigravity App (desktop, manual installation) | `Use the simp skill to audit this repository.` | `~/.gemini/config/skills/simp/` |

See [`simp/README.md`](simp/README.md) for project-scoped locations and apply
mode examples.

## Skill format

Each skill is a self-contained directory with a `SKILL.md` file containing YAML
frontmatter (`name`, `description`) and the full workflow prompt. Each skill declares its installer selection under `deployment`.
The Markdown workflow remains shared across agents.

Optional metadata files:

- `agents/openai.yaml`: UI metadata, invocation policy, and default prompts for
  Codex.
- `agents/runtime.yaml`: subagent routing when a host supports explicit `model`
  and `reasoning_effort` controls. Routing files distinguish `fork-safe` steps
  from `same-worktree` steps so Git mutations stay in the live repository.

## Contributing

See the [contributor guide](CONTRIBUTING.md) for Python helper requirements and examples.

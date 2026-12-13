# Agent Orchestration

## Source And Authority

Agent Runtime owns the shared role tree in `agents/runtime.yaml`.
Task skills own their steps in their own `agents/runtime.yaml` files.
Each task contract uses `kind: workflow` and `governance: mprlab-governor`.
Task contracts contain role references instead of model assignments.
The shared host bindings contain all delegated role model assignments.
For Claude Code, each binding names a built-in subagent, and Claude Code selects its model.
The host profile and invocation select the primary agent model and reasoning effort.

The host supplies native delegation, concurrency limits, context handling, and tool execution.
The shared instructions define role selection and the architect checkpoints.
The primary agent owns task decisions and the final result.
Use the primary checkout for every role.
Apply the task's independent review and authorization gates.
A step with `required_review: true` requires independent review.
An optional `review_condition` limits that requirement to the stated cases.
Apply the shared architect checkpoints separately.

## Delegation And Review

The primary agent owns delegation and delegates bounded independent work when it materially improves evidence or completion time.
Keep small tasks with the primary agent.
Each assignment specifies its goal, owned paths, expected output, validation, and stop condition.
Keep one editor for each file set and verify changes before integration.

The primary agent applies the shared checkpoints:

- Draft the plan, then obtain independent architect review before implementation for material shared-contract changes, security boundaries, consequential data migrations, and hard-to-reverse design decisions.
- After an unexplained error recurs following a proposed fix, review the evidence and failure hypothesis before another speculative fix.
- After implementation and focused checks, obtain independent review for material shared-contract changes, security-boundary changes, consequential data migrations, and specific failure scenarios that available evidence cannot settle.
- Resolve actionable findings before the selected final CI gate. Passing tests establish tested behavior, and the applicable independent review remains a completion requirement.

A material change alters behavior, data meaning, authorization, or an ownership boundary that other components depend on.
An equivalent wording change or a move of unchanged instructions alone does not activate a material-change checkpoint.
Task duration alone does not require review.
Use deterministic recovery for a known cause.
The checkpoint instructions guide the agent; they are not runtime hooks.
Delegated agents complete their assigned scope and return evidence to the primary agent.
They send proposed additional assignments and review needs to the primary agent.
The renderer gives delegation policy and checkpoints to the primary agent and gives assignment handoff instructions to children.

An applicable checkpoint or workflow step with `required_review: true` requires independent review.
Its `review_condition`, when present, determines applicability.
Resolve actionable review findings before completion and record review evidence with the result.
When native delegation is unavailable, the primary agent can perform optional work and disclose that execution method.
A required independent review remains pending with the missing capability identified until it runs or the user changes that requirement.
Self-review does not satisfy independence.

## Installation

The public installer reads `[runtime]` in `agents/install.toml`.
The descriptor names the contract, renderer, and optional reference files.
The renderer emits owned role files and a marked instruction section for Codex, OpenCode, and Antigravity, or an agent-read catalog for Muse.
It emits no files for Claude Code.
The installer validates every selected host plan before it writes governance files.
It checks for local edits and unowned file conflicts.
It preserves instructions outside the marked section.
It preserves the main model and effort in Codex configuration.
Controller model defaults belong to host configuration.
The runtime contract contains delegated role assignments only.
Approval policies and approval reviewers remain under host control.

The installer adds Agent Runtime for task skills that depend on it.
For a later workflow install, the host's `.governance/mprlab-governor.json` receipt identifies the shared source.
Keep that source available at its installed path.

```bash
./install-skills --dry-run
./install-skills --check
```

`--dry-run` shows governance diffs and planned skill operations.
`--check` returns zero when selected outputs match their source.
It returns one when drift exists.
Neither command changes host files or builds a backend.
Use the same command without these options to install approved changes.
Use `--force` to replace skill packages with existing content.
A Runtime-generated agent conflict still requires explicit reconciliation.
Bundled reviewers use `codex/agents/*.toml` inside each skill.
The installer validates their names and preflights destination conflicts before writes.
Identical reviewer files remain unchanged.
Use `--force` to back up and replace a conflicting bundled reviewer.

Muse packages contain tracked source files and explicitly declared runtime resources.
The installer preserves workflow role references during package creation.
It performs no per-skill model substitution.

## Host Adapters

| Host | Native role files | Model assignment | Shared instructions |
| --- | --- | --- | --- |
| Codex | `agents/mpr-*.toml` | Shared host bindings; existing controller settings preserved | Marked section in `AGENTS.md` |
| Claude Code | None; built-in subagents | Claude Code defaults | None |
| OpenCode | `agents/mpr-*.md` | Inherit the current model and effort | Marked section in `AGENTS.md` |
| Antigravity CLI (`agy`) | `config/agents/mpr-*.md` | Inherit the current model and effort | Marked section in `GEMINI.md` |
| Muse | `governance/mprlab-governor.json` | Agent-read catalog with inherited model assignments | Agent Runtime and dependent task instructions |

The `antigravity` target detects the `agy` executable.
It installs CLI skills under `~/.gemini/antigravity-cli/skills/`.
The Antigravity App uses `~/.gemini/config/skills/` for desktop skills.
Both surfaces use `~/.gemini/config/agents/` and the shared global rules.
The installer preserves existing desktop skills and controller model settings.

Muse's catalog requires the agent to read and apply the contract.
It does not register native persistent agents.
Codex, OpenCode, and Antigravity use the documented native role formats.
Read roles receive read-only instructions and native restrictions where supported.
The current host's permission settings still control tool execution.
Codex custom agents inherit the parent session's sandbox and approval settings.
The Codex adapter therefore emits no per-agent `sandbox_mode` override.
Read-only instructions constrain behavior but do not establish separate sandbox isolation.

Claude Code uses its built-in subagents and its default model selection.
The contract assigns `Explore` to the explorer and researcher roles, `Plan` to the architect role, and `general-purpose` to the worker role.
Read roles accept only the read-only built-in subagents `Explore` and `Plan`.
The installer writes no role files or instruction section for Claude Code. Its receipt records no generated files.
Claude Code receives the shared instructions and checkpoints only through repository instructions and workflow skills that read this contract.

To migrate a Claude Code profile with earlier generated outputs, move `agents/mpr-*.md` and `.governance/mprlab-governor.json` out of the profile root.
Remove any `MPRLAB-ORCHESTRATION` section from its `CLAUDE.md`. Then run the installer for the `claude` target.
The installer accepts bundled agents only with the supported fields in its selected schema.

## Model Updates

Before a model or orchestration change, apply [the lifecycle policy](lifecycle.md).
Agents own qualification tests and evidence collection.
The user supplies decisions and missing authorization.
The `maintenance` field names this policy relative to the skill root.
The governance contract remains under `agents/runtime.yaml`.
The renderer adds the policy reference to native instructions and the Muse catalog.
Read the policy only when orchestration maintenance applies.


1. Examine supported model IDs and effort values in the destination host.
2. Change the relevant host bindings in the shared contract.
3. Run the installer with `--dry-run`.
4. Review the generated diffs and reported conflicts.
5. Run the installer to update owned outputs.
6. Run the installer with `--check`.
7. Start a new host session and verify actual delegation metadata when available.

`inherit` follows the current host model selection.
An explicit model ID remains pinned until the shared source changes.
The installer does not infer a replacement from a model name.
Active profiles and invocation flags can override main configuration.
Inspect them separately and report their effect before model acceptance.

For ordinary delegation, use the available configured role and report a material assignment mismatch.
Keep exact model and effort records for model qualification or assignment diagnosis rather than routine task reporting.

## Sources

- [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)
- [Codex configuration](https://learn.chatgpt.com/docs/config-file/config-reference)
- [Claude Code subagents](https://code.claude.com/docs/en/sub-agents)
- [OpenCode agents](https://opencode.ai/docs/agents/)
- [Antigravity skills](https://antigravity.google/docs/skills)
- [Antigravity subagents](https://antigravity.google/docs/subagents)
- [Antigravity rules](https://antigravity.google/docs/rules)

Verify these native formats when a host update changes its agent contract.

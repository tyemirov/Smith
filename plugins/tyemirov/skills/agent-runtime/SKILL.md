---
name: agent-runtime
description: Shared role definitions and host configuration for skills that require independent review or delegated work.
deployment:
  include:
  - all
compatibility: >-
  Role execution depends on the selected host and its native delegation tools. The renderer requires Python 3.10 or later, PyYAML, and tomli-w.
---

# Agent Runtime

Use this package to resolve shared roles for dependent workflows.
The contract identifier is `mprlab-governor`.
The package contains the contract, renderer, and maintenance policy.

Use the configured native roles for the current host.
On Claude Code, use the built-in subagent that the contract assigns to each role.
Read [the runtime contract](agents/runtime.yaml) when selecting a role or inspecting host bindings.
Keep task authority with the primary agent.
Apply the task skill's authorization and validation gates.

The primary agent owns delegation and delegates bounded independent work when it materially improves evidence or completion time.
Give each assignment a goal, owned paths, expected output, validation, and stop condition.
Delegated agents complete their assigned scope and return evidence and proposed follow-up work to the primary agent.
The primary agent applies the contract's consequence-based review checkpoints.
For an applicable change, draft the plan, obtain independent architect review, implement, run focused checks, resolve completion-review findings, and run the selected final CI gate.
Required workflow reviews remain independent; optional delegation can use primary-agent execution when native delegation is unavailable.
Read-only roles are behavioral instructions within the host's permissions, not separate sandboxes.

For installation details, read [Agent orchestration](references/orchestration.md).
For model changes, host changes, orchestration policy changes, or retirement, read [Lifecycle policy](references/lifecycle.md).

From the collection root, run `./install-skills` to install the skills and their runtime dependency.
Use `--dry-run` to preview changes or `--check` to verify the installation.
The host profile and invocation select the primary agent model and reasoning effort.
The runtime contract owns delegated role assignments.
The installer preserves existing controller model settings.
It rejects conflicts with edited role files before it writes profile changes.

## Compatibility and prerequisites

- Instruction use depends on a host that can read this package and apply its role contract.
- Role execution requires the selected host's native delegation tools and supported model assignments.
- The Python renderer requires Python 3.10 or later, `PyYAML`, and `tomli-w`.
- The renderer reads and formats local configuration data.
- Model execution and authentication belong to the selected host.
- Collection installation has separate requirements in the [collection guide](https://github.com/tyemirov/Smith#local-installation).

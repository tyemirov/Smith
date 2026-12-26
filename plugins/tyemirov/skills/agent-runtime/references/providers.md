# Provider Adapters

A provider adapter runs a role through the non-interactive command of another host.
Use it when a workflow step declares `provider`, or when the user assigns a provider. Use native delegation for all other steps.

[providers.yaml](../agents/providers.yaml) declares the command of each provider: `openai` for Codex and `claude` for Claude Code.

## Workflow Steps

A step in a task contract can contain one field:

| Value | Meaning |
| --- | --- |
| `provider: different` | The step needs a provider other than the provider of the primary agent. |
| `provider: openai` or `provider: claude` | The step needs the named provider. |

A step without the field runs on the provider that `--provider` names.

## Launcher

[provider_run.py](../provider_run.py) needs `uv`. Run it from the target checkout:

```bash
uv run --script RUNTIME_ROOT/provider_run.py --workflow SKILL_ROOT/agents/runtime.yaml --step STEP_ID \
  --primary claude --prompt-file prompt.md --output _scratch/review
```

`RUNTIME_ROOT` is the `source` in the file `.governance/mprlab-governor.json` of the host profile, for example `~/.claude` or `~/.codex`.
`--primary` is the host of the primary agent. The step supplies the role, and the role supplies the access.

| Option | Meaning |
| --- | --- |
| `--provider NAME` | The assigned provider. It must satisfy the step. |
| `--schema FILE` | JSON schema for a structured final message. |
| `--timeout SECONDS` | Time limit. A role with write access requires it. Without it, the launcher waits for the command to end. |
| `--checkout DIRECTORY` | Working directory. The default is the current directory. |

The output directory must be absent or empty, and Git must ignore it. It receives the prompt, both output streams, `message.md` or `message.json`, and `result.json`.

| Exit code | Meaning |
| --- | --- |
| 0 | `completed`: the command succeeded and returned a final message. With a schema, the message is a JSON object. |
| 1 | `pending`: the field `blocker` in `result.json` gives the exact cause. |
| 2 | The arguments or the contracts are invalid. No command started. |

A missing `result.json` also means that the step is pending.
The result records the provider, role, access, model, reasoning effort, command version, arguments, exit code, and duration. `inherit` means that the host default applied and that the command did not report the value.
The launcher checks the schema syntax only. The task must validate the content of the message.

## Rules

- The read arguments limit the tools of the host command. They are host behavior and not a separate sandbox. The write arguments use the automatic approval review of the host.
- The launcher passes no credential. Each command uses its own authentication.
- After a failure, keep the step pending and report the blocker. Do not select another provider.
- The launcher stops the process group of the command at the timeout, at an interruption, and after the command ends. A process that leaves the group can continue. Before you start more work, read the state of the checkout and the remote branch again.
- A write task can take longer than the command limit of the primary host. Start it as a background command there.
- The host of the primary agent can deny the child command. That denial is a blocker.
- Do not put a secret in the prompt. The output directory keeps it.

## Adapter Changes

Apply [the lifecycle policy](lifecycle.md). For an adapter, record the command version and verify these behaviors on the host:

1. The read arguments prevent a file change.
2. The structured output arguments return an object that satisfies the schema.
3. The write arguments permit a commit, a push, and a network request.
4. The command starts inside a session of the other host.

Evidence for the current adapters, 2026-12-24:

| Provider | Command version | Verified behaviors |
| --- | --- | --- |
| `openai` | `codex-cli 0.177.4` | 1, 2, and 3. Behavior 4 from Claude Code. |
| `claude` | Claude Code 2.1.355 | 1, 2, and 3. Behavior 4 from Codex is not verified. |

With `--approve-for-me`, the automatic review of Codex denied a nested Claude Code command, because the command sends local files to another provider. The user must approve that transfer in the Codex session. Without the approval, the step stays pending.

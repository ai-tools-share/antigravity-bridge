# Antigravity Bridge

[中文使用指南](README.zh-CN.md)

**Keep Codex or Claude Code as your coding agent. Use your existing Antigravity quota for the analysis and reviews you choose to delegate.**

## Why this exists

Your coding agent already knows where to find the relevant files, how to run your tests, and what you tried earlier. You may also have unused Antigravity quota. Getting a second opinion can mean switching apps, reconstructing the context, and copying the findings back into the original conversation.

Antigravity Bridge keeps that work in one conversation. You choose what to delegate. Your agent sends selected text through the local `agy` CLI to Gemini or Claude on your Antigravity account. It then checks the findings against the codebase, edits files, and runs tests. You keep your existing development workflow without manually copying login tokens.

## Example: investigate a duplicate charge

Try this in Codex or Claude Code:

> Inspect the payment retry logic locally. Send only the redacted retry function and two synthetic log entries to Gemini and Claude through Antigravity. Ask each to identify paths that could charge a customer twice. Reproduce the issue in a local test, fix it, and run the regression suite.

| Who | Work | Model usage |
|---|---|---|
| Codex or Claude Code | Understand the project, select snippets, verify findings, implement and test the fix | Your host agent's own plan |
| Antigravity | Independently analyze the supplied snippets and report failure conditions | The relevant model groups on your Antigravity account |

Only requests delegated through `agy` use Antigravity quota. Planning, coordination, and processing the replies still use the host agent's own tokens. Savings depend on the task. You can also request a single review if only one model is available.

## Try it on macOS

Install [uv](https://docs.astral.sh/uv/), Python 3.12 via `uv python install 3.12`, and [Antigravity CLI](https://antigravity.google/docs/cli/headless/). Sign in with `agy`. For the reverse direction, sign in to Codex CLI using ChatGPT.

[Download the ZIP](https://github.com/ai-tools-share/antigravity-bridge-skill/archive/refs/heads/main.zip) and extract it, or clone the repository.

```sh
git clone https://github.com/ai-tools-share/antigravity-bridge-skill.git
cd antigravity-bridge-skill
```

Inspect `install.sh` and choose **one** command.

```sh
sh install.sh           # Codex
sh install.sh --all     # Codex plus Claude Code and Antigravity links
```

For Claude Code, choose `--all`. The installer copies the skill into `~/.agents/skills/antigravity-bridge` and refuses to overwrite existing installations. Start a new chat and try:

> Use $antigravity-bridge to check my Antigravity quota.

> Ask Neon and Opus to independently review this function. Send only the snippet below.

## CLI examples

Run from the repository root. The first two commands query account data. The last two submit prompts and may consume quota or credits.

```sh
uv run --no-project --python 3.12 scripts/bridge.py models
uv run --no-project --python 3.12 scripts/bridge.py usage
printf '%s\n' 'Explain a race condition.' | uv run --no-project --python 3.12 scripts/bridge.py review neon opus
printf '%s\n' 'Check this expression: 2+2=4' | uv run --no-project --python 3.12 scripts/bridge.py ask codex
```

## Optional quota-aware routing

Use `auto` **only if the same input may be sent to both Gemini and Claude through Antigravity**. For a single approved recipient, use `ask`. The following example submits synthetic text:

```sh
printf '%s\n' 'List two acceptance checks for an empty CSV export.' | uv run --no-project --python 3.12 scripts/bridge.py auto analysis --reserve 10 --deadline 100
```

Choose `simple`, `analysis`, `code`, `architecture`, or `review`. The bridge checks the available models and both quota windows before routing. It skips a pool with unknown quota or a balance at/below the reserve, and makes at most two inference requests under one deadline. Permission/policy refusals and unidentified errors stop routing. See [SKILL.md](SKILL.md) for priorities and budgets. Stdout contains the answer and metadata; save only the `record` if you need an audit trail. Exit code 2 with `handoff_needed` means control returns to the caller without launching Codex.

## Limits and privacy

- This independent skill delegates text using local CLIs. It does not transfer credits, export login tokens, or change the native model picker.
- Each recipient receives the supplied text. Only share authorized material. Remove secrets and sensitive data first. CLI sandbox and tool settings are safeguards, not a guarantee of isolation.
- Check plan limits, overage settings, and applicable provider terms before use. A successful reply does not independently verify billing or backend model identity.
- The model list intersects account availability with a fixed allowlist. CLI flags, quota fields, and supported models can change. macOS is the tested platform. Skill instructions and some messages are in Chinese.

## Development and removal

Run the offline checks with `uv run --no-project --python 3.12 -m unittest discover -s tests`. To uninstall, remove only the links created by the installer in `~/.claude/skills/` and `~/.gemini/config/skills/`, then remove the installed skill directory. Back up local edits first.

## License

[MIT](LICENSE)

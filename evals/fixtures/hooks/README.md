# Recorded hook payloads

Real PreToolUse/PostToolUse payloads, one shell call and one edit per agent, recorded on 2026-12-09 in a scratch
repository with hooks that wrote stdin to a file. Ids, paths and names are replaced by placeholders; everything else is
as recorded. `tests/engine/test_payloads.py` replays them through the adapters.

| Folder | Version | How |
|---|---|---|
| `claude-code/` | Claude Code 2.1.340 | `claude -p --settings <hooks> --permission-mode acceptEdits` |
| `codex/` | codex-cli 0.169.0 | `codex exec --trust --dangerously-bypass-hook-trust --sandbox workspace-write` |

Codex differs from Claude Code:
- shell calls arrive as `tool_name` `Bash` with `tool_input.command` as a string;
- edits arrive as `apply_patch` with the patch text in `tool_input.command`, and fire PreToolUse as well as PostToolUse;
- `tool_response` is a string, not an object;
- extra fields `turn_id` and `model`, no `prompt_id`, `scratchpad_dir` or `effort`;
- `permission_mode` is `bypassPermissions` under `--dangerously-bypass-hook-trust`;
- project hooks (`.codex/hooks.json`) load only in a trusted project (`codex exec --trust`).

To record again: point a PreToolUse and a PostToolUse hook with matcher `.*` at `cat > <dir>/<event>-$(date +%s%N).json`,
run one shell call and one edit, then replace ids, paths and names before committing (`scripts/check.py` refuses home
paths and project names).

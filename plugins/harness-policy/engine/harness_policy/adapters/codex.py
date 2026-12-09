"""Codex CLI hooks (PreToolUse, PostToolUse, SessionStart).

In: a JSON envelope on stdin like Claude Code's (``hook_event_name``, ``tool_name``, ``tool_input``,
``cwd``, ``session_id``; Codex adds ``turn_id`` and ``model``). Pinned by the recorded payloads in
``evals/fixtures/hooks/codex/`` (codex-cli 0.169.0): shell calls arrive as ``Bash`` with
``tool_input.command`` as a string; edits arrive as ``apply_patch`` with the patch text in
``tool_input.command``, whose ``*** Add/Update/Delete File:`` headers name the files, and fire
PreToolUse as well as PostToolUse. ``tool_response`` is a string. Older shapes are still read:
``shell``/``exec_command``/``local_shell`` with ``command``/``cmd`` as a string or an argv list
(``["bash", "-lc", script]`` is read as ``script``), and the patch under ``input``/``patch``.
Out: a refusal exits 2 with the reason on stderr. Codex hooks have no "ask", so ``ask`` is refused
too (fail closed); warnings go to stderr with exit 0.

Anything else is a ``PayloadError`` and is refused.
"""

from __future__ import annotations

import re
import shlex
from typing import Any

from harness_policy.adapters import Adapter, Output, _envelope, register
from harness_policy.model import Event, FileChange, PayloadError, Verdict

SHELL_TOOLS = ("shell", "exec_command", "local_shell", "Bash")
PATCH_TOOLS = ("apply_patch",)
_PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", re.M)
_SHELLS = ("bash", "sh", "zsh")


def _command(inp: dict[str, Any]) -> str:
    cmd = inp.get("command", inp.get("cmd"))
    if isinstance(cmd, str):
        return cmd
    if isinstance(cmd, list) and cmd and all(isinstance(p, str) for p in cmd):
        if len(cmd) == 3 and cmd[0].rsplit("/", 1)[-1] in _SHELLS and cmd[1] in ("-c", "-lc"):
            return cmd[2]
        return shlex.join(cmd)
    raise PayloadError("tool_input.command: expected a string or a list of strings")


def _patch_files(inp: dict[str, Any]) -> tuple[FileChange, ...]:
    patch = next((inp[k] for k in ("command", "input", "patch") if isinstance(inp.get(k), str)), None)
    if patch is None:
        raise PayloadError("tool_input.command: expected the patch text")
    paths = _PATCH_FILE.findall(patch)
    if not paths:
        raise PayloadError("apply_patch: no file headers in the patch")
    return tuple(FileChange(p.strip(), None, None) for p in paths)


@register
class CodexAdapter(Adapter):
    name = "codex"
    hooks = ("PreToolUse", "PostToolUse", "SessionStart")

    def parse(self, hook: str | None, args: list[str], stdin: str) -> Event:
        payload = _envelope.load(stdin)
        name = _envelope.hook_name(payload, hook, self.hooks)
        common: dict[str, Any] = {
            "tool": self.name,
            "hook": name,
            "cwd": _envelope.text(payload, "cwd", where="payload", required=False),
            "session": _envelope.text(payload, "session_id", where="payload", required=False),
            "raw": payload,
        }
        if name == "SessionStart":
            return Event(kind="session-start", **common)
        tool = _envelope.text(payload, "tool_name", where="payload")
        inp = _envelope.table(payload, "tool_input", where="payload")
        if tool in SHELL_TOOLS:
            if name != "PreToolUse":
                return Event(kind="other", tool_name=tool, **common)
            return Event(kind="bash", tool_name=tool, command=_command(inp), **common)
        if tool in PATCH_TOOLS:
            kind = "edit" if name == "PreToolUse" else "post-edit"
            return Event(kind=kind, tool_name=tool, files=_patch_files(inp), **common)
        return Event(kind="other", tool_name=tool, **common)

    def emit(self, verdict: Verdict, event: Event | None, hook: str | None) -> Output:
        if verdict.decision == "allow":
            return Output()
        if verdict.decision == "warn":
            return Output(0, "", verdict.text())
        return Output(2, "", verdict.text())

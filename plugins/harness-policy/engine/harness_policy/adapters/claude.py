"""Claude Code hooks (PreToolUse, PostToolUse, SessionStart).

In: the hook JSON on stdin (``hook_event_name``, ``tool_name``, ``tool_input``, ``cwd``, ``session_id``).
Out: exit 0 with a JSON answer. PreToolUse refusals use ``permissionDecision`` ``deny`` or ``ask``;
an allowed call prints nothing, so the user's own permission rules still apply (the engine never
answers ``allow``). PostToolUse findings use ``decision: block`` so the model sees them; warnings
use ``systemMessage``. SessionStart text goes into ``additionalContext``.
"""

from __future__ import annotations

import json
from typing import Any

from harness_policy.adapters import Adapter, Output, _envelope, register
from harness_policy.model import Event, FileChange, PayloadError, Verdict

EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def _files(tool: str, inp: dict[str, Any]) -> tuple[FileChange, ...]:
    where = "tool_input"
    if tool == "Write":
        return (
            FileChange(
                _envelope.text(inp, "file_path", where=where),
                None,
                _envelope.text(inp, "content", where=where),
            ),
        )
    if tool == "Edit":
        return (
            FileChange(
                _envelope.text(inp, "file_path", where=where),
                _envelope.text(inp, "old_string", where=where),
                _envelope.text(inp, "new_string", where=where),
            ),
        )
    if tool == "MultiEdit":
        path = _envelope.text(inp, "file_path", where=where)
        edits = inp.get("edits")
        if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
            raise PayloadError("tool_input.edits: expected a list of objects")
        return tuple(
            FileChange(
                path,
                _envelope.text(e, "old_string", where=f"{where}.edits[{i}]"),
                _envelope.text(e, "new_string", where=f"{where}.edits[{i}]"),
            )
            for i, e in enumerate(edits)
        )
    # NotebookEdit
    return (
        FileChange(
            _envelope.text(inp, "notebook_path", where=where),
            None,
            _envelope.text(inp, "new_source", where=where, required=False),
        ),
    )


@register
class ClaudeAdapter(Adapter):
    name = "claude"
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
        if tool == "Bash":
            if name != "PreToolUse":
                return Event(kind="other", tool_name=tool, **common)
            return Event(
                kind="bash",
                tool_name=tool,
                command=_envelope.text(inp, "command", where="tool_input"),
                **common,
            )
        if tool in EDIT_TOOLS:
            kind = "edit" if name == "PreToolUse" else "post-edit"
            return Event(kind=kind, tool_name=tool, files=_files(tool, inp), **common)
        return Event(kind="other", tool_name=tool, **common)

    def emit(self, verdict: Verdict, event: Event | None, hook: str | None) -> Output:
        name = event.hook if event else (hook or "PreToolUse")
        if verdict.decision == "allow":
            return Output()
        message = verdict.text()
        if verdict.decision == "warn":
            if name == "SessionStart":
                return _json({"hookSpecificOutput": {"hookEventName": name, "additionalContext": message}})
            return _json({"systemMessage": message})
        if name == "PreToolUse":
            return _json(
                {
                    "hookSpecificOutput": {
                        "hookEventName": name,
                        "permissionDecision": verdict.decision,  # deny or ask
                        "permissionDecisionReason": message,
                    }
                }
            )
        if name == "PostToolUse":
            return _json({"decision": "block", "reason": message})
        return _json({"hookSpecificOutput": {"hookEventName": name, "additionalContext": message}})


def _json(obj: dict[str, Any]) -> Output:
    return Output(0, json.dumps(obj, ensure_ascii=False))

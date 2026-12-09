"""Tool-neutral events and verdicts.

Adapters turn a tool's hook payload into an ``Event`` and a ``Verdict`` back into the tool's
protocol; rules see only ``Event`` and return ``Verdict``s.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Kind = Literal["bash", "edit", "post-edit", "session-start", "commit-msg", "pre-commit", "pre-push", "other"]
Decision = Literal["allow", "warn", "ask", "deny"]

# Most severe first; a combined verdict takes the most severe decision.
_ORDER: dict[str, int] = {"deny": 3, "ask": 2, "warn": 1, "allow": 0}


@dataclass(frozen=True)
class FileChange:
    """One file an edit touches. ``new_text`` is the full new content when the tool gives it."""

    path: str
    old_text: str | None = None
    new_text: str | None = None


@dataclass(frozen=True)
class Event:
    tool: str  # adapter name: claude, codex, git
    kind: Kind
    hook: str  # the tool's own event name, e.g. PreToolUse
    cwd: str = ""
    command: str = ""  # bash: the command line
    tool_name: str = ""  # the tool's own tool name, e.g. Bash, Edit, apply_patch
    files: tuple[FileChange, ...] = ()
    args: tuple[str, ...] = ()  # git hooks: their arguments
    stdin: str = ""  # git pre-push: the ref lines
    text: str = ""  # git commit-msg: the message
    session: str = ""
    raw: Any = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    rule: str  # rule id <group>.<name>
    message: str = ""
    suggest: str = ""
    combined: bool = False  # the message lists several verdicts, each with its own rule id

    def text(self) -> str:
        if self.combined:
            return self.message
        head = f"[{self.rule}] {self.message}".strip()
        return f"{head}\n  instead: {self.suggest}" if self.suggest else head


ALLOW = Verdict("allow", "engine.none")


def combine(verdicts: list[Verdict]) -> Verdict:
    """The most severe verdict; its message lists every verdict at that level and every warning."""
    if not verdicts:
        return ALLOW
    top = max(verdicts, key=lambda v: _ORDER[v.decision])
    if top.decision == "allow":
        return top
    shown = [v for v in verdicts if v.decision == top.decision or v.decision == "warn"]
    if len(shown) == 1:
        return top
    return Verdict(top.decision, top.rule, "\n".join(v.text() for v in shown), combined=True)


class PayloadError(ValueError):
    """A hook payload the adapter does not understand; the engine fails closed on it."""

"""Tool adapters: a tool's hook payload in, its hook protocol out.

An adapter is registered by name and enabled in configuration (``adapters.enabled``). Adding a tool
means adding a module here; the engine and the rules stay unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from harness_policy.model import Event, Verdict


@dataclass(frozen=True)
class Output:
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""


class Adapter:
    name: ClassVar[str]
    hooks: ClassVar[tuple[str, ...]]  # the tool's hook names this adapter understands

    def parse(self, hook: str | None, args: list[str], stdin: str) -> Event:
        """Normalise one hook call; raise ``PayloadError`` for anything not understood."""
        raise NotImplementedError

    def emit(self, verdict: Verdict, event: Event | None, hook: str | None) -> Output:
        """The tool's answer for a verdict. ``event`` is None when the payload could not be read."""
        raise NotImplementedError


_ADAPTERS: dict[str, type[Adapter]] = {}


def register(cls: type[Adapter]) -> type[Adapter]:
    if cls.name in _ADAPTERS:
        raise ValueError(f"adapter {cls.name} registered twice")
    _ADAPTERS[cls.name] = cls
    return cls


def get(name: str) -> Adapter:
    if name not in _ADAPTERS:
        raise KeyError(f"unknown adapter {name!r} (known: {', '.join(sorted(_ADAPTERS))})")
    return _ADAPTERS[name]()


def names() -> list[str]:
    return sorted(_ADAPTERS)


# Built-in adapters register themselves on import.
from harness_policy.adapters import claude, codex, git  # noqa: E402, F401

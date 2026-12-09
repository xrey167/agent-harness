"""Helpers for JSON hook payloads (Claude Code and Codex use the same envelope shape)."""

from __future__ import annotations

import json
from typing import Any

from harness_policy.model import PayloadError


def load(stdin: str) -> dict[str, Any]:
    try:
        payload = json.loads(stdin)
    except json.JSONDecodeError as exc:
        raise PayloadError(f"hook payload is not JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise PayloadError("hook payload is not a JSON object")
    return payload


def text(obj: dict[str, Any], key: str, *, where: str, required: bool = True) -> str:
    value = obj.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise PayloadError(f"{where}.{key}: expected a string")
    return value


def table(obj: dict[str, Any], key: str, *, where: str) -> dict[str, Any]:
    value = obj.get(key)
    if not isinstance(value, dict):
        raise PayloadError(f"{where}.{key}: expected an object")
    return value


def hook_name(payload: dict[str, Any], given: str | None, known: tuple[str, ...]) -> str:
    name = given or payload.get("hook_event_name")
    if not isinstance(name, str) or not name:
        raise PayloadError("hook_event_name missing")
    if given and payload.get("hook_event_name") not in (None, given):
        raise PayloadError(f"hook {given} called with a {payload.get('hook_event_name')} payload")
    if name not in known:
        raise PayloadError(f"unsupported hook {name!r} (known: {', '.join(known)})")
    return name

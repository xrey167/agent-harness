"""A small YAML-frontmatter reader for agent, rule and memory files (standard library only).

Reads what these files use: `key: value`, `key:` followed by `- item` lines, inline lists `[a, b]`, and one level
of nested mapping (`metadata:` with indented `key: value`). Anything else is reported, not guessed.
"""

from __future__ import annotations

import re

Value = str | list[str] | dict[str, str]
KEY = re.compile(r"^([A-Za-z_][\w-]*):(?:\s+(.*))?$")


class FrontmatterError(ValueError):
    pass


def _scalar(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    return raw


def split(text: str) -> tuple[dict[str, Value] | None, str]:
    """(frontmatter or None when the file has none, body). Raises FrontmatterError on a broken block."""
    if not text.startswith("---\n") and text.strip() != "---":
        return None, text
    end = text.find("\n---", 3)
    if end == -1:
        raise FrontmatterError("frontmatter is not closed with ---")
    block = text[4:end]
    body = text[end + 4 :].lstrip("\n")
    return parse(block), body


def parse(block: str) -> dict[str, Value]:
    data: dict[str, Value] = {}
    current: str | None = None
    for n, line in enumerate(block.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indented = line[0] in " \t"
        stripped = line.strip()
        if indented and current is not None:
            if stripped.startswith("- "):
                value = data.setdefault(current, [])
                if not isinstance(value, list):
                    raise FrontmatterError(f"line {n}: list item under {current!r}, which holds a mapping")
                value.append(_scalar(stripped[2:]))
                continue
            m = KEY.match(stripped)
            if m:
                value = data.setdefault(current, {})
                if not isinstance(value, dict):
                    raise FrontmatterError(f"line {n}: mapping entry under {current!r}, which holds a list")
                value[m.group(1)] = _scalar(m.group(2) or "")
                continue
            raise FrontmatterError(f"line {n}: cannot read {stripped!r}")
        m = KEY.match(line)
        if not m:
            raise FrontmatterError(f"line {n}: cannot read {line!r}")
        key, raw = m.group(1), (m.group(2) or "").strip()
        if key in data:
            raise FrontmatterError(f"line {n}: {key!r} given twice")
        if raw.startswith("[") and raw.endswith("]"):
            data[key] = [_scalar(x) for x in raw[1:-1].split(",") if x.strip()]
            current = None
        elif raw in ("", "|", ">"):
            current = key
        else:
            data[key] = _scalar(raw)
            current = None
    return data


def as_list(value: Value | None) -> list[str]:
    """A field that may be a list or a comma-separated string (tools, paths)."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        raise FrontmatterError("expected a list, got a mapping")
    return [v.strip() for v in value.split(",") if v.strip()]

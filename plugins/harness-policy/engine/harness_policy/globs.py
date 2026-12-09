"""Path globs as configured: ``*`` within one path part, ``**`` across parts, ``?`` one character,
``{a,b}`` one of the alternatives.

Paths are matched relative to the project root with ``/`` separators. A glob without ``/`` matches
the file name at any depth (``*.py``), as in gitignore.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=512)
def compile_glob(glob: str) -> re.Pattern[str]:
    anchored = "/" in glob.rstrip("/")
    pattern = glob.lstrip("/")
    out = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "{" and "}" in pattern[i:]:
            end = pattern.index("}", i)
            out.append("(?:" + "|".join(re.escape(x) for x in pattern[i + 1 : end].split(",")) + ")")
            i = end + 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    body = "".join(out)
    return re.compile(f"^{body}$" if anchored else f"^(?:.*/)?{body}$")


def matches(rel_path: str, glob: str) -> bool:
    return bool(compile_glob(glob).match(rel_path))


def relative(path: str, root: Path, cwd: str = "") -> str | None:
    """``path`` relative to ``root`` (``/``-separated), or None when it lies outside the root."""
    p = Path(path)
    if not p.is_absolute():
        p = Path(cwd or root) / p
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None

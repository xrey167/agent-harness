"""Content of the staged change (design D6).

``pre-commit`` (no message yet): code map for structural paths (``commit.codemap``, a warning: the merge
gate requires it per PR), debug leftovers
(``commit.debug_leftovers``), one OpenSpec change per commit (``commit.atomic``), layer span
(``commit.layer_span``, a warning).

``commit-msg`` (needs the commit type, the index is still staged): tests with code (``commit.tests``)
and the changelog entry (``commit.changelog``).

The staged change is ``git diff --cached`` against ``HEAD`` in the index git hands the hook
(``GIT_INDEX_FILE`` for ``git commit -a`` and ``git commit <paths>``). An amended commit is checked
for what the amend adds, not for the whole commit.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from harness_policy.checks.commit import _git_made, _type, parse
from harness_policy.config import Config
from harness_policy.globs import matches
from harness_policy.model import Event, Verdict
from harness_policy.rules import rule

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(?P<start>\d+)(?:,\d+)? @@")
_ARCHIVED = re.compile(r"^\d{4}-\d{2}-\d{2}-(?P<id>.+)$")
_LIST_LIMIT = 5


@dataclass
class Staged:
    status: list[tuple[str, str, str]] = field(default_factory=list)  # (A/M/D/R…, path, old path)
    added: dict[str, list[tuple[int, str]]] = field(default_factory=dict)  # path -> (line number, text)

    @property
    def paths(self) -> list[str]:
        out = []
        for _, path, old in self.status:
            out.append(path)
            if old:
                out.append(old)
        return out

    def structural(self) -> list[str]:
        """Paths added, deleted or moved (both ends of a move)."""
        out = []
        for code, path, old in self.status:
            if code[0] in "ADR":
                out.extend(p for p in (old, path) if p)
        return out


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60, check=False)
    return out.stdout if out.returncode == 0 else ""


def staged(root: Path) -> Staged:
    against = "HEAD" if _git(root, "rev-parse", "--verify", "-q", "HEAD").strip() else _empty_tree(root)
    result = Staged()
    for line in _git(root, "diff", "--cached", "--name-status", "-M", "--no-color", against).splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            result.status.append((parts[0], parts[2], parts[1]))
        elif len(parts) == 2:
            result.status.append((parts[0], parts[1], ""))
    path = ""
    number = 0
    for line in _git(root, "diff", "--cached", "-U0", "--no-color", "--no-ext-diff", against).splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else ""
        elif hunk := _HUNK.match(line):
            number = int(hunk["start"])
        elif line.startswith("+") and path:
            result.added.setdefault(path, []).append((number, line[1:]))
            number += 1
    return result


def _empty_tree(root: Path) -> str:
    return _git(root, "hash-object", "-t", "tree", "/dev/null").strip()


def _any(path: str, globs: list[str]) -> bool:
    return any(matches(path, g) for g in globs)


def _listed(items: list[str]) -> str:
    shown = ", ".join(items[:_LIST_LIMIT])
    return shown + (f" and {len(items) - _LIST_LIMIT} more" if len(items) > _LIST_LIMIT else "")


# ---------------------------------------------------------------- pre-commit


@rule("commit.codemap", ["pre-commit"])
def codemap(config: Config, event: Event) -> Verdict | None:
    target = str(config.get("docs.codemap") or "")
    globs = list(config.get("docs.structural_globs"))
    if not target or not globs:
        return None
    change = staged(config.root)
    moved = sorted({p for p in change.structural() if _any(p, globs)})
    if not moved or target in change.paths:
        return None
    # A warning here: the code map may follow in the same PR; the merge gate refuses a PR without it.
    return Verdict(
        "warn",
        "commit.codemap",
        f"{_listed(moved)} added, moved or removed, but {target} is not in the commit",
        f"update {target} in this commit or before the PR merges",
    )


@rule("commit.debug_leftovers", ["pre-commit"])
def debug_leftovers(config: Config, event: Event) -> Verdict | None:
    table = dict(config.get("commit.debug_patterns"))
    if not table:
        return None
    tests = list(config.get("commit.test_globs"))
    found = []
    for path, lines in staged(config.root).added.items():
        if _any(path, tests):
            continue
        patterns = [re.compile(p) for glob, ps in table.items() if matches(path, glob) for p in ps]
        found.extend(f"{path}:{n}" for n, text in lines if any(p.search(text) for p in patterns))
    if not found:
        return None
    return Verdict(
        "deny", "commit.debug_leftovers", f"debug leftover at {_listed(found)}", "remove it before committing"
    )


def _change_id(path: str, changes_dir: str) -> str | None:
    prefix = changes_dir.rstrip("/") + "/"
    if not path.startswith(prefix):
        return None
    parts = path[len(prefix) :].split("/")
    if parts[0] == "archive":
        if len(parts) < 3:  # a file directly in archive/
            return None
        archived = _ARCHIVED.match(parts[1])
        return archived["id"] if archived else parts[1]
    return parts[0] if len(parts) > 1 else None


@rule("commit.atomic", ["pre-commit"])
def atomic(config: Config, event: Event) -> Verdict | None:
    changes_dir = f"{config.get('openspec.dir')}/changes"
    ids = sorted({i for p in staged(config.root).paths if (i := _change_id(p, changes_dir))})
    if len(ids) <= 1:
        return None
    return Verdict(
        "deny",
        "commit.atomic",
        f"the commit touches {len(ids)} OpenSpec changes: {', '.join(ids)}",
        "commit each change on its own",
    )


@rule("commit.layer_span", ["pre-commit"])
def layer_span(config: Config, event: Event) -> Verdict | None:
    layers = dict(config.get("layers.globs"))
    limit = int(config.get("layers.warn_span_over"))
    if not layers:
        return None
    paths = staged(config.root).paths
    touched = sorted(name for name, globs in layers.items() if any(_any(p, list(globs)) for p in paths))
    if len(touched) <= limit:
        return None
    return Verdict(
        "warn",
        "commit.layer_span",
        f"the commit spans {len(touched)} layers ({', '.join(touched)}), more than {limit}",
        "split it by layer where the parts stand on their own",
    )


# ---------------------------------------------------------------- commit-msg


def _commit_type(event: Event) -> str | None:
    msg = parse(event.text)
    if _git_made(msg.subject):
        return None
    return _type(msg)


@rule("commit.tests", ["commit-msg"])
def tests(config: Config, event: Event) -> Verdict | None:
    kind = _commit_type(event)
    code_globs = list(config.get("commit.code_globs"))
    if kind not in config.get("commit.test_types") or not code_globs:
        return None
    test_globs = list(config.get("commit.test_globs"))
    paths = [p for code, p, _ in staged(config.root).status if code[0] != "D"]
    code = [p for p in paths if _any(p, code_globs) and not _any(p, test_globs)]
    if not code or any(_any(p, test_globs) for p in paths):
        return None
    trailer = str(config.get("commit.test_trailer"))
    for value in parse(event.text).values(trailer):
        for token in re.split(r"[\s,;:()`'\"]+", value):
            if token and _any(token, test_globs) and (config.root / token).is_file():
                return None
    return Verdict(
        "deny",
        "commit.tests",
        f"a {kind} commit changes code ({_listed(code)}) but no test, and its {trailer}: trailer names no "
        "existing test file",
        f"add or change a test, or name the existing test that covers it in {trailer}:",
    )


@rule("commit.changelog", ["commit-msg"])
def changelog(config: Config, event: Event) -> Verdict | None:
    kind = _commit_type(event)
    target = str(config.get("docs.changelog") or "")
    if not target or kind not in config.get("docs.changelog_types"):
        return None
    paths = staged(config.root).paths
    if target in paths:
        return None
    if not (config.root / target).exists():  # a project without a changelog
        return None
    return Verdict(
        "deny",
        "commit.changelog",
        f"a {kind} commit needs an entry in {target}",
        f"add it under the unreleased section of {target}",
    )

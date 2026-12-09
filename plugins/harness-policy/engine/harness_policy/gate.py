"""The configured check and its marker (design D5).

A green run of ``gates.check`` or ``gates.check_changed`` through ``run`` writes
``<git-dir>/<gates.marker_name>`` with the head SHA, its tree hash, the command and the time. The
marker counts only while the head is that SHA and no tracked file differs from it. Each worktree
has its own git dir, so a marker never leaks into another worktree.

``gates.heavy_guard`` wraps the command: with ``{command}`` in it, the command is put there;
otherwise it is appended after a space.
"""

from __future__ import annotations

import io
import json
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from harness_policy.config import Config


class GateError(Exception):
    """No check configured, or not inside a git work tree."""


@dataclass(frozen=True)
class Head:
    sha: str
    tree: str
    clean: bool


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=30, check=False)
    if out.returncode != 0:
        raise GateError(f"git {' '.join(args)} failed: {out.stderr.strip() or out.returncode}")
    return out.stdout.strip()


def head(root: Path) -> Head:
    sha = _git(root, "rev-parse", "HEAD")
    tree = _git(root, "rev-parse", "HEAD^{tree}")
    dirty = _git(root, "status", "--porcelain", "--untracked-files=no")
    return Head(sha, tree, not dirty)


def marker_path(config: Config) -> Path:
    git_dir = Path(_git(config.root, "rev-parse", "--absolute-git-dir"))
    return git_dir / str(config.get("gates.marker_name"))


def read_marker(config: Config) -> dict[str, str] | None:
    try:
        data = json.loads(marker_path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError, GateError):
        return None
    return data if isinstance(data, dict) else None


def marker_counts_for(config: Config, sha: str) -> bool:
    """True when a marker exists for ``sha``, ``sha`` is the head and no tracked file is changed."""
    return counts_at(config.root, str(config.get("gates.marker_name")), sha)


def counts_at(worktree: Path, marker_name: str, sha: str) -> bool:
    """``marker_counts_for`` for any worktree of the repository."""
    try:
        data = json.loads((Path(_git(worktree, "rev-parse", "--absolute-git-dir")) / marker_name).read_text())
        now = head(worktree)
    except (OSError, ValueError, GateError):
        return False
    if not isinstance(data, dict) or data.get("sha") != sha:
        return False
    return now.sha == sha and now.clean and data.get("tree") == now.tree


def worktrees(root: Path) -> dict[str, Path]:
    """Head SHA -> worktree path of every worktree of the repository."""
    out: dict[str, Path] = {}
    path: Path | None = None
    for line in _git(root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :])
        elif line.startswith("HEAD ") and path is not None:
            out[line[len("HEAD ") :]] = path
    return out


def command(config: Config, *, full: bool = False) -> str:
    """The check command wrapped in ``gates.heavy_guard``; ``full`` prefers ``gates.check``."""
    keys = ("gates.check", "gates.check_changed") if full else ("gates.check_changed", "gates.check")
    cmd = next((str(config.get(k)) for k in keys if config.get(k)), "")
    if not cmd:
        raise GateError("no check configured (gates.check_changed or gates.check)")
    guard = str(config.get("gates.heavy_guard") or "")
    if not guard:
        return cmd
    return guard.replace("{command}", cmd) if "{command}" in guard else f"{guard} {cmd}"


def run(config: Config, *, full: bool = False, out: IO[str] | None = None) -> tuple[int, str]:
    """Run the check at the project root; write the marker when it passes on a clean head.

    Returns the exit status and the command run. The command's output goes to ``out`` (stderr by
    default: inside a git hook, stdout is not the user's terminal for every client)."""
    cmd = command(config, full=full)
    before = head(config.root)
    stream = out if out is not None else sys.stderr
    env = {**os.environ, **config.env}
    try:  # stream to a real file descriptor; capture and copy when there is none (tests)
        fd = stream.fileno()
    except (AttributeError, OSError, io.UnsupportedOperation):
        fd = None
    proc = subprocess.run(
        ["bash", "-c", cmd],
        cwd=config.root,
        env=env,
        stdout=fd if fd is not None else subprocess.PIPE,
        stderr=fd if fd is not None else subprocess.STDOUT,
        text=True,
        check=False,
    )
    if proc.stdout:
        stream.write(proc.stdout)
        stream.flush()
    after = head(config.root)
    if proc.returncode == 0 and before == after and after.clean:
        marker_path(config).write_text(
            json.dumps(
                {
                    "sha": after.sha,
                    "tree": after.tree,
                    "command": cmd,
                    "at": datetime.now(UTC).isoformat(timespec="seconds"),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return proc.returncode, cmd


def describe(config: Config) -> str:
    """One line on the marker for the current head (``gate status``)."""
    marker = read_marker(config)
    now = head(config.root)
    if marker is None:
        return f"no check marker; run `harness-policy gate run` ({shlex.quote(command(config))})"
    if marker.get("sha") != now.sha:
        return f"marker is for {str(marker.get('sha'))[:12]}, head is {now.sha[:12]}"
    if not now.clean:
        return f"marker is for {now.sha[:12]}, but tracked files changed since"
    return f"green for {now.sha[:12]} ({marker.get('command')}, {marker.get('at')})"

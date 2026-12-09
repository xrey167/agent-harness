#!/usr/bin/env python3
"""The gate of this repository: every step must pass before a push, a merge and a release.

    uv run python scripts/check.py           # all steps
    uv run python scripts/check.py --fast    # without the steps that start Claude Code

Steps that need a tool which is not installed (Claude Code for plugin validation and mod tests)
are reported as skipped, never as passed; CI runs without them, a release runs with them.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine" / "bin" / "harness-policy"
SCAFFOLD = ROOT / "tools" / "harness-scaffold" / "bin" / "harness-scaffold"
NEUTRAL = ROOT / "scripts" / "neutrality.toml"

Result = tuple[str, str]  # (status, detail): ok | fail | skip


def run(argv: list[str]) -> Result:
    out = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=False)
    if out.returncode == 0:
        return "ok", ""
    return "fail", (out.stdout + out.stderr).strip()[-4000:]


def tracked() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True)
    return [ROOT / p for p in out.stdout.split("\0") if p]


def scan(patterns: dict[str, str], allow: dict[str, list[str]]) -> Result:
    """Each pattern must not occur in a tracked text file, apart from the listed files."""
    hits = []
    compiled = {name: re.compile(rx) for name, rx in patterns.items()}
    for path in tracked():
        rel = path.relative_to(ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for name, rx in compiled.items():
            if rel in allow.get(name, []):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{rel}:{n}: {name}")
    return ("fail", "\n".join(hits)) if hits else ("ok", "")


def neutrality() -> Result:
    cfg = tomllib.loads(NEUTRAL.read_text(encoding="utf-8"))
    return scan(cfg["project"], cfg.get("allow", {}))


def secrets() -> Result:
    cfg = tomllib.loads(NEUTRAL.read_text(encoding="utf-8"))
    return scan(cfg["secrets"], cfg.get("allow", {}))


def claude(argv: list[str]) -> Callable[[], Result]:
    def step() -> Result:
        if shutil.which("claude") is None:
            return "skip", "claude not installed"
        return run(["claude", *argv])

    return step


def plugin_validate() -> Result:
    if shutil.which("claude") is None:
        return "skip", "claude not installed"
    plugins = sorted(str(p.parent.parent.relative_to(ROOT)) for p in ROOT.glob("*/*/.claude-plugin/plugin.json"))
    for target in [".", *plugins]:
        argv = ["claude", "plugin", "validate", target]
        out = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=False)
        if out.returncode != 0:
            return "fail", f"{target}:\n{out.stdout[-2000:]}"
    return "ok", ""


def mod_tests() -> Result:
    if shutil.which("claude") is None:
        return "skip", "claude not installed"
    for mod in sorted(p for p in (ROOT / "mods").iterdir() if (p / "tests").is_dir()):
        status, detail = run(["claude", "plugin", "test", str(mod.relative_to(ROOT))])
        if status != "ok":
            return status, f"{mod.name}:\n{detail}"
    return "ok", ""


def openspec_validate() -> Result:
    if shutil.which("openspec") is None:
        return "skip", "openspec not installed"
    return run(["openspec", "validate", "--all", "--strict", "--no-interactive"])


def oldest_python() -> Result:
    """The engine promises Python 3.11: compile it with 3.11 (f-string rules changed in 3.12)."""
    if shutil.which("uv") is None:
        return "skip", "uv not installed"
    return run(
        ["uv", "run", "--no-project", "--python", "3.11", "python", "-m", "compileall", "-q", "engine", "scripts"]
    )


def steps(fast: bool) -> list[tuple[str, Callable[[], Result]]]:
    py = sys.executable
    out: list[tuple[str, Callable[[], Result]]] = [
        ("build is current", lambda: run([py, "scripts/build.py", "--check"])),
        ("ruff check", lambda: run([py, "-m", "ruff", "check", "."])),
        ("ruff format", lambda: run([py, "-m", "ruff", "format", "--check", "."])),
        ("pyright", lambda: run([py, "-m", "pyright"])),
        ("python 3.11 syntax", oldest_python),
        ("own policy config", lambda: run([py, str(ENGINE), "config", "check"])),
        ("pytest", lambda: run([py, "-m", "pytest", "-q"])),
        ("instruction files", lambda: run([py, str(SCAFFOLD), "check", "--strict"])),
        ("openspec validate", openspec_validate),
        ("neutrality", neutrality),
        ("secrets", secrets),
    ]
    if not fast:
        out += [("plugin validate", plugin_validate), ("mod tests", mod_tests)]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--fast", action="store_true", help="skip the steps that start Claude Code")
    args = parser.parse_args()
    failed = 0
    for name, step in steps(args.fast):
        status, detail = step()
        print(f"{status:>4}  {name}" + (f"  ({detail})" if status == "skip" else ""), flush=True)
        if status == "fail":
            failed += 1
            print("      " + detail.replace("\n", "\n      "), flush=True)
    print("check: " + ("green" if not failed else f"{failed} step(s) failed"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

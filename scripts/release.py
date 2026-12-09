#!/usr/bin/env python3
"""Release one bundle: check, test the install, tag `<bundle>/v<version>`, publish.

    uv run python scripts/release.py harness-policy            # dry run: every check, no tag
    uv run python scripts/release.py harness-policy --tag      # + annotated tag (local)
    uv run python scripts/release.py harness-policy --publish  # + push the tag, GitHub release

A release is cut from a clean `main` that matches `origin/main`, after the whole gate
(scripts/check.py, Claude Code steps included) and an install test of the engine package in a
fresh environment. A tag that exists already is never moved: bump the version instead.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build import engine_version, load_bundles  # noqa: E402


class ReleaseError(Exception):
    pass


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise ReleaseError(f"git {' '.join(args)}: {out.stderr.strip()}")
    return out.stdout.strip()


def step(name: str, argv: list[str], cwd: Path = ROOT) -> str:
    print(f"... {name}", flush=True)
    out = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise ReleaseError(f"{name} failed:\n{(out.stdout + out.stderr).strip()[-3000:]}")
    return out.stdout.strip()


def bundle_version(name: str) -> tuple[dict, str]:
    bundles = {b["name"]: b for b in load_bundles()}
    if name not in bundles:
        raise ReleaseError(f"unknown bundle {name!r} (known: {', '.join(sorted(bundles))})")
    bundle = bundles[name]
    if bundle.get("source"):
        manifest = json.loads((ROOT / bundle["source"] / ".claude-plugin" / "plugin.json").read_text())
        return bundle, manifest["version"]
    return bundle, bundle.get("version") or engine_version()


def preflight(branch: str) -> str:
    if git("status", "--porcelain"):
        raise ReleaseError("working tree is not clean")
    current = git("branch", "--show-current")
    if current != branch:
        raise ReleaseError(f"releases are cut from {branch}, not {current or 'a detached HEAD'}")
    git("fetch", "-q", "origin", branch)
    head, remote = git("rev-parse", "HEAD"), git("rev-parse", f"origin/{branch}")
    if head != remote:
        raise ReleaseError(f"{branch} is not origin/{branch}: pull or push first")
    return head


def install_test(version: str) -> None:
    """Build the engine package and install it into a fresh environment, as a project would."""
    with tempfile.TemporaryDirectory(prefix="ah-release-") as tmp:
        dist = Path(tmp) / "dist"
        step("build engine package", ["uv", "build", "--quiet", "--out-dir", str(dist), str(ROOT / "engine")])
        wheels = sorted(dist.glob("*.whl"))
        if len(wheels) != 1:
            raise ReleaseError(f"expected one wheel, got {[w.name for w in wheels]}")
        venv = Path(tmp) / "venv"
        step("fresh environment", ["uv", "venv", "--quiet", "--python", "3.11", str(venv)])
        step(
            "install wheel",
            ["uv", "pip", "install", "--quiet", "--python", str(venv / "bin" / "python"), str(wheels[0])],
        )
        got = step("installed --version", [str(venv / "bin" / "harness-policy"), "--version"])
        if got != f"harness-policy {version}":
            raise ReleaseError(f"installed engine says {got!r}, expected version {version}")
        project = Path(tmp) / "project"
        project.mkdir()
        (project / "harness.toml").write_text('[project]\nname = "release-test"\n', encoding="utf-8")
        step(
            "installed config check", [str(venv / "bin" / "harness-policy"), "--root", str(project), "config", "check"]
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("bundle")
    parser.add_argument("--tag", action="store_true", help="create the annotated tag")
    parser.add_argument("--publish", action="store_true", help="push the tag and create the GitHub release")
    parser.add_argument("--branch", default="main")
    args = parser.parse_args()
    args.tag = args.tag or args.publish

    try:
        bundle, version = bundle_version(args.bundle)
        tag = f"{args.bundle}/v{version}"
        if git("tag", "-l", tag):
            raise ReleaseError(f"tag {tag} exists already; bump the version")
        head = preflight(args.branch)
        if shutil.which("claude") is None:
            raise ReleaseError("a release runs the whole gate, which needs Claude Code (claude) on PATH")
        step("whole gate", [sys.executable, "scripts/check.py"])
        if bundle.get("engine"):
            install_test(version)
        if not args.tag:
            print(f"dry run ok: would tag {tag} at {head[:12]}")
            return 0
        git("tag", "-a", tag, "-m", f"{args.bundle} {version}")
        print(f"tagged {tag} at {head[:12]}")
        if args.publish:
            git("push", "origin", f"refs/tags/{tag}")
            notes = f'{args.bundle} {version}\n\nInstall the engine:\n\n```sh\nuv tool install "git+https://github.com/xrey167/agent-harness@{tag}#subdirectory=engine"\n```\n'
            step(
                "GitHub release",
                [
                    "gh",
                    "release",
                    "create",
                    tag,
                    "--title",
                    f"{args.bundle} {version}",
                    "--notes",
                    notes,
                    "--verify-tag",
                ],
            )
            print(f"published {tag}")
    except ReleaseError as err:
        print(f"release: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

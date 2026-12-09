"""End to end (task 4.6): a throwaway clone of a bare remote with the engine's git hooks installed, an agent
session in the environment, then commit, push and merge, each hook in its order."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "engine" / "bin" / "harness-policy"
FAKE_GH = Path(__file__).resolve().parents[1] / "engine" / "fixtures" / "fake-gh"
CONFIG = """
[project]
name = "Demo"
repo = "demo/demo"
[adapters]
enabled = ["git"]
[roles]
extra = ["builder"]
[commit]
required_trailers = ["Test"]
code_globs = ["src/**"]
[commit.debug_patterns]
"*.py" = ['^\\s*breakpoint\\(\\)']
[docs]
changelog = "CHANGELOG.md"
[gates]
check_changed = 'echo run >> "$E2E_RUNS"'
"""
HOOKS = {"pre-commit": "", "commit-msg": ' "$1"', "pre-push": ' "$@"'}


def run(cwd: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, env=env, check=False)


def test_agent_commit_push_and_merge_through_every_hook(tmp_path: Path) -> None:
    remote, clone = tmp_path / "remote.git", tmp_path / "clone"
    (tmp_path / "gh").mkdir()
    env = {
        "PATH": f"{FAKE_GH}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "HOME": str(tmp_path / "home"),
        "GIT_AUTHOR_NAME": "agent",
        "GIT_AUTHOR_EMAIL": "agent@example.invalid",
        "GIT_COMMITTER_NAME": "agent",
        "GIT_COMMITTER_EMAIL": "agent@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "E2E_RUNS": str(tmp_path / "runs"),
        "FAKE_GH_DIR": str(tmp_path / "gh"),
    }

    def git(*args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        done = run(clone, "git", *args, env=env)
        assert (done.returncode == 0) == ok, (args, done.stdout, done.stderr)
        return done

    assert run(tmp_path, "git", "init", "-q", "--bare", "-b", "main", str(remote), env=env).returncode == 0
    assert run(tmp_path, "git", "clone", "-q", str(remote), str(clone), env=env).returncode == 0
    (clone / "harness.toml").write_text(CONFIG, encoding="utf-8")
    (clone / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "chore: start\n\nTest: none (setup)")  # no hooks yet, no agent
    git("push", "-q", "origin", "main")

    for name, args in HOOKS.items():
        hook = clone / ".git" / "hooks" / name
        hook.write_text(f'#!/bin/sh\nexec "{BIN}" --root "{clone}" hook git {name}{args}\n', encoding="utf-8")
        hook.chmod(0o755)
    env |= {"CLAUDECODE": "1", "HARNESS_AGENT_ROLE": "builder"}
    git("checkout", "-q", "-b", "feat-x")

    # pre-commit refuses a debug leftover
    (clone / "src").mkdir()
    (clone / "src" / "x.py").write_text("x = 1\nbreakpoint()\n", encoding="utf-8")
    (clone / "tests").mkdir()
    (clone / "tests" / "test_x.py").write_text("def test_x(): pass\n", encoding="utf-8")
    git("add", ".")
    assert "src/x.py:2" in git("commit", "-q", "-m", "feat: x", ok=False).stderr

    # commit-msg refuses a missing agent trailer, then the changelog, then takes the full commit
    (clone / "src" / "x.py").write_text("x = 1\n", encoding="utf-8")
    git("add", ".")
    message = "feat: add x\n\nTest: tests/test_x.py\n"
    assert "commit.agent_identity" in git("commit", "-q", "-m", message, ok=False).stderr
    message += "Agent: builder (tool)\n"
    assert "CHANGELOG.md" in git("commit", "-q", "-m", message, ok=False).stderr
    (clone / "CHANGELOG.md").write_text("# Changelog\n\n- x\n", encoding="utf-8")
    git("add", "CHANGELOG.md")
    git("commit", "-q", "-m", message)

    # pre-push runs the check once and writes the marker; a pushed, checked head is not checked again
    git("push", "-q", "-u", "origin", "feat-x")
    runs = tmp_path / "runs"
    assert runs.read_text().count("run") == 1
    head = git("rev-parse", "HEAD").stdout.strip()
    assert run(clone, str(BIN), "gate", "status", env=env).returncode == 0
    git("push", "-q", "origin", "feat-x:feat-x-copy")
    assert runs.read_text().count("run") == 1

    # pr-merge checks the pushed head and merges it at that SHA
    (tmp_path / "gh" / "responses.json").write_text(
        json.dumps(
            {
                "GET repos/demo/demo/pulls/1": {
                    "number": 1,
                    "draft": False,
                    "mergeable": True,
                    "head": {"ref": "feat-x", "sha": head},
                    "base": {"ref": "main"},
                    "body": "Adds x.",
                },
                "PUT repos/demo/demo/pulls/1/merge": {"merged": True, "sha": "a" * 40},
                "GET repos/demo/demo/pulls?state=open": [],
                "DELETE repos/demo/demo/git/refs/heads/feat-x": {},
            }
        ),
        encoding="utf-8",
    )
    done = run(clone, str(BIN), "--root", str(clone), "pr-merge", "1", env=env)
    assert done.returncode == 0, done.stderr
    assert "merged #1" in done.stdout and "deleted branch feat-x" in done.stdout
    assert f"sha={head}" in (tmp_path / "gh" / "calls.log").read_text()

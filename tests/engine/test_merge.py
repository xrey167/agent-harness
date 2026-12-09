"""The merge gate `pr-merge` (task 4.5): a clone of a bare remote, a PR branch in its own worktree, a
recorded fake `gh` for the tracker."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from harness_policy import gate, merge
from harness_policy.config import load

FAKE_GH = Path(__file__).parent / "fixtures" / "fake-gh"
BIN = Path(__file__).resolve().parents[2] / "engine" / "bin" / "harness-policy"
CONFIG = """
[project]
name = "Demo"
repo = "demo/demo"
[adapters]
enabled = ["git"]
[commit]
required_trailers = []
[identity]
forbidden_attribution = ['(?i)generated with vendorbot']
[docs]
codemap = "MAP.md"
structural_globs = ["src/*"]
[gates]
check_changed = "true"
"""
GOOD = "feat: add {name}\n\nWhy.\n\nAgent: builder (tool)\n"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


class World:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.remote = tmp / "remote.git"
        self.clone = tmp / "clone"
        self.wt = tmp / "wt5"
        git(tmp, "init", "-q", "--bare", "-b", "main", str(self.remote))
        git(tmp, "clone", "-q", str(self.remote), str(self.clone))
        (self.clone / "harness.toml").write_text(CONFIG, encoding="utf-8")
        (self.clone / "MAP.md").write_text("map\n", encoding="utf-8")
        git(self.clone, "add", ".")
        git(self.clone, "commit", "-q", "-m", "init")
        git(self.clone, "push", "-q", "origin", "main")
        git(self.clone, "worktree", "add", "-q", "-b", "b5", str(self.wt))
        (tmp / "gh").mkdir()
        self.body = "Adds x.\n\nCloses #12\n"

    def env(self, **extra: str) -> dict[str, str]:
        return {
            "HOME": str(self.tmp / "home"),
            "PATH": f"{FAKE_GH}{os.pathsep}/usr/bin{os.pathsep}/bin",
            "FAKE_GH_DIR": str(self.tmp / "gh"),
            **extra,
        }

    def commit(self, name: str, message: str = GOOD, where: Path | None = None) -> str:
        root = where or self.wt
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(name, encoding="utf-8")
        git(root, "add", name)
        git(root, "commit", "-q", "-m", message.format(name=name))
        return git(root, "rev-parse", "HEAD")

    def push_and_check(self) -> str:
        git(self.wt, "push", "-q", "origin", "b5")
        gate.run(load(self.wt, env=self.env()), out=io.StringIO())
        return git(self.wt, "rev-parse", "HEAD")

    def answers(self, sha: str, *, draft: bool = False, mergeable: bool | None = True, base: str = "main") -> None:
        pr5 = {
            "number": 5,
            "draft": draft,
            "mergeable": mergeable,
            "head": {"ref": "b5", "sha": sha},
            "base": {"ref": base},
            "body": self.body,
        }
        child = {
            "number": 6,
            "title": "child",
            "head": {"ref": "b6", "sha": "6" * 40},
            "base": {"ref": "b5"},
            "labels": [],
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-01T00:00:00Z",
        }
        data = {
            "GET repos/demo/demo/pulls/5": pr5,
            "PUT repos/demo/demo/pulls/5/merge": {"merged": True, "sha": "m" * 40},
            "GET repos/demo/demo/pulls?state=open": [child],
            "PATCH repos/demo/demo/pulls/6": {},
            "GET repos/demo/demo/pulls/6": {**child, "base": {"ref": "main"}},
            "DELETE repos/demo/demo/git/refs/heads/b5": {},
            "POST repos/demo/demo/issues/12/comments": {},
        }
        (self.tmp / "gh" / "responses.json").write_text(json.dumps(data), encoding="utf-8")

    def calls(self) -> list[list[str]]:
        log = self.tmp / "gh" / "calls.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def config(self, **extra: str):
        return load(self.clone, env=self.env(**extra))


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def refused(world: World, **extra: str) -> str:
    with pytest.raises(merge.Refused) as info:
        merge.merge(world.config(**extra), 5)
    return "\n".join(info.value.reasons)


def test_green_pr_is_merged_and_cleaned_up_after(world: World) -> None:
    world.commit("x.txt")
    sha = world.push_and_check()
    world.answers(sha)
    report = merge.merge(world.config(HARNESS_AGENT_ROLE="builder"), 5)
    assert report.merged
    calls = world.calls()
    assert [
        "api",
        "-X",
        "PUT",
        "repos/demo/demo/pulls/5/merge",
        "-f",
        "merge_method=merge",
        "-f",
        f"sha={sha}",
    ] in calls
    assert ["api", "-X", "PATCH", "repos/demo/demo/pulls/6", "-f", "base=main"] in calls
    assert ["api", "-X", "DELETE", "repos/demo/demo/git/refs/heads/b5"] in calls
    assert any(c[:4] == ["api", "-X", "POST", "repos/demo/demo/issues/12/comments"] for c in calls)
    notes = "\n".join(report.notes)
    assert "retargeted #6 to main" in notes and f"removed worktree {world.wt}" in notes
    assert not world.wt.exists()


def test_dry_run_checks_without_merging(world: World) -> None:
    world.commit("x.txt")
    world.answers(world.push_and_check())
    report = merge.merge(world.config(), 5, dry_run=True)
    assert not report.merged and "dry run" in report.notes[0]
    assert not any("PUT" in c for c in world.calls())


def test_stale_base_is_refused_with_a_rebase(world: World) -> None:
    world.commit("x.txt")
    sha = world.push_and_check()
    world.commit("y.txt", "docs: y\n", where=world.clone)
    git(world.clone, "push", "-q", "origin", "main")
    world.answers(sha)
    assert "not rebased on origin/main; rebase" in refused(world)


def test_missing_marker_draft_conflicts_and_base_are_named(world: World) -> None:
    world.commit("x.txt")
    git(world.wt, "push", "-q", "origin", "b5")
    world.answers(git(world.wt, "rev-parse", "HEAD"), draft=True, mergeable=False, base="b4")
    reasons = refused(world)
    for needle in ("no green check marker", "is a draft", "has conflicts", "base is b4, not main"):
        assert needle in reasons


def test_foreign_role_is_refused_and_named(world: World) -> None:
    world.commit("x.txt")
    world.answers(world.push_and_check())
    assert "commits of role builder" in refused(world, HARNESS_AGENT_ROLE="qa")


def test_bad_commit_message_in_the_pr_is_refused(world: World) -> None:
    sha = world.commit("x.txt", "wip stuff\n")
    world.answers(world.push_and_check())
    assert f"commit {sha[:12]}: subject" in refused(world)


def test_forbidden_attribution_in_the_description(world: World) -> None:
    world.commit("x.txt")
    world.body = "Adds x.\n\nGenerated with VendorBot\n"
    world.answers(world.push_and_check())
    assert "forbidden attribution" in refused(world)


def test_new_module_without_code_map_in_the_pr(world: World) -> None:
    world.commit("src/new.py")
    world.answers(world.push_and_check())
    assert "src/new.py added, moved or removed, but the PR does not change MAP.md" in refused(world)


def test_dirty_worktree_is_kept_and_reported(world: World) -> None:
    world.commit("x.txt")
    world.answers(world.push_and_check())
    (world.wt / "scratch.txt").write_text("local", encoding="utf-8")
    report = merge.merge(world.config(), 5)
    assert report.merged and any("kept worktree" in n and "uncommitted" in n for n in report.notes)
    assert world.wt.exists()


def test_a_second_merge_waits_for_the_lock(world: World) -> None:
    world.commit("x.txt")
    world.answers(world.push_and_check())
    lock = Path(str(world.config().get("gates.merge_lock")))
    lock.parent.mkdir(parents=True, exist_ok=True)
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import fcntl,sys,time; f=open(sys.argv[1],'a'); fcntl.flock(f,fcntl.LOCK_EX); "
            "print('held',flush=True); time.sleep(1.5)",
            str(lock),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout and holder.stdout.readline().strip() == "held"
    started = time.monotonic()
    report = merge.merge(world.config(), 5, dry_run=True)
    waited = time.monotonic() - started
    holder.wait()
    assert waited >= 1.0 and "dry run" in report.notes[0]


def test_cli_exit_codes(world: World) -> None:
    world.commit("x.txt")
    git(world.wt, "push", "-q", "origin", "b5")
    world.answers(git(world.wt, "rev-parse", "HEAD"))
    done = subprocess.run(
        [str(BIN), "--root", str(world.clone), "pr-merge", "5"],
        capture_output=True,
        text=True,
        env=world.env(),
        check=False,
    )
    assert done.returncode == 1 and "merge gate refused #5" in done.stderr and "no green check marker" in done.stderr

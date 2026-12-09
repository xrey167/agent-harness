"""Check marker and the pre-push gate (design D5, task 4.1)."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest
from harness_policy import gate
from harness_policy.config import load
from harness_policy.hooks import run_hook

ZERO = "0" * 40
CONFIG = """
[project]
name = "Demo"
repo = "demo/demo"
[adapters]
enabled = ["git"]
[gates]
check_changed = "{check}"
heavy_guard = "{guard}"
"""
# The fake check counts its runs and passes unless the file FAIL exists.
CHECK = 'echo run >> "$HARNESS_TEST_RUNS"; echo checking; test ! -e FAIL'


def git(root: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def commit(root: Path, name: str) -> str:
    (root / name).write_text(name, encoding="utf-8")
    git(root, "add", name)
    git(root, "commit", "-q", "-m", f"add {name}")
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / ".gitignore").write_text("runs\nFAIL\n", encoding="utf-8")
    write_config(root)
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    return root


def write_config(root: Path, check: str = CHECK, guard: str = "") -> None:
    text = CONFIG.replace("{check}", check.replace('"', '\\"')).replace("{guard}", guard)
    (root / "harness.toml").write_text(text, encoding="utf-8")


def env(root: Path) -> dict[str, str]:
    return {"HOME": str(root.parent / "home"), "HARNESS_TEST_RUNS": str(root / "runs")}


def runs(root: Path) -> int:
    path = root / "runs"
    return len(path.read_text().splitlines()) if path.exists() else 0


def config(root: Path):
    return load(root, env=env(root))


def push(root: Path, sha: str, ref: str = "refs/heads/main"):
    line = f"{ref} {sha} {ref} {ZERO}\n"
    return run_hook("git", "pre-push", ["origin", "https://example.invalid/r.git"], line, root=root, env=env(root))


def test_green_run_writes_a_marker_bound_to_the_head(repo: Path) -> None:
    out = io.StringIO()
    code, cmd = gate.run(config(repo), out=out)
    assert code == 0 and "checking" in out.getvalue() and cmd.startswith("echo run")
    head = git(repo, "rev-parse", "HEAD")
    assert gate.marker_counts_for(config(repo), head)
    new = commit(repo, "a.txt")
    assert not gate.marker_counts_for(config(repo), new)
    assert not gate.marker_counts_for(config(repo), head)  # no longer the head


def test_failed_run_writes_no_marker(repo: Path) -> None:
    (repo / "FAIL").write_text("x", encoding="utf-8")
    code, _ = gate.run(config(repo), out=io.StringIO())
    assert code != 0
    assert not gate.marker_path(config(repo)).exists()


def test_changed_tracked_file_voids_the_marker(repo: Path) -> None:
    gate.run(config(repo), out=io.StringIO())
    (repo / "harness.toml").write_text((repo / "harness.toml").read_text() + "\n", encoding="utf-8")
    assert not gate.marker_counts_for(config(repo), git(repo, "rev-parse", "HEAD"))


def test_push_after_a_green_check_does_not_run_it_again(repo: Path) -> None:
    gate.run(config(repo), out=io.StringIO())
    assert runs(repo) == 1
    out = push(repo, git(repo, "rev-parse", "HEAD"))
    assert out.exit_code == 0, out
    assert runs(repo) == 1


def test_push_without_marker_runs_the_check_and_writes_it(repo: Path, capfd: pytest.CaptureFixture[str]) -> None:
    sha = commit(repo, "b.txt")
    out = push(repo, sha)
    assert out.exit_code == 0, out
    assert runs(repo) == 1 and gate.marker_counts_for(config(repo), sha)
    assert "checking" in capfd.readouterr().err
    assert push(repo, sha).exit_code == 0 and runs(repo) == 1


def test_push_with_a_failing_check_is_refused_and_names_it(repo: Path) -> None:
    sha = commit(repo, "c.txt")
    (repo / "FAIL").write_text("x", encoding="utf-8")
    out = push(repo, sha)
    assert out.exit_code == 1
    assert "[push.check_marker] the check failed" in out.stderr and "test ! -e FAIL" in out.stderr


def test_push_with_changed_tracked_files_is_refused(repo: Path) -> None:
    sha = commit(repo, "d.txt")
    (repo / "d.txt").write_text("changed", encoding="utf-8")
    out = push(repo, sha)
    assert out.exit_code == 1 and "commit or stash" in out.stderr
    assert runs(repo) == 0


def test_push_of_another_branch_is_refused(repo: Path) -> None:
    first = git(repo, "rev-parse", "HEAD")
    commit(repo, "e.txt")
    out = push(repo, first, ref="refs/heads/old")
    assert out.exit_code == 1 and "refs/heads/old is not the checked-out head" in out.stderr


def test_deleting_a_branch_needs_no_check(repo: Path) -> None:
    out = run_hook(
        "git",
        "pre-push",
        ["origin", "https://example.invalid/r.git"],
        f"(delete) {ZERO} refs/heads/gone {'1' * 40}\n",
        root=repo,
        env=env(repo),
    )
    assert out.exit_code == 0 and runs(repo) == 0


def test_without_a_configured_check_the_push_goes_through(repo: Path) -> None:
    write_config(repo, check="")
    git(repo, "commit", "-q", "-am", "no check")
    assert push(repo, git(repo, "rev-parse", "HEAD")).exit_code == 0


def test_each_worktree_keeps_its_own_marker(repo: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "-b", "side", str(other))
    gate.run(config(repo), out=io.StringIO())
    assert gate.marker_path(config(repo)).exists()
    assert not gate.marker_path(load(other, env=env(other))).exists()
    assert not gate.marker_counts_for(load(other, env=env(other)), git(other, "rev-parse", "HEAD"))


@pytest.mark.parametrize(
    ("guard", "expected"),
    [
        ("", "make check"),
        ("guard.sh --wait --", "guard.sh --wait -- make check"),
        ("guard.sh --wait -- {command} --quiet", "guard.sh --wait -- make check --quiet"),
    ],
)
def test_heavy_guard_wraps_the_command(repo: Path, guard: str, expected: str) -> None:
    write_config(repo, check="make check", guard=guard)
    assert gate.command(config(repo)) == expected


def test_cli_gate_run_and_status(repo: Path) -> None:
    bin_ = Path(__file__).resolve().parents[2] / "engine" / "bin" / "harness-policy"
    base = {"PATH": "/usr/bin:/bin", **env(repo)}

    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(bin_), "--root", str(repo), "gate", *args], capture_output=True, text=True, env=base, check=False
        )

    assert cli("status").returncode == 1
    done = cli("run")
    assert done.returncode == 0 and "green:" in done.stderr
    status = cli("status")
    assert status.returncode == 0 and status.stdout.startswith("green for")

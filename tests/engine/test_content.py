"""Content rules on the staged change (task 4.3): code map, debug leftovers, one change per commit,
layer span (pre-commit); tests with code and the changelog (commit-msg)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from harness_policy.hooks import run_hook

CONFIG = """
[project]
name = "Demo"
repo = "demo/demo"
[adapters]
enabled = ["git"]
[commit]
required_trailers = []
code_globs = ["src/**"]
[commit.debug_patterns]
"*.py" = ['^\\s*breakpoint\\(\\)', 'print\\(.DEBUG']
[docs]
changelog = "CHANGELOG.md"
codemap = "docs/MAP.md"
structural_globs = ["src/*/**"]
[rules.commit]
atomic = "error"  # the default is a warning
[layers]
warn_span_over = 1
[layers.globs]
core = ["src/core/**"]
ui = ["src/ui/**"]
"""
BIN = Path(__file__).resolve().parents[2] / "engine" / "bin" / "harness-policy"


def git(root: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def write(root: Path, rel: str, text: str = "x\n") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def stage(root: Path, *files: tuple[str, str]) -> None:
    for rel, text in files:
        write(root, rel, text)
        git(root, "add", rel)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    write(root, "harness.toml", CONFIG)
    write(root, "CHANGELOG.md", "# Changelog\n")
    write(root, "docs/MAP.md", "map\n")
    write(root, "src/core/a.py", "a = 1\n")
    write(root, "tests/test_a.py", "def test_a(): pass\n")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    return root


def pre_commit(root: Path):
    return run_hook("git", "pre-commit", [], "", root=root, env={"HOME": str(root.parent / "home")})


def commit_msg(root: Path, message: str):
    msg = root / ".git" / "COMMIT_EDITMSG"
    msg.write_text(message, encoding="utf-8")
    return run_hook("git", "commit-msg", [str(msg)], "", root=root, env={"HOME": str(root.parent / "home")})


# ---------------------------------------------------------------- pre-commit


def test_debug_leftover_is_refused_with_file_and_line(repo: Path) -> None:
    stage(repo, ("src/core/a.py", "a = 1\nb = 2\n    breakpoint()\n"))
    out = pre_commit(repo)
    assert out.exit_code == 1 and "[commit.debug_leftovers] debug leftover at src/core/a.py:3" in out.stderr


def test_debug_pattern_in_a_test_file_or_another_glob_passes(repo: Path) -> None:
    stage(repo, ("tests/test_a.py", "breakpoint()\n"), ("src/core/notes.md", "breakpoint()\n"))
    assert pre_commit(repo).exit_code == 0


def test_two_openspec_changes_are_refused_and_named(repo: Path) -> None:
    stage(repo, ("openspec/changes/add-x/tasks.md", "- [ ] 1\n"), ("openspec/changes/fix-y/tasks.md", "- [ ] 1\n"))
    out = pre_commit(repo)
    assert out.exit_code == 1 and "2 OpenSpec changes: add-x, fix-y" in out.stderr


def test_archiving_a_change_counts_as_that_change(repo: Path) -> None:
    stage(repo, ("openspec/changes/add-x/tasks.md", "- [x] 1\n"))
    git(repo, "commit", "-q", "-m", "x")
    git(repo, "mv", "openspec/changes/add-x", "openspec/changes/archive/2026-12-09-add-x")
    assert pre_commit(repo).exit_code == 0


def test_wide_commit_warns(repo: Path) -> None:
    stage(repo, ("src/core/a.py", "a = 2\n"), ("src/ui/b.ts", "b\n"), ("docs/MAP.md", "map 2\n"))
    out = pre_commit(repo)
    assert out.exit_code == 0 and "[commit.layer_span] the commit spans 2 layers (core, ui)" in out.stderr


def test_new_module_without_code_map_warns(repo: Path) -> None:
    stage(repo, ("src/core/new.py", "n = 1\n"))
    out = pre_commit(repo)
    assert out.exit_code == 0 and "[commit.codemap] src/core/new.py added" in out.stderr
    stage(repo, ("docs/MAP.md", "map with new\n"))
    assert "commit.codemap" not in pre_commit(repo).stderr


def test_changed_module_needs_no_code_map(repo: Path) -> None:
    stage(repo, ("src/core/a.py", "a = 3\n"))
    assert pre_commit(repo).stderr == ""


# ---------------------------------------------------------------- commit-msg


def test_feature_with_code_and_no_test_is_refused(repo: Path) -> None:
    stage(repo, ("src/core/a.py", "a = 4\n"), ("CHANGELOG.md", "# Changelog\n- a\n"))
    out = commit_msg(repo, "feat: change a\n\nTest: ran it by hand\n")
    assert out.exit_code == 1 and "[commit.tests] a feat commit changes code (src/core/a.py) but no test" in out.stderr


def test_feature_with_a_staged_or_named_test_passes(repo: Path) -> None:
    stage(repo, ("src/core/a.py", "a = 5\n"), ("CHANGELOG.md", "# Changelog\n- a\n"))
    assert commit_msg(repo, "feat: a\n\nTest: tests/test_a.py, 1 passed\n").exit_code == 0
    assert commit_msg(repo, "feat: a\n\nTest: tests/test_gone.py\n").exit_code == 1  # no such file
    stage(repo, ("tests/test_a.py", "def test_a(): assert True\n"))
    assert commit_msg(repo, "feat: a\n\nTest: tests\n").exit_code == 0


def test_refactor_and_docs_need_no_test(repo: Path) -> None:
    stage(repo, ("src/core/a.py", "a = 6\n"))
    assert commit_msg(repo, "refactor: a\n").exit_code == 0


def test_fix_without_changelog_is_refused_and_names_the_file(repo: Path) -> None:
    stage(repo, ("tests/test_a.py", "def test_a(): assert 1\n"))
    out = commit_msg(repo, "fix: a\n")
    assert out.exit_code == 1 and "[commit.changelog] a fix commit needs an entry in CHANGELOG.md" in out.stderr
    stage(repo, ("CHANGELOG.md", "# Changelog\n- fixed a\n"))
    assert commit_msg(repo, "fix: a\n").exit_code == 0


def test_project_without_a_changelog_is_not_asked_for_one(repo: Path) -> None:
    git(repo, "rm", "-q", "CHANGELOG.md")
    git(repo, "commit", "-q", "-m", "drop changelog")
    stage(repo, ("tests/test_a.py", "def test_a(): assert 2\n"))
    assert commit_msg(repo, "fix: a\n").exit_code == 0


def test_merge_commits_skip_the_type_rules(repo: Path) -> None:
    stage(repo, ("src/core/a.py", "a = 7\n"))
    assert commit_msg(repo, "Merge branch 'x'\n").exit_code == 0


# ---------------------------------------------------------------- real git, temporary index


def test_commit_all_is_checked_through_the_index_git_hands_the_hook(repo: Path) -> None:
    hooks = repo / ".git" / "hooks"
    for name, args in (("pre-commit", ""), ("commit-msg", ' "$1"')):
        (hooks / name).write_text(f'#!/bin/sh\nexec "{BIN}" --root "{repo}" hook git {name}{args}\n', encoding="utf-8")
        (hooks / name).chmod(0o755)
    write(repo, "src/core/a.py", "a = 8\nbreakpoint()\n")  # changed, not staged
    env = {**os.environ, "HOME": str(repo.parent / "home")}
    env.pop("CLAUDECODE", None)
    done = git(repo, "commit", "-a", "-m", "refactor: a", env=env)
    assert done.returncode != 0 and "src/core/a.py:2" in done.stderr
    write(repo, "src/core/a.py", "a = 8\n")
    done = git(repo, "commit", "-a", "-m", "refactor: a", env=env)
    assert done.returncode == 0, done.stderr

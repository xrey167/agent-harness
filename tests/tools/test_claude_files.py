"""harness-scaffold: subagents, memory (auto and subagent) and settings files: scaffold and schema checks."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "harness-scaffold"))

from harness_scaffold import claude  # noqa: E402
from harness_scaffold.cli import main  # noqa: E402
from harness_scaffold.frontmatter import FrontmatterError, parse, split  # noqa: E402


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("CLAUDE_CODE_PROJECT_DIR_NAME", raising=False)
    return root


def run(root: Path, *args: str) -> int:
    return main(["--root", str(root), *args])


def test_frontmatter_reader() -> None:
    front = parse('name: a\ntools: [Read, Grep]\npaths:\n  - "src/**"\nmetadata:\n  type: user\n')
    assert front == {"name": "a", "tools": ["Read", "Grep"], "paths": ["src/**"], "metadata": {"type": "user"}}
    assert split("no frontmatter\n") == (None, "no frontmatter\n")
    with pytest.raises(FrontmatterError):
        split("---\nname: a\n")
    with pytest.raises(FrontmatterError):
        parse("name: a\nname: b\n")


def test_auto_memory_dir_follows_the_repository(project: Path, tmp_path: Path) -> None:
    expected = tmp_path / "config" / "projects" / claude.project_dir_name(project.resolve()) / "memory"
    assert claude.auto_memory_dir(project) == expected
    worktree = tmp_path / "wt"
    ident = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]  # CI runners have no git identity
    subprocess.run(["git", "-C", str(project), *ident, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run(["git", "-C", str(project), "worktree", "add", "-q", str(worktree)], check=True)
    assert claude.auto_memory_dir(worktree) == expected  # worktrees share the repository's memory


def test_auto_memory_dir_setting_wins(project: Path, tmp_path: Path) -> None:
    (project / ".claude").mkdir()
    (project / ".claude" / "settings.local.json").write_text(json.dumps({"autoMemoryDirectory": str(tmp_path / "m")}))
    assert claude.auto_memory_dir(project) == tmp_path / "m"


def test_memory_add_and_check(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(project, "memory", "add", "pnpm", "--type", "feedback", "--description", "use pnpm, not npm") == 0
    directory = claude.auto_memory_dir(project)
    assert "- [pnpm](pnpm.md) — use pnpm, not npm" in (directory / "MEMORY.md").read_text()
    topic = (directory / "pnpm.md").read_text()
    assert topic.startswith("---\nname: pnpm\ndescription: use pnpm, not npm\ntype: feedback\n---")
    assert "**Why:**" in topic
    run(project, "memory", "add", "pnpm", "--type", "feedback", "--description", "again")
    assert (directory / "MEMORY.md").read_text().count("(pnpm.md)") == 1
    assert run(project, "memory", "check") == 0
    assert run(project, "memory", "add", "x", "--type", "nope", "--description", "d") == 2


def test_memory_check_finds_schema_problems(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    d = tmp_path / "mem"
    d.mkdir()
    (d / "MEMORY.md").write_text("# Memory index\n- [Gone](gone.md) — x\n" + "- line\n" * 200)
    (d / "bad.md").write_text("---\nname: bad\ntype: opinion\n---\nx\n")
    (d / "nested.md").write_text("---\nname: n\ndescription: d\nmetadata:\n  type: project\n---\nx\n")
    (d / "bare.md").write_text("just text\n")
    assert main(["memory", "check", "--dir", str(d)]) == 1
    out = capsys.readouterr().out
    for expected in ("only the first 200 lines", "links gone.md", "no description", "type 'opinion'",
                     "bare.md: no frontmatter", "nested.md: not listed in MEMORY.md"):  # fmt: skip
        assert expected in out, expected
    assert "nested.md: type" not in out  # type under metadata is accepted


def test_agent_with_project_and_local_memory(project: Path) -> None:
    assert run(project, "agent", "Code Reviewer", "--description", "Reviews diffs; use after a change.",
               "--memory", "project", "--model", "sonnet", "--tools", "Read, Grep") == 0  # fmt: skip
    agent = (project / ".claude" / "agents" / "code-reviewer.md").read_text()
    front, body = split(agent)
    assert front == {"name": "code-reviewer", "description": "Reviews diffs; use after a change.",
                     "model": "sonnet", "tools": "Read, Grep", "memory": "project"}  # fmt: skip
    assert ".claude/agent-memory/code-reviewer/" in body
    assert (project / ".claude" / "agent-memory" / "code-reviewer" / "MEMORY.md").is_file()
    run(project, "agent", "scratch", "--description", "d", "--memory", "local")
    assert (project / ".claude" / "agent-memory-local" / "scratch" / "MEMORY.md").is_file()
    assert ".claude/agent-memory-local/" in (project / ".gitignore").read_text()
    run(project, "agent", "scratch2", "--description", "d", "--memory", "local")
    assert (project / ".gitignore").read_text().count("agent-memory-local") == 1
    assert run(project, "check") == 0


def test_agent_check(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    agents = project / ".claude" / "agents"
    agents.mkdir(parents=True)
    (agents / "a.md").write_text("---\nname: a:b\ndescription: d\npermisionMode: plan\ncolor: teal\n---\nbody\n")
    (agents / "b.md").write_text("---\nname: dup\n---\n")
    (agents / "c.md").write_text("---\nname: dup\ndescription: d\nautoCompactWindow: 5000\n---\nx\n")
    (agents / "d.md").write_text("\n---\nname: late\ndescription: d\n---\n")
    assert run(project, "check") == 1
    out = capsys.readouterr().out
    for expected in ("must not contain ':'", "'permisionMode' is not a subagent field", "color 'teal'",
                     "b.md: no description", "also used by .claude/agents/b.md", "at least 100000",
                     "d.md: the opening --- must be the first line", "b.md: empty body"):  # fmt: skip
        assert expected in out, expected


def test_settings_scaffold_and_check(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(project, "settings") == 0
    data = json.loads((project / ".claude" / "settings.json").read_text())
    assert data["$schema"] == claude.SCHEMA_URL
    assert run(project, "settings", "--local") == 0
    assert ".claude/settings.local.json" in (project / ".gitignore").read_text()
    assert run(project, "check") == 0
    (project / ".claude" / "settings.json").write_text(json.dumps({
        "permissions": {"allow": "Bash(ls)", "defaultMode": "bypassPermissions"},
        "enabledPlugins": {"tool": True, "p@m": "yes", "q@elsewhere": True},
        "extraKnownMarketplaces": {"m": {"source": {"source": "github", "ref": "v1"}},
                                   "n": {"source": {"source": "svn"}}},
    }))  # fmt: skip
    assert run(project, "check") == 1
    out = capsys.readouterr().out
    for expected in ("permissions.allow must be a list", "does not take effect from project settings",
                     "'tool' must be plugin@marketplace", "['p@m'] must be true or false", "needs 'repo'",
                     "'ref' on a github source is not documented", "source.source 'svn'",
                     "names marketplace 'elsewhere'"):  # fmt: skip
        assert expected in out, expected


def test_committed_local_settings_is_an_error(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".claude").mkdir()
    (project / ".claude" / "settings.local.json").write_text("{}")
    subprocess.run(["git", "-C", str(project), "add", "-f", ".claude/settings.local.json"], check=True)
    assert run(project, "check") == 1
    assert "personal settings are committed" in capsys.readouterr().out

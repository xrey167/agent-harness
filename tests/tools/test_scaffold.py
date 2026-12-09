"""harness-scaffold: init, design, rule and check against throwaway projects."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "harness-scaffold"))

from harness_scaffold.cli import imports, main  # noqa: E402


@pytest.fixture
def project(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "harness.toml").write_text('[project]\nname = "demo"\n[gates]\ncheck = "make check"\n')
    return tmp_path


def run(project: Path, *args: str) -> int:
    return main(["--root", str(project), *args])


def test_init_writes_the_four_files_with_project_values(project: Path) -> None:
    assert run(project, "init") == 0
    for name in ("AGENTS.md", "CLAUDE.md", "DESIGN.md", "REVIEW.md"):
        assert (project / name).is_file(), name
    agents = (project / "AGENTS.md").read_text()
    assert agents.startswith("# demo:")
    assert "`make check`" in agents
    assert (project / "CLAUDE.md").read_text().startswith("@AGENTS.md")
    assert "{{" not in agents


def test_init_never_overwrites_without_force(project: Path) -> None:
    (project / "AGENTS.md").write_text("mine\n")
    run(project, "init", "--only", "agents")
    assert (project / "AGENTS.md").read_text() == "mine\n"
    run(project, "init", "--only", "agents", "--force")
    assert (project / "AGENTS.md").read_text() != "mine\n"


def test_unknown_only_and_bad_set_are_usage_errors(project: Path) -> None:
    assert run(project, "init", "--only", "nope") == 2
    assert main(["--root", str(project), "--set", "novalue", "init"]) == 2


def test_design_and_rule(project: Path) -> None:
    run(project, "design", "Rate limits!")
    (note,) = (project / "docs" / "design").glob("*-rate-limits.md")
    assert note.read_text().startswith("# Design: Rate limits!")
    run(project, "rule", "API", "--paths", "src/api/**/*.ts", "--paths", "lib/*.ts")
    rule = (project / ".claude" / "rules" / "api.md").read_text()
    assert rule.startswith('---\npaths:\n  - "src/api/**/*.ts"\n  - "lib/*.ts"\n---')


def test_fresh_scaffold_passes_check_but_not_strict(project: Path) -> None:
    run(project, "init")
    assert run(project, "check") == 0
    assert run(project, "check", "--strict") == 1


def test_check_finds_real_problems(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "AGENTS.md").write_text("# x\n\n@docs/missing.md\n" + "line\n" * 201)
    (project / "CLAUDE.md").write_text("# only Claude\n")
    rules = project / ".claude" / "rules"
    rules.mkdir(parents=True)
    (rules / "a.md").write_text('---\npaths:\n  - "photos [2024/**"\ndescription: x\n---\n# a\n')
    (rules / "b.md").write_text("---\npaths: x\n# never closed\n")
    (project / "REVIEW.md").write_text("Use {{check}} here\n")
    assert run(project, "check") == 1
    out = capsys.readouterr().out
    for expected in (
        "AGENTS.md: 204 lines",
        "@docs/missing.md does not exist",
        "AGENTS.md beside it is not imported",
        "unbalanced [",
        "['description'] are ignored",
        "frontmatter is not closed",
        "unfilled placeholder {{check}}",
    ):
        assert expected in out, expected


def test_imports_skip_code_comments_and_mail() -> None:
    text = "See @README.md and @docs/a.md.\n`@not/this.md`\n<!-- @hidden.md -->\nmail a@b.de\n```\n@fenced.md\n```\n"
    assert imports(text) == ["README.md", "docs/a.md"]


def test_check_skips_templates(project: Path) -> None:
    (project / "templates").mkdir()
    (project / "templates" / "AGENTS.md").write_text("{{project_name}}\n")
    assert run(project, "check") == 0

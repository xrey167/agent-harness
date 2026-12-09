"""`commit-msg` rules (task 4.2): subject, trailers, references, attribution, agent identity, override."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from harness_policy.checks.commit import parse
from harness_policy.hooks import run_hook

CONFIG = """
[project]
name = "Demo"
repo = "demo/demo"
[adapters]
enabled = ["git"]
[commit]
scopes = ["engine", "docs"]
[identity]
agent_trailer = "Agent"
forbidden_attribution = ['(?i)^co-authored-by:.*@vendor\\.example', '(?i)generated with vendorbot']
[identity.agent_env]
claude = ["CLAUDECODE"]
[roles]
source = ["agents/*.md"]
extra = ["orchestrator"]
"""
GOOD = "feat(engine): add a rule\n\nWhy it matters.\n\nTest: tests/x.py 3 passed\nDocs: docs/rules.md\nRefs: #12\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "harness.toml").write_text(CONFIG, encoding="utf-8")
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "reviewer.md").write_text("x", encoding="utf-8")
    changes = tmp_path / "openspec" / "changes" / "add-thing"
    changes.mkdir(parents=True)
    (changes / "tasks.md").write_text("- [ ] 1.1 do it\n- [x] 1.2 done\n", encoding="utf-8")
    return tmp_path


def hook(root: Path, message: str, **env: str):
    msg = root / ".git" / "COMMIT_EDITMSG"
    msg.write_text(message, encoding="utf-8")
    out = run_hook("git", "commit-msg", [str(msg)], "", root=root, env={"HOME": str(root / "home"), **env})
    return out, msg.read_text(encoding="utf-8")


def refused(root: Path, message: str, **env: str) -> str:
    out, _ = hook(root, message, **env)
    assert out.exit_code == 1, out
    return out.stderr


def test_good_message_passes(root: Path) -> None:
    out, _ = hook(root, GOOD)
    assert (out.exit_code, out.stderr) == (0, "")


def test_parse_drops_comments_and_finds_trailers() -> None:
    msg = parse("fix: x\n\nbody\n\nTest: a\n  continued\nRefs: #1\n# a comment\n")
    assert msg.subject == "fix: x"
    assert msg.body == "body"
    assert msg.trailers == (("Test", "a continued"), ("Refs", "#1"))


@pytest.mark.parametrize(
    ("message", "needle"),
    [
        ("feat(web): x\n\nTest: t\nDocs: d\nRefs: #1\n", "scope 'web' is not configured"),
        ("feat: " + "x" * 80 + "\n\nTest: t\nDocs: d\nRefs: #1\n", "the limit is 72"),
        ("wip: x\n\nTest: t\nDocs: d\nRefs: #1\n", "type 'wip' is not configured"),
        ("Add a thing\n\nTest: t\nDocs: d\nRefs: #1\n", "is not `type(scope): subject`"),
    ],
)
def test_subject(root: Path, message: str, needle: str) -> None:
    assert needle in refused(root, message)


def test_git_made_subjects_skip_the_format_rules(root: Path) -> None:
    out, _ = hook(root, "Merge branch 'x' into main\n")
    assert out.exit_code == 0, out


def test_feature_without_a_test_trailer(root: Path) -> None:
    err = refused(root, "feat: x\n\nDocs: d\nRefs: #1\n")
    assert "missing trailer `Test:`" in err


def test_none_needs_a_reason_and_an_allowed_type(root: Path) -> None:
    assert "needs a reason" in refused(root, "docs: x\n\nTest: none\nDocs: d\nRefs: #1\n")
    assert "allowed only for" in refused(root, "feat: x\n\nTest: none (later)\nDocs: d\nRefs: #1\n")
    out, _ = hook(root, "docs: x\n\nTest: none (documentation only)\nDocs: README\nRefs: #1\n")
    assert out.exit_code == 0, out


def test_vendor_coauthor_line(root: Path) -> None:
    err = refused(root, GOOD + "Co-Authored-By: Bot <bot@vendor.example>\n")
    assert "attribution line not allowed" in err and "bot@vendor.example" in err


def test_agent_commit_without_its_trailer(root: Path) -> None:
    err = refused(root, GOOD, CLAUDECODE="1")
    assert "`Agent: <role> (claude)`" in err


def test_agent_commit_with_unknown_and_known_roles(root: Path) -> None:
    err = refused(root, GOOD + "Agent: intern (claude)\n", CLAUDECODE="1")
    assert "unknown role 'intern'" in err and "orchestrator, reviewer" in err
    out, _ = hook(root, GOOD + "Agent: reviewer (claude)\n", CLAUDECODE="1")
    assert out.exit_code == 0, out


def test_agent_coauthor_line_when_configured(root: Path) -> None:
    flags = {"HARNESS_IDENTITY__COAUTHOR_NAME": "Agents", "HARNESS_IDENTITY__COAUTHOR_EMAIL": "agents@example.org"}
    err = refused(root, GOOD + "Agent: orchestrator\n", CLAUDECODE="1", **flags)
    assert "Co-Authored-By: Agents <agents@example.org>" in err
    out, _ = hook(
        root, GOOD + "Agent: orchestrator\nCo-Authored-By: Agents <agents@example.org>\n", CLAUDECODE="1", **flags
    )
    assert out.exit_code == 0, out


def test_human_commit_needs_no_agent_trailer(root: Path) -> None:
    out, _ = hook(root, GOOD)
    assert out.exit_code == 0


def test_refs_form_and_openspec(root: Path) -> None:
    base = "feat: x\n\nTest: t\nDocs: d\nRefs: "
    assert "neither an issue" in refused(root, base + "ticket-9\n")
    assert "no OpenSpec change 'missing'" in refused(root, base + "openspec/changes/missing\n")
    assert "task 2.1 is not in add-thing/tasks.md" in refused(root, base + "openspec/changes/add-thing#2.1\n")
    out, _ = hook(root, base + "#5, openspec/changes/add-thing#1.2\n")
    assert out.exit_code == 0, out


def test_unknown_issue_against_the_cache(root: Path) -> None:
    cache = root / ".git" / "harness"
    cache.mkdir()
    (cache / "issues.json").write_text(json.dumps({"issues": [12, 13]}), encoding="utf-8")
    err = refused(root, "feat: x\n\nTest: t\nDocs: d\nRefs: #99\n")
    assert "issue #99 is not in the issue cache" in err and "harness-policy pr-status" in err
    out, _ = hook(root, GOOD)  # #12 is cached
    assert out.exit_code == 0, out


def test_override_with_reason_is_recorded(root: Path) -> None:
    out, text = hook(root, "wip: x\n\nTest: t\nDocs: d\nRefs: #1\n", HARNESS_OVERRIDE="hotfix during outage")
    assert out.exit_code == 0 and "overridden" in out.stderr
    assert text.rstrip().endswith("Policy-Override: hotfix during outage")
    assert parse(text).values("Policy-Override") == ["hotfix during outage"]


def test_override_without_reason_is_refused(root: Path) -> None:
    assert "needs a reason" in refused(root, "wip: x\n\nTest: t\nDocs: d\nRefs: #1\n", HARNESS_OVERRIDE="")


def test_cli_commit_msg_does_not_wait_on_an_open_stdin(root: Path) -> None:
    msg = root / ".git" / "COMMIT_EDITMSG"
    msg.write_text(GOOD, encoding="utf-8")
    bin_ = Path(__file__).resolve().parents[2] / "engine" / "bin" / "harness-policy"
    with subprocess.Popen(["sleep", "30"], stdout=subprocess.PIPE) as never_closes:
        done = subprocess.run(
            [str(bin_), "--root", str(root), "hook", "git", "commit-msg", str(msg)],
            stdin=never_closes.stdout,
            capture_output=True,
            text=True,
            timeout=15,
            env={"PATH": "/usr/bin:/bin", "HOME": str(root / "home")},
        )
        never_closes.kill()
    assert done.returncode == 0, done.stderr

"""pr-status, the issue cache and PR limits (task 4.4), against a recorded fake `gh`."""

from __future__ import annotations

import io
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from harness_policy import gate, pr
from harness_policy.config import load
from harness_policy.hooks import check_direct, run_hook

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
[pr]
max_open_per_role = 2
max_open_total = 4
stale_days = 7
create_patterns = ['^gh pr create\\b']
[gates]
check_changed = "true"
"""


def stamp(days_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat(timespec="seconds").replace("+00:00", "Z")


def raw_pr(number: int, sha: str, *, role: str = "", idle: float = 1, base: str = "main") -> dict:
    return {
        "number": number,
        "title": f"PR {number}",
        "head": {"ref": f"b{number}", "sha": sha},
        "base": {"ref": base},
        "draft": False,
        "labels": [{"name": f"agent:{role}"}] if role else [{"name": "enhancement"}],
        "user": {"login": "someone"},
        "created_at": stamp(idle + 2),
        "updated_at": stamp(idle),
    }


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "harness.toml").write_text(CONFIG, encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    (tmp_path / "gh").mkdir()
    return root


def answers(root: Path, prs: list[dict], *, mergeable: dict[int, bool | None] | None = None) -> None:
    data: dict[str, object] = {
        "GET repos/demo/demo/pulls?state=open": prs,
        "GET repos/demo/demo/issues?state=all": [{"number": n} for n in (1, 2, 12, 40)],
    }
    for item in prs:
        data[f"GET repos/demo/demo/pulls/{item['number']}"] = {"mergeable": (mergeable or {}).get(item["number"], True)}
    (root.parent / "gh" / "responses.json").write_text(json.dumps(data), encoding="utf-8")


def env(root: Path, **extra: str) -> dict[str, str]:
    return {
        "HOME": str(root.parent / "home"),
        "PATH": f"{FAKE_GH}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "FAKE_GH_DIR": str(root.parent / "gh"),
        **extra,
    }


def calls(root: Path) -> list[list[str]]:
    log = root.parent / "gh" / "calls.log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


# ---------------------------------------------------------------- pr-status


def test_status_lists_role_age_conflicts_marker_and_stale(repo: Path) -> None:
    config = load(repo, env=env(repo))
    gate.run(config, out=io.StringIO())
    head = git(repo, "rev-parse", "HEAD")
    answers(
        repo,
        [raw_pr(5, head, role="builder"), raw_pr(6, "f" * 40, idle=30), raw_pr(7, "e" * 40, role="qa")],
        mergeable={6: False, 7: None},
    )
    rows, issues = pr.status(config)
    by = {r.number: r for r in rows}
    assert (by[5].role, by[5].marker, by[5].conflicts, by[5].stale) == ("builder", "green", "no", False)
    assert (by[6].role, by[6].marker, by[6].conflicts, by[6].stale) == ("-", "not checked out", "yes", True)
    assert by[7].conflicts == "unknown"
    assert issues == 4
    text = pr.table(rows)
    assert "#6" in text and "STALE" in text and "CONFLICTS" in text


def test_status_refreshes_the_issue_cache_the_commit_rules_read(repo: Path) -> None:
    answers(repo, [])
    pr.status(load(repo, env=env(repo)))
    cache = json.loads((repo / ".git" / "harness-issues.json").read_text())
    assert cache["issues"] == [1, 2, 12, 40]
    msg = repo / ".git" / "COMMIT_EDITMSG"
    msg.write_text("docs: x\n\nRefs: #99\n", encoding="utf-8")
    out = run_hook("git", "commit-msg", [str(msg)], "", root=repo, env=env(repo))
    assert out.exit_code == 1 and "issue #99 is not in the issue cache" in out.stderr
    msg.write_text("docs: x\n\nRefs: #12\n", encoding="utf-8")
    assert run_hook("git", "commit-msg", [str(msg)], "", root=repo, env=env(repo)).exit_code == 0


def test_stale_off_reports_nothing_stale(repo: Path) -> None:
    answers(repo, [raw_pr(6, "f" * 40, idle=30)])
    rows, _ = pr.status(load(repo, env=env(repo, HARNESS_RULES__PR__STALE="off")))
    assert not rows[0].stale


def test_tracker_none_lists_nothing_and_calls_nothing(repo: Path) -> None:
    rows, issues = pr.status(load(repo, env=env(repo), flags=["project.issue_tracker=none"]))
    assert rows == [] and issues == 0 and calls(repo) == []


def test_cli_json_and_exit_codes(repo: Path) -> None:
    answers(repo, [raw_pr(6, "f" * 40, idle=30)])
    done = subprocess.run(
        [str(BIN), "--root", str(repo), "pr-status", "--json"],
        capture_output=True,
        text=True,
        env=env(repo),
        check=False,
    )
    assert done.returncode == 1, done.stderr
    assert json.loads(done.stdout)[0]["stale"] is True
    (repo.parent / "gh" / "responses.json").write_text(
        json.dumps({"GET repos/demo/demo/pulls?state=open": {"_exit": 1, "_stderr": "HTTP 401"}}), encoding="utf-8"
    )
    done = subprocess.run(
        [str(BIN), "--root", str(repo), "pr-status"], capture_output=True, text=True, env=env(repo), check=False
    )
    assert done.returncode == 2 and "HTTP 401" in done.stderr


# ---------------------------------------------------------------- PR limits


def create(repo: Path, command: str = "gh pr create --title x", **extra: str):
    return check_direct("bash", command=command, root=repo, env=env(repo, **extra))


def test_role_at_its_limit_is_refused_and_lists_its_prs(repo: Path) -> None:
    answers(repo, [raw_pr(5, "a" * 40, role="builder"), raw_pr(8, "b" * 40, role="builder")])
    verdict = create(repo, HARNESS_AGENT_ROLE="builder")
    assert verdict.decision == "deny" and "role builder has 2 open pull requests" in verdict.message
    assert "#5 PR 5" in verdict.message and "#8 PR 8" in verdict.message
    assert create(repo, HARNESS_AGENT_ROLE="qa").decision != "deny"


def test_repository_at_its_total_limit_is_refused(repo: Path) -> None:
    answers(repo, [raw_pr(n, "c" * 40) for n in range(1, 5)])
    verdict = create(repo, HARNESS_AGENT_ROLE="qa")
    assert verdict.decision == "deny" and "4 pull requests are open, the limit is 4" in verdict.message


def test_missing_role_label_warns_and_names_it(repo: Path) -> None:
    answers(repo, [])
    verdict = create(repo, HARNESS_AGENT_ROLE="qa")
    assert verdict.decision == "warn" and "agent:qa" in verdict.message
    assert create(repo, "gh pr create --label agent:qa", HARNESS_AGENT_ROLE="qa").decision == "allow"


def test_humans_and_other_commands_are_not_counted(repo: Path) -> None:
    answers(repo, [raw_pr(n, "c" * 40) for n in range(1, 5)])
    assert create(repo).decision == "allow"  # no agent session
    assert create(repo, "gh pr list", HARNESS_AGENT_ROLE="qa").decision == "allow"
    assert calls(repo) == []


def test_unreadable_tracker_needs_approval(repo: Path) -> None:
    (repo.parent / "gh" / "responses.json").write_text(
        json.dumps({"GET repos/demo/demo/pulls?state=open": {"_exit": 1, "_stderr": "offline"}}), encoding="utf-8"
    )
    verdict = create(repo, HARNESS_AGENT_ROLE="qa")
    assert verdict.decision == "ask" and "offline" in verdict.message

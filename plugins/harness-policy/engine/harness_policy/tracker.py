"""Issue tracker access (``project.issue_tracker``; first ``github``, through ``gh api`` REST calls).

Hooks never fetch: only ``pr-status``, the PR-creation guard and the merge gate talk to the tracker.
``none`` turns every call into a no-op.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness_policy.config import Config

PAGE = 100
MAX_PAGES = 50
TIMEOUT_S = 60


class TrackerError(Exception):
    """A tracker call failed; the message names the call."""


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    head: str
    head_sha: str
    base: str
    draft: bool
    labels: tuple[str, ...]
    author: str
    created_at: str
    updated_at: str

    def age_days(self, now: datetime | None = None) -> float:
        return _days_since(self.created_at, now)

    def idle_days(self, now: datetime | None = None) -> float:
        return _days_since(self.updated_at, now)


def _days_since(stamp: str, now: datetime | None) -> float:
    then = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return ((now or datetime.now(UTC)) - then).total_seconds() / 86400


class GitHub:
    def __init__(self, config: Config):
        self.config = config
        self.repo = str(config.get("project.repo"))
        if not self.repo:
            raise TrackerError("project.repo is not set")

    def api(self, path: str, method: str = "GET", fields: dict[str, str] | None = None) -> Any:
        cmd = ["gh", "api", "-X", method, path]
        for key, value in (fields or {}).items():
            cmd += ["-f", f"{key}={value}"]
        env = {**os.environ, **self.config.env}
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S, env=env, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TrackerError(f"gh api {method} {path}: {exc}") from exc
        if out.returncode != 0:
            raise TrackerError(f"gh api {method} {path}: {out.stderr.strip() or out.returncode}")
        try:
            return json.loads(out.stdout) if out.stdout.strip() else None
        except ValueError as exc:
            raise TrackerError(f"gh api {method} {path}: not JSON") from exc

    def _pages(self, path: str) -> list[Any]:
        sep = "&" if "?" in path else "?"
        items: list[Any] = []
        for page in range(1, MAX_PAGES + 1):
            batch = self.api(f"{path}{sep}per_page={PAGE}&page={page}")
            if not isinstance(batch, list):
                raise TrackerError(f"gh api {path}: expected a list")
            items.extend(batch)
            if len(batch) < PAGE:
                break
        return items

    def open_prs(self) -> list[PullRequest]:
        return [_pr(raw) for raw in self._pages(f"repos/{self.repo}/pulls?state=open")]

    def pr(self, number: int) -> dict[str, Any]:
        data = self.api(f"repos/{self.repo}/pulls/{number}")
        if not isinstance(data, dict):
            raise TrackerError(f"PR #{number}: unexpected answer")
        return data

    def merge(self, number: int, method: str, sha: str) -> dict[str, Any]:
        data = self.api(f"repos/{self.repo}/pulls/{number}/merge", "PUT", {"merge_method": method, "sha": sha})
        return data if isinstance(data, dict) else {}

    def delete_branch(self, ref: str) -> None:
        self.api(f"repos/{self.repo}/git/refs/heads/{ref}", "DELETE")

    def retarget(self, number: int, base: str) -> str:
        """Set the PR's base and read it back; returns the base the tracker now reports."""
        self.api(f"repos/{self.repo}/pulls/{number}", "PATCH", {"base": base})
        return str(self.pr(number)["base"]["ref"])

    def comment(self, issue: int, body: str) -> None:
        self.api(f"repos/{self.repo}/issues/{issue}/comments", "POST", {"body": body})

    def issue_numbers(self) -> list[int]:
        """Every issue and PR number, open or closed (a reference may name a closed one)."""
        return sorted(int(raw["number"]) for raw in self._pages(f"repos/{self.repo}/issues?state=all"))


def _pr(raw: dict[str, Any]) -> PullRequest:
    return PullRequest(
        number=int(raw["number"]),
        title=str(raw.get("title", "")),
        head=str(raw["head"]["ref"]),
        head_sha=str(raw["head"]["sha"]),
        base=str(raw["base"]["ref"]),
        draft=bool(raw.get("draft")),
        labels=tuple(str(label["name"]) for label in raw.get("labels", [])),
        author=str((raw.get("user") or {}).get("login", "")),
        created_at=str(raw["created_at"]),
        updated_at=str(raw["updated_at"]),
    )


def tracker(config: Config) -> GitHub | None:
    kind = config.get("project.issue_tracker")
    if kind == "none":
        return None
    if kind == "github":
        return GitHub(config)
    raise TrackerError(f"unknown issue tracker {kind!r}")


def write_issue_cache(config: Config, numbers: list[int]) -> Path:
    path = Path(str(config.get("gates.issue_cache")))
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    path.write_text(json.dumps({"issues": numbers, "at": stamp}) + "\n", encoding="utf-8")
    return path


def role_of(config: Config, pr: PullRequest) -> str | None:
    """The role in the PR's ``pr.role_label`` label, e.g. ``agent:{role}``."""
    template = str(config.get("pr.role_label"))
    head, _, tail = template.partition("{role}")
    for label in pr.labels:
        if label.startswith(head) and label.endswith(tail) and len(label) > len(head) + len(tail):
            return label[len(head) : len(label) - len(tail)]
    return None

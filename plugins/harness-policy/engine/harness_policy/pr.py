"""``harness-policy pr-status``: open PRs with role, base, age, conflicts and marker state; stale PRs
(rule ``pr.stale``); refreshes the local issue cache (``gates.issue_cache``) the commit rules read."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from harness_policy import gate, tracker
from harness_policy.config import Config


@dataclass(frozen=True)
class Row:
    number: int
    title: str
    role: str
    base: str
    head: str
    draft: bool
    age_days: float
    idle_days: float
    stale: bool
    conflicts: str  # "no", "yes", "unknown"
    marker: str  # "green", "none", "not checked out"

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def status(config: Config) -> tuple[list[Row], int]:
    """The open PRs and the number of issue numbers written to the cache."""
    track = tracker.tracker(config)
    if track is None:
        return [], 0
    stale_after = float(config.get("pr.stale_days"))
    report_stale = config.severity("pr.stale") != "off"
    try:
        local = gate.worktrees(config.root)
    except gate.GateError:
        local = {}
    marker_name = str(config.get("gates.marker_name"))
    rows = []
    for pr in track.open_prs():
        mergeable = track.pr(pr.number).get("mergeable")
        where = local.get(pr.head_sha)
        if where is None:
            marker = "not checked out"
        else:
            marker = "green" if gate.counts_at(where, marker_name, pr.head_sha) else "none"
        rows.append(
            Row(
                number=pr.number,
                title=pr.title,
                role=tracker.role_of(config, pr) or "-",
                base=pr.base,
                head=pr.head,
                draft=pr.draft,
                age_days=round(pr.age_days(), 1),
                idle_days=round(pr.idle_days(), 1),
                stale=report_stale and pr.idle_days() > stale_after,
                conflicts="no" if mergeable is True else "yes" if mergeable is False else "unknown",
                marker=marker,
            )
        )
    numbers = track.issue_numbers()
    tracker.write_issue_cache(config, numbers)
    return rows, len(numbers)


def table(rows: list[Row]) -> str:
    if not rows:
        return "no open pull requests"
    lines = []
    for r in rows:
        flags = [f for f, on in (("draft", r.draft), ("STALE", r.stale), ("CONFLICTS", r.conflicts == "yes")) if on]
        lines.append(
            f"#{r.number}  {r.role:<16} {r.head} -> {r.base}  {r.age_days:g}d old, idle {r.idle_days:g}d  "
            f"marker: {r.marker}{'  ' + ' '.join(flags) if flags else ''}\n    {r.title}"
        )
    return "\n".join(lines)

"""``harness-policy pr-merge <n>``: the merge gate (design D7).

Under ``gates.merge_lock`` (a second run waits, then checks against the default branch as it is then):

1. fetch the default branch and the PR's head;
2. refuse a draft, a PR with conflicts, a base other than ``git.default_branch``, a head not rebased on
   it, a head without a counting check marker in a worktree here, commits of another role than the
   session's, commit messages that break the commit rules, forbidden attribution in the description,
   and structural paths without a code map change in the PR;
3. when the only failure is a head not rebased on the default branch and ``gates.check_delta`` is
   set, rebase the PR's worktree onto it (see ``_rebase``), re-check only what the default branch
   changed since the checked base, push the rebased head with a lease and check again;
4. merge with ``git.merge_method`` at exactly the checked head;
5. delete the branch (``git.delete_branch_on_merge``), retarget PRs based on it to the default branch
   and read them back, remove the branch's worktree when it is clean (kept and reported otherwise),
   and comment on the issues the description closes or refers to.
"""

from __future__ import annotations

import fcntl
import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness_policy import gate, tracker
from harness_policy.checks.commit import parse
from harness_policy.config import Config
from harness_policy.globs import matches
from harness_policy.model import Event
from harness_policy.rules import evaluate, registered

MESSAGE_RULES = ("commit.subject", "commit.trailers", "commit.vendor_attribution", "commit.refs")
_LINKED = re.compile(r"(?im)^\s*(?:closes|fixes|resolves|refs):?\s+(.+)$")
_NUMBER = re.compile(r"(?<![\w/])#(\d+)\b")


class Refused(Exception):
    """The gate refuses; ``reasons`` names each failed check."""

    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


@dataclass
class Report:
    number: int
    merged: bool = False
    sha: str = ""
    notes: list[str] = field(default_factory=list)


def _git(root: Path, *args: str, check: bool = True) -> str:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=300, check=False)
    if check and out.returncode != 0:
        raise gate.GateError(f"git {' '.join(args)}: {out.stderr.strip() or out.returncode}")
    return out.stdout.strip() if out.returncode == 0 else ""


@contextmanager
def merge_lock(config: Config) -> Iterator[None]:
    path = Path(str(config.get("gates.merge_lock")))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)  # waits for another merge
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _commits(root: Path, base: str, head: str) -> list[tuple[str, str]]:
    """(SHA, message) of the PR's commits that are not merges."""
    shas = _git(root, "rev-list", "--no-merges", "--reverse", f"{base}..{head}").split()
    return [(sha, _git(root, "log", "-1", "--format=%B", sha)) for sha in shas]


def _roles(config: Config, commits: list[tuple[str, str]]) -> set[str]:
    key = str(config.get("identity.agent_trailer"))
    roles = set()
    for _, text in commits:
        for value in parse(text).values(key):
            if value.split():
                roles.add(value.split()[0])
    return roles


def _message_problems(config: Config, commits: list[tuple[str, str]]) -> list[str]:
    rules = {k: v for k, v in registered().items() if k in MESSAGE_RULES}
    problems = []
    for sha, text in commits:
        event = Event(tool="git", kind="commit-msg", hook="commit-msg", text=text)
        verdict = evaluate(config, event, rules)
        if verdict.decision in ("deny", "ask"):
            problems.append(f"commit {sha[:12]}: {verdict.message}")
    return problems


def _codemap_problem(config: Config, base: str, head: str) -> str | None:
    target = str(config.get("docs.codemap") or "")
    globs = list(config.get("docs.structural_globs"))
    if not target or not globs or config.severity("commit.codemap") == "off":
        return None
    moved, changed = set(), set()
    for line in _git(config.root, "diff", "--name-status", "-M", f"{base}...{head}").splitlines():
        parts = line.split("\t")
        changed.update(parts[1:])
        if parts[0][:1] in "ADR":
            moved.update(p for p in parts[1:] if any(matches(p, g) for g in globs))
    if moved and target not in changed:
        return f"{', '.join(sorted(moved))} added, moved or removed, but the PR does not change {target}"
    return None


def _linked_issues(body: str, own: int) -> list[int]:
    found = []
    for line in _LINKED.findall(body or ""):
        found.extend(int(n) for n in _NUMBER.findall(line))
    return sorted({n for n in found if n != own})


STALE = "the head is not rebased on"


def check(config: Config, number: int, track: tracker.GitHub) -> dict[str, Any]:
    """Every gate check for PR ``number``; raises ``Refused`` with all failures. Returns the PR."""
    pr = track.pr(number)
    reasons = _reasons(config, pr)
    if reasons:
        raise Refused(reasons)
    return pr


def _reasons(config: Config, pr: dict[str, Any]) -> list[str]:
    """Every failed gate check for the PR as the tracker reported it (head SHA from ``pr``)."""
    remote = str(config.get("git.remote"))
    default = str(config.get("git.default_branch"))
    head_ref, head_sha, base = pr["head"]["ref"], pr["head"]["sha"], pr["base"]["ref"]
    _git(config.root, "fetch", "-q", remote, default, head_ref)
    upstream = f"{remote}/{default}"
    reasons = []
    if pr.get("draft"):
        reasons.append("the PR is a draft")
    if pr.get("mergeable") is False:
        reasons.append("the PR has conflicts with its base")
    if base != default:
        reasons.append(f"the PR's base is {base}, not {default}; merge or retarget its base first")
    fetched = _has(config.root, head_sha)
    if not fetched:
        reasons.append(f"head {head_sha[:12]} is not on {remote}/{head_ref}; push it first")
    elif not _is_ancestor(config.root, upstream, head_sha):
        reasons.append(f"{STALE} {upstream}; rebase, run the check again and push")
    where = gate.worktrees(config.root).get(head_sha)
    if where is None or not gate.counts_at(where, str(config.get("gates.marker_name")), head_sha):
        reasons.append(f"no green check marker for {head_sha[:12]}; run `harness-policy gate run` in its worktree")
    if fetched:
        commits = _commits(config.root, upstream, head_sha)
        own = config.env.get(str(config.get("identity.role_env")), "")
        others = sorted(_roles(config, commits) - {own}) if own else []
        if others:
            reasons.append(f"commits of role {', '.join(others)}; that role merges its own PR")
        reasons.extend(_message_problems(config, commits))
        problem = _codemap_problem(config, upstream, head_sha)
        if problem:
            reasons.append(problem)
    for pattern in config.get("identity.forbidden_attribution"):
        if re.search(pattern, pr.get("body") or "", re.M):
            reasons.append(f"the PR description has forbidden attribution ({pattern})")
    return reasons


def _has(root: Path, sha: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=root, capture_output=True).returncode == 0


def _is_ancestor(root: Path, ancestor: str, sha: str) -> bool:
    cmd = ["git", "merge-base", "--is-ancestor", ancestor, sha]
    return subprocess.run(cmd, cwd=root, capture_output=True).returncode == 0


def merge(config: Config, number: int, *, dry_run: bool = False) -> Report:
    track = tracker.tracker(config)
    if track is None:
        raise tracker.TrackerError("project.issue_tracker is none; the merge gate needs a tracker")
    report = Report(number)
    with merge_lock(config):
        pr = track.pr(number)
        reasons = _reasons(config, pr)
        attempts = int(config.get("gates.rebase_attempts") or 0) if config.get("gates.check_delta") else 0
        while attempts and len(reasons) == 1 and reasons[0].startswith(STALE):
            attempts -= 1
            if dry_run:
                reasons = _rebase(config, pr, report, dry_run=True)
                break
            reasons = _rebase(config, pr, report) or _reasons(config, pr)
        if reasons:
            raise Refused(reasons)
        head_sha = pr["head"]["sha"]
        if dry_run:
            report.notes.append(f"all checks pass for {head_sha[:12]}; not merged (dry run)")
            return report
        result = track.merge(number, str(config.get("git.merge_method")), head_sha)
        report.merged, report.sha = True, str(result.get("sha", ""))
        report.notes.append(f"merged #{number} ({config.get('git.merge_method')}) as {report.sha[:12]}")
        _after(config, track, pr, report)
    return report


def _names(root: Path, a: str, b: str) -> set[str]:
    return set(_git(root, "diff", "--name-only", "--no-renames", a, b).split("\n")) - {""}


def _rebase(config: Config, pr: dict[str, Any], report: Report, *, dry_run: bool = False) -> list[str]:
    """Bring a green PR head up to a moved default branch without running the whole check again.

    In the worktree that holds the head (its marker counts, so its tracked files are clean):

    - refuse when the PR has merge commits, or when a file the PR changes also changed on the default
      branch since the checked base (the merged file was never checked; run the full gate);
    - rebase onto the default branch; refuse and abort on a conflict;
    - make sure the rebased tree differs from the checked one only in the default branch's files;
    - run ``gates.check_delta`` for those files and write the marker for the rebased head;
    - push it with ``--force-with-lease`` on the checked head and update ``pr`` to the new head.

    Any failure before the push puts the worktree back on the checked head. Returns the refusal
    reasons (empty when the rebased head is pushed). ``dry_run`` stops after the file comparison."""
    remote, default = str(config.get("git.remote")), str(config.get("git.default_branch"))
    upstream, ref, old = f"{remote}/{default}", pr["head"]["ref"], pr["head"]["sha"]
    where = gate.worktrees(config.root)[old]
    target = _git(where, "rev-parse", upstream)
    base = _git(where, "merge-base", old, target)
    stale = f"{STALE} {upstream}"
    if _git(where, "rev-list", "--merges", f"{base}..{old}"):
        return [f"{stale}; the PR has merge commits, so the gate does not rebase it: rebase and run the check"]
    theirs, ours = _names(where, base, target), _names(where, base, old)
    overlap = sorted(theirs & ours)
    if overlap:
        shown = ", ".join(overlap[:5]) + (f" (+{len(overlap) - 5})" if len(overlap) > 5 else "")
        return [f"{stale}, and {default} changed files of the PR since the check ({shown}): rebase and run the check"]
    if dry_run:
        report.notes.append(
            f"would rebase {old[:12]} onto {target[:12]} and re-check {len(theirs)} file(s) changed on {default}"
        )
        return []
    if not _git(where, "symbolic-ref", "-q", "HEAD", check=False):
        return [f"{stale}; the worktree {where} has a detached head: rebase and run the check there"]
    if subprocess.run(["git", "rebase", "-q", target], cwd=where, capture_output=True, text=True).returncode:
        subprocess.run(["git", "rebase", "--abort"], cwd=where, capture_output=True)
        return [f"{stale}, and rebasing onto {target[:12]} conflicts: rebase by hand and run the check"]
    new = _git(where, "rev-parse", "HEAD")
    try:
        extra = sorted(_names(where, old, new) - theirs)
        if extra:
            raise Refused([f"{stale}; the rebased tree also differs in {', '.join(extra[:5])}: run the check"])
        code, cmd = gate.run_delta(config, where, sorted(theirs), base=target, rebased_from=old)
        if code:
            raise Refused([f"{stale}; the re-check for {default}'s changes failed (exit {code}): {cmd}"])
        lease = f"--force-with-lease=refs/heads/{ref}:{old}"
        push = subprocess.run(
            ["git", "push", "-q", lease, remote, f"HEAD:refs/heads/{ref}"], cwd=where, capture_output=True, text=True
        )
        if push.returncode:
            raise Refused([f"{stale}; pushing the rebased head failed: {push.stderr.strip() or push.returncode}"])
    except Refused as exc:
        _git(where, "reset", "-q", "--hard", old)
        return exc.reasons
    pr["head"]["sha"] = new
    report.notes.append(
        f"rebased {old[:12]} onto {target[:12]} ({default}), re-checked {len(theirs)} changed file(s) "
        f"({cmd}), pushed {new[:12]}"
    )
    return []


def _after(config: Config, track: tracker.GitHub, pr: dict[str, Any], report: Report) -> None:
    default = str(config.get("git.default_branch"))
    head_ref = pr["head"]["ref"]
    for child in track.open_prs():
        if child.base == head_ref:
            now = track.retarget(child.number, default)
            report.notes.append(
                f"retargeted #{child.number} to {now}" if now == default else f"#{child.number} still on {now}"
            )
    if config.get("git.delete_branch_on_merge"):
        try:
            track.delete_branch(head_ref)
            report.notes.append(f"deleted branch {head_ref}")
        except tracker.TrackerError as exc:
            report.notes.append(f"branch {head_ref} not deleted: {exc}")
    _remove_worktree(config, head_ref, report)
    for issue in _linked_issues(pr.get("body") or "", report.number):
        try:
            track.comment(issue, f"Merged in #{report.number} ({report.sha[:12]}).")
            report.notes.append(f"commented on #{issue}")
        except tracker.TrackerError as exc:
            report.notes.append(f"no comment on #{issue}: {exc}")


def _remove_worktree(config: Config, branch: str, report: Report) -> None:
    main = Path(_git(config.root, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent
    path: Path | None = None
    for line in _git(config.root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :])
        elif line == f"branch refs/heads/{branch}" and path is not None and path.resolve() != main.resolve():
            if _git(path, "status", "--porcelain", check=False):
                report.notes.append(f"kept worktree {path}: it has uncommitted changes")
            elif path.resolve() == config.root.resolve():
                report.notes.append(f"kept worktree {path}: the gate runs in it")
            else:
                _git(config.root, "worktree", "remove", str(path))
                report.notes.append(f"removed worktree {path}")
            return

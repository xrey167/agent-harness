"""`commit-msg` rules: subject, trailers, references, vendor attribution, agent identity (spec
policy-git-workflow). Every type, scope, trailer, pattern and role comes from the configuration.

A refusing rule can be overridden with ``<identity.override_env>=<reason>``: the hook then records
``<identity.override_trailer>: <reason>`` in the message (see ``record_override``).
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from harness_policy.config import Config
from harness_policy.globs import matches
from harness_policy.model import Event, Verdict
from harness_policy.rules import rule

_SUBJECT = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^()]*)\))?(?P<breaking>!)?: (?P<text>\S.*)$")
_GIT_MADE = ("Merge ", 'Revert "', "fixup! ", "squash! ", "amend! ")
_TRAILER = re.compile(r"^(?P<key>[A-Za-z][A-Za-z0-9-]*):\s*(?P<value>.*)$")
_SCISSORS = "# ------------------------ >8 ------------------------"
_NONE = re.compile(r"^none\b(?:\s*\((?P<reason>[^)]*\S[^)]*)\))?\s*$", re.I)
_ISSUE = re.compile(r"^(?:(?P<repo>[\w.-]+/[\w.-]+))?#(?P<num>\d+)$")
_CHANGE = re.compile(r"^(?P<dir>[\w./-]*?)changes/(?P<id>[a-z0-9][a-z0-9-]*)(?:#(?P<task>\d+(?:\.\d+)*))?$")


@dataclass(frozen=True)
class Message:
    subject: str
    body: str
    trailers: tuple[tuple[str, str], ...]
    text: str

    def values(self, key: str) -> list[str]:
        return [v for k, v in self.trailers if k.lower() == key.lower()]


def parse(raw: str) -> Message:
    """The message as git will record it: comment lines and everything below the scissors line dropped."""
    if _SCISSORS in raw:
        raw = raw[: raw.index(_SCISSORS)]
    lines = [ln.rstrip() for ln in raw.splitlines() if not ln.startswith("#")]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    subject = lines[0] if lines else ""
    rest = lines[1:]
    trailers: list[tuple[str, str]] = []
    if rest:
        start = len(rest)
        while start > 0 and rest[start - 1]:
            start -= 1
        block = rest[start:]
        if block and _TRAILER.match(block[0]) and all(_TRAILER.match(b) or b[:1].isspace() for b in block):
            for line in block:
                m = _TRAILER.match(line)
                if m:
                    trailers.append((m["key"], m["value"].strip()))
                elif trailers:
                    k, v = trailers[-1]
                    trailers[-1] = (k, f"{v} {line.strip()}")
            rest = rest[:start]
    return Message(subject, "\n".join(rest).strip(), tuple(trailers), "\n".join(lines))


def _git_made(subject: str) -> bool:
    return subject.startswith(_GIT_MADE)


def _type(msg: Message) -> str | None:
    m = _SUBJECT.match(msg.subject)
    return m["type"] if m else None


def _deny(rule_id: str, message: str, suggest: str = "") -> Verdict:
    return Verdict("deny", rule_id, message, suggest)


@rule("commit.subject", ["commit-msg"])
def subject(config: Config, event: Event) -> Verdict | None:
    msg = parse(event.text)
    if not msg.subject:
        return _deny("commit.subject", "empty commit message")
    limit = config.get("commit.subject_max")
    if len(msg.subject) > limit:
        return _deny("commit.subject", f"subject is {len(msg.subject)} characters, the limit is {limit}")
    if _git_made(msg.subject):
        return None
    types = config.get("commit.types")
    m = _SUBJECT.match(msg.subject)
    if not m:
        return _deny(
            "commit.subject",
            f"subject {msg.subject!r} is not `type(scope): subject`",
            f"start with one of: {', '.join(types)}",
        )
    if m["type"] not in types:
        return _deny("commit.subject", f"type {m['type']!r} is not configured", f"one of: {', '.join(types)}")
    scope = m["scope"]
    scopes = config.get("commit.scopes", [])
    if scope is None or scope == "":
        if config.get("commit.scope_required"):
            hint = f"one of: {', '.join(scopes)}" if scopes else "add a scope"
            return _deny("commit.subject", "the subject needs a scope", hint)
        return None
    if scopes and scope not in scopes:
        return _deny("commit.subject", f"scope {scope!r} is not configured", f"one of: {', '.join(scopes)}")
    if not re.match(config.get("commit.scope_pattern"), scope):
        return _deny("commit.subject", f"scope {scope!r} does not match {config.get('commit.scope_pattern')}")
    return None


@rule("commit.trailers", ["commit-msg"])
def trailers(config: Config, event: Event) -> Verdict | None:
    msg = parse(event.text)
    if _git_made(msg.subject):
        return None
    kind = _type(msg) or ""
    none_ok = kind in config.get("commit.none_allowed_for")
    problems: list[str] = []
    for key in config.get("commit.required_trailers"):
        values = msg.values(key)
        if not values or not any(v.strip() for v in values):
            problems.append(f"missing trailer `{key}:`")
            continue
        for value in values:
            none = _NONE.match(value)
            if none and not none["reason"]:
                problems.append(f"`{key}: none` needs a reason: `{key}: none (<why>)`")
            elif none and not none_ok:
                allowed = ", ".join(config.get("commit.none_allowed_for")) or "no type"
                problems.append(f"`{key}: none` is allowed only for {allowed}, not for {kind or 'this commit'}")
    if problems:
        return _deny(
            "commit.trailers",
            "; ".join(problems),
            "end the message with " + ", ".join(f"`{k}: ...`" for k in config.get("commit.required_trailers")),
        )
    return None


@rule("commit.vendor_attribution", ["commit-msg"])
def vendor_attribution(config: Config, event: Event) -> Verdict | None:
    msg = parse(event.text)
    for line in msg.text.splitlines():
        for pattern in config.get("identity.forbidden_attribution"):
            if re.search(pattern, line):
                return _deny(
                    "commit.vendor_attribution",
                    f"attribution line not allowed here: {line.strip()!r}",
                    f"remove it; agent commits carry `{config.get('identity.agent_trailer')}:` instead",
                )
    return None


def agent_session(config: Config) -> str | None:
    """The tool whose session this is, from the configured environment variables; None for a human."""
    env = config.env
    if env.get(config.get("identity.role_env")):
        return "agent"
    for tool, names in config.get("identity.agent_env").items():
        if any(env.get(n) for n in names):
            return tool
    return None


def known_roles(config: Config) -> list[str]:
    roles = set(config.get("roles.extra"))
    root = config.root
    for pattern in config.get("roles.source"):
        for path in root.rglob("*"):
            if path.is_file() and matches(path.relative_to(root).as_posix(), pattern):
                roles.add(path.stem)
    return sorted(roles)


@rule("commit.agent_identity", ["commit-msg"])
def agent_identity(config: Config, event: Event) -> Verdict | None:
    tool = agent_session(config)
    if tool is None:
        return None
    msg = parse(event.text)
    key = config.get("identity.agent_trailer")
    values = msg.values(key)
    form = f"`{key}: <role> ({tool})`"
    if not values:
        return _deny("commit.agent_identity", f"an agent commit needs the trailer {form}", f"add {form}")
    roles = known_roles(config)
    role = values[-1].split()[0] if values[-1].split() else ""
    wanted_role = config.env.get(config.get("identity.role_env"), "")
    if roles and role not in roles:
        return _deny("commit.agent_identity", f"unknown role {role!r} in `{key}:`", f"one of: {', '.join(roles)}")
    if wanted_role and role != wanted_role:
        return _deny("commit.agent_identity", f"`{key}:` names {role!r}, the session's role is {wanted_role!r}")
    name, email = config.get("identity.coauthor_name"), config.get("identity.coauthor_email")
    if name and email:
        line = f"{name} <{email}>"
        if not any(v == line for v in msg.values("Co-Authored-By")):
            return _deny(
                "commit.agent_identity", "an agent commit needs its co-author line", f"add `Co-Authored-By: {line}`"
            )
    return None


def _git_dir(root: Path) -> Path | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--absolute-git-dir"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None


def issue_cache(config: Config) -> set[int] | None:
    """Issue numbers from ``<git-dir>/harness/issues.json`` (``{"issues": [..]}``); None when there is none."""
    git_dir = _git_dir(config.root)
    if git_dir is None:
        return None
    path = git_dir / "harness" / "issues.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    issues = data.get("issues") if isinstance(data, dict) else None
    if not isinstance(issues, list):
        return None
    return {int(n) for n in issues if isinstance(n, int) or (isinstance(n, str) and n.isdigit())}


def _task_listed(tasks: Path, task: str) -> bool:
    try:
        text = tasks.read_text(encoding="utf-8")
    except OSError:
        return False
    return re.search(rf"^\s*- \[[ xX]\] {re.escape(task)}\b", text, re.M) is not None


@rule("commit.refs", ["commit-msg"])
def refs(config: Config, event: Event) -> Verdict | None:
    """Offline: issue references against the local cache (form only without one), OpenSpec change and
    task references against the working tree."""
    msg = parse(event.text)
    if _git_made(msg.subject):
        return None
    repo = config.get("project.repo")
    tracker = config.get("project.issue_tracker")
    cache = issue_cache(config) if tracker else None
    spec_dir = config.root / config.get("openspec.dir")
    problems: list[str] = []
    for value in msg.values("Refs"):
        if _NONE.match(value):
            continue  # `none` is judged by commit.trailers
        for token in (t.strip() for t in re.split(r"[,\s]+", value)):
            if not token:
                continue
            issue = _ISSUE.match(token)
            if issue:
                own = issue["repo"] in (None, repo)
                if own and cache is not None and int(issue["num"]) not in cache:
                    problems.append(f"issue {token} is not in the issue cache")
                continue
            change = _CHANGE.match(token)
            if change:
                folder = spec_dir / "changes" / change["id"]
                archived = list((spec_dir / "changes" / "archive").glob(f"*-{change['id']}"))
                where = folder if folder.is_dir() else (archived[0] if archived else None)
                if where is None:
                    problems.append(f"no OpenSpec change {change['id']!r}")
                elif change["task"] and not _task_listed(where / "tasks.md", change["task"]):
                    problems.append(f"task {change['task']} is not in {change['id']}/tasks.md")
                continue
            problems.append(
                f"reference {token!r} is neither an issue (#12) nor an OpenSpec change (openspec/changes/<id>)"
            )
    if problems:
        hint = "refresh the issue cache with `harness-policy pr-status`" if cache is not None else ""
        return _deny("commit.refs", "; ".join(problems), hint)
    return None


def record_override(config: Config, event: Event, verdict: Verdict) -> Verdict:
    """A refused commit with ``<override_env>=<reason>`` passes and records the reason as a trailer in
    the message file; the variable set but empty is refused."""
    name = config.get("identity.override_env")
    if verdict.decision not in ("deny", "ask") or name not in config.env:
        return verdict
    reason = config.env[name].strip()
    if not reason:
        return _deny("commit.override", f"{name} needs a reason", f"{name}='<why the rule does not apply>'")
    key = config.get("identity.override_trailer")
    path = Path(event.args[0])
    text = path.read_text(encoding="utf-8").rstrip("\n")
    msg = parse(text)
    separator = "\n" if msg.trailers else "\n\n"
    path.write_text(f"{text}{separator}{key}: {reason}\n", encoding="utf-8")
    return Verdict("warn", verdict.rule, f"overridden ({key}: {reason}): {verdict.message}")

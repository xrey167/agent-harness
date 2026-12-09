"""PR creation (rule ``pr.limits``, design D8).

A command matching ``pr.create_patterns`` in an agent session counts the open PRs: it is refused when
the repository has ``pr.max_open_total`` or the session's role (``identity.role_env``) has
``pr.max_open_per_role`` (counted by the ``pr.role_label`` label). Without the role label in the
command, it goes through with a warning that names the label to add. When the tracker cannot be read
the call needs approval.
"""

from __future__ import annotations

from harness_policy import tracker
from harness_policy.checks.commit import agent_session
from harness_policy.checks.guards import _regex, normalise
from harness_policy.config import Config
from harness_policy.model import Event, Verdict
from harness_policy.rules import rule

RULE = "pr.limits"


@rule(RULE, ["bash"])
def limits(config: Config, event: Event) -> Verdict | None:
    command = normalise(event.command)
    if not any(_regex(p).search(command) for p in config.get("pr.create_patterns")):
        return None
    if agent_session(config) is None:
        return None
    try:
        track = tracker.tracker(config)
        prs = track.open_prs() if track else []
    except tracker.TrackerError as exc:
        return Verdict("ask", RULE, f"cannot count the open pull requests: {exc}")
    role = config.env.get(str(config.get("identity.role_env")), "")
    total = int(config.get("pr.max_open_total"))
    if len(prs) >= total:
        return Verdict(
            "deny", RULE, f"{len(prs)} pull requests are open, the limit is {total}", "merge or close one first"
        )
    label = str(config.get("pr.role_label")).replace("{role}", role) if role else ""
    if role:
        own = [pr for pr in prs if tracker.role_of(config, pr) == role]
        per_role = int(config.get("pr.max_open_per_role"))
        if len(own) >= per_role:
            listed = ", ".join(f"#{pr.number} {pr.title}" for pr in own)
            return Verdict(
                "deny",
                RULE,
                f"role {role} has {len(own)} open pull requests, the limit is {per_role}: {listed}",
                "merge or close one of them first",
            )
        if label not in command:
            return Verdict("warn", RULE, f"the pull request needs the label {label!r}", f"add the label {label}")
    return None

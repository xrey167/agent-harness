"""pre-push: the pushed head must have a green check (rule ``push.check_marker``, design D5).

A marker for the pushed SHA with no tracked file changed lets the push through without running the
check again. Without one, the check (``gates.check_changed``, else ``gates.check``, under
``gates.heavy_guard``) runs once at the root; the push goes through only when it passes. A branch
other than the checked-out head cannot be checked here and is refused with the way to check it.
"""

from __future__ import annotations

from harness_policy import gate
from harness_policy.config import Config
from harness_policy.model import Event, Verdict
from harness_policy.rules import rule

RULE = "push.check_marker"


def _pushed(stdin: str) -> list[tuple[str, str]]:
    """(local ref, local SHA) of each ref line that pushes a commit (deletions have an all-zero SHA)."""
    out = []
    for line in stdin.splitlines():
        parts = line.split()
        if len(parts) == 4 and set(parts[1]) != {"0"}:
            out.append((parts[0], parts[1]))
    return out


@rule(RULE, ["pre-push"])
def check_marker(config: Config, event: Event) -> Verdict | None:
    pushed = _pushed(event.stdin)
    if not pushed or not (config.get("gates.check_changed") or config.get("gates.check")):
        return None
    todo = [(ref, sha) for ref, sha in pushed if not gate.marker_counts_for(config, sha)]
    if not todo:
        return None
    try:
        now = gate.head(config.root)
    except gate.GateError as exc:
        return Verdict("deny", RULE, str(exc))
    other = [ref for ref, sha in todo if sha != now.sha]
    if other:
        return Verdict(
            "deny",
            RULE,
            f"{', '.join(other)} is not the checked-out head, so its check cannot run here",
            "check it out, run `harness-policy gate run`, then push",
        )
    if not now.clean:
        return Verdict(
            "deny",
            RULE,
            "tracked files differ from the pushed head, so a check now would not test what is pushed",
            "commit or stash them, then push again",
        )
    code, cmd = gate.run(config)
    if code != 0:
        return Verdict(
            "deny", RULE, f"the check failed (exit {code}): {cmd}", "fix it; `harness-policy gate run` re-checks"
        )
    return None

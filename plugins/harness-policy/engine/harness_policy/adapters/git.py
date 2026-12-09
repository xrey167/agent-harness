"""git hooks (pre-commit, commit-msg, pre-push).

In: the hook's arguments (commit-msg: the message file; pre-push: remote name and URL) and, for
pre-push, the ref lines on stdin. Out: a refusal exits 1 with the reason on stderr; warnings go to
stderr with exit 0. git hooks have no "ask": it is refused (fail closed).
"""

from __future__ import annotations

from pathlib import Path

from harness_policy.adapters import Adapter, Output, register
from harness_policy.model import Event, PayloadError, Verdict

_REF_LINE_FIELDS = 4


@register
class GitAdapter(Adapter):
    name = "git"
    hooks = ("pre-commit", "commit-msg", "pre-push")

    def parse(self, hook: str | None, args: list[str], stdin: str) -> Event:
        if hook not in self.hooks:
            raise PayloadError(f"unsupported git hook {hook!r} (known: {', '.join(self.hooks)})")
        cwd = str(Path.cwd())
        if hook == "pre-commit":
            return Event(tool=self.name, kind="pre-commit", hook=hook, cwd=cwd, args=tuple(args))
        if hook == "commit-msg":
            if len(args) != 1:
                raise PayloadError("commit-msg: expected the message file as the only argument")
            try:
                message = Path(args[0]).read_text(encoding="utf-8")
            except OSError as exc:
                raise PayloadError(f"commit-msg: cannot read {args[0]}: {exc}") from exc
            return Event(
                tool=self.name, kind="commit-msg", hook=hook, cwd=cwd, args=tuple(args), text=message
            )
        if len(args) != 2:
            raise PayloadError("pre-push: expected remote name and URL")
        for line in stdin.splitlines():
            if line.strip() and len(line.split()) != _REF_LINE_FIELDS:
                raise PayloadError(f"pre-push: unexpected ref line {line!r}")
        return Event(tool=self.name, kind="pre-push", hook=hook, cwd=cwd, args=tuple(args), stdin=stdin)

    def emit(self, verdict: Verdict, event: Event | None, hook: str | None) -> Output:
        if verdict.decision == "allow":
            return Output()
        if verdict.decision == "warn":
            return Output(0, "", f"warning: {verdict.text()}")
        return Output(1, "", verdict.text())

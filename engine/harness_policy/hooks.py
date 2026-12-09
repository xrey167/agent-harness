"""One hook call: configuration, adapter, rules, answer — failing closed at every step.

- Invalid configuration: the call is held (``ask``; tools without "ask" refuse) and the message
  says how to see the bad keys.
- Payload the adapter cannot read: rule ``engine.payload`` (default ``error``: refused).
- A rule or the engine raising: refused.
- An adapter disabled in configuration: a silent no-op, so a hook file left behind does nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path

from harness_policy import adapters
from harness_policy.config import ConfigError, load
from harness_policy.model import Event, FileChange, Kind, PayloadError, Verdict
from harness_policy.rules import apply_severity, evaluate

CONFIG_HINT = "run `harness-policy config check` to see the invalid keys"


def run_hook(
    adapter_name: str,
    hook: str | None,
    args: list[str],
    stdin: str,
    *,
    root: Path | None = None,
    env: Mapping[str, str] | None = None,
    flags: Iterable[str] = (),
    config_path: Path | None = None,
) -> adapters.Output:
    try:
        adapter = adapters.get(adapter_name)
    except KeyError as exc:
        return adapters.Output(2, "", f"harness-policy: {exc.args[0]}")

    try:
        config = load(root, env=env, flags=flags, config_path=config_path)
    except ConfigError as exc:
        reason = "harness configuration invalid: " + "; ".join(exc.errors)
        return adapter.emit(Verdict("ask", "engine.config", reason, CONFIG_HINT), None, hook)

    if adapter_name not in config.get("adapters.enabled"):
        return adapters.Output()

    try:
        event = adapter.parse(hook, args, stdin)
    except PayloadError as exc:
        verdict = apply_severity(
            Verdict("deny", "engine.payload", f"hook payload not understood: {exc}"),
            config.severity("engine.payload"),
        )
        return adapter.emit(verdict or Verdict("allow", "engine.payload"), None, hook)

    try:
        import harness_policy.checks  # noqa: F401  (registers the rules)

        verdict = evaluate(config, event)
        if event.kind == "commit-msg":
            from harness_policy.checks.commit import record_override

            verdict = record_override(config, event, verdict)
    except Exception as exc:  # the engine itself failed: never let the call through silently
        verdict = Verdict("deny", "engine.internal", f"policy engine failed: {type(exc).__name__}: {exc}")
    return adapter.emit(verdict, event, hook)


def check_direct(
    kind: Kind,
    *,
    command: str = "",
    paths: Iterable[str] = (),
    cwd: str = "",
    root: Path | None = None,
    env: Mapping[str, str] | None = None,
    flags: Iterable[str] = (),
    config_path: Path | None = None,
) -> Verdict:
    """The verdict for one command or set of files without a tool in between (CLI `bash`, `edit`,
    `format`). Raises ``ConfigError`` on invalid configuration; a failing rule is refused."""
    config = load(root, env=env, flags=flags, config_path=config_path)
    event = Event(
        tool="cli",
        kind=kind,
        hook=kind,
        cwd=cwd or str(Path.cwd()),
        command=command,
        files=tuple(FileChange(p) for p in paths),
    )
    import harness_policy.checks  # noqa: F401  (registers the rules)

    return evaluate(config, event)

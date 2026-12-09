"""Command line of the harness policy engine.

    harness-policy [--root DIR] [--config FILE] [--set KEY=VALUE ...] config show [--json] [KEY]
    harness-policy ... config get KEY
    harness-policy ... config check
    harness-policy ... config render [--check]         (tool configuration files of the enabled adapters)
    harness-policy ... hook ADAPTER [HOOK] [ARGS...]   (payload on stdin; answer in the tool's protocol)
    harness-policy ... bash COMMAND                    (would the guards let this command through?)
    harness-policy ... edit PATH...                    (may an agent edit these files?)
    harness-policy ... format PATH...                  (run the configured formatters on these files)
    harness-policy ... gate run [--full]               (the configured check; a green run writes the marker)
    harness-policy ... gate status                     (does the marker count for the current head?)
    harness-policy ... pr-status [--json]              (open PRs, stale ones; refreshes the issue cache)
    harness-policy ... pr-merge N [--dry-run]          (the merge gate: check, merge, clean up)

Exit codes of `config`: 0 fine, 1 invalid configuration, 2 usage error. `hook` exits as the
adapter's protocol says (see adapters/). `bash`, `edit`, `format`: 0 allowed (a warning goes to
stderr), 1 refused, 2 usage error or invalid configuration, 3 needs the user's approval.
`gate run` exits with the check's status (2 when none is configured); `gate status` 0 green, 1 not.
`pr-status` 0, 1 when a PR is stale or has conflicts, 2 when the tracker cannot be read.
`pr-merge` 0 merged (or would merge), 1 refused, 2 the tracker or git failed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from harness_policy import VERSION
from harness_policy.config import ConfigError, check, load
from harness_policy.hooks import check_direct, run_hook
from harness_policy.model import Kind


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="harness-policy", description="Project-neutral agent harness policy.")
    p.add_argument("--version", action="version", version=f"harness-policy {VERSION}")
    p.add_argument("--root", type=Path, help="project root (default: $CLAUDE_PROJECT_DIR, git top level, cwd)")
    p.add_argument("--config", type=Path, help="project configuration file (default: <root>/harness.toml)")
    p.add_argument(
        "--set",
        dest="flags",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override one value for this call (TOML literal or plain text)",
    )
    sub = p.add_subparsers(dest="command", required=True)

    cfg = sub.add_parser("config", help="show, read or check the effective configuration")
    cfg_sub = cfg.add_subparsers(dest="action", required=True)
    show = cfg_sub.add_parser("show", help="every value with the layer it came from")
    show.add_argument("key", nargs="?", help="only this key or table")
    show.add_argument("--json", action="store_true", help="JSON: {key: {value, source}}")
    get = cfg_sub.add_parser("get", help="one value (strings plain, others as JSON)")
    get.add_argument("key")
    cfg_sub.add_parser("check", help="validate; exit 1 and name every bad key")
    rnd = cfg_sub.add_parser("render", help="write the tool configuration files of the enabled adapters")
    rnd.add_argument("--check", action="store_true", help="write nothing; exit 1 when a file has drifted")

    hook = sub.add_parser("hook", help="answer one hook call of a tool (payload on stdin)")
    hook.add_argument("adapter", help="claude, codex or git")
    hook.add_argument("hook", nargs="?", help="hook name (git: pre-commit, commit-msg, pre-push)")
    hook.add_argument("hook_args", nargs="*", help="the hook's own arguments (git)")
    for name, help_text in (
        ("edit", "may an agent edit these files? (generated and pinned paths)"),
        ("format", "run the configured formatters on these files"),
    ):
        direct = sub.add_parser(name, help=help_text)
        direct.add_argument("paths", nargs="+", metavar="PATH")
    gate_p = sub.add_parser("gate", help="run the configured check or show its marker")
    gate_sub = gate_p.add_subparsers(dest="action", required=True)
    gate_run = gate_sub.add_parser("run", help="run gates.check_changed (or gates.check) under gates.heavy_guard")
    gate_run.add_argument("--full", action="store_true", help="prefer gates.check")
    gate_sub.add_parser("status", help="does the marker count for the current head?")
    prs = sub.add_parser("pr-status", help="open PRs with role, marker, age, conflicts; refresh the issue cache")
    prs.add_argument("--json", action="store_true", help="one JSON list of PRs")
    prm = sub.add_parser("pr-merge", help="the merge gate: check the PR, merge it, clean up after it")
    prm.add_argument("number", type=int)
    prm.add_argument("--dry-run", action="store_true", help="check only")
    bash = sub.add_parser("bash", help="would the configured guards let this command through?")
    bash.add_argument("words", nargs="+", metavar="COMMAND", help="the command line (quote it, or put it after --)")
    return p


EXIT = {"allow": 0, "warn": 0, "deny": 1, "ask": 3}
KINDS: dict[str, Kind] = {"bash": "bash", "edit": "edit", "format": "post-edit"}


def _direct(args: argparse.Namespace) -> int:
    try:
        verdict = check_direct(
            KINDS[args.command],
            command=" ".join(getattr(args, "words", [])),
            paths=getattr(args, "paths", []),
            root=args.root,
            flags=args.flags,
            config_path=args.config,
        )
    except ConfigError as exc:
        print("harness-policy: invalid configuration", file=sys.stderr)
        for err in exc.errors:
            print(f"  {err}", file=sys.stderr)
        return 2
    if verdict.decision == "allow":
        print("allowed")
    else:
        label = {"warn": "warning", "deny": "refused", "ask": "needs approval"}[verdict.decision]
        print(f"{label}: {verdict.text()}", file=sys.stderr if verdict.decision == "warn" else sys.stdout)
    return EXIT[verdict.decision]


def _gate(args: argparse.Namespace) -> int:
    from harness_policy import gate

    try:
        config = load(args.root, flags=args.flags, config_path=args.config)
        if args.action == "status":
            print(gate.describe(config))
            return 0 if gate.marker_counts_for(config, gate.head(config.root).sha) else 1
        code, cmd = gate.run(config, full=args.full)
    except ConfigError as exc:
        print("harness-policy: invalid configuration", file=sys.stderr)
        for err in exc.errors:
            print(f"  {err}", file=sys.stderr)
        return 2
    except gate.GateError as exc:
        print(f"harness-policy: {exc}", file=sys.stderr)
        return 2
    print(f"{'green' if code == 0 else f'failed (exit {code})'}: {cmd}", file=sys.stderr)
    return code


def _pr_status(args: argparse.Namespace) -> int:
    from harness_policy import pr, tracker

    try:
        config = load(args.root, flags=args.flags, config_path=args.config)
        rows, issues = pr.status(config)
    except ConfigError as exc:
        print("harness-policy: invalid configuration", file=sys.stderr)
        for err in exc.errors:
            print(f"  {err}", file=sys.stderr)
        return 2
    except tracker.TrackerError as exc:
        print(f"harness-policy: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([r.as_dict() for r in rows], indent=2))
    else:
        print(pr.table(rows))
        print(f"issue cache: {issues} numbers", file=sys.stderr)
    return 1 if any(r.stale or r.conflicts == "yes" for r in rows) else 0


def _pr_merge(args: argparse.Namespace) -> int:
    from harness_policy import gate, merge, tracker

    try:
        config = load(args.root, flags=args.flags, config_path=args.config)
        report = merge.merge(config, args.number, dry_run=args.dry_run)
    except ConfigError as exc:
        print("harness-policy: invalid configuration", file=sys.stderr)
        for err in exc.errors:
            print(f"  {err}", file=sys.stderr)
        return 2
    except merge.Refused as exc:
        print(f"harness-policy: merge gate refused #{args.number}:", file=sys.stderr)
        for reason in exc.reasons:
            print(f"  - {reason}", file=sys.stderr)
        return 1
    except (tracker.TrackerError, gate.GateError) as exc:
        print(f"harness-policy: {exc}", file=sys.stderr)
        return 2
    for note in report.notes:
        print(note)
    return 0


def _render(config: Any, *, check_only: bool) -> int:
    from harness_policy import render

    try:
        check(config)
    except ConfigError as exc:
        print("harness-policy: invalid configuration", file=sys.stderr)
        for err in exc.errors:
            print(f"  {err}", file=sys.stderr)
        return 1
    files = render.render(config)
    rel = {p: p.relative_to(config.root).as_posix() for p in files}
    problems = render.verify_with_tools(files)
    for problem in problems:
        print(f"harness-policy: {problem}", file=sys.stderr)
    if check_only:
        stale = render.drift(files)
        for path in stale:
            print(f"harness-policy: {rel[path]} is stale; run `harness-policy config render`", file=sys.stderr)
        if not stale and not problems:
            print(f"rendered files up to date ({', '.join(rel.values()) or 'none'})")
        return 1 if stale or problems else 0
    for path in render.write(files):
        print(f"wrote {rel[path]}")
    return 1 if problems else 0


def _fmt(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command in KINDS:
        return _direct(args)
    if args.command == "gate":
        return _gate(args)
    if args.command == "pr-status":
        return _pr_status(args)
    if args.command == "pr-merge":
        return _pr_merge(args)
    if args.command == "hook":
        # Git gives a payload on stdin only to pre-push; reading it for any other git hook would wait on
        # whatever stdin the caller left open.
        wants_stdin = args.adapter != "git" or args.hook == "pre-push"
        stdin = "" if not wants_stdin or sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
        out = run_hook(
            args.adapter,
            args.hook,
            args.hook_args,
            stdin,
            root=args.root,
            flags=args.flags,
            config_path=args.config,
        )
        if out.stdout:
            print(out.stdout)
        if out.stderr:
            print(out.stderr, file=sys.stderr)
        return out.exit_code
    try:
        config = load(args.root, flags=args.flags, config_path=args.config)
    except ConfigError as exc:
        print("harness-policy: invalid configuration", file=sys.stderr)
        for err in exc.errors:
            print(f"  {err}", file=sys.stderr)
        return 1

    if args.command == "config":
        if args.action == "check":
            files = ", ".join(f"{k}={v}" for k, v in config.files.items() if v)
            print(f"configuration ok ({files})")
            return 0
        if args.action == "render":
            return _render(config, check_only=args.check)
        if args.action == "get":
            try:
                print(_fmt(config.get(args.key)))
            except KeyError:
                print(f"harness-policy: no key {args.key!r}", file=sys.stderr)
                return 2
            return 0
        rows = [(k, v, s) for k, v, s in config.flat() if not args.key or k == args.key or k.startswith(args.key + ".")]
        if args.key and not rows:
            print(f"harness-policy: no key {args.key!r}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps({k: {"value": v, "source": s} for k, v, s in rows}, indent=2, ensure_ascii=False))
        else:
            width = max((len(k) for k, _, _ in rows), default=0)
            for k, v, s in rows:
                print(f"{k.ljust(width)} = {_fmt(v)}  [{s}]")
        return 0
    return 2

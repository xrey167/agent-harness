"""Engine skeleton: adapters (Claude, Codex, git), rule evaluation, fail-closed paths.

Payloads here follow the documented hook shapes; the recorded payloads of real sessions are replayed in
test_payloads.py (evals/fixtures/hooks/).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from harness_policy import adapters, rules
from harness_policy.config import load
from harness_policy.hooks import run_hook
from harness_policy.model import Event, PayloadError, Verdict, combine

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "engine" / "bin" / "harness-policy"
CONFIG = '[project]\nname = "Demo"\nrepo = "demo/demo"\n[adapters]\nenabled = ["claude", "codex", "git"]\n'


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "harness.toml").write_text(CONFIG, encoding="utf-8")
    return tmp_path


def env(root: Path, **extra: str) -> dict[str, str]:
    return {"HOME": str(root / "home"), **extra}


def claude(hook: str = "PreToolUse", tool: str = "Bash", **tool_input: object) -> str:
    return json.dumps(
        {
            "hook_event_name": hook,
            "tool_name": tool,
            "tool_input": tool_input,
            "cwd": "/w",
            "session_id": "s1",
        }
    )


def codex(tool: str = "shell", **tool_input: object) -> str:
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input})


PATCH = "*** Begin Patch\n*** Update File: src/a.py\n@@\n-x\n+y\n*** Add File: docs/b.md\n+hi\n*** End Patch\n"


@pytest.fixture
def deny_just_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stand-in rule under a real rule id: refuses `just check` outside heavy-guard."""

    def fn(config, event: Event) -> Verdict | None:
        if "just check" in event.command:
            return Verdict(
                "deny",
                "bash.heavy",
                "heavy job outside the guard",
                "workspace/tools/heavy-guard.sh -- just check",
            )
        return None

    monkeypatch.setitem(rules._REGISTRY, "bash.heavy", rules.Rule("bash.heavy", frozenset({"bash"}), fn))


# ---------------------------------------------------------------- registry


def test_builtin_adapters_registered() -> None:
    assert adapters.names() == ["claude", "codex", "git"]
    with pytest.raises(KeyError, match="unknown adapter"):
        adapters.get("cursor")


# ---------------------------------------------------------------- Claude parsing


def test_claude_bash_and_edits() -> None:
    a = adapters.get("claude")
    ev = a.parse(None, [], claude(command="just check"))
    assert (ev.kind, ev.command, ev.cwd, ev.session) == ("bash", "just check", "/w", "s1")
    ev = a.parse(None, [], claude(tool="Edit", file_path="a.py", old_string="x", new_string="y"))
    assert ev.kind == "edit" and ev.files[0].path == "a.py" and ev.files[0].new_text == "y"
    ev = a.parse(None, [], claude(tool="Write", file_path="b.md", content="hi"))
    assert ev.files[0].new_text == "hi" and ev.files[0].old_text is None
    ev = a.parse(
        None,
        [],
        claude(tool="MultiEdit", file_path="c.py", edits=[{"old_string": "1", "new_string": "2"}] * 2),
    )
    assert len(ev.files) == 2
    ev = a.parse(None, [], claude(hook="PostToolUse", tool="Edit", file_path="a.py", old_string="x", new_string="y"))
    assert ev.kind == "post-edit"
    ev = a.parse(None, [], claude(tool="Read", file_path="a.py"))
    assert ev.kind == "other"
    ev = a.parse(None, [], json.dumps({"hook_event_name": "SessionStart", "source": "startup"}))
    assert ev.kind == "session-start"


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        "[1, 2]",
        json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}),  # no hook name
        json.dumps({"hook_event_name": "Teleport", "tool_name": "Bash", "tool_input": {}}),
        json.dumps({"hook_event_name": "PreToolUse", "tool_input": {"command": "ls"}}),  # no tool name
        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": "ls"}),
        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": 3}}),
        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": "a"}}),
        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "MultiEdit", "tool_input": {"file_path": "a"}}),
    ],
)
def test_claude_unknown_payloads_raise(payload: str) -> None:
    with pytest.raises(PayloadError):
        adapters.get("claude").parse(None, [], payload)


def test_hook_argument_must_match_payload() -> None:
    with pytest.raises(PayloadError, match="called with a PostToolUse payload"):
        adapters.get("claude").parse("PreToolUse", [], claude(hook="PostToolUse", command="ls"))


# ---------------------------------------------------------------- Codex parsing


def test_codex_shell_forms_and_patch() -> None:
    a = adapters.get("codex")
    assert a.parse(None, [], codex(command="just check")).command == "just check"
    assert a.parse(None, [], codex(command=["bash", "-lc", "just check"])).command == "just check"
    assert a.parse(None, [], codex(tool="exec_command", cmd=["git", "push", "-f"])).command == "git push -f"
    ev = a.parse(None, [], codex(tool="apply_patch", input=PATCH))
    assert (ev.kind, [f.path for f in ev.files]) == ("edit", ["src/a.py", "docs/b.md"])
    with pytest.raises(PayloadError):
        a.parse(None, [], codex(command={"x": 1}))
    with pytest.raises(PayloadError, match="no file headers"):
        a.parse(None, [], codex(tool="apply_patch", input="garbage"))


# ---------------------------------------------------------------- git parsing


def test_git_hooks(tmp_path: Path) -> None:
    a = adapters.get("git")
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_text("feat(x): y\n", encoding="utf-8")
    assert a.parse("commit-msg", [str(msg)], "").text == "feat(x): y\n"
    ev = a.parse("pre-push", ["origin", "url"], "refs/heads/a 1111 refs/heads/a 0000\n")
    assert ev.kind == "pre-push" and ev.args == ("origin", "url")
    assert a.parse("pre-commit", [], "").kind == "pre-commit"
    for hook, args, stdin in [
        ("post-merge", [], ""),
        ("commit-msg", [], ""),
        ("commit-msg", [str(tmp_path / "missing")], ""),
        ("pre-push", ["origin"], ""),
        ("pre-push", ["origin", "url"], "only two fields\n"),
    ]:
        with pytest.raises(PayloadError):
            a.parse(hook, args, stdin)


# ---------------------------------------------------------------- protocols


def test_claude_protocol_never_answers_allow() -> None:
    a = adapters.get("claude")
    ev = a.parse(None, [], claude(command="ls"))
    assert a.emit(Verdict("allow", "x"), ev, None).stdout == ""
    deny = json.loads(a.emit(Verdict("deny", "bash.heavy", "no", "do this"), ev, None).stdout)
    assert deny["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "do this" in deny["hookSpecificOutput"]["permissionDecisionReason"]
    ask = json.loads(a.emit(Verdict("ask", "r.x", "hmm"), ev, None).stdout)
    assert ask["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert "systemMessage" in json.loads(a.emit(Verdict("warn", "r.x", "careful"), ev, None).stdout)
    post = a.parse(None, [], claude(hook="PostToolUse", tool="Write", file_path="a", content="b"))
    assert json.loads(a.emit(Verdict("deny", "r.x", "fix it"), post, None).stdout)["decision"] == "block"


@pytest.mark.parametrize(("name", "code"), [("codex", 2), ("git", 1)])
def test_tools_without_ask_refuse_it(name: str, code: int) -> None:
    a = adapters.get(name)
    assert a.emit(Verdict("ask", "r.x", "hmm"), None, None).exit_code == code
    assert a.emit(Verdict("deny", "r.x", "no"), None, None).exit_code == code
    warn = a.emit(Verdict("warn", "r.x", "careful"), None, None)
    assert warn.exit_code == 0 and "careful" in warn.stderr


# ---------------------------------------------------------------- rules and severity


def test_combine_takes_the_most_severe() -> None:
    assert combine([]).decision == "allow"
    v = combine([Verdict("warn", "a.b", "w"), Verdict("deny", "c.d", "d"), Verdict("ask", "e.f", "q")])
    assert v.decision == "deny" and "[a.b] w" in v.message and "[c.d] d" in v.message


def test_same_verdict_for_claude_and_codex(root: Path, deny_just_check: None) -> None:
    cfg = load(root, env=env(root))
    from_claude = rules.evaluate(cfg, adapters.get("claude").parse(None, [], claude(command="just check")))
    from_codex = rules.evaluate(
        cfg, adapters.get("codex").parse(None, [], codex(command=["bash", "-lc", "just check"]))
    )
    assert from_claude == from_codex
    assert from_claude.decision == "deny"


def test_severity_from_configuration(root: Path, deny_just_check: None) -> None:
    event = adapters.get("claude").parse(None, [], claude(command="just check"))
    warn = rules.evaluate(load(root, env=env(root, HARNESS_RULES__BASH__HEAVY="warn")), event)
    assert warn.decision == "warn"
    off = rules.evaluate(load(root, env=env(root, HARNESS_RULES__BASH__HEAVY="off")), event)
    assert off.decision == "allow"


def test_broken_rule_refuses(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(config, event):
        raise RuntimeError("bug")

    monkeypatch.setitem(rules._REGISTRY, "bash.tmpfs", rules.Rule("bash.tmpfs", frozenset({"bash"}), boom))
    v = rules.evaluate(load(root, env=env(root)), adapters.get("claude").parse(None, [], claude(command="ls")))
    assert v.decision == "deny" and "rule failed" in v.message


def test_rule_registered_twice_is_an_error() -> None:
    rules.rule("hygiene.report", ["session-start"])(lambda c, e: None)
    try:
        with pytest.raises(ValueError, match="twice"):
            rules.rule("hygiene.report", ["session-start"])(lambda c, e: None)
    finally:
        rules.unregister("hygiene.report")


# ---------------------------------------------------------------- run_hook: fail closed


def test_unreadable_payload_is_refused_per_tool(root: Path, tmp_path: Path) -> None:
    out = run_hook("claude", None, [], "{oops", root=root, env=env(root))
    assert json.loads(out.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert run_hook("codex", None, [], "{oops", root=root, env=env(root)).exit_code == 2
    assert run_hook("git", "commit-msg", [], "", root=root, env=env(root)).exit_code == 1


def test_payload_rule_severity(root: Path) -> None:
    warn = run_hook("claude", None, [], "{oops", root=root, env=env(root, HARNESS_RULES__ENGINE__PAYLOAD="warn"))
    assert "systemMessage" in json.loads(warn.stdout)
    off = run_hook("claude", None, [], "{oops", root=root, env=env(root, HARNESS_RULES__ENGINE__PAYLOAD="off"))
    assert (off.exit_code, off.stdout) == (0, "")


def test_invalid_configuration_holds_the_call(root: Path) -> None:
    (root / "harness.toml").write_text(CONFIG + "[pr]\nmax_open_total = 0\n", encoding="utf-8")
    out = run_hook("claude", None, [], claude(command="ls"), root=root, env=env(root))
    answer = json.loads(out.stdout)["hookSpecificOutput"]
    assert answer["permissionDecision"] == "ask" and "pr.max_open_total" in answer["permissionDecisionReason"]
    assert run_hook("git", "pre-commit", [], "", root=root, env=env(root)).exit_code == 1


def test_disabled_adapter_is_a_no_op(root: Path) -> None:
    out = run_hook("codex", None, [], "{oops", root=root, env=env(root), flags=['adapters.enabled=["claude"]'])
    assert (out.exit_code, out.stdout, out.stderr) == (0, "", "")


def test_allowed_call_answers_nothing(root: Path, deny_just_check: None) -> None:
    out = run_hook("claude", None, [], claude(command="ls -la"), root=root, env=env(root))
    assert (out.exit_code, out.stdout) == (0, "")


def test_cli_hook_end_to_end(root: Path) -> None:
    proc = subprocess.run(
        [sys.executable, str(BIN), "--root", str(root), "hook", "claude"],
        input="{oops",
        capture_output=True,
        text=True,
        env=env(root),
        check=False,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_combined_verdict_names_each_rule_once() -> None:
    from harness_policy.model import Verdict, combine

    verdict = combine([Verdict("deny", "a.one", "first"), Verdict("deny", "b.two", "second", "do this")])
    assert verdict.text() == "[a.one] first\n[b.two] second\n  instead: do this"

"""Guards as configuration (task 2.2): bash patterns, edit globs, format commands, all read from config."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from harness_policy.checks.guards import check_command, format_commands, normalise
from harness_policy.config import ConfigError, check, load
from harness_policy.globs import matches, relative
from harness_policy.hooks import run_hook

BASE = '[project]\nname = "Demo"\nrepo = "demo/demo"\n[adapters]\nenabled = ["claude", "git"]\n'

GUARDS = r"""
[[guards.bash]]
id = "slow-tests"
rule = "bash.heavy"
pattern = '^(?!.*guard\.sh)(?:.*\s)?pytest\b'
decision = "deny"
message = "tests run behind the guard"
suggest = "guard.sh pytest"
examples.match = ["pytest -q", "cd x && pytest"]
examples.no_match = ["guard.sh pytest", "echo pytes"]

[[guards.bash]]
id = "danger"
pattern = 'rm -rf /'
decision = "ask"
message = "really?"

[[guards.edit]]
glob = "gen/**"
generator = "make gen"

[[guards.edit]]
glob = "*.lock"
reason = "package manager only"

[[format.rules]]
glob = "*.{py,pyi}"
command = "fmt --write {file}"
exclude = ["vendor/**"]
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "harness.toml").write_text(BASE + GUARDS, encoding="utf-8")
    return tmp_path


def env(root: Path, **extra: str) -> dict[str, str]:
    return {"HOME": str(root / "home"), **extra}


def bash(root: Path, command: str, **extra: str):
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(root),
    }
    return run_hook("claude", None, [], json.dumps(payload), root=root, env=env(root, **extra))


def edit(root: Path, path: str):
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": path, "content": "x"},
        "cwd": str(root),
    }
    return run_hook("claude", None, [], json.dumps(payload), root=root, env=env(root))


def decision(out) -> str | None:
    if not out.stdout:
        return None
    return json.loads(out.stdout).get("hookSpecificOutput", {}).get("permissionDecision")


# ------------------------------------------------------------------ globs


@pytest.mark.parametrize(
    ("path", "glob", "hit"),
    [
        ("a/b/c.py", "*.py", True),
        ("c.py", "*.py", True),
        ("a/b/c.pyc", "*.py", False),
        ("gen/x/y.ts", "gen/**", True),
        ("src/gen/y.ts", "gen/**", False),
        ("a/gen/y.ts", "**/gen/**", True),
        ("x.tsx", "*.{ts,tsx}", True),
        ("x.js", "*.{ts,tsx}", False),
        ("contracts/schemas/agent/v1/agent.schema.json", "contracts/schemas/*/v*/*.schema.json", True),
        ("contracts/schemas/agent/v1/examples/a.json", "contracts/schemas/*/v*/*.schema.json", False),
    ],
)
def test_globs(path: str, glob: str, hit: bool) -> None:
    assert matches(path, glob) is hit


def test_relative_keeps_paths_inside_the_root(tmp_path: Path) -> None:
    assert relative(str(tmp_path / "a" / "b.py"), tmp_path) == "a/b.py"
    assert relative("b.py", tmp_path, str(tmp_path / "a")) == "a/b.py"
    assert relative("/elsewhere/b.py", tmp_path) is None


# ------------------------------------------------------------------ configuration


def test_guard_examples_are_checked(tmp_path: Path) -> None:
    bad = GUARDS.replace(
        'examples.no_match = ["guard.sh pytest", "echo pytes"]', 'examples.no_match = ["pytest"]'
    )
    (tmp_path / "harness.toml").write_text(BASE + bad, encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        check(load(tmp_path, env=env(tmp_path)))
    assert any("examples.no_match[0]" in e for e in exc.value.errors)


def test_guard_rule_must_be_known_and_ids_unique(tmp_path: Path) -> None:
    extra = '\n[[guards.bash]]\nid = "danger"\nrule = "bash.nope"\npattern = "x"\ndecision = "deny"\nmessage = "m"\n'
    (tmp_path / "harness.toml").write_text(BASE + GUARDS + extra, encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        check(load(tmp_path, env=env(tmp_path)))
    errors = " ".join(exc.value.errors)
    assert "used twice" in errors
    assert "bash.nope" in errors


def test_project_config_examples_hold() -> None:
    project = Path(__file__).resolve().parents[3]
    if not (project / "harness.toml").is_file():
        pytest.skip("no project configuration next to the plugin")
    check(load(project, env={"HOME": "/home/x"}))


# ------------------------------------------------------------------ bash


def test_normalise_collapses_whitespace() -> None:
    assert normalise("cd x &&\\\n  pytest\t-q") == "cd x && pytest -q"


def test_bash_guard_denies_with_message_and_suggestion(root: Path) -> None:
    out = bash(root, "cd x && pytest -q")
    assert decision(out) == "deny"
    body = json.loads(out.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "tests run behind the guard (slow-tests)" in body
    assert "guard.sh pytest" in body


def test_bash_guard_lets_the_guarded_form_pass(root: Path) -> None:
    assert bash(root, "guard.sh pytest -q").stdout == ""


def test_guard_without_rule_belongs_to_bash_custom(root: Path) -> None:
    assert decision(bash(root, "rm -rf / --no-preserve-root")) == "ask"
    config = load(root, env=env(root))
    assert check_command(config, "bash.custom", "rm -rf /").decision == "ask"
    assert check_command(config, "bash.heavy", "rm -rf /") is None


def test_rule_severity_turns_a_guard_into_a_warning(root: Path) -> None:
    out = bash(root, "pytest", HARNESS_RULES__BASH__HEAVY="warn")
    assert decision(out) is None
    assert "tests run behind the guard" in json.loads(out.stdout)["systemMessage"]


def test_rule_off_silences_it(root: Path) -> None:
    assert bash(root, "pytest", HARNESS_RULES__BASH__HEAVY="off").stdout == ""


# ------------------------------------------------------------------ edit


def test_generated_file_is_refused_with_its_generator(root: Path) -> None:
    out = edit(root, str(root / "gen" / "types.ts"))
    assert decision(out) == "deny"
    reason = json.loads(out.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "gen/types.ts" in reason and "make gen" in reason


def test_lock_file_is_refused_with_its_reason(root: Path) -> None:
    out = edit(root, "sub/uv.lock")
    assert "package manager only" in json.loads(out.stdout)["hookSpecificOutput"]["permissionDecisionReason"]


def test_ordinary_and_outside_files_pass(root: Path) -> None:
    assert edit(root, str(root / "src" / "a.py")).stdout == ""
    assert edit(root, "/elsewhere/gen/x.ts").stdout == ""


# ------------------------------------------------------------------ format


def test_format_commands_fill_in_the_file(root: Path) -> None:
    config = load(root, env=env(root))
    assert format_commands(config, "a/b.py", "/r/a/b.py") == [["fmt", "--write", "/r/a/b.py"]]
    assert format_commands(config, "vendor/b.py", "/r/vendor/b.py") == []
    assert format_commands(config, "a/b.ts", "/r/a/b.ts") == []


def test_post_edit_runs_the_formatter_and_reports_failure(tmp_path: Path) -> None:
    script = tmp_path / "fmt.py"
    script.write_text("import sys\nprint('cannot parse', file=sys.stderr)\nsys.exit(3)\n")
    rules = f'\n[[format.rules]]\nglob = "*.py"\ncommand = "{sys.executable} {script} {{file}}"\n'
    (tmp_path / "harness.toml").write_text(BASE + rules, encoding="utf-8")
    (tmp_path / "a.py").write_text("x = 1\n")
    payload = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Edit",
        "tool_input": {"file_path": str(tmp_path / "a.py"), "old_string": "1", "new_string": "2"},
        "cwd": str(tmp_path),
    }
    out = run_hook("claude", None, [], json.dumps(payload), root=tmp_path, env=env(tmp_path))
    assert "exit 3: cannot parse" in json.loads(out.stdout)["systemMessage"]  # default severity: warn

    strict = env(tmp_path, HARNESS_RULES__FORMAT__ON_EDIT="error")
    body = json.loads(run_hook("claude", None, [], json.dumps(payload), root=tmp_path, env=strict).stdout)
    assert body["decision"] == "block"
    assert "exit 3: cannot parse" in body["reason"]


def test_post_edit_with_a_working_formatter_is_silent(tmp_path: Path) -> None:
    rules = f'\n[[format.rules]]\nglob = "*.py"\ncommand = "{sys.executable} -c pass {{file}}"\n'
    (tmp_path / "harness.toml").write_text(BASE + rules, encoding="utf-8")
    payload = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "a.py"), "content": "x"},
        "cwd": str(tmp_path),
    }
    assert run_hook("claude", None, [], json.dumps(payload), root=tmp_path, env=env(tmp_path)).stdout == ""

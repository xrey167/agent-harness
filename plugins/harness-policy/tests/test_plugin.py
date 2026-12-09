"""Plugin packaging (task 2.7): manifest, hooks wired to the engine, a hook call as Claude makes it."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]


def test_manifest() -> None:
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["name"] == "harness-policy"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
    from harness_policy import VERSION

    assert manifest["version"] == VERSION


def test_hooks_call_the_engine_through_the_plugin_root() -> None:
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
    assert set(hooks) == {"PreToolUse", "PostToolUse", "SessionStart"}
    for groups in hooks.values():
        for group in groups:
            for hook in group["hooks"]:
                assert hook["type"] == "command"
                assert '"${CLAUDE_PLUGIN_ROOT}/bin/harness-policy" hook claude' in hook["command"]
    assert {"Bash", "Edit", "Write"} <= set(hooks["PreToolUse"][0]["matcher"].split("|"))


def test_bin_is_executable() -> None:
    assert os.access(PLUGIN / "bin" / "harness-policy", os.X_OK)


def run_configured_hook(tmp_path: Path, event: dict) -> subprocess.CompletedProcess[str]:
    """Expand the hook command as Claude Code does and feed it the payload."""
    (tmp_path / "harness.toml").write_text(
        '[project]\nname = "Demo"\nrepo = "demo/demo"\n'
        '[[guards.bash]]\nid = "no-curl"\npattern = "curl"\ndecision = "deny"\nmessage = "no network"\n',
        encoding="utf-8",
    )
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
    command = hooks[event["hook_event_name"]][0]["hooks"][0]["command"]
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path / "home"),
        "CLAUDE_PLUGIN_ROOT": str(PLUGIN),
        "CLAUDE_PROJECT_DIR": str(tmp_path),
    }
    return subprocess.run(  # noqa: S602 (the hook command line as configured)
        command,
        shell=True,
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )


def test_configured_hook_refuses_and_allows(tmp_path: Path) -> None:
    pre = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(tmp_path)}
    refused = run_configured_hook(tmp_path, {**pre, "tool_input": {"command": "curl x"}})
    assert refused.returncode == 0, refused.stderr
    assert json.loads(refused.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    allowed = run_configured_hook(tmp_path, {**pre, "tool_input": {"command": "ls"}})
    assert allowed.returncode == 0
    assert allowed.stdout == ""


def test_session_start_is_silent_without_rules(tmp_path: Path) -> None:
    out = run_configured_hook(
        tmp_path, {"hook_event_name": "SessionStart", "source": "startup", "cwd": str(tmp_path)}
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout == ""


def test_project_without_harness_toml_is_left_alone(tmp_path: Path) -> None:
    """An old branch or another repository: the hook answers nothing instead of holding every call."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S607
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "ls"},
        "cwd": str(tmp_path),
    }
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
    command = hooks["PreToolUse"][0]["hooks"][0]["command"]
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "CLAUDE_PLUGIN_ROOT": str(PLUGIN),
        "CLAUDE_PROJECT_DIR": str(tmp_path),
    }
    out = subprocess.run(  # noqa: S602
        command,
        shell=True,
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    assert (out.returncode, out.stdout) == (0, "")


def test_repository_marketplace_and_project_settings() -> None:
    market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    entry = next(p for p in market["plugins"] if p["name"] == "harness-policy")
    assert (REPO / entry["source"] / ".claude-plugin" / "plugin.json").is_file()
    settings = json.loads((REPO / ".claude" / "settings.json").read_text())
    assert settings["enabledPlugins"][f"harness-policy@{market['name']}"] is True
    assert market["name"] in settings["extraKnownMarketplaces"]

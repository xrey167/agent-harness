"""Replay the recorded hook payloads (evals/fixtures/hooks/) through the adapters and the hook runner."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from harness_policy import adapters
from harness_policy.hooks import run_hook

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "evals" / "fixtures" / "hooks"
CONFIG = (
    '[project]\nname = "Demo"\nrepo = "demo/demo"\n[adapters]\nenabled = ["claude", "codex", "git"]\n'
    '[[guards.edit]]\nglob = "NOTES.md"\ngenerator = "make notes"\n'
)
# (adapter, folder, file) -> expected (kind, tool_name, command, files)
CASES = {
    ("claude", "claude-code", "pre-tool-use-bash"): ("bash", "Bash", "echo hook-probe", ()),
    ("claude", "claude-code", "post-tool-use-bash"): ("other", "Bash", "", ()),
    ("claude", "claude-code", "pre-tool-use-edit"): ("edit", "Edit", "", ("/work/NOTES.md",)),
    ("claude", "claude-code", "post-tool-use-edit"): ("post-edit", "Edit", "", ("/work/NOTES.md",)),
    ("codex", "codex", "pre-tool-use-bash"): ("bash", "Bash", "echo hook-probe .", ()),
    ("codex", "codex", "post-tool-use-bash"): ("other", "Bash", "", ()),
    ("codex", "codex", "pre-tool-use-apply_patch"): ("edit", "apply_patch", "", ("NOTES.md",)),
    ("codex", "codex", "post-tool-use-apply_patch"): ("post-edit", "apply_patch", "", ("NOTES.md",)),
}


def payload(folder: str, name: str) -> str:
    return (FIXTURES / folder / f"{name}.json").read_text(encoding="utf-8")


def test_every_fixture_is_replayed() -> None:
    found = {(p.parent.name, p.stem) for p in FIXTURES.glob("*/*.json")}
    assert found == {(folder, name) for _, folder, name in CASES}


@pytest.mark.parametrize(("adapter", "folder", "name"), sorted(CASES))
def test_recorded_payload_parses(adapter: str, folder: str, name: str) -> None:
    kind, tool_name, command, files = CASES[(adapter, folder, name)]
    event = adapters.get(adapter).parse(None, [], payload(folder, name))
    assert (event.kind, event.tool_name, event.command) == (kind, tool_name, command)
    assert tuple(f.path for f in event.files) == files
    assert event.cwd == "/work"
    assert event.session.startswith("00000000-")


@pytest.mark.parametrize(("adapter", "folder", "name"), sorted(CASES))
def test_recorded_payload_is_allowed_without_rules(adapter: str, folder: str, name: str, tmp_path: Path) -> None:
    (tmp_path / "harness.toml").write_text(
        '[project]\nname = "Demo"\nrepo = "demo/demo"\n[adapters]\nenabled = ["claude", "codex"]\n', encoding="utf-8"
    )
    out = run_hook(adapter, None, [], payload(folder, name), root=tmp_path, env={"HOME": str(tmp_path / "home")})
    assert (out.exit_code, out.stdout, out.stderr) == (0, "", "")


def in_project(text: str, root: Path) -> str:
    """The recorded payload with its scratch folder /work replaced by the test project."""
    return json.dumps(json.loads(text.replace("/work", str(root))))


@pytest.mark.parametrize(
    ("adapter", "folder", "name"),
    [("claude", "claude-code", "pre-tool-use-edit"), ("codex", "codex", "pre-tool-use-apply_patch")],
)
def test_recorded_edit_hits_the_edit_guard_before_it_runs(adapter: str, folder: str, name: str, tmp_path: Path) -> None:
    (tmp_path / "harness.toml").write_text(CONFIG, encoding="utf-8")
    out = run_hook(
        adapter,
        None,
        [],
        in_project(payload(folder, name), tmp_path),
        root=tmp_path,
        env={"HOME": str(tmp_path / "home")},
    )
    if adapter == "codex":
        assert out.exit_code == 2 and "make notes" in out.stderr
    else:
        answer = json.loads(out.stdout)["hookSpecificOutput"]
        assert answer["permissionDecision"] in ("deny", "ask") and "make notes" in answer["permissionDecisionReason"]

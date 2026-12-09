"""scripts/build.py: generated plugins and marketplace match their sources."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from harness_policy import VERSION

REPO = Path(__file__).resolve().parents[1]


def test_generated_files_are_current() -> None:
    out = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "build.py"), "--check"], capture_output=True, text=True, check=False
    )
    assert out.returncode == 0, out.stdout + out.stderr


def test_plugin_version_is_the_engine_version() -> None:
    manifest = json.loads((REPO / "plugins" / "harness-policy" / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["version"] == VERSION


def test_every_marketplace_entry_is_a_plugin() -> None:
    market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    assert market["name"] == "agent-harness"
    for entry in market["plugins"]:
        assert (REPO / entry["source"] / ".claude-plugin" / "plugin.json").is_file(), entry["name"]

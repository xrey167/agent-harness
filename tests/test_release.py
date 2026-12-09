"""scripts/release.py: version and tag naming, refusals before anything is tagged."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import release  # noqa: E402
from harness_policy import VERSION  # noqa: E402


def test_engine_bundle_uses_the_engine_version() -> None:
    _, version = release.bundle_version("harness-policy")
    assert version == VERSION


def test_mod_bundle_uses_its_manifest_version() -> None:
    bundle, version = release.bundle_version("harness-pane")
    assert bundle["source"] == "mods/harness-pane"
    assert version


def test_unknown_bundle_is_refused() -> None:
    with pytest.raises(release.ReleaseError, match="unknown bundle"):
        release.bundle_version("nope")


def test_refuses_off_the_release_branch() -> None:
    out = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "release.py"), "harness-policy", "--branch", "no-such-branch"],
        capture_output=True, text=True, check=False, cwd=REPO,
    )  # fmt: skip
    assert out.returncode == 1
    assert "release:" in out.stderr


def test_tool_bundle_uses_its_package_version() -> None:
    from harness_scaffold import VERSION as SCAFFOLD_VERSION

    bundle, version = release.bundle_version("harness-scaffold")
    assert version == SCAFFOLD_VERSION
    assert release.install_target(bundle) == ("tools/harness-scaffold", "harness-scaffold", ["check"])


def test_engine_install_target() -> None:
    bundle, _ = release.bundle_version("harness-policy")
    assert release.install_target(bundle) == ("engine", "harness-policy", ["config", "check"])

"""The shipped verified OpenSpec schema (task 5.1): rendered under the project's name with its values."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from harness_policy.config import load
from harness_policy.render import drift, openspec_schema, render, write

BASE = '[project]\nname = "Demo"\nrepo = "demo/demo"\n[adapters]\nenabled = ["claude", "git"]\n'
VERIFIED = '[openspec]\nverified_schema = "demo-verified"\n'
OPENSPEC = shutil.which("openspec")


def project(tmp_path: Path, extra: str = "") -> Path:
    (tmp_path / "harness.toml").write_text(BASE + extra, encoding="utf-8")
    return tmp_path


def cfg(root: Path):
    return load(root, env={"HOME": str(root / "home")})


def test_nothing_without_a_verified_schema(tmp_path: Path) -> None:
    assert openspec_schema(cfg(project(tmp_path))) == {}


def test_schema_is_installed_under_the_projects_name(tmp_path: Path) -> None:
    files = openspec_schema(cfg(project(tmp_path, VERIFIED)))
    base = "openspec/schemas/demo-verified"
    assert set(files) == {
        f"{base}/schema.yaml",
        *(f"{base}/templates/{n}.md" for n in ("proposal", "spec", "design", "tasks", "verification")),
    }
    schema = files[f"{base}/schema.yaml"]
    assert schema.startswith("name: demo-verified\n")
    assert "- id: verification" in schema and "generates: verification.md" in schema
    assert "`^Issue: #\\d+`" in schema  # the configured issue line
    assert "`CHANGELOG.md`" in schema and "`feat`, `fix`" in schema
    assert "`live`, `owner`" in schema
    assert files[f"{base}/templates/proposal.md"].startswith("# Proposal\n\nIssue: #")
    assert "## Test strategy" in files[f"{base}/templates/design.md"]
    assert "{{" not in "".join(files.values())


def test_project_values_and_diagrams(tmp_path: Path) -> None:
    extra = (
        VERIFIED + 'diagrams = true\n[docs]\ncodemap = "docs/MAP.md"\n[gates]\ncheck_changed = "make check-changed"\n'
    )
    files = openspec_schema(cfg(project(tmp_path, extra)))
    schema = files["openspec/schemas/demo-verified/schema.yaml"]
    assert "`docs/MAP.md`" in schema and "`make check-changed`" in schema
    assert "**Diagrams**" in schema
    assert "### Data flow" in files["openspec/schemas/demo-verified/templates/design.md"]


def test_diagrams_are_left_out_by_default(tmp_path: Path) -> None:
    files = openspec_schema(cfg(project(tmp_path, VERIFIED)))
    assert "Diagrams" not in files["openspec/schemas/demo-verified/schema.yaml"]
    assert "Diagrams" not in files["openspec/schemas/demo-verified/templates/design.md"]
    assert "#if" not in "".join(files.values()) and "#endif" not in "".join(files.values())


def test_render_writes_and_checks_the_schema(tmp_path: Path) -> None:
    root = project(tmp_path, VERIFIED)
    files = render(cfg(root))
    assert root / "openspec/schemas/demo-verified/schema.yaml" in files
    write(files)
    assert drift(render(cfg(root))) == []


@pytest.mark.skipif(OPENSPEC is None, reason="openspec not installed")
def test_openspec_accepts_the_schema_and_a_change_under_it(tmp_path: Path) -> None:
    root = project(tmp_path, VERIFIED + "diagrams = true\n")
    (root / "openspec").mkdir()
    (root / "openspec/config.yaml").write_text("schema: demo-verified\n", encoding="utf-8")
    write(render(cfg(root)))

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(OPENSPEC), *args], cwd=root, capture_output=True, text=True, check=False)

    valid = run("schema", "validate", "demo-verified")
    assert valid.returncode == 0, valid.stdout + valid.stderr
    assert run("new", "change", "probe").returncode == 0
    assert "schema: demo-verified" in (root / "openspec/changes/probe/.openspec.yaml").read_text(encoding="utf-8")
    status = run("status", "--change", "probe", "--json")
    artifacts = [a["id"] for a in json.loads(status.stdout)["artifacts"]]
    assert artifacts == ["proposal", "specs", "design", "tasks", "verification"]

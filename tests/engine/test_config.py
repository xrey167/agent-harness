"""Configuration core: layers, references, schema, rule severities, CLI."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from harness_policy.config import ConfigError, env_layer, load, parse_value

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "engine" / "bin" / "harness-policy"
OTHER = Path(__file__).parent / "fixtures" / "other-project" / "harness.toml"

MINIMAL = '[project]\nname = "Demo"\nrepo = "demo/demo"\n'


def project(tmp_path: Path, text: str = MINIMAL, local: str | None = None) -> Path:
    (tmp_path / "harness.toml").write_text(text, encoding="utf-8")
    if local is not None:
        (tmp_path / "harness.local.toml").write_text(local, encoding="utf-8")
    return tmp_path


def env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {"HOME": str(tmp_path / "home"), **extra}


# ---------------------------------------------------------------- layers


def test_defaults_then_project(tmp_path: Path) -> None:
    cfg = load(project(tmp_path), env=env(tmp_path))
    assert cfg.get("project.name") == "Demo"
    assert cfg.source("project.name") == "project"
    assert cfg.get("pr.max_open_per_role") == 3
    assert cfg.source("pr.max_open_per_role") == "defaults"
    assert cfg.get("paths.root") == str(tmp_path.resolve())
    assert cfg.source("paths.root") == "computed"


def test_layer_order_local_env_flags(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        MINIMAL + "[pr]\nmax_open_per_role = 3\nmax_open_total = 8\n",
        local="[pr]\nmax_open_per_role = 4\n",
    )
    cfg = load(root, env=env(tmp_path))
    assert (cfg.get("pr.max_open_per_role"), cfg.source("pr.max_open_per_role")) == (4, "local")
    cfg = load(root, env=env(tmp_path, HARNESS_PR__MAX_OPEN_PER_ROLE="5"))
    assert (cfg.get("pr.max_open_per_role"), cfg.source("pr.max_open_per_role")) == (5, "env")
    cfg = load(root, env=env(tmp_path, HARNESS_PR__MAX_OPEN_PER_ROLE="5"), flags=["pr.max_open_per_role=6"])
    assert (cfg.get("pr.max_open_per_role"), cfg.source("pr.max_open_per_role")) == (6, "flags")
    assert cfg.get("pr.max_open_total") == 8


def test_tables_merge_lists_replace(tmp_path: Path) -> None:
    cfg = load(project(tmp_path, MINIMAL + '[commit]\ntypes = ["feat"]\n'), env=env(tmp_path))
    assert cfg.get("commit.types") == ["feat"]
    assert cfg.get("commit.subject_max") == 72  # sibling key from defaults survives


def test_env_values_are_toml_literals_or_text() -> None:
    assert parse_value("5") == 5
    assert parse_value("true") is True
    assert parse_value('["a", "b"]') == ["a", "b"]
    assert parse_value("just check") == "just check"
    layer = env_layer({"HARNESS_GIT__DEFAULT_BRANCH": "trunk", "HARNESS_OVERRIDE": "x", "OTHER": "y"})
    assert layer == {"git": {"default_branch": "trunk"}}


def test_config_file_from_env(tmp_path: Path) -> None:
    root = project(tmp_path)
    alt = tmp_path / "conf" / "harness.toml"
    alt.parent.mkdir()
    alt.write_text('[project]\nname = "Alt"\nrepo = "a/b"\n', encoding="utf-8")
    cfg = load(root, env=env(tmp_path, HARNESS_CONFIG=str(alt)))
    assert cfg.get("project.name") == "Alt"
    with pytest.raises(ConfigError, match="not found"):
        load(root, env=env(tmp_path, HARNESS_CONFIG=str(tmp_path / "missing.toml")))


# ---------------------------------------------------------------- references


def test_references_keep_type_and_interpolate(tmp_path: Path) -> None:
    cfg = load(project(tmp_path), env=env(tmp_path))
    assert cfg.get("git.protected_branches") == ["main"]
    assert cfg.get("gates.merge_lock") == str(tmp_path / "home" / ".cache" / "harness" / "merge.lock")
    cfg = load(project(tmp_path), env=env(tmp_path), flags=["git.default_branch=trunk"])
    assert cfg.get("git.protected_branches") == ["trunk"]


def test_env_reference_fallback_and_escape(tmp_path: Path) -> None:
    text = MINIMAL + '[paths]\nscratch = "${env:SCRATCH:-/var/scratch}"\nworktree_root = "$${literal}"\n'
    cfg = load(project(tmp_path, text), env=env(tmp_path))
    assert cfg.get("paths.scratch") == "/var/scratch"
    assert cfg.get("paths.worktree_root") == "${literal}"


def test_reference_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="reference cycle"):
        load(project(tmp_path), env=env(tmp_path), flags=["gates.lock_dir=${gates.merge_lock}"])
    with pytest.raises(ConfigError, match=r"unknown reference \$\{nope.key\}"):
        load(project(tmp_path), env=env(tmp_path), flags=["paths.scratch=${nope.key}"])
    with pytest.raises(ConfigError, match="HOME is not set"):
        load(project(tmp_path), env={})


# ---------------------------------------------------------------- schema and rules


@pytest.mark.parametrize(
    ("flag", "message"),
    [
        ("pr.max_open_total=zero", "pr.max_open_total: expected integer"),
        ("pr.unknown=1", "pr.unknown: unknown key"),
        ("git.merge_method=octopus", "git.merge_method"),
        ("rules.commit.bogus=off", "rules.commit.bogus: unknown rule id"),
        ("rules.commit.atomic=loud", "rules.commit.atomic"),
        ("commit.scope_pattern=[a-", "commit.scope_pattern: invalid regular expression"),
        ("harness.min_version=99.0.0", "harness.min_version: needs engine 99.0.0"),
        ("pr.role_label=agents", "pr.role_label"),
    ],
)
def test_invalid_configuration_names_the_key(tmp_path: Path, flag: str, message: str) -> None:
    with pytest.raises(ConfigError) as err:
        load(project(tmp_path), env=env(tmp_path), flags=[flag])
    assert any(message in e for e in err.value.errors), err.value.errors


def test_project_values_default_to_empty_placeholders(tmp_path: Path) -> None:
    cfg = load(project(tmp_path, "[pr]\nstale_days = 2\n"), env=env(tmp_path))
    assert cfg.get("project.name") == ""  # the defaults carry empty placeholders


def test_rule_severity_switch(tmp_path: Path) -> None:
    cfg = load(project(tmp_path), env=env(tmp_path, HARNESS_RULES__COMMIT__ATOMIC="off"))
    assert cfg.severity("commit.atomic") == "off"
    assert not cfg.enabled("commit.atomic")
    assert cfg.severity("commit.trailers") == "error"
    with pytest.raises(KeyError):
        cfg.severity("commit.nope")


# ---------------------------------------------------------------- second project


def test_second_project_profile(tmp_path: Path) -> None:
    shutil.copy(OTHER, tmp_path / "harness.toml")
    cfg = load(tmp_path, env=env(tmp_path))
    assert cfg.get("project.repo") == "acme/ledger"
    assert cfg.get("identity.agent_trailer") == "Acme-Bot"
    assert cfg.get("git.protected_branches") == ["trunk"]
    assert cfg.get("git.merge_method") == "squash"
    assert cfg.get("commit.required_trailers") == ["Ticket"]
    assert (cfg.get("pr.max_open_per_role"), cfg.get("pr.max_open_total")) == (1, 2)
    assert cfg.get("gates.merge_lock") == f"{tmp_path.resolve()}/.locks/merge.lock"
    assert cfg.get("adapters.enabled") == ["git"]
    assert cfg.severity("commit.changelog") == "off"


# ---------------------------------------------------------------- CLI


def run(root: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(BIN), "--root", str(root), *args],
        capture_output=True,
        text=True,
        env=env(root, **extra),
        check=False,
    )


def test_cli_show_get_check(tmp_path: Path) -> None:
    root = project(tmp_path)
    out = run(root, "config", "show", "pr", HARNESS_PR__STALE_DAYS="2")
    assert out.returncode == 0, out.stderr
    assert "pr.stale_days" in out.stdout and "= 2  [env]" in out.stdout
    data = json.loads(run(root, "config", "show", "--json", "project").stdout)
    assert data["project.name"] == {"value": "Demo", "source": "project"}
    assert run(root, "config", "get", "git.protected_branches").stdout.strip() == '["main"]'
    assert run(root, "config", "check").returncode == 0
    bad = run(root, "--set", "pr.max_open_total=0", "config", "check")
    assert bad.returncode == 1 and "pr.max_open_total" in bad.stderr
    assert run(root, "config", "get", "no.such").returncode == 2

"""Layered configuration of the harness.

Layers, later wins:

1. ``computed``  values the engine derives (project root, git directories, engine version)
2. ``defaults``  ``defaults.toml`` next to this module (generic)
3. ``project``   the repository's ``harness.toml`` (or ``$HARNESS_CONFIG``)
4. ``local``     ``harness.local.toml`` next to it (untracked, per machine or worktree)
5. ``env``       ``HARNESS_<SECTION>__<KEY>`` environment variables (``__`` separates levels)
6. ``flags``     ``--set key=value`` of a single call

Tables merge key by key; every other value (lists included) replaces the lower layer's value.
After merging, string values may reference other values (``${git.default_branch}``) or the
environment (``${env:HOME}``, ``${env:NAME:-fallback}``); ``$${`` writes a literal ``${``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness_policy import VERSION
from harness_policy.schema import validate

ENGINE_DIR = Path(__file__).resolve().parent
DEFAULTS_FILE = ENGINE_DIR / "defaults.toml"
SCHEMA_FILE = ENGINE_DIR / "config.schema.json"

PROJECT_FILE = "harness.toml"
LOCAL_FILE = "harness.local.toml"
ENV_PREFIX = "HARNESS_"
ENV_CONFIG = "HARNESS_CONFIG"
LAYERS = ("computed", "defaults", "project", "local", "env", "flags")
SEVERITIES = ("off", "warn", "error")

_REF = re.compile(r"\$(\$?)\{([^{}]+)\}")
_MISSING = object()


class ConfigError(Exception):
    """The configuration cannot be loaded or is invalid; ``errors`` names each key."""

    def __init__(self, errors: Iterable[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass
class Config:
    data: dict[str, Any]
    sources: dict[str, str]
    root: Path
    files: dict[str, Path | None] = field(default_factory=dict)
    env: Mapping[str, str] = field(default_factory=dict, compare=False, repr=False)  # the caller's environment

    def get(self, key: str, default: Any = _MISSING) -> Any:
        node: Any = self.data
        for part in key.split("."):
            if not isinstance(node, Mapping) or part not in node:
                if default is _MISSING:
                    raise KeyError(key)
                return default
            node = node[part]
        return node

    def source(self, key: str) -> str | None:
        if key in self.sources:
            return self.sources[key]
        prefix = key + "."
        found = {v for k, v in self.sources.items() if k.startswith(prefix)}
        return found.pop() if len(found) == 1 else ("mixed" if found else None)

    def severity(self, rule_id: str) -> str:
        """``off``, ``warn`` or ``error`` for a rule id ``<group>.<name>``; unknown ids raise."""
        group, _, name = rule_id.partition(".")
        value = self.data.get("rules", {}).get(group, {}).get(name)
        if value is None:
            raise KeyError(f"unknown rule id {rule_id!r}")
        return value

    def enabled(self, rule_id: str) -> bool:
        return self.severity(rule_id) != "off"

    def flat(self) -> list[tuple[str, Any, str]]:
        return [(k, self.get(k), s) for k, s in sorted(self.sources.items())]


# ---------------------------------------------------------------- discovery


def find_root(env: Mapping[str, str] | None = None, cwd: Path | None = None) -> Path:
    """Project root: ``$CLAUDE_PROJECT_DIR``, else the git top level, else the working directory."""
    env = os.environ if env is None else env
    cwd = Path.cwd() if cwd is None else cwd
    explicit = env.get("CLAUDE_PROJECT_DIR")
    if explicit:
        return Path(explicit).resolve()
    top = _git(cwd, "rev-parse", "--show-toplevel")
    return Path(top).resolve() if top else cwd.resolve()


def _git(cwd: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None


def _computed(root: Path) -> dict[str, Any]:
    git_dir = _git(root, "rev-parse", "--absolute-git-dir")
    common = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    fallback = str(root / ".git")
    return {
        "engine": {"version": VERSION},
        "paths": {
            "root": str(root),
            "git_dir": git_dir or fallback,
            "git_common_dir": common or git_dir or fallback,
        },
    }


# ---------------------------------------------------------------- layers


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError([f"{path}: {exc}"]) from exc


def parse_value(text: str) -> Any:
    """A TOML literal (``5``, ``true``, ``["a", "b"]``, ``"x"``) or else the plain string."""
    try:
        return tomllib.loads(f"v = {text}")["v"]
    except tomllib.TOMLDecodeError:
        return text


def _nest(path: list[str], value: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    node = out
    for part in path[:-1]:
        node = node.setdefault(part, {})
    node[path[-1]] = value
    return out


def env_layer(env: Mapping[str, str]) -> dict[str, Any]:
    layer: dict[str, Any] = {}
    for name in sorted(env):
        if not name.startswith(ENV_PREFIX):
            continue
        rest = name[len(ENV_PREFIX) :]
        if "__" not in rest:  # HARNESS_CONFIG, HARNESS_OVERRIDE, HARNESS_AGENT_ROLE: not values
            continue
        path = [p.lower() for p in rest.split("__")]
        if not all(path):
            raise ConfigError([f"{name}: empty key part"])
        _merge(layer, _nest(path, parse_value(env[name])), {}, "env")
    return layer


def flags_layer(flags: Iterable[str]) -> dict[str, Any]:
    layer: dict[str, Any] = {}
    for flag in flags:
        key, sep, value = flag.partition("=")
        if not sep or not key.strip():
            raise ConfigError([f"--set {flag!r}: expected key=value"])
        _merge(layer, _nest(key.strip().split("."), parse_value(value)), {}, "flags")
    return layer


def _merge(base: dict[str, Any], top: Mapping[str, Any], sources: dict[str, str], layer: str, prefix: str = "") -> None:
    for key, value in top.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, Mapping) and isinstance(base.get(key), dict):
            _merge(base[key], value, sources, layer, dotted + ".")
            continue
        if isinstance(value, Mapping):
            base[key] = {}
            for old in [k for k in sources if k == dotted or k.startswith(dotted + ".")]:
                del sources[old]
            _merge(base[key], value, sources, layer, dotted + ".")
            if not value:
                sources[dotted] = layer
            continue
        for old in [k for k in sources if k.startswith(dotted + ".")]:
            del sources[old]
        base[key] = value
        sources[dotted] = layer


# ---------------------------------------------------------------- references


def resolve(data: dict[str, Any], env: Mapping[str, str]) -> dict[str, Any]:
    """Replace ``${…}`` references in every string; cycles and unknown keys are errors."""
    errors: list[str] = []
    done: dict[str, Any] = {}

    def lookup(key: str, stack: tuple[str, ...], at: str) -> Any:
        if key in stack:
            raise ConfigError([f"reference cycle: {' -> '.join((*stack, key))}"])
        if key in done:
            return done[key]
        node: Any = data
        for part in key.split("."):
            if not isinstance(node, Mapping) or part not in node:
                raise ConfigError([f"{at}: unknown reference ${{{key}}}"])
            node = node[part]
        value = walk(node, key, (*stack, key))
        done[key] = value
        return value

    def ref(expr: str, at: str, stack: tuple[str, ...]) -> Any:
        if expr.startswith("env:"):
            name, sep, fallback = expr[4:].partition(":-")
            if name in env and env[name] != "":
                return env[name]
            if sep:
                return fallback
            raise ConfigError([f"{at}: environment variable {name} is not set"])
        return lookup(expr, stack, at)

    def walk(node: Any, at: str, stack: tuple[str, ...]) -> Any:
        if isinstance(node, Mapping):
            return {k: walk(v, f"{at}.{k}" if at else k, stack) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, f"{at}[{i}]", stack) for i, v in enumerate(node)]
        if not isinstance(node, str) or "${" not in node:
            return node
        whole = _REF.fullmatch(node)
        if whole and not whole.group(1):
            return ref(whole.group(2), at, stack)

        def sub(m: re.Match[str]) -> str:
            if m.group(1):
                return "${" + m.group(2) + "}"
            value = ref(m.group(2), at, stack)
            return value if isinstance(value, str) else json.dumps(value)

        return _REF.sub(sub, node)

    try:
        resolved = walk(data, "", ())
    except ConfigError as exc:
        errors.extend(exc.errors)
    if errors:
        raise ConfigError(errors)
    return resolved


# ---------------------------------------------------------------- load


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


def load(
    root: Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
    flags: Iterable[str] = (),
    config_path: Path | None = None,
    validate_schema: bool = True,
) -> Config:
    env = dict(os.environ if env is None else env)
    root = find_root(env) if root is None else Path(root).resolve()
    if config_path is None and env.get(ENV_CONFIG):
        config_path = Path(env[ENV_CONFIG])
    project_file = config_path if config_path is not None else root / PROJECT_FILE
    if not project_file.is_absolute():
        project_file = root / project_file
    local_file = project_file.with_name(LOCAL_FILE)

    layers: list[tuple[str, dict[str, Any]]] = [
        ("computed", _computed(root)),
        ("defaults", _read_toml(DEFAULTS_FILE)),
    ]
    files: dict[str, Path | None] = {"defaults": DEFAULTS_FILE, "project": None, "local": None}
    if project_file.is_file():
        layers.append(("project", _read_toml(project_file)))
        files["project"] = project_file
    elif config_path is not None:
        raise ConfigError([f"{project_file}: configuration file not found"])
    if local_file.is_file():
        layers.append(("local", _read_toml(local_file)))
        files["local"] = local_file
    layers.append(("env", env_layer(env)))
    layers.append(("flags", flags_layer(flags)))

    data: dict[str, Any] = {}
    sources: dict[str, str] = {}
    for name, layer in layers:
        _merge(data, layer, sources, name)

    data = resolve(data, env)
    config = Config(data=data, sources=sources, root=root, files=files, env=env)
    if validate_schema:
        check(config)
    return config


def rule_ids(data: Mapping[str, Any]) -> set[str]:
    rules = data.get("rules", {})
    return {
        f"{group}.{name}"
        for group, names in rules.items()
        for name in (names if isinstance(names, Mapping) else {"": None})
    }


def _regex_values(data: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Every configured value that is a regular expression, with its key."""
    out: list[tuple[str, str]] = []
    commit = data.get("commit", {})
    if isinstance(commit.get("scope_pattern"), str):
        out.append(("commit.scope_pattern", commit["scope_pattern"]))
    for glob, patterns in (commit.get("debug_patterns") or {}).items():
        out += [(f"commit.debug_patterns.{glob}[{i}]", p) for i, p in enumerate(patterns or [])]
    for i, p in enumerate(data.get("identity", {}).get("forbidden_attribution", []) or []):
        out.append((f"identity.forbidden_attribution[{i}]", p))
    for i, rule in enumerate(data.get("guards", {}).get("bash", []) or []):
        if isinstance(rule, Mapping) and isinstance(rule.get("pattern"), str):
            out.append((f"guards.bash[{i}].pattern", rule["pattern"]))
    for key in ("issue_line", "evidence_pattern"):
        value = data.get("openspec", {}).get(key)
        if isinstance(value, str):
            out.append((f"openspec.{key}", value))
    return [(k, p) for k, p in out if isinstance(p, str)]


def _guard_examples(data: Mapping[str, Any], known_rules: set[str]) -> list[str]:
    """Each bash guard names a known rule, its id is unique, and its examples match as stated."""
    from harness_policy.render import prefix_errors

    errors: list[str] = []
    seen: set[str] = set()
    for i, guard in enumerate(data.get("guards", {}).get("bash", []) or []):
        if not isinstance(guard, Mapping):
            continue
        where = f"guards.bash[{i}]"
        gid = guard.get("id")
        if str(gid) in seen:
            errors.append(f"{where}.id: {gid!r} used twice")
        seen.add(str(gid))
        rule_id = guard.get("rule", "bash.custom")
        if rule_id not in known_rules:
            errors.append(f"{where}.rule: unknown rule id {rule_id!r}")
        try:
            pattern = re.compile(guard.get("pattern", ""))
        except re.error:
            continue  # reported by the regular expression check
        errors += prefix_errors(dict(guard), where)
        examples = guard.get("examples", {}) or {}
        for j, text in enumerate(examples.get("match", []) or []):
            if not pattern.search(" ".join(str(text).split())):
                errors.append(f"{where}.examples.match[{j}]: {text!r} does not match the pattern")
        for j, text in enumerate(examples.get("no_match", []) or []):
            if pattern.search(" ".join(str(text).split())):
                errors.append(f"{where}.examples.no_match[{j}]: {text!r} matches the pattern")
    return errors


def check(config: Config) -> None:
    """Schema, rule ids and engine version; raises ``ConfigError`` naming every bad key."""
    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    errors = validate(config.data, schema)
    known = rule_ids(_read_toml(DEFAULTS_FILE))
    for rule_id in sorted(rule_ids(config.data) - known):
        errors.append(f"rules.{rule_id}: unknown rule id")
    for key, pattern in _regex_values(config.data):
        try:
            re.compile(pattern)
        except re.error as exc:
            errors.append(f"{key}: invalid regular expression ({exc})")
    errors += _guard_examples(config.data, known)
    needed = config.data.get("harness", {}).get("min_version")
    if isinstance(needed, str) and _version_tuple(needed) > _version_tuple(VERSION):
        errors.append(f"harness.min_version: needs engine {needed}, this engine is {VERSION}")
    if errors:
        raise ConfigError(errors)

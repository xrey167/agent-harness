"""Claude Code's memory, subagent and settings files: where they live, and checks of their schema.

Facts from the Claude Code documentation (memory, sub-agents, settings pages):
- auto memory: <config dir>/projects/<project>/memory/, <project> derived from the git repository (all worktrees
  share it), or `CLAUDE_CODE_PROJECT_DIR_NAME`, or the `autoMemoryDirectory` setting; MEMORY.md loads up to 200
  lines or 25KB; topic files carry a `type` of user | feedback | project | reference;
- subagent `memory`: user -> <config dir>/agent-memory/<name>/, project -> .claude/agent-memory/<name>/,
  local -> .claude/agent-memory-local/<name>/, same MEMORY.md limits;
- subagent frontmatter: camelCase fields, unknown ones ignored silently; name required (no `:`, not starting
  with `-`, at most 256 characters), description required, the opening `---` on the first line;
- settings: .claude/settings.json (shared), .claude/settings.local.json (personal, not committed).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from harness_scaffold.frontmatter import FrontmatterError, as_list, split

MEMORY_TYPES = {"user", "feedback", "project", "reference"}
MEMORY_MAX_LINES = 200
MEMORY_MAX_BYTES = 25 * 1024
AGENT_MEMORY_SCOPES = ("user", "project", "local")
AGENT_FIELDS = {
    "name", "description", "tools", "disallowedTools", "model", "permissionMode", "maxTurns", "autoCompactWindow",
    "skills", "mcpServers", "hooks", "memory", "background", "omitClaudeMd", "effort", "isolation", "color",
    "initialPrompt", "experimental",
}  # fmt: skip
AGENT_ENUMS = {
    "permissionMode": {"default", "acceptEdits", "auto", "dontAsk", "bypassPermissions", "plan", "manual"},
    "memory": set(AGENT_MEMORY_SCOPES),
    "effort": {"low", "medium", "high", "xhigh", "max"},
    "isolation": {"worktree"},
    "color": {"red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan"},
    "background": {"true", "false"},
    "omitClaudeMd": {"true", "false"},
}
DEFAULT_MODES = {"default", "acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions", "manual"}
MARKETPLACE_SOURCES = {
    "github": "repo",
    "git": "url",
    "url": "url",
    "file": "path",
    "directory": "path",
    "settings": "plugins",
}
SCHEMA_URL = "https://json.schemastore.org/claude-code-settings.json"
INDEX_LINK = re.compile(r"\[[^\]]+\]\(([^)\s]+\.md)\)")

Findings = tuple[list[str], list[str]]  # (errors, warnings)


# ----------------------------------------------------------------------------- locations


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()


def repo_root(root: Path) -> Path:
    """The main worktree's root: auto memory is per repository, shared by its worktrees."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
    except OSError:
        return root
    common = out.stdout.strip()
    if out.returncode != 0 or not common:
        return root
    path = Path(common)
    return path.parent if path.name == ".git" else path


def project_dir_name(path: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def _settings_value(root: Path, key: str) -> object | None:
    for path in (root / ".claude" / "settings.local.json", root / ".claude" / "settings.json",
                 config_dir() / "settings.json"):  # fmt: skip
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and key in data:
            return data[key]
    return None


def auto_memory_dir(root: Path) -> Path:
    custom = _settings_value(root, "autoMemoryDirectory")
    if isinstance(custom, str) and custom:
        return Path(custom).expanduser()
    name = os.environ.get("CLAUDE_CODE_PROJECT_DIR_NAME") or project_dir_name(repo_root(root))
    return config_dir() / "projects" / name / "memory"


def agent_memory_dir(root: Path, agent: str, scope: str) -> Path:
    if scope == "user":
        return config_dir() / "agent-memory" / agent
    if scope == "project":
        return root / ".claude" / "agent-memory" / agent
    if scope == "local":
        return root / ".claude" / "agent-memory-local" / agent
    raise ValueError(f"memory scope {scope!r}: choose from {', '.join(AGENT_MEMORY_SCOPES)}")


# ----------------------------------------------------------------------------- checks


def check_memory_dir(directory: Path, label: str) -> Findings:
    errors: list[str] = []
    warnings: list[str] = []
    index = directory / "MEMORY.md"
    if not index.is_file():
        return [f"{label}: no MEMORY.md index"], warnings
    data = index.read_bytes()
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if len(lines) > MEMORY_MAX_LINES or len(data) > MEMORY_MAX_BYTES:
        errors.append(
            f"{label}/MEMORY.md: {len(lines)} lines, {len(data)} bytes; only the first {MEMORY_MAX_LINES} lines or "
            f"{MEMORY_MAX_BYTES // 1024}KB load: move detail into topic files"
        )
    visible = re.sub(r"(?s)<!--.*?-->", "", text)  # examples in maintainer comments are not links
    linked = {m.group(1) for m in INDEX_LINK.finditer(visible)}
    for target in sorted(linked):
        if not (directory / target).is_file():
            errors.append(f"{label}/MEMORY.md: links {target}, which does not exist")
    for topic in sorted(p for p in directory.glob("*.md") if p.name != "MEMORY.md"):
        where = f"{label}/{topic.name}"
        try:
            front, _ = split(topic.read_text(encoding="utf-8"))
        except FrontmatterError as exc:
            errors.append(f"{where}: {exc}")
            continue
        if front is None:
            errors.append(f"{where}: no frontmatter (name, description, type)")
            continue
        for key in ("name", "description"):
            if not front.get(key):
                errors.append(f"{where}: frontmatter has no {key}")
        meta = front.get("metadata")
        kind = front.get("type") or (meta.get("type") if isinstance(meta, dict) else None)
        if kind not in MEMORY_TYPES:
            errors.append(f"{where}: type {kind!r} is not one of {', '.join(sorted(MEMORY_TYPES))}")
        if topic.name not in linked:
            warnings.append(f"{where}: not listed in MEMORY.md, so it is only found by searching")
    return errors, warnings


def check_agent(root: Path, path: Path, names: dict[str, Path]) -> Findings:
    errors: list[str] = []
    warnings: list[str] = []
    rel = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return [f"{rel}: the opening --- must be the first line, or Claude Code skips the agent"], warnings
    try:
        front, body = split(text)
    except FrontmatterError as exc:
        return [f"{rel}: {exc}; Claude Code skips the agent"], warnings
    front = front or {}
    name = front.get("name")
    if not isinstance(name, str) or not name:
        errors.append(f"{rel}: no name; Claude Code skips the agent")
    else:
        if ":" in name or name.startswith("-") or len(name) > 256:
            errors.append(f"{rel}: name {name!r} must not contain ':', start with '-' or exceed 256 characters")
        if name in names:
            errors.append(f"{rel}: name {name!r} also used by {names[name].relative_to(root).as_posix()}")
        names[name] = path
    if not front.get("description"):
        errors.append(f"{rel}: no description; Claude Code skips the agent and cannot tell when to delegate")
    for key in sorted(set(front) - AGENT_FIELDS):
        errors.append(f"{rel}: field {key!r} is not a subagent field and is ignored silently (typo?)")
    for key, allowed in AGENT_ENUMS.items():
        value = front.get(key)
        if value is not None and (not isinstance(value, str) or value not in allowed):
            errors.append(f"{rel}: {key} {value!r} is not one of {', '.join(sorted(allowed))}")
    for key in ("maxTurns", "autoCompactWindow"):
        value = front.get(key)
        if value is not None and not (isinstance(value, str) and value.isdigit()):
            errors.append(f"{rel}: {key} must be an integer")
    window = front.get("autoCompactWindow")
    if isinstance(window, str) and window.isdigit() and int(window) < 100_000:
        errors.append(f"{rel}: autoCompactWindow must be at least 100000")
    try:
        as_list(front.get("tools"))
        as_list(front.get("disallowedTools"))
    except FrontmatterError as exc:
        errors.append(f"{rel}: tools: {exc}")
    if not body.strip():
        warnings.append(f"{rel}: empty body; the body is the agent's system prompt")
    scope = front.get("memory")
    if isinstance(scope, str) and scope in ("project", "local") and isinstance(name, str) and name:
        directory = agent_memory_dir(root, name, scope)
        if directory.is_dir():
            e, w = check_memory_dir(directory, directory.relative_to(root).as_posix())
            errors += e
            warnings += w
    return errors, warnings


def _tracked(root: Path, rel: str) -> bool:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", rel],
                         capture_output=True, text=True, check=False)  # fmt: skip
    return out.returncode == 0


def check_settings(root: Path, path: Path) -> Findings:
    errors: list[str] = []
    warnings: list[str] = []
    rel = path.relative_to(root).as_posix()
    local = path.name == "settings.local.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"{rel}: not valid JSON ({exc})"], warnings
    if not isinstance(data, dict):
        return [f"{rel}: the top level must be an object"], warnings
    if local and _tracked(root, rel):
        errors.append(f"{rel}: personal settings are committed; remove them from git and ignore the file")
    perms = data.get("permissions", {})
    if not isinstance(perms, dict):
        errors.append(f"{rel}: permissions must be an object")
        perms = {}
    for key in ("allow", "ask", "deny", "additionalDirectories"):
        value = perms.get(key)
        if value is not None and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            errors.append(f"{rel}: permissions.{key} must be a list of strings")
    mode = perms.get("defaultMode")
    if mode is not None:
        if mode not in DEFAULT_MODES:
            errors.append(f"{rel}: permissions.defaultMode {mode!r} is not one of {', '.join(sorted(DEFAULT_MODES))}")
        elif mode in ("auto", "bypassPermissions"):
            errors.append(f"{rel}: permissions.defaultMode {mode!r} does not take effect from project settings")
    plugins = data.get("enabledPlugins", {})
    if not isinstance(plugins, dict):
        errors.append(f"{rel}: enabledPlugins must be an object")
        plugins = {}
    for key, value in plugins.items():
        if "@" not in key:
            errors.append(f"{rel}: enabledPlugins key {key!r} must be plugin@marketplace")
        if not isinstance(value, bool):
            errors.append(f"{rel}: enabledPlugins[{key!r}] must be true or false")
    markets = data.get("extraKnownMarketplaces", {})
    if not isinstance(markets, dict):
        errors.append(f"{rel}: extraKnownMarketplaces must be an object")
        markets = {}
    for name, entry in markets.items():
        source = entry.get("source") if isinstance(entry, dict) else None
        kind = source.get("source") if isinstance(source, dict) else None
        if kind not in MARKETPLACE_SOURCES:
            errors.append(f"{rel}: marketplace {name!r}: source.source {kind!r} is not one of "
                          f"{', '.join(MARKETPLACE_SOURCES)}")  # fmt: skip
            continue
        assert isinstance(source, dict)
        if not source.get(MARKETPLACE_SOURCES[kind]):
            errors.append(f"{rel}: marketplace {name!r}: a {kind} source needs {MARKETPLACE_SOURCES[kind]!r}")
        if kind == "github" and "ref" in source:
            warnings.append(f"{rel}: marketplace {name!r}: 'ref' on a github source is not documented; check in a "
                            "live session that the pinned ref is used")  # fmt: skip
    for key, value in plugins.items():
        market = key.partition("@")[2]
        if value and market and market not in markets and not local:
            warnings.append(f"{rel}: {key} names marketplace {market!r}, which this file does not declare")
    if data.get("$schema") not in (None, SCHEMA_URL):
        warnings.append(f"{rel}: $schema is not {SCHEMA_URL}")
    return errors, warnings


def project_findings(root: Path) -> Findings:
    """Agents, their project/local memory and the settings files of a project."""
    errors: list[str] = []
    warnings: list[str] = []
    names: dict[str, Path] = {}
    agents = root / ".claude" / "agents"
    for path in sorted(agents.rglob("*.md")) if agents.is_dir() else []:
        e, w = check_agent(root, path, names)
        errors += e
        warnings += w
    for name in ("settings.json", "settings.local.json"):
        path = root / ".claude" / name
        if path.is_file():
            e, w = check_settings(root, path)
            errors += e
            warnings += w
    return errors, warnings

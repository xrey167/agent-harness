"""harness-scaffold: scaffold and check the instruction files coding agents read.

    harness-scaffold init [--only agents,claude,design,review] [--force] [--set key=value ...]
    harness-scaffold design "<title>" [--out PATH]
    harness-scaffold rule <name> --paths GLOB [--paths GLOB ...]
    harness-scaffold agent <name> --description TEXT [--memory user|project|local] [--model M] [--tools a,b]
    harness-scaffold memory init|add|check [--dir DIR | --agent NAME --scope user|project|local]
    harness-scaffold settings [--local]
    harness-scaffold check [--strict] [--memory]

Files are never overwritten without --force. Values come from --set, then the project's harness.toml
(`project.name`, `gates.check`), then git; anything still unknown stays a visible TODO(scaffold) line,
which `check --strict` refuses.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable
from importlib import resources
from pathlib import Path

from harness_scaffold import VERSION, claude

TODO = "TODO(scaffold)"
MAX_LINES = 200  # Claude Code's guidance for CLAUDE.md / AGENTS.md
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
INIT_FILES = {"agents": "AGENTS.md", "claude": "CLAUDE.md", "design": "DESIGN.md", "review": "REVIEW.md"}
INSTRUCTION_NAMES = {"AGENTS.md", "CLAUDE.md", "CLAUDE.local.md"}
SKIP_DIRS = {".git", "node_modules", "vendor", ".venv", "target", "dist", "build", "__pycache__"}


class ScaffoldError(Exception):
    pass


# ----------------------------------------------------------------------------- values


def _git(root: Path, *args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    except OSError:
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def _harness(root: Path) -> dict:
    path = root / "harness.toml"
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ScaffoldError(f"{path}: {exc}") from exc


def _default_branch(root: Path) -> str:
    ref = _git(root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    return ref.split("/", 1)[1] if "/" in ref else "main"


def values(root: Path, overrides: dict[str, str]) -> dict[str, str]:
    cfg = _harness(root)
    project = cfg.get("project", {})
    gates = cfg.get("gates", {})
    base = {
        "project_name": project.get("name") or root.resolve().name,
        "project_summary": f"{TODO}: one paragraph: what this repository is, who uses it, and its main parts",
        "check": gates.get("check") or f"{TODO}: the full gate command",
        "default_branch": _default_branch(root),
        "date": dt.date.today().isoformat(),
        "title": "template (copy per change: harness-scaffold design <title>)",
        "owner": f"{TODO}: owner",
        "area_glob": f"{TODO}/**",
        "area_title": f"{TODO}: area",
    }
    return {**base, **overrides}


def render(text: str, vals: dict[str, str]) -> str:
    missing = sorted({m.group(1) for m in PLACEHOLDER.finditer(text)} - set(vals))
    if missing:
        raise ScaffoldError(f"no value for {', '.join(missing)} (use --set key=value)")
    return PLACEHOLDER.sub(lambda m: vals[m.group(1)], text)


def template(name: str) -> str:
    return resources.files("harness_scaffold").joinpath("templates", name).read_text(encoding="utf-8")


def write(path: Path, text: str, force: bool) -> str:
    if path.exists() and not force:
        return f"kept    {path} (exists; --force to replace)"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return f"wrote   {path}"


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if not s:
        raise ScaffoldError(f"cannot make a file name from {text!r}")
    return s


# ----------------------------------------------------------------------------- check


def _strip_code(text: str) -> str:
    """Text without fenced blocks, code spans and HTML comments: what @imports and TODOs are read from."""
    text = re.sub(r"(?ms)^(```|~~~).*?^\1", "", text)
    text = re.sub(r"(?s)<!--.*?-->", "", text)
    return re.sub(r"`[^`\n]*`", "", text)


IMPORT = re.compile(r"(?<![\w@])@((?:~/|\.{1,2}/|/)?[\w.-][\w./\\ -]*?)(?=[\s,;:)]|$)")


def imports(text: str) -> list[str]:
    out = []
    for line in _strip_code(text).splitlines():
        for m in IMPORT.finditer(line):
            ref = m.group(1).rstrip(".")
            if "/" in ref or ref.endswith(".md") or "." in ref:
                out.append(ref.replace("\\ ", " "))
    return out


def instruction_files(root: Path) -> list[Path]:
    listed = _git(root, "ls-files", "--cached", "--others", "--exclude-standard")
    candidates: Iterable[Path]
    if listed:
        candidates = (root / p for p in listed.splitlines())
    else:
        candidates = (p for p in root.rglob("*") if not SKIP_DIRS.intersection(p.relative_to(root).parts))
    out = []
    for p in candidates:
        rel = p.relative_to(root).parts
        if not p.is_file() or SKIP_DIRS.intersection(rel):
            continue
        if "templates" in rel:  # scaffold sources, full of placeholders by design
            continue
        if p.name in INSTRUCTION_NAMES or p.name in {"DESIGN.md", "REVIEW.md"}:
            out.append(p)
        elif p.suffix == ".md" and (_is_rule(rel) or _is_agent(rel)):
            out.append(p)
    return sorted(set(out))


def _is_agent(parts: tuple[str, ...]) -> bool:
    return any(parts[i : i + 2] == (".claude", "agents") for i in range(len(parts) - 1))


def _is_rule(parts: tuple[str, ...]) -> bool:
    return any(parts[i : i + 2] == (".claude", "rules") for i in range(len(parts) - 1))


def check_file(root: Path, path: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    todos: list[str] = []
    rel = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if path.name in INSTRUCTION_NAMES and len(lines) > MAX_LINES:
        errors.append(
            f"{rel}: {len(lines)} lines (keep instruction files under {MAX_LINES}; move parts to rules or skills)"
        )
    for n, line in enumerate(lines, 1):
        if found := PLACEHOLDER.search(line):
            errors.append(f"{rel}:{n}: unfilled placeholder {found.group(0)}")
    for line in _strip_code(text).splitlines():
        if TODO in line:
            todos.append(f"{rel}: {line.strip()[:100]}")
    for ref in imports(text):
        target = Path(ref).expanduser() if ref.startswith("~/") else path.parent / ref
        if not target.exists():
            errors.append(f"{rel}: @{ref} does not exist")
    if path.name == "CLAUDE.md" and (path.parent / "AGENTS.md").is_file():
        if "AGENTS.md" not in imports(text) and not path.is_symlink():
            errors.append(
                f"{rel}: AGENTS.md beside it is not imported (add `@AGENTS.md`; Claude Code reads CLAUDE.md instead)"
            )
    if _is_rule(path.relative_to(root).parts):
        if text.startswith("---"):
            end = text.find("\n---", 3)
            if end == -1:
                errors.append(f"{rel}: frontmatter is not closed with ---")
            else:
                front = text[3:end]
                keys = {m.group(1) for m in re.finditer(r"(?m)^([A-Za-z_]+):", front)}
                if keys - {"paths"}:
                    errors.append(
                        f"{rel}: frontmatter keys {sorted(keys - {'paths'})} are ignored (only `paths` is read)"
                    )
                for glob in re.findall(r"""(?m)^\s*-\s*["']?([^"'\n]+)""", front):
                    if glob.count("[") != glob.count("]"):
                        errors.append(f"{rel}: path pattern {glob!r} has an unbalanced [ and matches nothing")
    return errors, todos


# ----------------------------------------------------------------------------- commands


def cmd_init(root: Path, args: argparse.Namespace, vals: dict[str, str]) -> int:
    chosen = list(INIT_FILES) if not args.only else [s.strip() for s in args.only.split(",")]
    unknown = [c for c in chosen if c not in INIT_FILES]
    if unknown:
        raise ScaffoldError(f"--only: unknown {unknown} (choose from {', '.join(INIT_FILES)})")
    for key in chosen:
        name = INIT_FILES[key]
        print(write(root / name, render(template(name), vals), args.force))
    return 0


def cmd_design(root: Path, args: argparse.Namespace, vals: dict[str, str]) -> int:
    out = Path(args.out) if args.out else Path("docs/design") / f"{vals['date']}-{slug(args.title)}.md"
    print(write(root / out, render(template("DESIGN.md"), {**vals, "title": args.title}), args.force))
    return 0


def cmd_rule(root: Path, args: argparse.Namespace, vals: dict[str, str]) -> int:
    text = render(template("rules/area.md"), {**vals, "area_glob": args.paths[0], "area_title": args.name})
    extra = "".join(f'  - "{p}"\n' for p in args.paths[1:])
    text = text.replace(f'  - "{args.paths[0]}"\n', f'  - "{args.paths[0]}"\n{extra}', 1)
    print(write(root / ".claude" / "rules" / f"{slug(args.name)}.md", text, args.force))
    return 0


def _ignore(root: Path, pattern: str) -> str | None:
    """Add a line to the project's .gitignore unless git already ignores the pattern's path."""
    probe = pattern.rstrip("/") + ("/x" if pattern.endswith("/") else "")
    probe_cmd = ["git", "-C", str(root), "check-ignore", "-q", "--no-index", probe]
    if subprocess.run(probe_cmd, capture_output=True, check=False).returncode == 0:
        return None
    gi = root / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.is_file() else ""
    gi.write_text(text + ("" if not text or text.endswith("\n") else "\n") + pattern + "\n", encoding="utf-8")
    return f"ignored {pattern} (.gitignore)"


def _memory_dir(root: Path, args: argparse.Namespace) -> Path:
    if getattr(args, "dir", None):
        return Path(args.dir).expanduser()
    if getattr(args, "agent", None):
        return claude.agent_memory_dir(root, args.agent, args.scope)
    return claude.auto_memory_dir(root)


def _init_memory(directory: Path, vals: dict[str, str], force: bool) -> str:
    return write(directory / "MEMORY.md", render(template("memory/MEMORY.md"), vals), force)


def cmd_agent(root: Path, args: argparse.Namespace, vals: dict[str, str]) -> int:
    name = slug(args.name)
    fields = ""
    for key, value in (("model", args.model), ("tools", args.tools), ("memory", args.memory), ("color", args.color)):
        if value:
            fields += f"{key}: {value}\n"
    section = ""
    if args.memory:
        where = claude.agent_memory_dir(root, name, args.memory)
        shown = where.relative_to(root).as_posix() if where.is_relative_to(root) else str(where)
        section = (
            "\n## Memory\n\n"
            f"- Your memory directory is `{shown}/`; MEMORY.md (index, one line per entry) loads into your prompt.\n"
            "- Save what a later run needs and cannot derive from the code: decisions, recurring pitfalls, where\n"
            "  things are. One fact per file, linked from MEMORY.md; update or delete entries that turn out wrong.\n"
        )
    text = render(template("agents/agent.md"), {**vals, "name": name, "description": args.description,
                                                  "fields": fields, "memory_section": section})  # fmt: skip
    print(write(root / ".claude" / "agents" / f"{name}.md", text, args.force))
    if args.memory:
        print(_init_memory(claude.agent_memory_dir(root, name, args.memory), vals, args.force))
        if args.memory == "local":
            note = _ignore(root, ".claude/agent-memory-local/")
            if note:
                print(note)
    return 0


def cmd_memory(root: Path, args: argparse.Namespace, vals: dict[str, str]) -> int:
    directory = _memory_dir(root, args)
    if args.action == "init":
        print(_init_memory(directory, vals, args.force))
        return 0
    if args.action == "add":
        if args.type not in claude.MEMORY_TYPES:
            raise ScaffoldError(f"--type: choose from {', '.join(sorted(claude.MEMORY_TYPES))}")
        name = slug(args.name)
        index = directory / "MEMORY.md"
        if not index.is_file():
            print(_init_memory(directory, vals, False))
        why = "\n\n**Why:** \n**How to apply:** " if args.type in ("feedback", "project") else ""
        body = args.body or f"{TODO}: the fact{why}"
        text = render(template("memory/topic.md"), {**vals, "name": name, "description": args.description,
                                                       "type": args.type, "body": body})  # fmt: skip
        print(write(directory / f"{name}.md", text, args.force))
        line = f"- [{args.title or name}]({name}.md) — {args.description}"
        current = index.read_text(encoding="utf-8")
        if f"({name}.md)" not in current:
            index.write_text(current + ("" if current.endswith("\n") else "\n") + line + "\n", encoding="utf-8")
            print(f"indexed {name}.md in {index}")
        return 0
    errors, warnings = claude.check_memory_dir(directory, str(directory))
    for e in errors:
        print(f"error   {e}")
    for w in warnings:
        print(f"warn    {w}")
    print(f"memory {directory}: {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


def cmd_settings(root: Path, args: argparse.Namespace, vals: dict[str, str]) -> int:
    name = "settings.local.json" if args.local else "settings.json"
    print(write(root / ".claude" / name, template(f"settings/{name}"), args.force))
    if args.local:
        note = _ignore(root, ".claude/settings.local.json")
        if note:
            print(note)
    return 0


def cmd_check(root: Path, args: argparse.Namespace) -> int:
    files = instruction_files(root)
    errors: list[str] = []
    todos: list[str] = []
    for f in files:
        e, t = check_file(root, f)
        errors += e
        todos += t
    e, warnings = claude.project_findings(root)
    errors += e
    if args.memory:
        directory = claude.auto_memory_dir(root)
        if directory.is_dir():
            e, w = claude.check_memory_dir(directory, str(directory))
            errors += e
            warnings += w
    for e in errors:
        print(f"error   {e}")
    for w in warnings:
        print(f"warn    {w}")
    for t in todos:
        print(f"{'error' if args.strict else 'todo':<7} {t}")
    failed = bool(errors) or (args.strict and bool(todos))
    counts = f"{len(errors)} errors, {len(warnings)} warnings, {len(todos)} TODO(scaffold) lines"
    print(f"{len(files)} instruction files, {counts}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness-scaffold", description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--version", action="version", version=f"harness-scaffold {VERSION}")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="project root (default: current directory)")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="template value")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init", help="AGENTS.md, CLAUDE.md, DESIGN.md, REVIEW.md")
    p.add_argument("--only", help="comma-separated: " + ",".join(INIT_FILES))
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("design", help="a design note for one change")
    p.add_argument("title")
    p.add_argument("--out", help="path relative to the root (default docs/design/<date>-<slug>.md)")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("rule", help="a path-scoped rule in .claude/rules/")
    p.add_argument("name")
    p.add_argument("--paths", action="append", required=True, help="glob, repeatable")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("agent", help="a subagent definition in .claude/agents/, optionally with persistent memory")
    p.add_argument("name")
    p.add_argument("--description", required=True, help="what it does and when Claude should delegate to it")
    p.add_argument("--memory", choices=claude.AGENT_MEMORY_SCOPES)
    p.add_argument("--model")
    p.add_argument("--tools", help="comma-separated; omit to inherit all tools")
    p.add_argument("--color", choices=sorted(claude.AGENT_ENUMS["color"]))
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("memory", help="auto memory or a subagent's memory: init, add, check")
    p.add_argument("action", choices=["init", "add", "check"])
    p.add_argument("name", nargs="?", help="add: the memory's file name")
    p.add_argument("--dir", help="memory directory (default: this project's auto memory)")
    p.add_argument("--agent", help="a subagent's memory instead (with --scope)")
    p.add_argument("--scope", choices=claude.AGENT_MEMORY_SCOPES, default="project")
    p.add_argument("--type", help="add: " + " | ".join(sorted(claude.MEMORY_TYPES)))
    p.add_argument("--description", help="add: one line, used to decide relevance")
    p.add_argument("--title", help="add: index title (default: the name)")
    p.add_argument("--body", help="add: the fact (default: a TODO(scaffold) line)")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("settings", help=".claude/settings.json, or --local for settings.local.json (git-ignored)")
    p.add_argument("--local", action="store_true")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("check", help="check instruction files, agents, their memory and settings files")
    p.add_argument("--strict", action="store_true", help="TODO(scaffold) lines are errors")
    p.add_argument("--memory", action="store_true", help="also check this project's auto memory directory")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    try:
        overrides = dict(s.split("=", 1) for s in args.set)
    except ValueError:
        print("harness-scaffold: --set takes KEY=VALUE", file=sys.stderr)
        return 2
    try:
        if args.command == "check":
            return cmd_check(root, args)
        vals = values(root, overrides)
        if args.command == "memory" and args.action == "add" and not (args.name and args.type and args.description):
            raise ScaffoldError("memory add needs a name, --type and --description")
        commands = {"init": cmd_init, "design": cmd_design, "rule": cmd_rule, "agent": cmd_agent,
                    "memory": cmd_memory, "settings": cmd_settings}  # fmt: skip
        return commands[args.command](root, args, vals)
    except ScaffoldError as exc:
        print(f"harness-scaffold: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

# instructions

Instruction files every coding agent reads, as templates, and the rules they follow. `harness-scaffold`
(`tools/harness-scaffold`) writes them into a project and checks them.

| Template | Becomes | Read by | Holds |
|---|---|---|---|
| [AGENTS.md](templates/AGENTS.md) | `AGENTS.md` | every coding agent; Claude Code directly, or through `@AGENTS.md` | commands, conventions that differ from defaults, workflow, boundaries, where to look |
| [CLAUDE.md](templates/CLAUDE.md) | `CLAUDE.md` | Claude Code | `@AGENTS.md` plus Claude-only guidance |
| [DESIGN.md](templates/DESIGN.md) | `DESIGN.md`, `docs/design/<date>-<slug>.md` | people and agents planning a change | context, goals, constraints, approach, alternatives, risks, tests, rollout |
| [REVIEW.md](templates/REVIEW.md) | `REVIEW.md` | people and agents reviewing a change | what to check here, how to report findings |
| [rules/area.md](templates/rules/area.md) | `.claude/rules/<name>.md` | Claude Code, only for files matching `paths` | rules for one part of the tree |
| [agents/agent.md](templates/agents/agent.md) | `.claude/agents/<name>.md` | Claude Code, when it delegates | a subagent: frontmatter configures it, the body is its system prompt |
| [memory/MEMORY.md](templates/memory/MEMORY.md), [memory/topic.md](templates/memory/topic.md) | auto memory or a subagent's memory | Claude Code: the index at start, topic files on demand | one fact per topic file, one index line per fact |
| [settings/settings.json](templates/settings/settings.json), [settings.local.json](templates/settings/settings.local.json) | `.claude/settings.json`, `.claude/settings.local.json` | Claude Code | shared and personal settings (`$schema`, permissions, env, plugins) |

## Rules for instruction files

- **Under 200 lines** per `AGENTS.md`/`CLAUDE.md`; longer files cost context and are followed less. Move parts that
  matter for one folder into a path-scoped rule or an `AGENTS.md` in that folder, and procedures into a skill.
- **Checkable lines.** "Run `just check` before a push", not "test your changes".
- **Only what the code does not say.** No directory trees or dependency lists; pitfalls, rationale and conventions
  that differ from tool defaults.
- **No contradictions** across root, nested files and rules: the model picks one at random.
- **Guide in text, enforce with hooks.** Anything that must hold whatever the model decides is a hook or a guard in
  `harness.toml` (harness-policy), and the text only explains it.
- **Maintainer notes** go into block HTML comments; Claude Code strips them before the text reaches the model.
- **`CLAUDE.md` imports `AGENTS.md`.** With both present Claude Code reads only `CLAUDE.md`, so it starts with
  `@AGENTS.md`. Personal notes go into a git-ignored `CLAUDE.local.md`.
- **Add a line when a mistake repeats**, remove it when it no longer applies.

`harness-scaffold check` enforces the mechanical part: size, unfilled `{{placeholders}}`, `@imports` that do not
resolve, `CLAUDE.md` beside `AGENTS.md` without the import, rule frontmatter that Claude Code ignores or cannot match;
`--strict` also refuses `TODO(scaffold)` lines.

## Memory, subagents and settings

| What | Where | Rules the check enforces |
|---|---|---|
| Auto memory | `<config dir>/projects/<repo>/memory/` (one per repository, shared by its worktrees; `autoMemoryDirectory` or `CLAUDE_CODE_PROJECT_DIR_NAME` move it) | `MEMORY.md` within 200 lines and 25KB (the rest never loads); every index link exists; every topic file has `name`, `description` and `type` (`user`, `feedback`, `project`, `reference`; top level or under `metadata`) and is listed in the index |
| Subagent memory (`memory:` in the agent) | `user`: `<config dir>/agent-memory/<agent>/`; `project`: `.claude/agent-memory/<agent>/` (committed); `local`: `.claude/agent-memory-local/<agent>/` (git-ignored) | same as auto memory; it only works while auto memory is on |
| Subagents | `.claude/agents/*.md` | `---` on the first line; `name` (no `:`, not starting with `-`, at most 256 characters, unique) and `description`; only known fields, since unknown ones are ignored silently; enum values for `permissionMode`, `memory`, `effort`, `isolation`, `color`; integers for `maxTurns`, `autoCompactWindow` (≥ 100000) |
| Settings | `.claude/settings.json` (committed), `.claude/settings.local.json` (personal, never committed) | valid JSON; permission lists of strings; `defaultMode` known and not `auto`/`bypassPermissions` (no effect from project files); `enabledPlugins` as `plugin@marketplace: bool`; marketplace sources complete; warns about undocumented `ref` on github sources |

Facts from the Claude Code documentation (memory, sub-agents, settings pages); the `$schema` URL is
`https://json.schemastore.org/claude-code-settings.json`.

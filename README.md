# agent-harness

Project-neutral building blocks for coding-agent harnesses: skills, agents, hooks, workflows,
commands, instructions, functions, MCP servers and extensions, evals and the policy engine that
ties them together. Every block exists once as a source; installable plugins, the Codex mirror and
MCP bundles are generated from it. Project values (repository, limits, paths, roles) never live
here: each project keeps them in its own `harness.toml`.

Status: `harness-policy` (engine, guards, Claude Code plugin) and the `harness-pane` mod are here; `python3 scripts/build.py` builds `plugins/` and the marketplace from `bundles/`.

## Layout

```
agent-harness/
├── .claude-plugin/marketplace.json   # generated: every bundle, installable with /plugin install
│
├── skills/<name>/                    # SKILL.md + references/ examples/ scripts/
├── agents/<name>.md                  # subagent definitions
├── commands/<name>.md                # slash commands
├── hooks/                            # hook definitions (<name>.json) and scripts/
├── workflows/<name>.js               # multi-agent workflows, each with a dry-run test
├── output-styles/<name>.md
├── mods/<name>/                      # UI mods (panes, bands, status line)
├── statusline/
├── settings/                         # templates: permissions, sandbox, env (values come from the project)
│
├── instructions/                     # rules/, prompts/, agent-roles/ → rendered into CLAUDE.md / AGENTS.md
├── functions/                        # schemas/ (one source for MCP, Claude and Codex tools) + lib/
├── mcp/<server>/                     # MCP servers: tools/ resources/ prompts/ apps/ extension/ extensions/
├── engine/                           # harness-policy engine (Python, standard library only)
├── references/                       # protocols/, workflows/, decisions/ – linked from skills
├── tools/                            # helpers shipped to projects (heavy-job guard, sync, renderers)
├── apps/                             # CLIs, desktop and tray apps
│
├── bundles/<name>.toml               # which blocks go into which plugin
├── plugins/<name>/                   # GENERATED from bundles/
├── codex/                            # GENERATED: Codex agents, skills, rules
│
├── evals/                            # per block kind, plus fixtures/ (recorded sessions, hook payloads)
├── tests/                            # unit and structure tests per block kind
├── scripts/                          # this repository only: build, check, release, eval runs
└── docs/  CHANGELOG.md  harness.toml
```

### MCP servers

```
mcp/<server>/
├── server.toml                       # name, version, transports, auth, scopes, hosts
├── tools/<tool>/                     # tool.toml (annotations, effect class), input/output schemas
│                                     # (or a reference to functions/schemas), handler, examples/
├── resources/  prompts/  apps/       # MCP resources, prompts, UI apps (bundled, no CDN)
├── instructions.md                   # server instructions
├── extension/                        # desktop extension source: manifest.toml, user_config.toml,
│                                     # icon.png, screenshots/, privacy.md, platforms/
├── extensions/<ext>/                 # protocol extensions the server offers, each with a fallback
├── src/  config/  tests/  evals/  CHANGELOG.md
└── dist/                             # GENERATED: .mcp.json (plugins), codex.toml, extension/, .mcpb
```

## Rules

- **One source per block.** `plugins/`, `codex/` and `mcp/*/dist/` are generated;
  `scripts/build --check` fails when they drift from their sources.
- **Project-neutral.** A test scans every source folder for project literals.
- **Evidence before release.** A bundle or server is tagged (`<name>/vX.Y.Z`) only when the tests and
  evals of every block in it pass.
- **One schema per function.** MCP tools, Claude tools and Codex functions are generated from
  `functions/schemas/`.
- **No secrets, no runtime downloads.** Configuration names environment variables; extensions get
  secrets through `user_config` with `sensitive = true`; dependencies are bundled.
- **Effect classes.** Every tool is `read`, `write` or `destructive`; the policy engine decides per
  project whether to allow, ask or refuse.

## Installing

Once the first bundle is published:

```
/plugin marketplace add xrey167/agent-harness
/plugin install harness-policy@agent-harness
```

## License

MIT, see [LICENSE](LICENSE). Contact: xrey@finx.dev

## Development

```sh
uv sync --group dev            # tooling (pytest, ruff, pyright, pre-commit)
uv run pre-commit install      # pre-commit, commit-msg and pre-push hooks
python3 scripts/build.py       # regenerate plugins/ and the marketplace after changing a source
uv run python scripts/check.py # the gate: build current, ruff, pyright, Python 3.11 syntax, own policy,
                               # pytest, neutrality and secret scan, plugin validation, mod tests
```

Instruction files: `harness-scaffold` (`tools/harness-scaffold`, templates in `instructions/templates/`) writes
`AGENTS.md`, `CLAUDE.md`, `DESIGN.md`, `REVIEW.md` and path-scoped rules into a project and checks them; see
[`instructions/README.md`](instructions/README.md).

Releases: `uv run python scripts/release.py <bundle>` runs every release check (clean `main`
equal to `origin/main`, the whole gate, an install test of the engine package) as a dry run;
`--tag` adds the annotated tag `<bundle>/vX.Y.Z`, `--publish` pushes it and creates the GitHub
release. Tags are never moved. Decisions: [`references/decisions/`](references/decisions/).

`main` changes only through pull requests; CI runs `scripts/check.py --fast` on every PR (the steps
that need Claude Code run in the pre-push hook). The repository applies its own policy:
[`harness.toml`](harness.toml).

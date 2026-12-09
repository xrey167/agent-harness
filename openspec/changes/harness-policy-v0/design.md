# Design

## Context

Claude Code and Codex can refuse a tool call through PreToolUse hooks and command policies; git hooks are the one
layer that covers every author, human or agent. Hosted CI may be unavailable or too expensive to be the merge gate,
so the engine has to make the local gate trustworthy. Projects differ in every value (branch names, trailers, roles,
limits, gate commands, generated paths), so the engine holds none of them.

This repository is a collection of harness blocks: sources live once (`engine/`, `hooks/`, `skills/`, …),
installable plugins are generated from `bundles/`, and projects adopt a pinned release.

## Decisions

### D0 Everything is configuration; the engine knows no project

The engine (`engine/harness_policy/`, standard-library Python 3.11+) contains no project names, paths, numbers, roles
or vendor strings. Values resolve in layers, later wins:

1. computed values (`paths.root`, `paths.git_dir`, `paths.git_common_dir`, `engine.version`),
2. built-in defaults (`engine/harness_policy/defaults.toml`, documented inline),
3. the project's `harness.toml` (or the file named by `HARNESS_CONFIG`),
4. `harness.local.toml` next to it (untracked, per machine or worktree),
5. environment variables `HARNESS_<SECTION>__<KEY>` (for example `HARNESS_PR__MAX_OPEN_PER_ROLE=5`),
6. `--set section.key=value` flags of one call.

Tables merge key by key; other values, lists included, replace. Strings may reference values (`${git.default_branch}`)
and the environment (`${env:NAME:-fallback}`); a pure reference keeps the referenced type; `$${` escapes; unknown
references and cycles are errors. `config show` prints each value with its layer, `config check` validates against
`engine/harness_policy/config.schema.json` and checks every guard example.

| Section | Variables (examples) |
|---|---|
| `project` | `name`, `repo`, `issue_tracker`, message `language` |
| `identity` | `agent_trailer`, `coauthor_name`, `coauthor_email`, `forbidden_attribution`, `agent_env` (per tool) |
| `roles` | `source` (glob over agent definitions), `extra`, `human_role` |
| `git` | `remote`, `default_branch`, `merge_method`, `delete_branch_on_merge`, `protected_branches` |
| `commit` | `types`, `scopes`, `subject_max`, `required_trailers` per type, `none_allowed_for`, `debug_patterns` per glob |
| `layers` | name → globs; `warn_span_over` |
| `docs` | `changelog`, `codemap`, `structural_globs`, `changelog_types` |
| `pr` | `max_open_per_role`, `max_open_total`, `stale_days`, `role_label` |
| `gates` | `check`, `check_changed`, `heavy_guard`, `marker_name`, `lock_dir`, `merge_lock` (commands and templates) |
| `guards` | `bash` and `edit` rule lists |
| `format` | `rules`: glob → command template with `{file}`, `exclude` |
| `paths` | `tmpfs`, `worktree_root`, `scratch` |
| `render` | output paths per rendered file |
| `openspec` | `dir`, `default_schema`, `verified_schema`, `issue_line`, `evidence_pattern`, `live_markers`, `hygiene_stale_days` |
| `ci` | `workflow`, `paths_ignore`, `on_demand_label` |
| `adapters` | `enabled` |
| `rules` | `<group>.<name>` → `off`/`warn`/`error` |

### D1 One engine, pluggable adapters

An adapter (`engine/harness_policy/adapters/`, `@register`) turns a tool payload into a neutral event (`bash`,
`edit`, `post-edit`, `session-start`, `commit-msg`, `pre-commit`, `pre-push`); rules (`checks/`,
`@rule("<group>.<name>", kinds=[…])`) return verdicts (`allow`, `warn`, `ask`, `deny`); the most severe wins; the
adapter answers in the tool's protocol. A tool without `ask` refuses instead. Adding a tool is a module plus an entry
in `adapters.enabled`, no engine change. Standard library only, so hooks start without an install step.

### D2 Fail closed

An unreadable payload is refused (rule `engine.payload`), a rule that raises refuses, an invalid configuration holds
the call (`ask`, refused where the tool has no ask). An adapter missing from `adapters.enabled` does nothing. Text
matching is a guard against mistakes, not a security boundary; git hooks and the merge gate carry the hard checks.

### D3 Guards are configuration with checked examples

`[[guards.bash]]` (`id`, `pattern`, `decision`, `message`, `suggest`, `rule`, `examples.match/no_match`),
`[[guards.edit]]` (`glob` with `generator` or `reason`) and `[[format.rules]]` (`glob`, `command`, `exclude`). The
built-in rule ids (`bash.heavy`, `bash.tmpfs`, `bash.no_verify`, `bash.force_push`, `bash.direct_merge`,
`bash.custom`, `edit.generated`, `format.on_edit`) carry severities only; patterns come from the project.

### D4 Rendered tool files from the same configuration

`config render` writes the files of enabled adapters; `--check` writes nothing and exits 1 on drift. Codex: one
`prefix_rule` per `codex_prefixes` item of a bash guard whose rule is `error` (deny → `forbidden`, ask → `prompt`),
with the guard's examples as `match`/`not_match`; `config check` refuses a prefix that hits a `no_match` example; when
`codex` is installed, `codex execpolicy` loads the file. Codex `hooks.json` waits for recorded payloads (task 1.1).
Claude Code needs no rendered file: the plugin's hooks call the engine.

### D5 Check marker bound to a tree

A green run of `gates.check` or `gates.check_changed` writes `<git-dir>/${gates.marker_name}` with head SHA, tree hash
and the command run. `pre-push` and the merge gate accept only a marker whose SHA equals the head with a clean tree;
`pre-push` runs `gates.check_changed` under `gates.heavy_guard` when it is missing. Worktrees have their own git dir,
so markers never leak between sessions.

### D6 Commit policy in `commit-msg`, content checks in `pre-commit`

`commit-msg` checks subject, trailers, forbidden attribution, agent identity (session detected from
`identity.agent_env` or `HARNESS_AGENT_ROLE`) and `Refs:` against a local issue cache in the git dir (refreshed by
`pr-status`/`hygiene`, never fetched in a hook). `pre-commit` checks the staged diff: tests, changelog, code map, debug
leftovers, one change per commit, layer span. `HARNESS_OVERRIDE=<reason>` records a `Policy-Override:` trailer
instead of a silent bypass.

### D7 Merge gate with a lock

`harness-policy pr-merge <n>` takes `gates.merge_lock`, fetches and checks rebase state, marker, conflicts, draft,
owner role, the policy of every commit and OpenSpec verification; merges with `git.merge_method`; deletes the branch,
retargets stacked children and re-reads them, removes a clean worktree and comments on the issue. The tracker access
goes through `project.issue_tracker` (first: `github` via `gh`).

### D8 PR limits from labels

The bash guard wraps PR creation: it adds `pr.role_label` and refuses when the role reaches `pr.max_open_per_role` or
the repository `pr.max_open_total` (for example 3 per role and 8 in total). `pr-status` lists open PRs and refreshes
the issue cache.

### D9 Verified OpenSpec schema shipped with the harness

The harness ships a generic schema `verified` that forks `spec-driven`: the design instruction requires
`## Test strategy`; tasks require test, documentation, changelog and code-map tasks; a last artifact `verification.md`
maps scenario → test `path::name` → level → result/date → evidence. A project installs it under the name in
`openspec.verified_schema`; changes under `openspec.default_schema` stay valid and only warn.

### D10 Knowledge skill and commands stay generic

`skills/harness-policy/` explains the commit format, merge gate, limits and overrides and tells the agent to read
values with `harness-policy config show`; commands `pr-status`, `pr-merge`, `config`, `verify` call the engine.

### D11 Plugin layout

```
plugins/harness-policy/           GENERATED by scripts/build.py from bundles/harness-policy.toml
├── .claude-plugin/plugin.json    name, version (= engine version), description
├── hooks/hooks.json              merged from hooks/policy.json; every command is
│                                 python3 "${CLAUDE_PLUGIN_ROOT}/bin/harness-policy" hook claude
├── bin/harness-policy            finds the project via $CLAUDE_PROJECT_DIR, git top level, cwd
├── engine/harness_policy/        copied from engine/harness_policy/
├── skills/  commands/            from skills/harness-policy/ and commands/ (task 2.8)
└── README.md                     from docs/harness-policy.md
```

A project without `harness.toml` is left alone. Git hooks and `config render` use the engine installed from the same
tag (`uv tool install …#subdirectory=engine`).

### D12 Source layout and generated plugins

Recorded as ADR-0001 (`references/decisions/0001-collection-repo-generated-plugins-pinned-adoption.md`): this
repository is a collection of blocks with one source each; `plugins/`, `codex/` and `mcp/*/dist/` are generated and
`scripts/build.py --check` fails on drift; a bundle is tagged `<bundle>/vX.Y.Z` only when its tests and evals pass;
projects adopt a pinned tag (marketplace `ref`, engine install) and keep only their configuration. A later
`harness-mcp` server exposes the same engine over MCP and is out of this change.

## Test strategy

| Scenario group | Level | Where |
|---|---|---|
| Layers, references, schema, severities, `config show`/`check`, second profile | unit + CLI | `tests/engine/test_config.py` (second profile: `tests/engine/fixtures/other-project/harness.toml`) |
| Adapters, protocols, fail closed, same verdict across tools, disabled adapter | unit + CLI | `tests/engine/test_engine.py` |
| Guards as configuration, examples, globs, severities, format after edit | unit | `tests/engine/test_guards.py` |
| `bash`/`edit`/`format` subcommands, exit codes, real ruff | integration | `tests/engine/test_direct.py` |
| `config render`, prefixes, drift, `codex execpolicy` when installed | unit + integration | `tests/engine/test_render.py` |
| Plugin structure, hook commands, project without `harness.toml` | unit + integration | `tests/plugins/test_harness_policy.py`; `claude plugin validate` in `scripts/check.py` |
| Generated plugin current, version = engine version | unit | `tests/test_build.py`; `scripts/build.py --check` |
| Neutrality of every tracked source | gate | `scripts/check.py` neutrality step with `scripts/neutrality.toml` |
| Python 3.11 | gate | `scripts/check.py` "python 3.11 syntax"; CI installs 3.11 |
| Recorded hook payloads (Claude, Codex) | unit | `evals/fixtures/hooks/` replayed by `tests/engine/test_payloads.py` (planned) |
| commit-msg / pre-commit rules | integration | `tests/engine/test_commit.py` (planned): temp repos with staged diffs and agent env vars |
| Check marker, pre-push | integration | `tests/engine/test_push.py` (planned): fake gate command returning 0/1; SHA and dirty-tree cases |
| PR limits, pr-status, merge gate, lock, retarget | integration | `tests/engine/test_pr.py`, `test_merge.py` (planned): recorded fake `gh`, two processes for the lock |
| Verified schema, `openspec-verify`, tick, archive, hygiene | unit + integration | `tests/engine/test_openspec.py` (planned) with fixture changes; real `openspec validate` when installed |
| End to end | e2e | `tests/e2e/test_git_workflow.py` (planned): throwaway clone, agent env, bare remote, every hook in order |

No test talks to a hosted service; live checks belong to the adopting project.

## Risks / Trade-offs

- Too strict hooks stall agents: every refusal names what to run instead; severities let a project start a rule as
  `warn`; overrides leave a trailer.
- Codex payload fields are not documented as identical to Claude's; recorded fixtures pin them; unknown shapes fail
  closed.
- A marker file can be forged; the merge gate re-runs the check when the marker is older than the last commit —
  accepted residual risk for single-owner repositories.
- Regex guards are coarser than shell parsing; examples and Codex prefix checks keep them honest, git hooks back them.

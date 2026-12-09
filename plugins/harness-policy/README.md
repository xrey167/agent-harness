# harness-policy

A project-neutral policy engine for agent harnesses (Claude Code, Codex, git hooks). It holds no
project values: every name, limit, path, command, pattern and rule severity comes from
configuration. A repository brings its own `harness.toml`.

Status: configuration core (spec task 2.0). Guards, hooks, commit and merge checks follow.

## Use

```sh
plugins/harness-policy/bin/harness-policy config show [KEY]     # every value and its layer
plugins/harness-policy/bin/harness-policy config show --json pr
plugins/harness-policy/bin/harness-policy config get gates.merge_lock
plugins/harness-policy/bin/harness-policy config check           # exit 1 names every bad key
plugins/harness-policy/bin/harness-policy --set pr.max_open_total=12 config show pr
```

Stdlib Python 3.11+ only; no install step.

## Configuration layers

Later layers win. Tables merge key by key; other values, lists included, replace.

| Layer | Source |
|---|---|
| computed | `paths.root`, `paths.git_dir`, `paths.git_common_dir`, `engine.version` |
| defaults | `engine/harness_policy/defaults.toml` |
| project | `<root>/harness.toml`, or the file named by `HARNESS_CONFIG` |
| local | `harness.local.toml` next to it (keep it untracked) |
| env | `HARNESS_<SECTION>__<KEY>=value`, `__` between levels, e.g. `HARNESS_RULES__COMMIT__ATOMIC=off` |
| flags | `--set section.key=value` |

The root is `$CLAUDE_PROJECT_DIR`, else the git top level, else the working directory. Values in env
and flags are TOML literals (`5`, `true`, `["a"]`) or plain text.

Strings may reference other values, `${git.default_branch}`, or the environment, `${env:HOME}` and
`${env:NAME:-fallback}`. A string that is only a reference keeps the referenced type. `$${` writes a
literal `${`. Unknown references and cycles are errors.

## Sections

`project`, `identity`, `roles`, `git`, `commit`, `layers`, `docs`, `pr`, `gates`, `guards`,
`format`, `paths`, `openspec`, `ci`, `adapters`, `rules`. Keys, types and allowed values are in
`engine/harness_policy/config.schema.json`; defaults with comments in `defaults.toml`.

Each rule has an id `<group>.<name>` and a severity `off`, `warn` or `error` under
`[rules.<group>]`. A project can soften or switch off any rule without a code change.

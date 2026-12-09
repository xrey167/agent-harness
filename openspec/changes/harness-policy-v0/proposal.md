# Proposal

## Why

Coding agents (Claude Code, Codex) and humans share the same checkouts, and the rules for how they work usually live
in prose: agent instructions, contributing guides, skills and per-user memory. Prose advises; it does not refuse.
Typical consequences in projects that run several agents in parallel: heavy whole-workspace jobs started side by side
exhaust memory, pushes go out without a green local check, generated files are edited by hand, spec tasks are ticked
without evidence, commit messages carry vendor attribution instead of the project's own trailers, and agents that are
allowed to merge their own pull requests have no gate that does not rely on hosted CI or on good intent.

`harness-policy` is a project-neutral policy engine that turns those rules into checks every binding calls (agent
tool hooks, git hooks, the project's gate) while every value stays in the project's configuration. Its configuration
core, guards and Claude Code plugin already exist in this repository; this change records the whole engine as
specs, marks what is done with evidence and plans the rest up to the first release `harness-policy/v0.1.0`.

## What Changes

- **Configuration, not code.** The engine (`engine/harness_policy/`, standard-library Python 3.11+) reads every value
  from layers: built-in defaults < the project's `harness.toml` < an untracked `harness.local.toml` <
  `HARNESS_<SECTION>__<KEY>` environment variables < `--set` flags. Values may reference each other (`${…}`); a
  JSON schema validates them; each rule has a severity `off`/`warn`/`error`; `config show` names each value's layer.
- **Pluggable adapters.** `claude`, `codex` and `git` adapters turn tool payloads into neutral events and answer in
  each tool's protocol; adapters are enabled by configuration; unreadable payloads fail closed.
- **Guards as configuration.** `[[guards.bash]]`, `[[guards.edit]]` and `[[format.rules]]` hold patterns, globs,
  messages, suggestions and checked examples; the engine knows no command or path. `bash`, `edit` and `format`
  subcommands answer the same questions outside a hook.
- **Rendered tool files.** `config render` writes the Codex `prefix_rule` file from the same guards; `--check` reports
  drift. Codex `hooks.json` follows once recorded hook payloads pin its format.
- **Generated plugin.** `scripts/build.py` builds `plugins/harness-policy/` and the marketplace from
  `bundles/harness-policy.toml`; a project without `harness.toml` is left alone.
- **Git workflow rules (engine side).** `commit-msg`, `pre-commit` and `pre-push` rules, a check marker bound to a
  tree, PR limits and coordination, and a merge gate with a lock — every trailer, limit, branch, command and
  tracker comes from configuration; vendor attribution is refused by configured patterns.
- **Verified specs.** A generic `verified` OpenSpec schema shipped with the harness (test strategy, verification
  record), evidence on ticks, an archive guard, spec checks in a project's gate and a hygiene report. The schema name a
  project uses is configuration (`openspec.verified_schema`).
- **Release.** A release script tags bundles (`<bundle>/vX.Y.Z`) only when the gate is green; the first tag is
  `harness-policy/v0.1.0`.

## Capabilities

### New Capabilities

- `policy-engine`: configuration layers, references, schema and severities; adapters; fail-closed behaviour; guards
  as configuration with checked examples; `bash`/`edit`/`format` subcommands; `config render`; plugin packaging from
  bundles; projects without configuration; neutrality of every source.
- `policy-git-workflow`: the engine's commit-msg, pre-commit and pre-push rules, the check marker, PR limits and
  coordination, and the merge gate, all driven by configuration.
- `policy-spec-verification`: the shipped `verified` OpenSpec schema, `openspec-verify`, tick evidence, the archive
  guard, spec checks in the gate and the hygiene report.

### Modified Capabilities

(none)

## Impact

- Engine: `engine/harness_policy/` (new rule modules under `checks/`, subcommands, templates), `defaults.toml`,
  `config.schema.json`.
- Sources: `hooks/policy.json`, `bundles/harness-policy.toml`, new `skills/harness-policy/`, `commands/`, the shipped
  OpenSpec schema, `references/decisions/0001-collection-repo-generated-plugins-pinned-adoption.md`.
- Generated: `plugins/harness-policy/`, `.claude-plugin/marketplace.json` (through `scripts/build.py`).
- Tests and evals: `tests/engine/`, `tests/plugins/`, `tests/test_build.py`, new `evals/fixtures/hooks/` and an
  end-to-end test against a bare remote.
- This repository's own gate (`scripts/check.py`, `.pre-commit-config.yaml`, `.github/workflows/check.yml`) and own
  policy (`harness.toml`).
- New: `scripts/release.py` and the tag `harness-policy/v0.1.0`.

## Not in this change (each adopting project's own change)

- Writing the project's `harness.toml` with its values (trailer names, roles, limits, branches, gate commands, guard
  patterns, generated paths, formatter commands, issue tracker).
- Enabling the plugin in the project's `.claude/settings.json` pinned to a release tag, installing the git hooks, and
  wiring `config render` into the project's own sync tooling.
- The project's hosted CI triggers (for example an on-demand workflow with a label and path filters).
- Prose rules in the project's agent instructions and contributing guide, and moving per-user memory rules into them.
- Scoped area rule files of the project and their rendering.
- `Issue:` lines or other backfills on the project's existing OpenSpec changes; the project choosing
  `openspec.verified_schema` as its default for new changes.
- Server-side repository settings (branch rulesets, delete-on-merge) and dedicated agent accounts or co-author
  addresses.
- Live checks in the project's repository (real pull requests merged through the gate from each agent tool, a direct
  push refused by the host, CI usage before and after).

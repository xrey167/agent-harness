# Tasks

## 1. Prerequisites

- [x] 1.1 Record one Claude Code and one Codex PreToolUse/PostToolUse payload each for a shell call and an edit (Edit/Write, apply_patch) under `evals/fixtures/hooks/`, scrubbed of paths and names; replay them in `tests/engine/test_payloads.py`; pin the Codex adapter fields (verified 2026-12-09: Claude Code 2.1.340 and codex-cli 0.169.0 recorded in a scratch repo, 8 payloads in `evals/fixtures/hooks/{claude-code,codex}/`; tests/engine/test_payloads.py 19 passed, 5 of them fail without the adapter fix: Codex sends the apply_patch text in `tool_input.command`, which the provisional adapter refused)
- [x] 1.2 Commit ADR-0001 at `references/decisions/0001-collection-repo-generated-plugins-pinned-adoption.md` (verified 2026-12-09: merged in PR #3)

## 2. Configuration and engine

- [x] 2.0 Configuration core: layered loader (computed, defaults, `harness.toml`, `harness.local.toml`, `HARNESS_*` env, `--set` flags), `${…}` references, `config.schema.json`, `config show`/`get`/`check`, rule severity switch, second project profile (verified 2026-12-09: tests/engine/test_config.py incl. test_second_project_profile and test_cli_show_get_check)
- [x] 2.1 Engine skeleton and adapter registry (`claude`, `codex`, `git`, enabled by configuration): normalisation, output protocols, fail closed on unknown payloads (verified 2026-12-09: tests/engine/test_engine.py; Codex fields provisional until 1.1)
- [x] 2.2 Guards as configuration (`guards.bash`, `guards.edit`, `format.rules`) with examples; rules registered by id (verified 2026-12-09: tests/engine/test_guards.py, `config check` runs guard examples)
- [x] 2.3 `bash` subcommand with exit codes 0/1/2/3 (verified 2026-12-09: tests/engine/test_direct.py::test_bash, test_bash_warning_exits_zero_on_stderr)
- [x] 2.4 `edit` subcommand: generated and pinned paths with generator or reason (verified 2026-12-09: tests/engine/test_direct.py::test_edit, tests/engine/test_guards.py edit cases)
- [x] 2.5 `format` subcommand and post-edit formatting with exclusions and failure report (verified 2026-12-09: tests/engine/test_direct.py runs real ruff incl. parse failure; tests/engine/test_guards.py::test_post_edit_runs_the_formatter_and_reports_failure)
- [x] 2.6 `config render` for Codex `prefix_rule` with `--check` and example verification (verified 2026-12-09: tests/engine/test_render.py incl. test_write_then_drift and test_codex_accepts_the_rendered_rules)
- [x] 2.7 `config render` for Codex `hooks.json` from the recorded payloads (needs 1.1); tests (verified 2026-12-09: render target `codex_hooks` → `.codex/hooks.json`, command `render.codex_hook_command`; tests/engine/test_render.py::test_codex_hooks_send_the_recorded_tools_to_the_engine matches the matchers against the tool names in `evals/fixtures/hooks/codex/`, and ::test_codex_hook_command_is_configurable; not yet loaded by a live Codex)
- [x] 2.8 Claude Code plugin packaging generated from `bundles/harness-policy.toml` (manifest, `hooks/hooks.json` with `${CLAUDE_PLUGIN_ROOT}`, `bin/harness-policy`, README, marketplace entry); project without `harness.toml` left alone (verified 2026-12-09: tests/plugins/test_harness_policy.py, tests/test_build.py, `claude plugin validate` in scripts/check.py)
- [x] 2.9 Python 3.11 compatibility (verified 2026-12-09: scripts/check.py "python 3.11 syntax" step, .github/workflows/check.yml installs 3.11)
- [ ] 2.10 Knowledge skill `skills/harness-policy/` (trigger description, lean body, details in `references/`, values only via `config show`) and commands `pr-status`, `pr-merge`, `config`, `verify` added to the bundle; skill review; structure tests

## 3. Build, gate and own policy

- [x] 3.1 `scripts/build.py` builds `plugins/` and the marketplace from `bundles/`; `--check` reports drift (verified 2026-12-09: tests/test_build.py)
- [x] 3.2 `scripts/check.py` gate (build current, ruff, pyright, 3.11 syntax, own policy config, pytest, neutrality and secret scan, plugin validation, mod tests; `--fast` without Claude Code) (verified 2026-12-09: `uv run python scripts/check.py --fast` green)
- [x] 3.3 Own policy `harness.toml`, `.pre-commit-config.yaml` (pre-commit, commit-msg, pre-push) and CI `.github/workflows/check.yml` (verified 2026-12-09: `harness-policy config check` in scripts/check.py; check.yml runs `scripts/check.py --fast`)

## 4. Git workflow rules

- [x] 4.1 Check marker written after a green `gates.check`/`gates.check_changed` (`harness-policy gate run`); `pre-push` rule using it, running `gates.check_changed` under `gates.heavy_guard` when missing; tests in `tests/engine/test_push.py` (verified 2026-12-09: `uv run pytest tests/engine/test_push.py`, 15 passed: marker bound to SHA and tree, new commit and changed tracked file void it, push with marker skips the check, push without runs it, failing check refused naming the command, other branch and dirty tree refused, deletions pass, worktrees keep their own marker, heavy_guard wrapping, CLI `gate run`/`gate status`)
- [x] 4.2 `commit-msg` rules: subject/type/scope, required trailers and `none` reasons, forbidden attribution, agent trailer and co-author line for agent sessions, `Refs:` against the issue cache, override trailer; tests in `tests/engine/test_commit.py` (verified 2026-12-09: `uv run pytest tests/engine/test_commit.py`, 19 passed; the last 15 non-merge commits of main replayed through `hook git commit-msg`, 14 pass, 1 refused for a 78-character subject)
- [x] 4.3 `pre-commit` content rules: tests with code, changelog for configured types, code map for structural paths, debug leftovers per glob, one OpenSpec change per commit, layer-span warning; tests (verified 2026-12-09: `uv run pytest tests/engine/test_content.py`, 14 passed, incl. a real `git commit -a` through installed hooks; tests and changelog need the commit type and run at commit-msg on the staged index, the code map is a commit warning and a merge-gate refusal per PR)
- [x] 4.4 `pr-status` and the issue cache (`project.issue_tracker`, first `github`); PR limits and role label in the PR-creation guard; stale report; tests with a recorded fake `gh` in `tests/engine/test_pr.py` (verified 2026-12-09: `uv run pytest tests/engine/test_pr.py`, 10 passed against `tests/engine/fixtures/fake-gh/gh`; the role label is required by a warning naming it, since a pre-tool hook cannot rewrite the command)
- [x] 4.5 `pr-merge <n>`: lock, rebase/marker/conflict/draft/owner/policy/verify checks, configured merge method, branch delete, child retarget with re-read, clean worktree removal, issue comment; tests in `tests/engine/test_merge.py` (verified 2026-12-09: `uv run pytest tests/engine/test_merge.py`, 11 passed against a bare remote and the fake `gh`, incl. a second run waiting on the lock; the OpenSpec verification of touched changes joins the gate with 5.2 `openspec-verify`)
- [x] 4.6 End-to-end run against a bare remote (`tests/e2e/test_git_workflow.py`): throwaway clone, agent env vars, commit, push, every hook in order (verified 2026-12-09: `uv run pytest tests/e2e`, 1 passed: pre-commit refuses a debug leftover, commit-msg refuses a missing agent trailer and changelog, pre-push runs the check once and skips it for a checked head, `pr-merge` merges at the pushed SHA)

## 5. Spec verification

- [x] 5.1 Shipped `verified` OpenSpec schema (design test strategy, tasks with test/docs/changelog/code-map tasks, `verification` artifact) and its installation under `openspec.verified_schema`; validate with fixture changes (verified 2026-12-09: `engine/harness_policy/openspec_schemas/verified/`, installed by `config render` as `<openspec.dir>/schemas/<verified_schema>/` with the project's values; tests/engine/test_openspec_schema.py 6 passed, incl. OpenSpec 2.2.0 `schema validate` and a fixture change getting five artifacts)
- [ ] 5.2 `openspec-verify <change>` subcommand (`--run` through `gates.heavy_guard`); tests with fixture changes
- [ ] 5.3 Tick guard (evidence pattern, live markers, earlier ticks untouched) and archive guard; tests
- [ ] 5.4 `openspec validate --strict` and verify for touched changes as a gate step a project calls from `gates.check`; default-schema changes warn; tests
- [ ] 5.5 `hygiene` subcommand with cached report and session-start one-liner; tests without network

## 6. Release

- [x] 6.1 `scripts/release.py`: tags `<bundle>/vX.Y.Z` only on a green full gate and matching versions; changelog entry; tests (verified 2026-12-09: PR #3, `tests/test_release.py`, install test into a fresh Python 3.11 environment run by hand; the changelog entry follows with 7.2)
- [ ] 6.2 First tag `harness-policy/v0.1.0` and installation from it checked in a throwaway project (plugin from the marketplace `ref`, engine via `uv tool install`)
- [ ] 6.3 Later, separate change: `harness-mcp` server exposing the engine over MCP

## 7. Documentation

- [ ] 7.1 `docs/harness-policy.md`: git workflow rules, merge gate, PR limits, overrides, verified schema, re-trusting Codex hooks
- [ ] 7.2 `CHANGELOG.md` entries for the engine and the first release

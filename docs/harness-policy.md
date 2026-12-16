# harness-policy

A project-neutral policy engine for agent harnesses (Claude Code, Codex, git hooks). It holds no
project values: every name, limit, path, command, pattern and rule severity comes from
configuration. A repository brings its own `harness.toml`.

Status: configuration core and engine skeleton (spec tasks 2.0, 2.1). The rules themselves (guards,
commit, push and merge checks) follow.

## Use

```sh
harness-policy config show [KEY]     # every value and its layer
harness-policy config show --json pr
harness-policy config get gates.merge_lock
harness-policy config check           # exit 1 names every bad key
harness-policy --set pr.max_open_total=12 config show pr
harness-policy bash "bunx vitest run"   # would the guards let it through?
harness-policy edit uv.lock src/a.py     # may an agent edit these files?
harness-policy format src/a.py           # run the configured formatters
```

`bash`, `edit` and `format` exit 0 when allowed (a warning goes to stderr), 1 when refused, 3 when
the user must approve, 2 on a usage error or invalid configuration. Relative paths count from the
current directory.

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

## Hooks and adapters

```sh
harness-policy hook claude            # Claude Code hook JSON on stdin (PreToolUse, PostToolUse, SessionStart)
harness-policy hook codex             # Codex hook JSON on stdin
harness-policy hook git commit-msg .git/COMMIT_EDITMSG
harness-policy hook git pre-push origin <url> < ref-lines
```

An adapter turns a tool's payload into a tool-neutral event (`bash`, `edit`, `post-edit`,
`session-start`, `commit-msg`, `pre-commit`, `pre-push`), the rules return verdicts (`allow`, `warn`,
`ask`, `deny`), and the adapter answers in the tool's protocol:

| Adapter | Refusal | Ask | Warning | Allowed |
|---|---|---|---|---|
| `claude` | `permissionDecision: deny` (PostToolUse: `decision: block`) | `permissionDecision: ask` | `systemMessage` | no output, so the user's own permission rules still apply |
| `codex` | exit 2, reason on stderr | refused (no ask in Codex hooks) | stderr, exit 0 | exit 0 |
| `git` | exit 1, reason on stderr | refused | stderr, exit 0 | exit 0 |

Fail closed: an unreadable payload is refused (rule `engine.payload`), a failing rule or engine
refuses, an invalid configuration holds the call (`ask`; refused where there is no ask). An adapter
missing from `adapters.enabled` does nothing. The payload fields are pinned by recorded
sessions in `evals/fixtures/hooks/` (Claude Code 2.1.340, codex-cli 0.169.0), replayed by
`tests/engine/test_payloads.py`; Codex sends `apply_patch` with the patch text in `tool_input.command`.

Adding a tool: a module in `engine/harness_policy/adapters/` with `@register`, listed in
`adapters.enabled`. Adding a rule: a function in `engine/harness_policy/checks/` decorated with
`@rule("<group>.<name>", kinds=[...])` and its default severity in `defaults.toml`.

## Guards

Every guard is configuration; the engine knows no command, path or tool.

- `[[guards.bash]]`: `id`, `pattern` (a regular expression searched in the command with whitespace
  collapsed), `decision` (`deny`/`ask`), `message`, optional `suggest`, and `rule`, the rule id whose
  severity applies (`bash.heavy`, `bash.tmpfs`, `bash.no_verify`, `bash.force_push`,
  `bash.direct_merge`, default `bash.custom`). `examples.match` / `examples.no_match` are checked
  by `harness-policy config check`, so a pattern cannot drift from its intent. A pattern may use
  `${…}` references, for example `${git.default_branch}` (inserted as is, not escaped).
- `[[guards.edit]]`: `glob` and `generator` or `reason`. Edits by the agent to a matching file are
  refused with the generator to run instead. Commits of regenerated files stay allowed.
- `[[format.rules]]`: `glob`, `command` with `{file}`, optional `exclude`. Runs after each edit;
  a failing formatter is reported (rule `format.on_edit`, `warn` by default).

Globs: `*` within one path part, `**` across parts, `?`, `{a,b}`; a glob without `/` matches the file
name at any depth. Turning one rule down: `HARNESS_RULES__BASH__HEAVY=warn` or `[rules.bash] heavy = "off"`.

## Commit messages

`harness-policy hook git commit-msg <file>` checks the message git is about to record:

- `commit.subject`: `type(scope): subject` with a type from `commit.types`, a scope from
  `commit.scopes` when that list is set, at most `commit.subject_max` characters, no trailing period.
  Subjects git writes itself (`Merge `, `Revert "`, `fixup! `, `squash! `, `amend! `) are skipped.
- `commit.trailers`: every trailer in `commit.required_trailers`; `none` only as `none (reason)` and
  only for the types in `commit.none_allowed_for`.
- `commit.vendor_attribution`: no line matching `identity.forbidden_attribution`.
- `commit.agent_identity`: in an agent session (`identity.agent_env`, `identity.role_env`) the
  `identity.agent_trailer` names a known role (`roles.source` globs plus `roles.extra`), and the
  co-author line is present when `identity.coauthor_name`/`coauthor_email` are set.
- `commit.refs`: `#N`, `owner/repo#N` or `openspec/changes/<id>[#task]`. A change must exist; an issue
  must be in the issue cache (`gates.issue_cache`) when there is one (form only without it).

The content of the staged change (`git diff --cached` in the index git hands the hook, so `git commit -a`
is covered; an amend is checked for what it adds):

- `commit.tests` (commit-msg): a commit of a `commit.test_types` type that changes a path in
  `commit.code_globs` must also change a path in `commit.test_globs`, or name an existing test file in
  its `commit.test_trailer` trailer. Empty `code_globs` turns it off.
- `commit.changelog` (commit-msg): a commit of a `docs.changelog_types` type changes `docs.changelog`;
  a project without that file is not asked for one.
- `commit.codemap` (pre-commit, a warning): a path matching `docs.structural_globs` was added, moved or
  removed and `docs.codemap` is not in the commit. The merge gate refuses a PR without it.
- `commit.debug_leftovers` (pre-commit): an added line matching a pattern of `commit.debug_patterns`
  (glob → regular expressions) outside the test globs, named as `file:line`.
- `commit.atomic` (pre-commit, a warning by default): the commit touches more than one directory under
  `<openspec.dir>/changes/` (an archived change counts as itself). Set it to `error` to refuse.
- `commit.layer_span` (pre-commit, a warning): the commit touches more layers (`layers.globs`) than
  `layers.warn_span_over`.

`HARNESS_OVERRIDE=<reason> git commit …` lets a refused message through and appends
`Policy-Override: <reason>` to it, so the override stays in history; an empty reason is refused.

## Check marker and push gate

`harness-policy gate run` runs `gates.check_changed` (`--full`: `gates.check`) at the project root,
wrapped in `gates.heavy_guard` (with `{command}` in it the command goes there, otherwise it is
appended). A green run on a head with no changed tracked file writes `<git-dir>/${gates.marker_name}`
with the head SHA, its tree, the base it was checked on (merge base with the default branch), the
command and the time. `harness-policy gate status` says whether the
marker counts: only for that SHA while no tracked file differs. Worktrees have their own git dir and
so their own marker.

`harness-policy hook git pre-push` (rule `push.check_marker`) lets a push through when the pushed SHA
has a counting marker. Without one, it runs the check once and pushes only when it passes. A pushed
branch other than the checked-out head, or changed tracked files, are refused with what to do. With
no check configured the rule does nothing.

## Pull requests

The tracker is `project.issue_tracker` (`github`, through `gh api` REST calls; `none` turns it off).
Hooks never fetch from it.

`harness-policy pr-status [--json]` lists the open PRs with role (from the `pr.role_label` label),
base, age, idle time, conflicts and marker state (`green` when a worktree here has the PR's head with
a counting marker). PRs idle for more than `pr.stale_days` are marked stale (rule `pr.stale`). It
refreshes the issue cache (`gates.issue_cache`) that `commit.refs` reads. Exit 1 when a PR is stale or
has conflicts, 2 when the tracker cannot be read.

Rule `pr.limits` (bash): in an agent session, a command matching `pr.create_patterns` is refused when
the repository has `pr.max_open_total` open PRs or the session's role (`identity.role_env`) has
`pr.max_open_per_role`, listing that role's PRs. Without the role label in the command it goes
through with a warning naming the label. When the tracker cannot be read, the call needs approval.

## Merge gate

`harness-policy pr-merge <n> [--dry-run]` merges one PR, one at a time: it holds `gates.merge_lock`
(a second run waits, then checks against the default branch as it is by then). It fetches and
refuses, naming every failure:

- a draft, conflicts, a base other than `git.default_branch`, a head not rebased on it;
- no counting check marker for the head in a worktree here (`harness-policy gate run` there);
- commits whose agent trailer names another role than the session's (`identity.role_env`);
- commit messages that break `commit.subject`, `commit.trailers`, `commit.vendor_attribution` or
  `commit.refs`;
- forbidden attribution in the PR description;
- structural paths added, moved or removed without a change to `docs.codemap` in the PR.

When the only refusal is a head not rebased on the default branch and `gates.check_delta` is set,
the gate brings the head up to date itself instead of asking for a whole new check:

1. In the worktree that holds the green head it rebases onto the default branch.
2. It runs `gates.check_delta` (wrapped in `gates.heavy_guard`; the files at `{paths}`, otherwise
   appended) for the files the default branch changed since the checked base, and writes a marker
   for the rebased head with `base` and `rebased_from`. No such files: nothing runs.
3. It pushes the rebased head with `--force-with-lease` on the checked head and checks again. When
   the default branch moved meanwhile, it repeats, at most `gates.rebase_attempts` times (default 3).

It refuses instead, with the worktree and the remote branch back on the checked head, when the PR has
merge commits, when the default branch changed a file the PR changes (that merged file was never
checked), when the rebase does not apply, when the rebased tree differs in other files than the
default branch's, when the re-check fails or when the push is refused. `--dry-run` names the rebase
it would make without making it. For example, with a changed-files check that takes paths:

```toml
[gates]
check_delta = "just check-changed-paths {paths}"
```

It merges with `git.merge_method` at exactly the checked head. Then it retargets PRs based on the merged
branch to the default branch and reads them back, deletes the branch (`git.delete_branch_on_merge`),
removes the branch's worktree when it is clean (a dirty one is kept and reported), and comments on the
issues the description closes or refers to (`Closes #N`, `Refs: #N`). Exit 0 merged, 1 refused, 2 the
tracker or git failed.

## Rendered tool files

`harness-policy config render` writes the files of the enabled adapters from the same
configuration; `--check` writes nothing and exits 1 when one has drifted. `tools/harness/sync-codex.py`
(and its `--check`) runs it after the Codex copy.

| Adapter | File (`[render]`) | Content |
|---|---|---|
| codex | `codex_rules` | one `prefix_rule` per `codex_prefixes` item of a bash guard whose rule is `error` (deny → `forbidden`, ask → `prompt`), with the guard's examples as `match`/`not_match` |
| codex | `codex_hooks` | `.codex/hooks.json`: PreToolUse for `Bash`, `apply_patch` and the older shell tool names, PostToolUse for `apply_patch`, SessionStart; each runs `codex_hook_command` (default `harness-policy hook codex`, so the engine must be on Codex's PATH). The notice that the file is generated is its `description`. Codex loads project hooks only in a trusted project, and asks to trust them again when the file changes |
| (any) | `openspec.verified_schema` | the shipped `verified` OpenSpec schema (design D9) under `<openspec.dir>/schemas/<name>/`: proposal with the issue line, design with `## Test strategy` (and `## Diagrams` with `openspec.diagrams = true`), tasks with evidence, changelog and code-map tasks, and a final `verification.md` mapping each scenario to a test with a dated result; the project's values (issue line, evidence pattern, live markers, changelog, code map, gate) are filled in. Set `schema: <name>` in `openspec/config.yaml` to make it the default for new changes |

A token prefix is coarser than a regular expression, so a guard opts in with
`codex_prefixes = [["git", "push", ["--force", "-f"]]]` (a list element is a set of alternatives).
`config check` refuses a prefix that hits one of the guard's `no_match` examples; when `codex` is
installed, `config render` lets `codex execpolicy` load the file and run its examples too.
Claude Code needs no rendered file: the plugin's own hooks call the engine.

## Installation as a Claude Code plugin

From the `agent-harness` marketplace:

```
/plugin marketplace add xrey167/agent-harness
/plugin install harness-policy@agent-harness
```

A project enables it for everyone in its committed `.claude/settings.json`, pinned to a release tag:

```json
{
  "extraKnownMarketplaces": {
    "agent-harness": { "source": { "source": "github", "repo": "xrey167/agent-harness", "ref": "harness-policy/v0.3.0" } }
  },
  "enabledPlugins": { "harness-policy@agent-harness": true }
}
```

The plugin's hooks call `bin/harness-policy hook claude` before every Bash call and edit, after
every edit (formatting) and at session start. A project without `harness.toml` is left alone.
Git hooks and `config render` need the engine outside Claude Code too:
`uv tool install "git+https://github.com/xrey167/agent-harness@harness-policy/v0.3.0#subdirectory=engine"`.
While developing the engine: `python3 scripts/build.py`, then `claude --plugin-dir plugins/harness-policy`.

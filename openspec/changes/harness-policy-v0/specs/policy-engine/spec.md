## ADDED Requirements

### Requirement: Layered configuration

The engine SHALL resolve every value from layers, later winning: computed values, built-in defaults, the project's
`harness.toml` (or the file named by `HARNESS_CONFIG`), an untracked `harness.local.toml`, `HARNESS_<SECTION>__<KEY>`
environment variables and `--set` flags. Tables SHALL merge key by key; other values SHALL replace.

#### Scenario: Limit raised by environment

- **WHEN** `harness.toml` sets `pr.max_open_per_role` to 3 and the environment sets `HARNESS_PR__MAX_OPEN_PER_ROLE=5`
- **THEN** the effective value is 5 and `config show pr.max_open_per_role` names the environment as its layer

#### Scenario: List replaced, table merged

- **WHEN** the local file sets one key of a table and a list that the project file also sets
- **THEN** the other keys of the table keep their project values and the list is the local one

### Requirement: References between values

Configuration strings SHALL be able to reference other values (`${section.key}`) and the environment
(`${env:NAME}`, `${env:NAME:-fallback}`); a string that is only a reference SHALL keep the referenced type, `$${`
SHALL write a literal `${`, and unknown references and cycles MUST be reported as configuration errors.

#### Scenario: Reference cycle

- **WHEN** two values reference each other
- **THEN** `config check` exits non-zero and names both keys

#### Scenario: Typed reference

- **WHEN** a value is exactly `${pr.max_open_total}` and that value is an integer
- **THEN** the resolved value is the same integer, not text

### Requirement: Validated configuration

The engine SHALL validate the resolved configuration against its JSON schema and SHALL name every unknown key, wrong
type or disallowed value; `config check` SHALL exit non-zero on any error so a project can run it in its gate.

#### Scenario: Unknown key

- **WHEN** `harness.toml` contains a key the schema does not know
- **THEN** `config check` fails and names the key and its file

### Requirement: Per-rule severities

Every rule SHALL have an id `<group>.<name>` and a default severity `off`, `warn` or `error`, and a project SHALL be
able to change it at any configuration layer; a rule set to `off` MUST neither refuse nor warn.

#### Scenario: Rule softened

- **WHEN** `[rules.bash] heavy = "warn"` is configured and a command matches a guard of that rule
- **THEN** the command is allowed and the guard's message is shown as a warning

#### Scenario: Rule switched off

- **WHEN** a rule's severity is `off`
- **THEN** a matching call is allowed silently and `config show rules` lists the rule as off

### Requirement: Values are explained

`config show [KEY]` SHALL print each effective value with the layer it came from, `config show --json` SHALL print it
as JSON, and `config get KEY` SHALL print one value for scripts.

#### Scenario: Value from a flag

- **WHEN** `harness-policy --set pr.max_open_total=12 config show pr` runs
- **THEN** `max_open_total` shows 12 with the layer `flags`

### Requirement: Pluggable adapters

Each agent tool or hook system SHALL be an adapter registered by name that turns its payload into a neutral event and
answers the verdict in its own protocol; only adapters listed in `adapters.enabled` SHALL act, and adding a tool
MUST NOT require a change to rules or the engine core.

#### Scenario: Adapter disabled

- **WHEN** the `codex` adapter is not in `adapters.enabled`
- **THEN** a Codex hook call does nothing and `config render` writes no Codex files

#### Scenario: Same verdict in two tools

- **WHEN** a Claude Code payload and a Codex payload carry the same refused shell command
- **THEN** both are refused with the same message and suggestion, each in its tool's protocol

### Requirement: Tool protocols

The `claude` adapter SHALL answer a refusal with a deny decision, an approval request with an ask decision, a warning
as a system message and an allowed call with no output; tools without an ask (Codex, git) SHALL refuse instead of
asking.

#### Scenario: Allowed call stays silent

- **WHEN** a Claude Code PreToolUse call is allowed
- **THEN** the engine prints nothing, so the user's own permission rules still apply

#### Scenario: Ask in a tool without ask

- **WHEN** a rule asks for approval in a git hook
- **THEN** the hook refuses with the rule's message

### Requirement: Fail closed

The engine SHALL refuse a payload it cannot read (rule `engine.payload`), SHALL refuse when a rule raises, and SHALL
hold the call (ask, or refuse where there is no ask) when the configuration is invalid.

#### Scenario: Unreadable payload

- **WHEN** a hook payload cannot be parsed into a tool name and input
- **THEN** the call is refused and the reason names the unreadable payload

#### Scenario: Broken rule

- **WHEN** a rule function raises an exception
- **THEN** the call is refused and the reason names the rule

### Requirement: Guards are configuration

Command, edit and format guards SHALL be configuration entries (`[[guards.bash]]`, `[[guards.edit]]`,
`[[format.rules]]`) with patterns or globs, a decision or generator, a message and an optional suggestion; the engine
MUST NOT contain any command, path or tool name of its own.

#### Scenario: Configured command guard

- **WHEN** a project configures a bash guard with rule `bash.heavy` for a whole-workspace test command and an agent runs it
- **THEN** the call is refused with the configured message and suggestion

#### Scenario: Generated file

- **WHEN** an agent edits a file matching an edit guard that names a generator
- **THEN** the edit is refused and the reason names the generator command

#### Scenario: Pattern with a reference

- **WHEN** a guard pattern contains `${git.default_branch}`
- **THEN** it matches the configured default branch of that project

### Requirement: Guard examples are checked

Each bash guard MAY list `examples.match` and `examples.no_match`; `config check` SHALL fail when an example does not
produce its expected result, when a guard names an unknown rule or when two guards share an id.

#### Scenario: Example drifted from pattern

- **WHEN** a guard lists a command under `examples.match` that its pattern does not match
- **THEN** `config check` fails and names the guard and the example

### Requirement: Formatting after edits

After an agent edit the engine SHALL run each matching `[[format.rules]]` command on the edited file, honouring its
excludes, and SHALL report a failing formatter with the severity of `format.on_edit` (warn by default) without
undoing the edit.

#### Scenario: Formatter fails

- **WHEN** the configured formatter cannot parse the edited file
- **THEN** the agent receives a warning that names the file and the formatter output, and the edit stays

### Requirement: Direct subcommands

`harness-policy bash <command>`, `edit <paths…>` and `format <paths…>` SHALL answer the same rules outside a hook and
SHALL exit 0 when allowed (warnings on stderr), 1 when refused, 3 when approval is needed and 2 on a usage error or
invalid configuration; relative paths SHALL count from the working directory.

#### Scenario: Refused command

- **WHEN** `harness-policy bash` is given a command a deny guard matches
- **THEN** it exits 1 and prints the message and suggestion

#### Scenario: Invalid configuration

- **WHEN** the configuration is invalid
- **THEN** each direct subcommand exits 2 and names the bad key

### Requirement: Rendered Codex rules

`config render` SHALL write, for the enabled `codex` adapter, one `prefix_rule` per `codex_prefixes` item of each bash
guard whose rule severity is `error` (deny as forbidden, ask as prompt) with the guard's examples, to the path in
`render.codex_rules`; `config render --check` SHALL write nothing and exit 1 on drift.

#### Scenario: Hand-edited rules file

- **WHEN** the rules file differs from what the configuration renders
- **THEN** `config render --check` exits 1 and names the file

#### Scenario: Prefix too coarse

- **WHEN** a guard's Codex prefix matches one of its `no_match` examples
- **THEN** `config check` fails and names the guard

#### Scenario: Codex installed

- **WHEN** `codex` is on the PATH during `config render`
- **THEN** the rendered file is loaded by `codex execpolicy` and its examples are run

### Requirement: Rendered Codex hooks

`config render` SHALL write the Codex hook file for the enabled `codex` adapter so that shell calls and patches reach
`harness-policy hook codex`, using payload fields pinned by recorded fixtures, and the drift check SHALL cover it.

#### Scenario: Recorded payload replayed

- **WHEN** a recorded Codex PreToolUse payload for a refused command is replayed through the rendered hook
- **THEN** the engine refuses it with the same reason as for Claude Code

### Requirement: Plugin built from a bundle

The Claude Code plugin SHALL be generated from `bundles/harness-policy.toml` by `scripts/build.py` (manifest with the
engine's version, merged hook file, engine, entry point, README), every hook command SHALL resolve through
`${CLAUDE_PLUGIN_ROOT}`, and `build.py --check` SHALL fail when the generated plugin drifts.

#### Scenario: Source changed, plugin not rebuilt

- **WHEN** a file under `engine/harness_policy/` changes and `scripts/build.py` is not run
- **THEN** `scripts/build.py --check` fails and names the generated file

#### Scenario: Plugin version

- **WHEN** the plugin is built
- **THEN** its manifest version equals the engine version

### Requirement: Projects without configuration are left alone

When the project root has no `harness.toml` and `HARNESS_CONFIG` is not set, the plugin's hooks SHALL allow every
call silently, so an installed plugin never acts on an unconfigured repository.

#### Scenario: Plugin enabled in an unconfigured repository

- **WHEN** a session in a repository without `harness.toml` runs a command that a default guard would refuse
- **THEN** the hook prints nothing and the call goes on

### Requirement: Knowledge skill and commands

The plugin SHALL ship a knowledge skill and commands (`pr-status`, `pr-merge`, `config`, `verify`) whose text names no
project values and tells the agent to read them with `harness-policy config show`.

#### Scenario: Skill explains limits

- **WHEN** the skill explains PR limits
- **THEN** it names the configuration keys and the command to read them, not numbers

### Requirement: Neutral sources

No tracked source of the harness SHALL contain names of projects that use it, private addresses, home paths or
credentials; the gate SHALL scan every tracked file against configured patterns and fail on a hit outside its allow
list.

#### Scenario: Project name in a source

- **WHEN** a tracked file contains the name of a project that uses the harness
- **THEN** the neutrality step of `scripts/check.py` fails and names the file and line

#### Scenario: Second profile

- **WHEN** the engine runs with another project's `harness.toml` (other branch, roles, trailer and limits)
- **THEN** every rule applies that project's values without a code change

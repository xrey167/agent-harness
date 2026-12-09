## ADDED Requirements

### Requirement: Shipped verified schema

The harness SHALL ship a generic OpenSpec schema `verified` (proposal, specs, design with a `## Test strategy`
section, tasks with test, documentation, changelog and code-map tasks, and a final `verification.md`) and SHALL
install it in a project under the name configured in `openspec.verified_schema`.

#### Scenario: Schema installed under the project's name

- **WHEN** a project sets `openspec.verified_schema` and installs the schema
- **THEN** `openspec/schemas/<that name>/` holds the schema and `openspec validate` accepts a fixture change using it

#### Scenario: No verified schema configured

- **WHEN** `openspec.verified_schema` is empty
- **THEN** every change is treated as a default-schema change and the verify rules only warn

### Requirement: Verification record

`verification.md` SHALL map every scenario of the change's delta specs to a test (`path::name`), its level, its result
with a date and its evidence; a row MAY be marked live with one of `openspec.live_markers`.

#### Scenario: Scenario without a row

- **WHEN** a delta scenario has no row in `verification.md`
- **THEN** `openspec-verify` fails and names the scenario

#### Scenario: Named test missing

- **WHEN** a row names a test file that does not exist or does not contain the named test
- **THEN** `openspec-verify` fails and names the row

### Requirement: Verify command

`harness-policy openspec-verify <change>` SHALL check the test strategy section, the scenario-to-test mapping, task
evidence and the issue line of a change under the verified schema; `--run` SHALL run the listed tests through
`gates.heavy_guard`.

#### Scenario: Design without test strategy

- **WHEN** a verified-schema change's `design.md` lacks `## Test strategy`
- **THEN** `openspec-verify` fails and names the missing section

#### Scenario: Live row without live evidence

- **WHEN** a row is marked live and has no dated live evidence yet
- **THEN** verification passes for merging and the change is reported as not archivable

### Requirement: Issue line

When `openspec.issue_line` is configured, a verified-schema change's `proposal.md` SHALL start with a line matching it,
and hygiene SHALL report a line that names a pull request instead of an issue.

#### Scenario: Missing issue line

- **WHEN** a verified-schema proposal does not start with the configured issue line
- **THEN** `openspec-verify` fails and shows the expected form

### Requirement: Ticks need evidence

The rule `openspec.tick_evidence` SHALL refuse an agent edit that turns `- [ ]` into `- [x]` unless the line matches
`openspec.evidence_pattern`; a task naming a live marker SHALL also name it in its evidence. Ticks already in the file
SHALL NOT be re-checked.

#### Scenario: Tick without evidence

- **WHEN** an agent ticks a task without evidence matching the configured pattern
- **THEN** the edit is refused and shows the expected evidence form

#### Scenario: Earlier ticks

- **WHEN** an agent edits a `tasks.md` that already contains ticks without evidence
- **THEN** those lines are not checked

### Requirement: Archive guard

The rule `openspec.archive` SHALL refuse archiving a change while a task is open, its verification fails, a live row
lacks live evidence or `openspec` reports that a delta would not apply.

#### Scenario: Open live task

- **WHEN** an agent runs the archive command for a change with an open live or owner task
- **THEN** the call is refused and names the task

### Requirement: Spec checks in the project gate

The engine SHALL offer a gate step that runs `openspec validate --strict` and `openspec-verify` for every change the
branch touches, so a project can call it from its configured gate command (`gates.check`); default-schema changes SHALL
only warn.

#### Scenario: Broken delta in a touched change

- **WHEN** a branch touches a change whose delta modifies a requirement that does not exist
- **THEN** the gate step fails and names the change

#### Scenario: Untouched change

- **WHEN** a change fails verification but the branch does not touch it
- **THEN** the gate step does not fail for it

### Requirement: Hygiene report

`harness-policy hygiene` SHALL report changes without an issue line, issue lines naming pull requests, closed issues
with open non-live tasks, finished but unarchived changes, archive blockers and changes untouched for
`openspec.hygiene_stale_days`, with the severity of `hygiene.report`.

#### Scenario: Finished but not archived

- **WHEN** every task of a change is ticked and it verifies
- **THEN** hygiene lists it as ready to archive

### Requirement: Session start summary

At session start the engine SHALL show a one-line hygiene summary from the cached report without network calls, and
SHALL stay silent when no OpenSpec directory or no rule is configured.

#### Scenario: Session start offline

- **WHEN** a session starts without network access
- **THEN** the summary shows the cached counts and their age

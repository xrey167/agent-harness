## ADDED Requirements

### Requirement: Commit subject

The `commit-msg` rule `commit.subject` SHALL accept only a conventional subject whose type is in `commit.types`, whose
scope is in `commit.scopes` (when configured) and whose length is at most `commit.subject_max`.

#### Scenario: Unknown scope

- **WHEN** a commit subject uses a scope that is not configured
- **THEN** the commit is refused and the message lists the configured scopes

#### Scenario: Subject too long

- **WHEN** the subject is longer than `commit.subject_max`
- **THEN** the commit is refused and names the limit

### Requirement: Required trailers

The rule `commit.trailers` SHALL require the trailers configured for the commit's type in `commit.required_trailers`
(for example `Test:`, `Docs:`, `Refs:`); a value `none` SHALL be accepted only with a reason and only for types in
`commit.none_allowed_for`.

#### Scenario: Feature without a test trailer

- **WHEN** a commit of a type that requires a test trailer has none
- **THEN** the commit is refused and names the missing trailer

#### Scenario: Documentation commit

- **WHEN** a commit of a type listed in `commit.none_allowed_for` carries `Test: none (documentation only)`
- **THEN** the commit is accepted

### Requirement: References resolve offline

The rule `commit.refs` SHALL check issue references against a local issue cache in the git directory and OpenSpec task
references against the change's `tasks.md`, and MUST NOT call the network from a hook; with no `project.issue_tracker`
configured, issue references SHALL only be checked for form.

#### Scenario: Unknown issue

- **WHEN** a reference names an issue that is not in the cache
- **THEN** the commit is refused and names the reference and the command that refreshes the cache

### Requirement: No vendor attribution

The rule `commit.vendor_attribution` SHALL refuse commit messages and PR descriptions that match any pattern in
`identity.forbidden_attribution` (for example vendor co-author lines or "Generated with" lines), for agents and humans
alike.

#### Scenario: Vendor co-author line

- **WHEN** a commit message contains a line matching a configured forbidden attribution pattern
- **THEN** the commit is refused and names the line

### Requirement: Agent identity

A commit from an agent session (detected from the variables in `identity.agent_env` or `HARNESS_AGENT_ROLE`) SHALL
carry the trailer named by `identity.agent_trailer` with a role from `roles.source` or `roles.extra`, and the co-author
line from `identity.coauthor_name`/`coauthor_email` when configured.

#### Scenario: Agent commit without its trailer

- **WHEN** an agent session commits without the configured agent trailer
- **THEN** the commit is refused and shows the expected trailer form

#### Scenario: Unknown role

- **WHEN** the agent trailer names a role that is not in the configured role source
- **THEN** the commit is refused and lists the known roles

#### Scenario: Human commit

- **WHEN** a commit is made outside an agent session
- **THEN** the agent trailer is not required and every other commit rule still applies

### Requirement: Recorded override

`HARNESS_OVERRIDE=<reason>` SHALL turn a refusing commit rule into a pass that records a `Policy-Override: <reason>`
trailer in the message; an override without a reason MUST be refused.

#### Scenario: Override with reason

- **WHEN** a commit that a rule refuses is made with `HARNESS_OVERRIDE` set to a reason
- **THEN** the commit is accepted and its message carries the override trailer with that reason

### Requirement: Changelog and code map duty

A commit whose type is in `docs.changelog_types` SHALL change `docs.changelog`, and a change that adds, moves or
removes a path matching `docs.structural_globs` SHALL change `docs.codemap` in the same commit or, at the merge gate,
in the same PR.

#### Scenario: Fix without changelog entry

- **WHEN** a commit of a changelog type does not touch the configured changelog
- **THEN** the commit is refused and names the file

#### Scenario: New module without code map

- **WHEN** a PR adds a path matching a structural glob and does not change the code map
- **THEN** the merge gate refuses the PR and names the new path

### Requirement: Tests with code

The rule `commit.tests` SHALL refuse a commit of a behaviour-changing type that changes code paths but no test path and
whose test trailer names no existing test.

#### Scenario: Code without test

- **WHEN** a staged change touches code but no test and the test trailer is empty
- **THEN** the commit is refused

### Requirement: Atomic and clean commits

The `pre-commit` rules SHALL refuse staged changes that touch more than one OpenSpec change directory (`commit.atomic`)
or add a line matching `commit.debug_patterns` for its glob (`commit.debug_leftovers`), and SHALL warn when a commit
spans more layers than `layers.warn_span_over`.

#### Scenario: Debug leftover

- **WHEN** the staged diff adds a line matching a configured debug pattern in a non-test file
- **THEN** the commit is refused and names the file and line

#### Scenario: Two changes in one commit

- **WHEN** the staged changes touch two OpenSpec change directories
- **THEN** the commit is refused and names both

#### Scenario: Wide commit

- **WHEN** the staged changes span more configured layers than allowed
- **THEN** the commit goes through with a warning to split it

### Requirement: Check marker bound to the tree

A green run of `gates.check` or `gates.check_changed` through the engine SHALL write `gates.marker_name` in the git
directory with the head SHA, the tree hash and the command; a marker SHALL count only for that SHA with a clean
working tree, and each worktree SHALL keep its own marker.

#### Scenario: New commit after the check

- **WHEN** a commit is made after the marker was written
- **THEN** the marker no longer counts for the new head

#### Scenario: Two worktrees

- **WHEN** a check passes in one worktree
- **THEN** no marker appears in another worktree of the same repository

### Requirement: Push gate

The `pre-push` rule `push.check_marker` SHALL refuse a push whose head has no valid marker; when the marker is missing
it SHALL run `gates.check_changed` through `gates.heavy_guard` and push only when it passes.

#### Scenario: Push without a green check

- **WHEN** a head is pushed whose SHA differs from the marker and the configured check fails
- **THEN** the push is refused and names the check command

#### Scenario: Push after a green check

- **WHEN** the marker matches the pushed head and the tree is clean
- **THEN** the push goes through without running the check again

### Requirement: Direct merges refused

The rule `bash.direct_merge` SHALL refuse agent commands that merge a pull request or merge into a protected branch
outside the merge gate, using the patterns the project configures, and SHALL suggest the merge gate command.

#### Scenario: Direct merge command

- **WHEN** an agent runs a command matched by a configured direct-merge guard
- **THEN** the call is refused and names `harness-policy pr-merge <n>`

### Requirement: Merge gate checks

`harness-policy pr-merge <n>` SHALL merge only when the PR is rebased on `git.default_branch`, not a draft, free of
conflicts, has a valid marker for its head, every commit passes the commit rules, the PR description has no forbidden
attribution and touched OpenSpec changes verify.

#### Scenario: Stale base

- **WHEN** the PR's base is behind the default branch
- **THEN** the gate refuses and asks for a rebase and a new check

#### Scenario: Foreign PR

- **WHEN** an agent runs the gate for a PR whose commits carry another role in the agent trailer
- **THEN** the gate refuses and names the owning role

### Requirement: One merge at a time

The merge gate SHALL hold the lock named by `gates.merge_lock` while it checks and merges, SHALL merge with
`git.merge_method`, and a second gate run SHALL wait and re-check that its PR is still rebased on the new default
branch.

#### Scenario: Concurrent merges

- **WHEN** two sessions run the merge gate at the same time
- **THEN** the second waits for the first and then re-checks its rebase state

### Requirement: Coordination after a merge

After a merge the gate SHALL delete the branch when `git.delete_branch_on_merge` is set, retarget open PRs based on it
to the default branch and confirm by reading them back, remove its clean worktree and comment on the linked issue in
the configured tracker.

#### Scenario: Stacked child

- **WHEN** a merged PR is the base of another open PR
- **THEN** the child's base becomes the default branch and the gate confirms it by reading the PR again

#### Scenario: Dirty worktree

- **WHEN** the merged branch's worktree has uncommitted changes
- **THEN** the worktree is kept and the gate reports it

### Requirement: PR limits

The PR-creation guard SHALL add the label from `pr.role_label` and SHALL refuse a new PR when the agent's role already
has `pr.max_open_per_role` open PRs or the repository has `pr.max_open_total` (for example 3 per role and 8 in total).

#### Scenario: Role at its limit

- **WHEN** an agent role at its configured limit creates a PR
- **THEN** the call is refused and lists the role's open PRs

### Requirement: PR status

`harness-policy pr-status` SHALL list open PRs with role, base, marker state, age and conflicts, report PRs without
movement for `pr.stale_days` (rule `pr.stale`) and refresh the local issue cache.

#### Scenario: Stale PR

- **WHEN** an open PR has not changed for longer than `pr.stale_days`
- **THEN** `pr-status` marks it as stale

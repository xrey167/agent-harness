## ADDED Requirements

### Requirement: Clean rebase at the merge gate

When `gates.check_delta` is set and a PR's head is refused only for not being rebased on `git.default_branch`, the
merge gate SHALL, under `gates.merge_lock`, rebase the PR's worktree onto the default branch, run `gates.check_delta`
for the files the default branch changed since the checked base, write a marker for the rebased head, push it with a
lease on the checked head and check the PR again, at most `gates.rebase_attempts` times.

#### Scenario: Main moved in other files

- **WHEN** a PR's head has a green marker on base X and the default branch moved to Y in files the PR does not touch
- **THEN** the gate rebases onto Y, re-checks only the files changed between X and Y, pushes and merges the rebased
  head with `git.merge_method`

#### Scenario: Main moves during the re-check

- **WHEN** the default branch moves again while `gates.check_delta` runs
- **THEN** the gate rebases and re-checks again for the new files, up to `gates.rebase_attempts` times, then refuses

### Requirement: Unsafe rebases refused

The merge gate SHALL refuse a rebase, leaving the worktree and the remote branch on the checked head, when the PR has
merge commits, when a file the PR changes also changed on the default branch since the checked base, when the rebase
does not apply, when the rebased tree differs from the checked one in other files, or when the re-check fails.

#### Scenario: Main changed a file of the PR

- **WHEN** the default branch changed a file the PR also changes since the checked base
- **THEN** the gate refuses, names the files and asks for a rebase and a new check; nothing is pushed

#### Scenario: Re-check fails

- **WHEN** `gates.check_delta` fails on the rebased head
- **THEN** the gate refuses, the worktree is back on the checked head and the remote branch is unchanged

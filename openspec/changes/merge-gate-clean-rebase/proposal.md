## Why

The merge gate refuses a head that is not a descendant of the default branch. In a busy repository the default branch
moves while a long check runs (a project measured 26 minutes for one suite and a merge into main every 30–60 minutes),
so a PR with a green check is refused, rebased, checked again in full and refused again: the gate does not converge.

## What Changes

- The check marker records the base it was checked on (the merge base with the default branch).
- New `gates.check_delta` (command with `{paths}`) and `gates.rebase_attempts` (default 3). When the only refusal is a
  stale head and `gates.check_delta` is set, `pr-merge` (under `gates.merge_lock`) rebases the PR's worktree onto the
  default branch, runs `gates.check_delta` only for the files the default branch changed since the checked base,
  writes a marker for the rebased head (with `base` and `rebased_from`), pushes it with `--force-with-lease` on the
  checked head and checks again. When the default branch moved again meanwhile, it repeats up to
  `gates.rebase_attempts` times.
- It refuses instead, putting the worktree back on the checked head, when the PR has merge commits, when the default
  branch changed a file the PR changes, when the rebase does not apply, when the rebased tree differs in other files,
  when the re-check fails or when the push is refused.
- Unchanged: a green check on what is merged, no merge with a conflict, `git.merge_method`. Without
  `gates.check_delta` the gate behaves as before.

## Impact

- `engine/harness_policy/gate.py`, `merge.py`, `defaults.toml`, `config.schema.json`; `docs/harness-policy.md`;
  tests in `tests/engine/test_merge.py`.
- Projects opt in by setting `gates.check_delta`, for example a changed-files check that takes explicit paths.

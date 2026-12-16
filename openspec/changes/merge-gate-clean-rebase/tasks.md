## 1. Engine

- [x] 1.1 Marker records `base`; `gate.run_delta` re-checks a rebased head for given paths and writes its marker (verified 2026-12-16: `uv run pytest -q tests/engine/test_merge.py`, 21 passed; `uv run python scripts/check.py` green)
- [x] 1.2 `pr-merge`: clean-rebase path under the merge lock (overlap, merge commits, conflict, extra files, failed
  re-check, refused push each refuse and restore the worktree), repeat up to `gates.rebase_attempts`, dry run names it (verified 2026-12-16: `uv run pytest -q tests/engine/test_merge.py`, 21 passed; `uv run python scripts/check.py` green)
- [x] 1.3 `gates.check_delta` and `gates.rebase_attempts` in defaults and schema (verified 2026-12-16: `scripts/check.py` steps own policy config, pytest green)

## 2. Tests and docs

- [x] 2.1 Tests in `tests/engine/test_merge.py` for every path above, against a bare remote and the fake `gh` (verified 2026-12-16: `uv run pytest -q tests/engine/test_merge.py`, 21 passed; `uv run python scripts/check.py` green)
- [x] 2.2 `docs/harness-policy.md` (check marker, merge gate); generated plugin copy (`scripts/build.py`) (verified 2026-12-16: `scripts/check.py` step build is current, openspec validate ok)

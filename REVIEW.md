# Review guide for agent-harness

<!-- Checked by `harness-scaffold check --strict`. Add a line when a review misses the same thing twice. -->

## Before reading the diff

- Read the linked spec task or decision: review against what the change claims to do.
- The gate (`uv run python scripts/check.py`) ran green on the head under review, and CI is green.

## What to check

1. **Correctness.** Failure paths included: invalid configuration, missing tools, unreadable payloads. The engine
   fails closed: an error must never let a call through silently.
2. **Tests.** New behaviour has a test that fails without the change; tests that run git or subprocesses work in a
   temporary directory and never on this repository.
3. **Neutrality.** No project names, paths or values; examples are marked as examples.
4. **Generated files.** Changes to `plugins/`, the marketplace or packaged templates come with the source change and a
   `scripts/build.py` run, never alone.
5. **Compatibility.** `harness.toml` keys, CLI flags, exit codes and hook output are interfaces of every adopting
   project: a change is additive, or the break is in the changelog and the version.
6. **Python 3.11 and the standard library** in `engine/` and `tools/*/`.

## How to report

- One finding per item: file and line, what goes wrong in which situation, a suggested fix.
- Severity: **blocking**, **should fix**, **nit**; say which findings you verified by running something.
- Do not report what ruff, pyright or the formatter own.

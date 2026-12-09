# Review guide for {{project_name}}

<!--
Scaffolded by harness-scaffold on {{date}}. Used by people and agents reviewing a change (a pull request, a branch or
a working tree). Keep it short and specific to this repository: generic advice every reviewer knows costs context and
gets ignored. Add a line when a review misses the same thing twice.
-->

## Before reading the diff

- Read the linked issue, spec or [DESIGN.md](DESIGN.md) note: review against what the change claims to do.
- Check that the full gate (`{{check}}`) ran green on the head being reviewed; ask for the output, not a summary.

## What to check

1. **Correctness.** Does the code do what the change claims, including failure paths, empty input and concurrency?
2. **Tests.** New behaviour has a test that fails without the change; bug fixes have a regression test. Evidence
   (test names, command output) is named, not described.
3. **Boundaries.** No hand edits to generated files, no secrets or machine paths, no new run-time network access, no
   dependency added without a reason in the description.
4. **Interfaces.** Public APIs, schemas, configuration keys and CLI flags: compatible, or the break is announced.
5. **Documentation.** Changelog for user-visible changes; code map or README when structure moves.
6. TODO(scaffold): checks specific to this repository (layers that must not import each other, migration rules, UI
   tokens, licences)

## How to report

- One finding per item: file and line, what goes wrong in which situation, and a suggested fix.
- Severity: **blocking** (wrong result, data loss, security, broken gate), **should fix** (a bug in an edge case,
  missing test), **nit** (naming, wording). Say which findings you verified by running something.
- Do not report style that the formatter or linter owns, or pre-existing problems the change does not touch (mention
  those separately, once).

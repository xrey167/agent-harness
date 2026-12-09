# {{project_name}}: notes for coding agents

<!--
Scaffolded by harness-scaffold on {{date}}. Read by every coding agent (Claude Code reads it directly or through
CLAUDE.md's @AGENTS.md import). Block HTML comments like this one are stripped before the text reaches the model:
use them for notes to maintainers.

Keep it under 200 lines. Write facts an agent needs in every session and cannot derive from the code: commands,
conventions that differ from tool defaults, boundaries, pitfalls. Make each line checkable ("run X before a push",
not "test your changes"). A procedure with many steps belongs in a skill; a rule for one part of the tree belongs
in .claude/rules/<area>.md with `paths:` or in an AGENTS.md inside that folder.
Replace every TODO(scaffold) line; `harness-scaffold check --strict` fails while one is left.
-->

{{project_summary}}

## Commands

- Full gate before every push: `{{check}}`
- TODO(scaffold): fast checks for one change (lint, types, the tests of one package)
- TODO(scaffold): how to run the application locally, and how to tell it is up

## Conventions

<!-- Only what differs from the language's and tools' defaults. Drop the section if nothing does. -->

- TODO(scaffold): naming, error handling, logging or formatting rules a reviewer would otherwise correct

## Workflow

- Work on a branch; `{{default_branch}}` changes only through a pull request.
- One change per commit, with its tests and documentation in the same commit.
- Push only after the full gate is green on the commit you push.
- Design notes for larger changes: [DESIGN.md](DESIGN.md). Reviews: [REVIEW.md](REVIEW.md).

## Boundaries

<!-- Things an agent must never do here. Back the important ones with a hook or a guard in harness.toml: these
lines guide, a hook enforces. -->

- Do not edit generated files by hand; regenerate them. TODO(scaffold): name the generated paths and their generator
- Do not commit secrets, local configuration or machine paths.

## Where to look

- TODO(scaffold): the entry point of the code map or architecture document, and where tests live

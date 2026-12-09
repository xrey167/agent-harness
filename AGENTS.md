# agent-harness: notes for coding agents

<!-- Checked by `harness-scaffold check --strict` in scripts/check.py. Keep it under 200 lines. -->

Project-neutral building blocks for coding-agent harnesses (policy engine, plugins, mods, instruction templates,
tools), built into installable artefacts and released per bundle. Decisions: `references/decisions/`; specs:
`openspec/`.

## Commands

- Full gate before every push: `uv run python scripts/check.py` (the pre-push hook runs it).
- Fast loop: `uv run pytest -q tests/<area>`, `uv run ruff check .`, `uv run pyright`.
- After changing a source that a plugin or package carries: `python3 scripts/build.py` (`--check` in the gate).
- Release one bundle: `uv run python scripts/release.py <bundle>` (dry run), `--publish` to tag and publish.

## Conventions

- Python 3.11 and the standard library only in `engine/` and `tools/*/`; tooling may use the dev group.
- Nothing project-specific: no project names, private paths or mail addresses (the gate's neutrality scan refuses
  them). Project values belong in each project's `harness.toml`.
- Commits: `type(scope): subject`, body says why; end with `Agent: <role>` for agent commits; no vendor co-author or
  "Generated with" lines.

## Workflow

- Work on a branch; `main` changes only through a pull request with green CI and a green local gate.
- One change per commit, with its tests and documentation.
- A spec change goes through `openspec/changes/<id>/`; tick a task only with evidence (test or command output).

## Boundaries

- Never edit `plugins/**`, `.claude-plugin/marketplace.json` or `tools/*/*/templates/**` by hand: they are generated
  by `scripts/build.py` from `engine/`, `hooks/`, `bundles/` and `instructions/templates/`.
- Never move or delete a release tag; bump the version instead.
- Tests must not inherit `GIT_*` variables (`tests/conftest.py` clears them): a hook's `GIT_DIR` once turned this
  repository bare.

## Where to look

- Layout and install: [README.md](README.md). Engine documentation: [docs/harness-policy.md](docs/harness-policy.md).
- Instruction templates and their rules: [instructions/README.md](instructions/README.md).
- Reviews: [REVIEW.md](REVIEW.md).

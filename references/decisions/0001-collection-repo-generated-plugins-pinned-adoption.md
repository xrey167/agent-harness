# ADR-0001: Harness building blocks in one collection repo, built into plugins, adopted at a pinned version

**Status:** Accepted (option A)
**Date:** 2026-12-09
**Deciders:** repository owner

## Context

The harness policy (engine, guards, hooks, Codex rule renderer, Claude Code plugin) grew inside one
project but is project-neutral by design. Four forces move it out:

- **Versioning.** A plugin loaded from a project's default branch has no pin and no rollback: a
  broken engine commit reaches every session at once.
- **Reuse.** Other repositories should get the same mechanism with their own `harness.toml`.
- **Cost.** Every engine change paid for the host project's full gate.
- **More block kinds.** Skills, agents, workflows, MCP servers and `.mcpb` extensions, functions,
  instructions and evals follow and need one structure.

Constraints: Claude Code copies only the plugin folder on install (no references outside it); git
hooks and `config render` run without Claude Code; no network at run time.

## Decision

1. This repository is the source of every project-neutral building block, one source folder per
   kind (`engine/`, `hooks/`, `skills/`, `agents/`, `workflows/`, `mcp/`, `functions/`,
   `instructions/`, `evals/`, `references/`, `mods/`).
2. Installable artefacts are **generated** from `bundles/*.toml` by `scripts/build.py`
   (`plugins/`, the marketplace, later `codex/` and `mcp/*/dist/`) and committed so the
   marketplace can install them; `build.py --check` fails on drift.
3. A release is one tag per bundle, `<bundle>/vX.Y.Z`, cut by `scripts/release.py` only after the
   whole gate and an install test.
4. Projects adopt at a pinned version: the marketplace entry in `.claude/settings.json` names the
   tag as `ref`; the engine for git hooks comes from
   `uv tool install "git+https://github.com/xrey167/agent-harness@<tag>#subdirectory=engine"`; a
   `harness.lock` records the version and the project's gate fails when they disagree.
5. Specs split: the generic capabilities live in this repository's `openspec/`; each project keeps
   an adoption change with its values, wiring and rollout.

## Options considered

| Option | Complexity | Cost per engine change | Reuse | Verdict |
|---|---|---|---|---|
| A. Collection repo, generated plugins, pinned adoption | medium (build + release, once) | small gate here, pin bump there | high | **chosen** |
| B. Keep the plugin inside the host project | low | host project's full gate | none | no pin, no rollback |
| C. One repo per plugin or server | high (N repos, N releases) | small | medium | shared sources (functions, references, evals) break apart |
| D. Collection repo without a build | low at first | small | high | hand-kept copies drift; symlinks do not survive install |

## Consequences

- Easier: engine work without the host project's gate; rollback by pinning the previous tag;
  reuse in other repositories; free CI on a public repository; clear ownership (this repository
  owns the mechanism, a project owns its values).
- Harder: an engine change a project needs takes two steps (release here, pin bump there); spec
  work spans two linked changes; build and release scripts need upkeep.
- Revisit: whether generated plugins stay committed; signing of releases and `.mcpb` bundles;
  compatibility promises for `harness.toml` keys once more than one or two projects adopt.

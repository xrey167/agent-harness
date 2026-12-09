# harness-scaffold

Scaffolds the instruction files every coding agent reads, and checks them.

```sh
uv tool install "git+https://github.com/xrey167/agent-harness@harness-scaffold/v0.1.0#subdirectory=tools/harness-scaffold"
harness-scaffold init                      # AGENTS.md, CLAUDE.md (@AGENTS.md), DESIGN.md, REVIEW.md; never overwrites
harness-scaffold design "Rate limits"      # docs/design/<date>-rate-limits.md from the design template
harness-scaffold rule api --paths "src/api/**/*.ts"   # .claude/rules/api.md, loaded only for matching files
harness-scaffold check [--strict]          # size, placeholders, @imports, CLAUDE.md→AGENTS.md, rule frontmatter
```

Values come from `harness.toml` (`project.name`, `gates.check`), git (default branch) and `--set key=value`.
Templates: [`instructions/templates/`](../../instructions/templates/) (the source; copied into the package by
`scripts/build.py`). Guidance: [`instructions/README.md`](../../instructions/README.md).

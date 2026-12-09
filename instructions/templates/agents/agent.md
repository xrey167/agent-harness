---
name: {{name}}
description: {{description}}
{{fields}}---

<!--
Scaffolded by harness-scaffold on {{date}}. A subagent definition: the frontmatter configures it, the body is its
system prompt. Fields (camelCase; unknown ones are ignored silently, so typos fail quietly):
  tools / disallowedTools  list or comma-separated; omitted = inherits all tools
  model                    sonnet | opus | haiku | fable | inherit | a full model ID
  permissionMode           default | acceptEdits | auto | dontAsk | bypassPermissions | plan | manual
  memory                   user | project | local  (persistent memory: MEMORY.md loaded into the prompt)
  skills, mcpServers, hooks, maxTurns, background, effort, isolation: worktree, color, omitClaudeMd
The description decides when Claude delegates: say what the agent does and when to use it.
-->

You are the {{name}} agent. TODO(scaffold): its job in one sentence.

## Inputs

- TODO(scaffold): what the caller passes (goal, paths, issue)

## Steps

1. TODO(scaffold): the procedure, in the order it runs

## Output

- TODO(scaffold): what it hands back and where (a file path or a short report), and what counts as done
{{memory_section}}

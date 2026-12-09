import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Snapshot, Tree } from '../types'

// Everything shown comes from the repository: worktrees from git, values from each tree's
// `harness-policy config show --json`, PR counts from gh. The mod holds no project values.
const PANE = 'harness'
// The engine inside the tree (a checkout of the policy itself), else `harness-policy` on PATH
// (installed plugin or `uv tool install`).
const ENGINE = 'plugins/harness-policy/bin/harness-policy'
const CONFIG = 'harness.toml'
// Processes counted as running checks (pgrep -f pattern).
const CHECK_PATTERN = 'check_changed.py|heavy-guard.sh|just check'
const REFRESH_MS = 120_000

const snapshot = atom({ plugin: 'harness-pane', key: 'snapshot' } as const, null, { shape: 'snapshot-1' })
const isBusy = atom({ plugin: 'harness-pane', key: 'isBusy' } as const, false)

type $ = EngineInterface

function parseWorktrees(porcelain: string): { path: string; branch: string }[] {
  const out: { path: string; branch: string }[] = []
  for (const block of porcelain.split('\n\n')) {
    const path = /^worktree (.+)$/m.exec(block)?.[1]
    if (!path) continue
    const branch = /^branch refs\/heads\/(.+)$/m.exec(block)?.[1] ?? (/^detached$/m.test(block) ? '(detached)' : '')
    out.push({ path, branch })
  }
  return out
}

async function readTree($: $, path: string, branch: string): Promise<Tree | null> {
  const hasConfig = await $.fs.exists(`${path}/${CONFIG}`)
  if (!hasConfig) return null
  const inTree = await $.fs.exists(`${path}/${ENGINE}`)
  const engine = inTree ? ['python3', `${path}/${ENGINE}`] : ['harness-policy']
  let ran
  try {
    ran = await $.process.run([...engine, '--root', path, 'config', 'show', '--json'], {
        cwd: path,
      timeoutMs: 15_000,
    })
  } catch {
    return { path, branch, error: 'harness-policy not found (plugin or uv tool install)' }
  }
  if (ran.exitCode !== 0) {
    const first = ran.stderr.split('\n').find(line => line.trim() && !line.startsWith('harness-policy:'))
    return { path, branch, error: (first ?? ran.stderr).trim().slice(0, 120) || `exit ${ran.exitCode}` }
  }
  const values = JSON.parse(ran.stdout) as Record<string, { value: unknown }>
  const get = (key: string) => values[key]?.value
  return {
    path,
    branch,
    repo: String(get('project.repo') ?? ''),
    perRole: Number(get('pr.max_open_per_role')),
    total: Number(get('pr.max_open_total')),
    adapters: (get('adapters.enabled') as string[] | undefined) ?? [],
    engine: String(get('engine.version') ?? ''),
  }
}

async function runningChecks($: $, places: { path: string; branch: string }[]): Promise<string[]> {
  const ran = await $.process.run(['pgrep', '-af', CHECK_PATTERN], { timeoutMs: 5_000 })
  if (ran.exitCode !== 0) return []
  // Longest path first, so a worktree inside the main checkout's folder is named, not the checkout.
  const known = [...places].sort((a, b) => b.path.length - a.path.length)
  return ran.stdout
    .split('\n')
    .filter(line => line.trim() && !line.includes('pgrep'))
    .map(line => {
      const where = known.find(p => line.includes(p.path))
      const what = /(check_changed\.py[^\n]*|just check[\w-]*)/.exec(line)?.[1] ?? line
      return `${where ? where.branch || where.path : 'elsewhere'}: ${what}`.slice(0, 90)
    })
}

async function openPrs($: $, repo: string): Promise<number | null> {
  if (!repo) return null
  try {
    const ran = await $.process.run(['gh', 'pr', 'list', '--repo', repo, '--state', 'open', '--json', 'number'], {
      timeoutMs: 20_000,
    })
    return ran.exitCode === 0 ? (JSON.parse(ran.stdout) as unknown[]).length : null
  } catch {
    return null
  }
}

async function refresh($: $, withPrs: boolean): Promise<void> {
  if (await read($, isBusy)) return
  await update($, isBusy, () => true)
  try {
    const cwd = await $.session.cwd()
    const listed = await $.process.run(['git', 'worktree', 'list', '--porcelain'], { cwd, timeoutMs: 10_000 })
    const trees: Tree[] = []
    const places = listed.exitCode === 0 ? parseWorktrees(listed.stdout) : []
    if (listed.exitCode === 0) {
      for (const wt of places) {
        const tree = await readTree($, wt.path, wt.branch)
        if (tree) trees.push(tree)
      }
    }
    const checks = await runningChecks($, places)
    const before = await read($, snapshot)
    const repo = trees.find(t => t.repo)?.repo ?? ''
    const prs = withPrs ? await openPrs($, repo) : (before?.openPrs ?? null)
    const note = listed.exitCode === 0 ? undefined : 'not a git checkout'
    await update($, snapshot, () => ({ at: Date.now(), trees, checks, openPrs: prs, note }))
    $.ui.status(checks.length ? `harness: ${checks.length} check${checks.length > 1 ? 's' : ''} running` : undefined)
  } finally {
    await update($, isBusy, () => false)
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'harness', description: 'Show the harness policy state in a pane' })
    $.clock.every(REFRESH_MS, () => void refresh($, true))
    void refresh($, true)
    return next(e)
  })

  on('command.run', { command: 'harness' }, async $ => {
    await $.ui.open({ id: PANE, title: 'Harness' })
    void refresh($, true)
    return { text: 'Harness pane opened.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const snap = await read($, snapshot)
    const busy = await read($, isBusy)
    const limit = snap?.trees.find(t => t.total)?.total

    return (
      <Box flexDirection="column">
        <Box>
          <Text bold>Harness policy </Text>
          <Button key="refresh" label={busy ? 'Refreshing…' : 'Refresh'} onPress={() => refresh($, true)} />
        </Box>
        {!snap && <Text dimColor>Reading worktrees…</Text>}
        {snap?.note && <Text color="yellow">{snap.note}</Text>}
        {snap && snap.trees.length === 0 && !snap.note && (
          <Text dimColor>No worktree with {CONFIG} and the harness-policy plugin.</Text>
        )}
        {snap?.trees.map(t => (
          <Box flexDirection="column" marginTop={1}>
            <Text>
              {t.branch || '(no branch)'} <Text dimColor>{t.path}</Text>
            </Text>
            {t.error ? (
              <Text color="red">  config invalid: {t.error}</Text>
            ) : (
              <Text dimColor>
                {'  '}
                {t.repo} · PRs {t.perRole}/role, {t.total} total · adapters {t.adapters?.join(', ')} · engine {t.engine}
              </Text>
            )}
          </Box>
        ))}
        {snap && (
          <Box flexDirection="column" marginTop={1}>
            <Text bold>Checks</Text>
            {snap.checks.length === 0 ? (
              <Text dimColor>  none running</Text>
            ) : (
              snap.checks.map(c => <Text color="yellow">  {c}</Text>)
            )}
            <Text>
              <Text bold>Open PRs </Text>
              {snap.openPrs === null ? (
                <Text dimColor>unknown (gh gave no answer)</Text>
              ) : (
                <Text color={limit !== undefined && snap.openPrs >= limit ? 'red' : undefined}>
                  {snap.openPrs}
                  {limit !== undefined ? ` / ${limit}` : ''}
                </Text>
              )}
            </Text>
            <Text dimColor>updated {new Date(snap.at).toLocaleTimeString()}</Text>
          </Box>
        )}
      </Box>
    )
  })
}

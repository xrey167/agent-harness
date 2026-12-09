import { expect, test } from 'claude-code/testing'

const PANE = {
  plugin: 'harness-pane',
  component: 'Pane',
  requestId: 'harness',
  props: {
    title: 'Harness',
    isFocused: false,
    bodyColumns: 100,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 30 },
    view: {},
  },
} as const

const CONFIG = JSON.stringify({
  'project.repo': { value: 'acme/ledger', source: 'project' },
  'pr.max_open_per_role': { value: 1, source: 'project' },
  'pr.max_open_total': { value: 2, source: 'project' },
  'adapters.enabled': { value: ['git'], source: 'project' },
  'engine.version': { value: '0.1.0', source: 'computed' },
})

function run(argv: readonly string[]) {
  const [cmd, ...rest] = argv
  if (cmd === 'git') return { exitCode: 0, stdout: 'worktree /repo\nHEAD 1\nbranch refs/heads/trunk\n', stderr: '' }
  if (cmd === 'python3') return { exitCode: 0, stdout: CONFIG, stderr: '' }
  if (cmd === 'pgrep') return { exitCode: 0, stdout: '42 python /repo/tools/check_changed.py --run\n', stderr: '' }
  if (cmd === 'gh') return { exitCode: 0, stdout: '[{"number":1},{"number":2}]', stderr: '' }
  return { exitCode: 1, stdout: '', stderr: `unexpected ${rest.join(' ')}` }
}

test('the pane shows the configured limits, running checks and open PRs, on every surface', async ($, on) => {
  on('session.cwd', () => ({ value: '/repo' }))
  on('fs.exists', () => ({ value: true }))
  on('process.run', (_, e) => ({ value: run(e.argv) }))
  on('ui.status', () => ({ value: undefined }))

  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    await ui.press({ key: 'refresh' })

    expect((await ui.find({ type: 'Text', text: /PRs 1\/role, 2 total/ }))?.text).toContain('acme/ledger')
    expect((await ui.find({ type: 'Text', text: /check_changed/ }))?.text).toContain('trunk')
    expect((await ui.find({ type: 'Text', text: /^2 \/ 2$/ }))?.text).toBe('2 / 2')
    await ui.unmount()
  }
})

test('an invalid configuration is shown, not hidden', async ($, on) => {
  on('session.cwd', () => ({ value: '/repo' }))
  on('fs.exists', () => ({ value: true }))
  on('process.run', (_, e) =>
    e.argv[0] === 'python3'
      ? { value: { exitCode: 1, stdout: '', stderr: 'harness-policy: invalid configuration\n  pr.max_open_total: expected integer\n' } }
      : { value: run(e.argv) },
  )
  on('ui.status', () => ({ value: undefined }))

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'refresh' })
  expect((await ui.find({ type: 'Text', text: /config invalid/ }))?.text).toContain('pr.max_open_total')
  await ui.unmount()
})

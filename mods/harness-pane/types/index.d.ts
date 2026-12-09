export type Tree = {
  path: string
  branch: string
  /** `harness-policy config show --json` failed: its first error line */
  error?: string
  repo?: string
  perRole?: number
  total?: number
  adapters?: string[]
  engine?: string
}

export type Snapshot = {
  at: number
  trees: Tree[]
  /** running check processes, one short line each */
  checks: string[]
  /** open PRs of the first tree's repository; null when `gh` gave no answer */
  openPrs: number | null
  note?: string
}

declare module 'claude-code' {
  interface PluginState {
    'harness-pane': { snapshot: Shaped<Snapshot | null>; isBusy: boolean }
  }
}

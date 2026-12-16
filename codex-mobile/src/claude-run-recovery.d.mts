import type { RunStatus } from './types'

export interface ClaudeRunRecoveryInput {
  runId: string
  currentText?: string
  currentThreadId?: string
  getRunStatus: (runId: string) => Promise<RunStatus>
  onToken?: (token: string) => void
  signal?: AbortSignal
  now?: () => number
  sleep?: (milliseconds: number) => Promise<void>
  timeoutMs?: number
  intervalMs?: number
}

export function recoverClaudeRun(input: ClaudeRunRecoveryInput): Promise<{
  text: string
  threadId?: string
  done: boolean
  error?: string
}>

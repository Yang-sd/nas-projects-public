const DEFAULT_TTL_MS = 20 * 60 * 1000
const DEFAULT_MAX_ENTRIES = 32
const DEFAULT_MAX_TEXT_CHARS = 250_000

export const createClaudeRunStateStore = ({
  now = Date.now,
  ttlMs = DEFAULT_TTL_MS,
  maxEntries = DEFAULT_MAX_ENTRIES,
  maxTextChars = DEFAULT_MAX_TEXT_CHARS,
} = {}) => {
  const records = new Map()

  const prune = () => {
    const currentTime = now()
    for (const [runId, record] of records) {
      if (!record.active && currentTime - record.updatedAt > ttlMs) records.delete(runId)
    }
    while (records.size > maxEntries) {
      const oldestFinished = [...records.entries()].find(([, record]) => !record.active)
      if (!oldestFinished) break
      records.delete(oldestFinished[0])
    }
  }

  return {
    start(runId, threadId) {
      prune()
      records.set(runId, {
        active: true,
        done: false,
        threadId,
        text: '',
        error: undefined,
        truncated: false,
        updatedAt: now(),
      })
      prune()
    },
    updateThread(runId, threadId) {
      const record = records.get(runId)
      if (!record) return
      record.threadId = threadId
      record.updatedAt = now()
    },
    append(runId, text) {
      const record = records.get(runId)
      if (!record || !text) return
      const remaining = Math.max(0, maxTextChars - record.text.length)
      if (text.length > remaining) record.truncated = true
      record.text += text.slice(0, remaining)
      record.updatedAt = now()
    },
    finish(runId, error) {
      const record = records.get(runId)
      if (!record) return
      record.active = false
      record.done = true
      record.error = error || undefined
      record.updatedAt = now()
      prune()
    },
    get(runId) {
      prune()
      const record = records.get(runId)
      return record ? { ...record } : undefined
    },
  }
}

export const isSuccessfulClaudeResultEvent = (event) =>
  Boolean(event && event.type === 'result' && event.is_error !== true && event.subtype !== 'error')

export const claudeRunFailure = ({ code, resultSeen, resultError, diagnostic, resuming }) => {
  if (code === 0 && resultSeen && !resultError) return ''
  if (resultError) return resultError
  if (code === 0) return 'NAS Claude 已退出，但没有收到成功的最终结果事件；已保留已收到的部分输出。'
  return `NAS Claude ${resuming ? 'resume' : 'run'} 退出（${code ?? 'unknown'}）${diagnostic ? `：${diagnostic}` : ''}`
}

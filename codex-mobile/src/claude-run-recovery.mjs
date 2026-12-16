export const recoverClaudeRun = async ({
  runId,
  currentText = '',
  currentThreadId,
  getRunStatus,
  onToken,
  signal,
  now = Date.now,
  sleep = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)),
  timeoutMs = 16 * 60_000,
  intervalMs = 1_000,
}) => {
  const deadline = now() + timeoutMs
  let text = currentText
  let threadId = currentThreadId
  let consecutiveStatusFailures = 0

  while (now() < deadline) {
    if (signal?.aborted) throw new DOMException('Run canceled', 'AbortError')
    try {
      const status = await getRunStatus(runId)
      consecutiveStatusFailures = 0
      if (status.provider === 'claude') {
        if (status.threadId) threadId = status.threadId
        const recoveredText = status.text ?? ''
        if (recoveredText.length > text.length) {
          if (!recoveredText.startsWith(text)) {
            return { text, threadId, done: false, error: 'Claude 回复流与恢复记录不一致；当前部分输出已保留。' }
          }
          const delta = recoveredText.slice(text.length)
          text = recoveredText
          if (delta) onToken?.(delta)
        }
        if (status.error) return { text, threadId, done: true, error: status.error }
        if (status.done) return { text, threadId, done: true }
        if (!status.active) {
          return { text, threadId, done: false, error: 'Claude 运行记录已过期或服务已重启；请刷新会话历史查看已保存内容。' }
        }
      } else if (!status.active) {
        return { text, threadId, done: false, error: '无法找到这次 Claude 运行的恢复记录；请刷新会话历史。' }
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') throw error
      consecutiveStatusFailures += 1
      if (consecutiveStatusFailures >= 3) {
        return { text, threadId, done: false, error: '无法连接 Claude 运行状态服务；已保留当前部分输出。' }
      }
    }
    await sleep(intervalMs)
  }

  return { text, threadId, done: false, error: 'Claude 仍未返回最终结果；请稍后刷新会话历史。' }
}

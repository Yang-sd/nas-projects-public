const record = (value) => value && typeof value === 'object' && !Array.isArray(value) ? value : {}

const eventParts = (event) => {
  const value = record(event)
  return {
    value,
    item: record(value.item),
    payload: record(value.payload),
    nestedEvent: record(value.event),
  }
}

export const textFromCodexEvent = (event) => {
  if (!event || typeof event !== 'object') return ''
  const { value, item, payload, nestedEvent } = eventParts(event)
  const itemDelta = record(item.delta)
  const payloadDelta = record(payload.delta)
  const candidates = [
    value.delta,
    value.text,
    value.message,
    item.text,
    item.message,
    itemDelta.text,
    itemDelta.message,
    payload.text,
    payload.message,
    payloadDelta.text,
    payloadDelta.message,
    nestedEvent.text,
    nestedEvent.message,
  ]
  for (const candidate of candidates) if (typeof candidate === 'string' && candidate.trim()) return candidate
  const content = item.content ?? payload.content ?? nestedEvent.content
  if (!Array.isArray(content)) return ''
  return content.map((part) => {
    if (typeof part === 'string') return part
    return typeof record(part).text === 'string' ? record(part).text : ''
  }).filter(Boolean).join('')
}

export const deltaFromCodexEvent = (event) => {
  if (!event || typeof event !== 'object') return ''
  const { value, item, payload, nestedEvent } = eventParts(event)
  for (const candidate of [value.delta, item.delta, payload.delta, nestedEvent.delta]) {
    if (typeof candidate === 'string' && candidate) return candidate
    if (!candidate || typeof candidate !== 'object') continue
    const delta = record(candidate)
    const text = [delta.text, delta.delta, delta.message].find((part) => typeof part === 'string' && part.length > 0)
    if (text) return text
  }
  const type = [value.type, payload.type, nestedEvent.type].find((candidate) => typeof candidate === 'string') || ''
  return /delta/i.test(type) ? textFromCodexEvent(event) : ''
}

export const codexItemKey = (event) => {
  if (!event || typeof event !== 'object') return ''
  const { value, item, payload } = eventParts(event)
  const candidates = [value.item_id, value.itemId, item.id, payload.item_id, payload.itemId]
  return candidates.find((candidate) => typeof candidate === 'string' && candidate.length > 0) || ''
}

export const codexTextDelta = (event, snapshots) => {
  const key = codexItemKey(event) || 'assistant'
  const previous = snapshots.get(key) || ''
  const delta = deltaFromCodexEvent(event)
  if (delta) {
    snapshots.set(key, previous + delta)
    return delta
  }
  const text = textFromCodexEvent(event)
  if (!text) return ''
  if (text.startsWith(previous)) {
    snapshots.set(key, text)
    return text.slice(previous.length)
  }
  if (previous.startsWith(text)) return ''
  snapshots.set(key, text)
  return previous ? '' : text
}

export const codexProgressLabel = (event) => {
  if (!event || typeof event !== 'object') return ''
  const { value, item, payload, nestedEvent } = eventParts(event)
  const eventType = [value.type, payload.type, nestedEvent.type].find((candidate) => typeof candidate === 'string' && candidate.length > 0) || ''
  const itemType = typeof item.type === 'string' ? item.type : ''
  const type = /item/i.test(eventType) && itemType ? itemType : eventType || itemType
  if (!type) return ''
  if (/thread[._ -]?started/i.test(eventType)) return '会话已连接，正在准备任务…'
  if (/turn[._ -]?started/i.test(eventType)) return '正在分析请求…'
  if (/reason|thinking|analysis/i.test(type)) return '正在分析任务…'
  if (/tool|command|function|shell|mcp/i.test(type)) return '正在执行工作区操作…'
  if (/file.change/i.test(type)) return '正在处理文件变更…'
  if (/message|response|agent/i.test(type)) return '正在生成回复…'
  if (/complete|done|result/i.test(eventType)) return '正在收尾…'
  const normalized = eventType.replace(/[._-]+/g, ' ').trim()
  return normalized ? `Codex · ${normalized}` : ''
}

export const codexThreadIdFromEvent = (event, isUuid) => {
  if (!event || typeof event !== 'object') return ''
  const { value, item, payload } = eventParts(event)
  const candidates = [value.thread_id, value.threadId, item.thread_id, item.threadId, payload.thread_id, payload.threadId]
  return candidates.find((candidate) => isUuid(candidate)) || ''
}

export const isCodexTaskComplete = (event) => {
  if (!event || typeof event !== 'object') return false
  const { value, item, payload } = eventParts(event)
  return [value.type, item.type, payload.type].some((type) => type === 'task_complete' || type === 'turn.completed')
}

const codexErrorCode = (value) => {
  if (!value || typeof value !== 'object') return ''
  const recordValue = record(value)
  const candidate = [recordValue.code, recordValue.error_code, recordValue.errorCode]
    .find((item) => typeof item === 'string' && item.trim())
  return candidate ? candidate.trim() : codexErrorCode(recordValue.codex_error_info)
}

const codexErrorText = (value) => {
  if (typeof value === 'string') return value.trim()
  if (!value || typeof value !== 'object') return ''
  const recordValue = record(value)
  const candidate = [recordValue.message, recordValue.detail, recordValue.reason, recordValue.description]
    .find((item) => typeof item === 'string' && item.trim())
  return candidate ? candidate.trim() : ''
}

/** Return a concise, user-facing message for Codex CLI failure events. */
export const codexErrorMessage = (event) => {
  if (!event || typeof event !== 'object') return ''
  const { value, item, payload, nestedEvent } = eventParts(event)
  const eventType = [value.type, payload.type, nestedEvent.type, item.type]
    .find((candidate) => typeof candidate === 'string' && candidate.trim()) || ''
  const errorNodes = [
    value.error, value.failure, value.reason, value.details,
    payload.error, payload.failure, payload.reason,
    nestedEvent.error, nestedEvent.failure, item.error,
  ].filter((candidate) => candidate !== undefined && candidate !== null)
  const isFailureEvent = /^(?:error|turn[._-]?failed)$/i.test(eventType)
    || /(?:^|[._-])(?:error|failed)(?:$|[._-])/i.test(eventType)
    || errorNodes.length > 0
  if (!isFailureEvent) return ''

  const message = errorNodes.map(codexErrorText).find(Boolean)
    || (eventType ? [value, payload, nestedEvent, item].map(codexErrorText).find(Boolean) : '')
    || ''
  const code = errorNodes.map(codexErrorCode).find(Boolean)
    || [value, payload, nestedEvent, item].map(codexErrorCode).find(Boolean)
    || message.match(/["']code["']\s*:\s*["']([A-Za-z0-9_-]+)["']/)?.[1]
    || ''
  const fallback = code.toUpperCase() === 'INSUFFICIENT_BALANCE'
    ? '账户余额不足，请检查 Codex 账户余额或切换模型。'
    : code
      ? `上游返回 ${code}`
      : '上游任务失败，请检查 Codex 配置后重试。'
  const detail = code.toUpperCase() === 'INSUFFICIENT_BALANCE'
    ? `${fallback}${message ? ` 上游详情：${message}` : ''}`
    : message || fallback
  return `Codex 上游错误${code ? `（${code}）` : ''}：${detail}`
}

export const sanitizeRunDiagnostic = (value) => String(value)
  .replace(/\x1B\[[0-?]*[ -\/]*[@-~]/g, '')
  .replace(/\b(Bearer|Basic)\s+[^\s]+/gi, '$1 [redacted]')
  .replace(/\bsk-(?:ant|proj)-[A-Za-z0-9_-]{16,}\b/gi, '[redacted API key]')
  .replace(/\bsk-[A-Za-z0-9]{32,}\b/g, '[redacted API key]')
  .replace(/([?&](?:api[_-]?key|access[_-]?token|token|secret|password)=)[^&\s]+/gi, '$1[redacted]')
  .replace(/((?:["']?(?:api[_-]?key|access[_-]?token|token|secret|password)["']?\s*[:=]\s*)["']?)[^"'{}\s,;]+/gi, '$1[redacted]')
  .replace(/(api[_-]?key|authorization|cookie|token|secret|password)\s*[:=]\s*[^\s]+/gi, '$1=[redacted]')

export const formatRunDiagnostic = (value, limit = 16_384) =>
  sanitizeRunDiagnostic(value).replace(/\r/g, '').slice(0, limit)

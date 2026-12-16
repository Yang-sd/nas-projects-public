import assert from 'node:assert/strict'
import test from 'node:test'
import {
  codexProgressLabel,
  codexErrorMessage,
  codexTextDelta,
  formatRunDiagnostic,
  isCodexTaskComplete,
} from '../src/codex-stream-events.mjs'

test('Codex full-message snapshots stream only newly appended text', () => {
  const snapshots = new Map()
  const first = { type: 'item.updated', item: { id: 'assistant-1', type: 'agent_message', text: 'The task' } }
  const second = { type: 'item.updated', item: { id: 'assistant-1', type: 'agent_message', text: 'The task is running' } }
  const completed = { type: 'item.completed', item: { id: 'assistant-1', type: 'agent_message', text: 'The task is running' } }

  assert.equal(codexTextDelta(first, snapshots), 'The task')
  assert.equal(codexTextDelta(second, snapshots), ' is running')
  assert.equal(codexTextDelta(completed, snapshots), '')
})

test('Codex nested deltas stream incrementally and keep separate item snapshots', () => {
  const snapshots = new Map()
  assert.equal(codexTextDelta({ type: 'event_msg', payload: { item_id: 'one', delta: { text: 'Hello' } } }, snapshots), 'Hello')
  assert.equal(codexTextDelta({ type: 'event_msg', payload: { item_id: 'one', delta: { text: ' world' } } }, snapshots), ' world')
  assert.equal(codexTextDelta({ type: 'item.updated', item: { id: 'two', text: 'Separate message' } }, snapshots), 'Separate message')
})

test('Codex progress events produce readable running states', () => {
  assert.equal(codexProgressLabel({ type: 'turn.started' }), '正在分析请求…')
  assert.equal(codexProgressLabel({ type: 'item.started', item: { type: 'command_execution' } }), '正在执行工作区操作…')
  assert.equal(codexProgressLabel({ type: 'item.updated', item: { type: 'agent_message' } }), '正在生成回复…')
})

test('Codex CLI turn.completed is recognized as the end of a streamed run', () => {
  assert.equal(isCodexTaskComplete({ type: 'turn.completed' }), true)
  assert.equal(isCodexTaskComplete({ type: 'item.completed', item: { type: 'agent_message' } }), false)
})

test('Codex failure events expose upstream error codes and actionable fallbacks', () => {
  assert.equal(
    codexErrorMessage({ type: 'turn.failed', error: { message: 'payment required', codex_error_info: { code: 'INSUFFICIENT_BALANCE' } } }),
    'Codex 上游错误（INSUFFICIENT_BALANCE）：账户余额不足，请检查 Codex 账户余额或切换模型。 上游详情：payment required',
  )
  assert.equal(
    codexErrorMessage({ type: 'error', payload: { error: { code: 'RATE_LIMITED', message: 'try again later' } } }),
    'Codex 上游错误（RATE_LIMITED）：try again later',
  )
  assert.equal(
    codexErrorMessage({
      type: 'error',
      message: 'Reconnecting... 1/5 (unexpected status 403 Forbidden: {"code":"INSUFFICIENT_BALANCE","message":"Insufficient account balance"})',
    }),
    'Codex 上游错误（INSUFFICIENT_BALANCE）：账户余额不足，请检查 Codex 账户余额或切换模型。 上游详情：Reconnecting... 1/5 (unexpected status 403 Forbidden: {"code":"INSUFFICIENT_BALANCE","message":"Insufficient account balance"})',
  )
  assert.equal(codexErrorMessage({ type: 'item.updated', item: { text: 'still working' } }), '')
})

test('run diagnostics preserve line breaks and redact credentials within the size bound', () => {
  const value = formatRunDiagnostic('Reading additional input from stdin...\nAuthorization: Bearer abc123\napi_key=private-value\nsk-ant-api03-privateCredential123456\nsk-proj-privateCredential123456789')
  assert.match(value, /Reading additional input from stdin\.\.\./)
  assert.match(value, /\n/)
  assert.doesNotMatch(value, /abc123|private-value|privateCredential/)
  assert.match(value, /\[redacted API key\]/)
  assert.equal(formatRunDiagnostic('x'.repeat(20), 8), 'x'.repeat(8))
})

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { runInNewContext } from 'node:vm'
import test from 'node:test'

const sessionId = '11111111-2222-4333-8444-555555555555'
const otherSessionId = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
const configSource = readFileSync(path.resolve('vite.config.ts'), 'utf8')
const uuidHelpersStart = configSource.indexOf('const isUuid =')
const uuidHelpersEnd = configSource.indexOf('\nconst isNasRolloutPath', uuidHelpersStart)
const metadataStart = configSource.indexOf('const normalizeNasSessionMetadata =')
const metadataEnd = configSource.indexOf('\n\nconst readClaudeArchiveMetadata =', metadataStart)
assert.ok(uuidHelpersStart >= 0 && uuidHelpersEnd > uuidHelpersStart, 'NAS UUID helpers must remain a self-contained block')
assert.ok(metadataStart >= 0 && metadataEnd > metadataStart, 'NAS session metadata helpers must remain a self-contained block')
const uuidHelpersSource = configSource.slice(uuidHelpersStart, uuidHelpersEnd)
  .replace('const isUuid = (value: unknown): value is string =>', 'const isUuid = (value) =>')
  .replace('const nasSessionIdForThread = (provider: string, threadId: unknown) =>', 'const nasSessionIdForThread = (provider, threadId) =>')
const metadataHelpers = runInNewContext(
  `${uuidHelpersSource}\n${configSource.slice(metadataStart, metadataEnd)}\n({ isUuid, nasSessionIdForThread, normalizeNasSessionMetadata, updateNasSessionArchiveState, updateNasSessionTrashState, updateNasSessionRunPreferences })`,
)

test('legacy archive-only metadata remains readable and is normalized', () => {
  const actual = metadataHelpers.normalizeNasSessionMetadata(JSON.stringify({
    [sessionId.toUpperCase()]: { archived: true },
    [otherSessionId]: { archived: false },
  }))

  assert.deepEqual(JSON.parse(JSON.stringify(actual)), {
    [sessionId]: { archived: true },
  })
})

test('malformed metadata records fail closed', () => {
  for (const source of [
    '{',
    '[]',
    JSON.stringify({ 'not-a-uuid': { archived: true } }),
    JSON.stringify({ [sessionId]: null }),
    JSON.stringify({ [sessionId]: { archived: 'true' } }),
    JSON.stringify({ [sessionId]: { unrelated: 'value' } }),
  ]) {
    assert.throws(() => metadataHelpers.normalizeNasSessionMetadata(source))
  }
})

test('archive and trash transitions preserve preferences and other session metadata', () => {
  const metadata = metadataHelpers.normalizeNasSessionMetadata(JSON.stringify({
    [sessionId]: { archived: true, model: 'gpt-5.2', reasoning: 'high' },
    [otherSessionId]: { trashed: true, model: 'claude-sonnet-4-5', reasoning: 'medium' },
  }))

  metadataHelpers.updateNasSessionArchiveState(metadata, sessionId, false)
  metadataHelpers.updateNasSessionTrashState(metadata, sessionId, true)
  metadataHelpers.updateNasSessionArchiveState(metadata, sessionId, true)
  metadataHelpers.updateNasSessionTrashState(metadata, sessionId, false)

  assert.deepEqual(JSON.parse(JSON.stringify(metadata)), {
    [sessionId]: { model: 'gpt-5.2', reasoning: 'high', archived: true },
    [otherSessionId]: { trashed: true, model: 'claude-sonnet-4-5', reasoning: 'medium' },
  })
})

test('invalid session IDs and run preferences are rejected', () => {
  const metadata = {}

  assert.throws(() => metadataHelpers.updateNasSessionArchiveState(metadata, '../state', true), /NAS 会话 ID 无效/)
  assert.throws(() => metadataHelpers.updateNasSessionTrashState(metadata, 'not-a-uuid', true), /NAS 会话 ID 无效/)
  assert.equal(metadataHelpers.isUuid('11111111-2222-9333-8444-555555555555'), false)
  assert.equal(metadataHelpers.isUuid('11111111-2222-7333-7444-555555555555'), false)
  assert.throws(() => metadataHelpers.updateNasSessionRunPreferences(metadata, sessionId, { model: 'gpt; rm -rf /', reasoning: 'high' }), /模型或推理强度参数无效/)
  assert.throws(() => metadataHelpers.updateNasSessionRunPreferences(metadata, sessionId, { model: 'gpt-5.2', reasoning: 'super' }), /模型或推理强度参数无效/)
  assert.deepEqual(JSON.parse(JSON.stringify(metadata)), {})
})

test('UUIDv7 NAS Codex thread IDs save model preferences', () => {
  const uuidV7 = '01a0181c-cfe0-7f93-8c4c-452b7cd69120'
  const threadId = `example-nas-${uuidV7}`
  const sessionId = metadataHelpers.nasSessionIdForThread('codex', threadId)
  const metadata = metadataHelpers.normalizeNasSessionMetadata('{}')

  assert.equal(metadataHelpers.isUuid(uuidV7), true)
  assert.equal(sessionId, uuidV7)
  metadataHelpers.updateNasSessionRunPreferences(metadata, sessionId, { model: 'gpt-5.2', reasoning: 'high' })
  assert.deepEqual(JSON.parse(JSON.stringify(metadata)), {
    [uuidV7]: { model: 'gpt-5.2', reasoning: 'high' },
  })
})

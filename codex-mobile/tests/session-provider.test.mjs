import test from 'node:test'
import assert from 'node:assert/strict'
import { providerForSnapshotThread, providerForThread } from '../src/session-provider.mjs'

test('provider-scoped Claude history accepts IDs without a Claude prefix', () => {
  assert.equal(providerForSnapshotThread('session-123', undefined, undefined, 'claude'), 'claude')
})

test('explicit session and snapshot providers take precedence over request scope', () => {
  assert.equal(providerForSnapshotThread('session-123', 'claude', undefined, 'codex'), 'claude')
  assert.equal(providerForSnapshotThread('session-123', undefined, 'claude-nas', 'codex'), 'claude')
  assert.equal(providerForSnapshotThread('nas-claude-session', undefined, undefined, 'codex'), 'claude')
})

test('legacy lifecycle calls infer Claude only when no provider was supplied', () => {
  assert.equal(providerForThread('nas-claude-session'), 'claude')
  assert.equal(providerForThread('arbitrary-claude-id', 'claude'), 'claude')
  assert.equal(providerForThread('arbitrary-codex-id', 'codex'), 'codex')
})

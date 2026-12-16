import test from 'node:test'
import assert from 'node:assert/strict'
import { findThreadForBucket } from '../src/session-bucket.mjs'

const thread = (id, deviceId, bucket, updatedAt) => ({
  id,
  deviceId,
  provider: 'codex',
  bucket,
  archived: bucket === 'archived',
  updatedAt,
})

test('session bucket selection stays on the selected device', () => {
  const next = findThreadForBucket([
    thread('mac-archived', 'mac', 'archived', '2026-11-02T02:00:00Z'),
    thread('nas-archived', 'nas', 'archived', '2026-11-01T02:00:00Z'),
  ], { deviceId: 'nas', provider: 'codex', bucket: 'archived' })

  assert.equal(next?.id, 'nas-archived')
})

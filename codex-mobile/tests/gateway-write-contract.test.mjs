import test from 'node:test'
import assert from 'node:assert/strict'
import { gatewayWriteErrorMessage, isGatewayWriteAcknowledged } from '../src/gateway-write-contract.mjs'

test('Gateway lifecycle writes require an explicit success acknowledgement or 204', () => {
  assert.equal(isGatewayWriteAcknowledged(undefined), true)
  assert.equal(isGatewayWriteAcknowledged({ ok: true }), true)
  assert.equal(isGatewayWriteAcknowledged({ ok: false }), false)
  assert.equal(isGatewayWriteAcknowledged({ error: 'model rejected' }), false)
  assert.equal(isGatewayWriteAcknowledged({}), false)
  assert.equal(isGatewayWriteAcknowledged(null), false)
})

test('Gateway write errors preserve a useful server message', () => {
  assert.equal(gatewayWriteErrorMessage({ error: 'thread is running' }), 'thread is running')
  assert.equal(gatewayWriteErrorMessage({ error: '   ' }), undefined)
  assert.equal(gatewayWriteErrorMessage(null), undefined)
})

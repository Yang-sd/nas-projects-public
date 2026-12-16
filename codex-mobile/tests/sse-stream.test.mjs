import assert from 'node:assert/strict'
import test from 'node:test'
import { readSseEvents } from '../src/sse-stream.mjs'

test('preserves an SSE application error when the stream resets afterward', async () => {
  let sent = false
  const stream = new ReadableStream({
    pull(controller) {
      if (!sent) {
        sent = true
        controller.enqueue(new TextEncoder().encode('data: {"error":"Codex 余额不足"}\n\n'))
      } else {
        controller.error(new TypeError('network error'))
      }
    },
  })
  let applicationError
  const consumeEvent = (event) => {
    const data = event.split(/\r?\n/).find((line) => line.startsWith('data:'))?.slice(5).trim()
    if (data) {
      const payload = JSON.parse(data)
      if (payload.error) applicationError = new Error(payload.error)
    }
  }

  await assert.rejects(
    readSseEvents(stream.getReader(), consumeEvent, () => applicationError),
    { message: 'Codex 余额不足' },
  )
})

test('keeps a transport failure when no SSE application error was received', async () => {
  const stream = new ReadableStream({
    start(controller) {
      controller.error(new TypeError('network error'))
    },
  })

  await assert.rejects(readSseEvents(stream.getReader(), () => {}), { message: 'network error' })
})

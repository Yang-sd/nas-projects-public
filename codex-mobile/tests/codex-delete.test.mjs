import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { runInNewContext } from 'node:vm'
import test from 'node:test'

const configSource = readFileSync(path.resolve('vite.config.ts'), 'utf8')

const deleteStart = configSource.indexOf('const isStrictSessionUuid =')
const deleteEnd = configSource.indexOf('\n\nconst runCapturedProcess', deleteStart)
assert.ok(deleteStart >= 0 && deleteEnd > deleteStart, 'Codex delete helpers must remain a self-contained block')
const deleteHelpers = runInNewContext(
  `${configSource.slice(deleteStart, deleteEnd)}\n({ isStrictSessionUuid, buildNasCodexDeleteScript, invokeNasCodexDelete })`,
  { Buffer },
)

const runStart = configSource.indexOf('const activeRunMatchesSession =')
const runEnd = configSource.indexOf('\n\nconst bridgeRunId', runStart)
assert.ok(runStart >= 0 && runEnd > runStart, 'Active run helpers must remain a self-contained block')
const runHelpers = runInNewContext(
  `${configSource.slice(runStart, runEnd)}\n({ activeRunMatchesSession, updateActiveRunThread, clearActiveRun, waitForRunClose })`,
  { setTimeout, clearTimeout },
)

const sessionId = '11111111-2222-4333-8444-555555555555'

test('local NAS Codex deletion uses the fixed CLI argument vector', async () => {
  const calls = []
  const result = { code: 0, stdout: '', stderr: '' }
  const actual = await deleteHelpers.invokeNasCodexDelete(sessionId, {
    localMode: true,
    binary: '/opt/codex',
    spawnOptions: { cwd: '/nas/home' },
    timeoutMs: 1,
  }, {
    spawn: (...args) => { calls.push(args); return result },
    ssh: () => assert.fail('local deletion must not invoke SSH'),
  })

  assert.equal(actual, result)
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [['/opt/codex', ['delete', '--force', sessionId], { cwd: '/nas/home' }]])
})

test('remote NAS Codex deletion sends an encoded fixed script over SSH', async () => {
  const calls = []
  const result = { code: 0, stdout: '', stderr: '' }
  const actual = await deleteHelpers.invokeNasCodexDelete(sessionId, {
    localMode: false,
    binary: '/var/services/homes/appuser/.local/bin/codex',
    codeHome: '/var/services/homes/appuser/.codex with spaces',
    remotePath: '/opt/node/bin:/usr/bin',
    timeoutMs: 4_000,
  }, {
    spawn: () => assert.fail('remote deletion must not spawn the Codex CLI locally'),
    ssh: (...args) => { calls.push(args); return result },
  })

  assert.equal(actual, result)
  assert.equal(calls.length, 1)
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0][0])), ['bash', '-s'])
  assert.equal(calls[0][2], 4_000)
  assert.match(calls[0][1], /CODEX_HOME=\$\(printf %s [A-Za-z0-9+/=]+ \| base64 -d\)/)
  assert.match(calls[0][1], /exec "\/var\/services\/homes\/appuser\/\.local\/bin\/codex" delete --force "11111111-2222-4333-8444-555555555555"/)
  assert.doesNotMatch(calls[0][1], /\/var\/services\/homes\/appuser\/\.codex with spaces/)
})

test('Codex deletion rejects malformed UUIDs before calling either runner', () => {
  let called = false
  const runners = {
    spawn: () => { called = true },
    ssh: () => { called = true },
  }

  assert.throws(() => deleteHelpers.buildNasCodexDeleteScript('../state', '/nas/.codex', '/usr/bin', 'codex'), /会话 ID 无效/)
  assert.throws(() => deleteHelpers.invokeNasCodexDelete('not-a-uuid', { localMode: true, binary: 'codex' }, runners), /会话 ID 无效/)
  assert.equal(called, false)
  assert.equal(deleteHelpers.isStrictSessionUuid(sessionId), true)
})

test('active session mapping follows the child until its close event', async () => {
  const child = new EventEmitter()
  child.exitCode = null
  child.signalCode = null
  child.kill = (signal) => {
    child.signalCode = signal
    setImmediate(() => child.emit('close', null, signal))
    return true
  }
  const runs = new Map([['run-1', {
    child,
    deviceId: 'nas',
    provider: 'codex',
    threadId: `example-nas-${sessionId}`,
  }]])

  assert.equal(runHelpers.activeRunMatchesSession(runs, 'nas', 'codex', `example-nas-${sessionId}`), true)
  runHelpers.updateActiveRunThread(runs, 'run-1', child, `example-nas-${sessionId}`)
  await runHelpers.waitForRunClose(runs, 'run-1', 100)
  assert.equal(runs.has('run-1'), false)
})

test('stale child events cannot update or clear a replacement run', () => {
  const oldChild = {}
  const currentChild = {}
  const runs = new Map([['run-1', {
    child: currentChild,
    deviceId: 'nas',
    provider: 'codex',
    threadId: `example-nas-${sessionId}`,
  }]])

  runHelpers.updateActiveRunThread(runs, 'run-1', oldChild, 'example-nas-replacement')
  runHelpers.clearActiveRun(runs, 'run-1', oldChild)
  assert.equal(runs.get('run-1').threadId, `example-nas-${sessionId}`)
  assert.equal(runs.has('run-1'), true)
})

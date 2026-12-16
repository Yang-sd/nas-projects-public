import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { runInNewContext } from 'node:vm'
import test from 'node:test'

const sessionId = '11111111-2222-4333-8444-555555555555'
const fixturePath = path.resolve('tests/fixtures/claude-session.jsonl')
const configSource = readFileSync(path.resolve('vite.config.ts'), 'utf8')
const parserStart = configSource.indexOf('const parseClaudeTranscript =')
const parserEnd = configSource.indexOf('\n\nconst nasClaudePathAllowed', parserStart)
assert.ok(parserStart >= 0 && parserEnd > parserStart, 'Claude parser source must remain a self-contained block')
const parseClaudeTranscript = runInNewContext(`${configSource.slice(parserStart, parserEnd)}\nparseClaudeTranscript`)

test('Claude JSONL fixture tolerates partial lines and exposes only user/assistant text', () => {
  const workspaceRoot = '/var/services/homes/appuser/project/codex-mobile-test'
  const workspace = `${workspaceRoot}/project`
  const source = readFileSync(fixturePath, 'utf8').replaceAll('__WORKSPACE__', workspaceRoot)
  const session = parseClaudeTranscript(source, `/var/services/homes/appuser/.claude/projects/workspace/${sessionId}.jsonl`)

  assert.equal(session.id, sessionId)
  assert.equal(session.cwd, workspace)
  assert.equal(session.title, 'Project overview')
  assert.equal(session.model, 'claude-sonnet-4-5')
  assert.deepEqual(JSON.parse(JSON.stringify(session.messages.map(({ role, content }) => [role, content]))), [
    ['user', 'Summarize this project'],
    ['assistant', 'The project contains a web app.'],
  ])
})


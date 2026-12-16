import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { runInNewContext } from 'node:vm'
import test from 'node:test'

const configSource = readFileSync(path.resolve('vite.config.ts'), 'utf8')
const authStart = configSource.indexOf('const unifiedToken =')
const authEnd = configSource.indexOf('\n\nconst unifiedRequestAuthenticated', authStart)
assert.ok(authStart >= 0 && authEnd > authStart, 'Unified auth helpers must remain a self-contained block')
const authSource = configSource.slice(authStart, authEnd)
  .replace('const unifiedToken = (cookieHeader: string) =>', 'const unifiedToken = (cookieHeader) =>')
  .replace('const unifiedAuthResponseActive = async (response: Response) =>', 'const unifiedAuthResponseActive = async (response) =>')
  .replace('const unifiedSessionActive = async (req: Connect.IncomingMessage) =>', 'const unifiedSessionActive = async (req) =>')

const buildSessionCheck = (response, onFetch = () => {}) => runInNewContext(
  `${authSource}\nunifiedSessionActive`,
  {
    UNIFIED_COOKIE_NAME: 'exampleuser_session',
    UNIFIED_AUTH_CACHE: new Map(),
    UNIFIED_AUTH_TIMEOUT_MS: 1_000,
    UNIFIED_AUTH_URL: 'http://account-center/sso/api/me',
    fetch: async (...args) => { onFetch(...args); return response },
    AbortController,
    clearTimeout,
    setTimeout,
  },
)

const accountResponse = (status, contentType, payload) => ({
  status,
  headers: { get: (name) => name.toLowerCase() === 'content-type' ? contentType : null },
  json: async () => payload,
})

const request = { headers: { cookie: 'exampleuser_session=valid-token' } }

test('accepts only the account-center authenticated user response', async () => {
  const check = buildSessionCheck(accountResponse(200, 'application/json; charset=utf-8', { user: { id: 'user-1' } }))
  assert.equal(await check(request), true)
})

test('fails closed for invalid sessions, redirects, HTML, and incomplete JSON', async () => {
  const responses = [
    accountResponse(401, 'application/json', { error: '请先登录。' }),
    accountResponse(302, 'text/html', '<a href="/sso/login">login</a>'),
    accountResponse(200, 'text/html', '<h1>登录</h1>'),
    accountResponse(200, 'application/json', {}),
    accountResponse(200, 'application/json', { user: null }),
  ]

  for (const response of responses) {
    const check = buildSessionCheck(response)
    assert.equal(await check(request), false)
  }
})

test('does not follow redirects while validating the session', async () => {
  let options
  const check = buildSessionCheck(accountResponse(302, 'text/html', ''), (_url, fetchOptions) => { options = fetchOptions })
  assert.equal(await check(request), false)
  assert.equal(options.redirect, 'manual')
})

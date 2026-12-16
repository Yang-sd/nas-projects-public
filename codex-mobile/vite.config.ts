// @ts-nocheck
import { createRequire } from 'node:module'
import { randomUUID } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, readdirSync, realpathSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { spawn, spawnSync, type ChildProcess } from 'node:child_process'
import { networkInterfaces } from 'node:os'
import path from 'node:path'
import { defineConfig, type Connect, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import {
  codexProgressLabel as streamCodexProgressLabel,
  codexTextDelta,
  codexThreadIdFromEvent as streamCodexThreadIdFromEvent,
  formatRunDiagnostic,
  sanitizeRunDiagnostic,
  codexErrorMessage as streamCodexErrorMessage,
  isCodexTaskComplete as streamIsCodexTaskComplete,
} from './src/codex-stream-events.mjs'
import { claudeRunFailure, createClaudeRunStateStore, isSuccessfulClaudeResultEvent } from './src/claude-run-state.mjs'
import { isNasProjectInventoryRequest, nasProjectDirectoryNames, renderNasProjectInventoryPrompt } from './src/nas-project-inventory.mjs'
import { claudeNasPermissionArgs, codexNasPermissionArgs, isWithinNasProjectRoots, resolveWithinNasProjectRoots } from './src/nas-agent-permissions.mjs'
import { listReadableDirectories } from './src/nas-directory-browser.mjs'

// Node 20 (the Synology runtime) does not expose `node:sqlite`. The bridge
// needs small indexed reads and archive updates, so use the system sqlite3 CLI
// as a compatibility path while retaining the native implementation where it
// is available (Node 22+ on the desktop runtime).
type SqliteStatement = {
  all: (...params: unknown[]) => unknown[]
  get: (...params: unknown[]) => unknown
  run: (...params: unknown[]) => { changes?: number; lastInsertRowid?: number }
}
type SqliteDatabase = { prepare: (query: string) => SqliteStatement; close: () => void }
const nativeRequire = createRequire(import.meta.url)
const NativeDatabaseSync = (() => {
  try { return nativeRequire('node:sqlite').DatabaseSync as new (filePath: string, options?: unknown) => SqliteDatabase } catch { return undefined }
})()
const sqliteLiteral = (value: unknown) => typeof value === 'number' && Number.isFinite(value)
  ? String(value)
  : `'${String(value ?? '').replace(/'/g, "''")}'`
const bindSqliteParams = (query: string, params: unknown[]) => {
  let index = 0
  return query.replace(/\?/g, () => sqliteLiteral(params[index++]))
}
class CliDatabaseSync implements SqliteDatabase {
  constructor(private readonly filePath: string) {}
  prepare(query: string): SqliteStatement {
    const run = (params: unknown[]) => {
      const result = spawnSync(process.env.CODEX_MOBILE_SQLITE_BINARY?.trim() || 'sqlite3', [
        '-json', this.filePath, bindSqliteParams(query, params),
      ], { encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 })
      if (result.error || result.status !== 0) throw result.error || new Error(result.stderr?.trim() || 'sqlite3 查询失败')
      const output = result.stdout.trim()
      if (!output) return []
      const parsed = JSON.parse(output)
      return Array.isArray(parsed) ? parsed : []
    }
    return {
      all: (...params: unknown[]) => run(params),
      get: (...params: unknown[]) => run(params)[0],
      run: (...params: unknown[]) => {
        const result = spawnSync(process.env.CODEX_MOBILE_SQLITE_BINARY?.trim() || 'sqlite3', [
          this.filePath,
          `${bindSqliteParams(query, params)}; SELECT changes();`,
        ], { encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 })
        if (result.error || result.status !== 0) throw result.error || new Error(result.stderr?.trim() || 'sqlite3 写入失败')
        const lines = result.stdout.trim().split(/\s+/)
        const changes = Number(lines.at(-1) || 0)
        return { changes: Number.isFinite(changes) ? changes : undefined }
      },
    }
  }
  close() {}
}
const DatabaseSync = NativeDatabaseSync || CliDatabaseSync

const HOME = process.env.CODEX_MOBILE_HOME?.trim() || '/Users/exampleuser'
const CODEX_HOME = process.env.CODEX_HOME?.trim() || path.join(HOME, '.codex')
const NAS_HEALTH_URL = process.env.CODEX_MOBILE_NAS_HEALTH_URL?.trim() || 'http://192.0.2.10:8190/readyz'
const MAC_HEALTH_URL = process.env.CODEX_MOBILE_MAC_HEALTH_URL?.trim() || 'http://127.0.0.1:15721/health'
const BRIDGE_ENABLED = process.env.CODEX_MOBILE_LOCAL_BRIDGE !== '0'
const CODEX_BINARY = process.env.CODEX_MOBILE_CODEX_BINARY?.trim() || '/Applications/ChatGPT.app/Contents/Resources/codex'
const CODEX_STATE_DB = process.env.CODEX_MOBILE_STATE_DB?.trim() || ''
/** CC Switch keeps the same model directory used by the Codex desktop picker.
 * Keep this read-only and configurable so a gateway deployment can point at
 * its own CC Switch database without copying credentials into the bridge. */
const CC_SWITCH_DB = process.env.CODEX_MOBILE_CC_SWITCH_DB?.trim() || path.join(HOME, '.cc-switch', 'cc-switch.db')
const DESKTOP_MODEL_ORDER = ['gpt-5.6-sol', 'gpt-5.6-terra', 'gpt-5.6-luna', 'gpt-5.5', 'gpt-5.2']
const DESKTOP_MODEL_LABELS: Record<string, string> = {
  'gpt-5.6-sol': '5.6 Sol',
  'gpt-5.6-terra': '5.6 Terra',
  'gpt-5.6-luna': '5.6 Luna',
  'gpt-5.5': '5.5',
  'gpt-5.2': '5.2',
}
const NAS_SSH_TARGET = process.env.CODEX_MOBILE_NAS_SSH_TARGET?.trim() || 'example-nas'
const NAS_LOCAL_MODE = process.env.CODEX_MOBILE_NAS_LOCAL === '1'
// A NAS process must never treat its own Codex database as the Mac's local
// workspace. Enable this only when a real Mac Host Agent/database bridge is
// configured on the deployment host.
const MAC_LOCAL_BRIDGE_ENABLED = process.env.CODEX_MOBILE_MAC_LOCAL_BRIDGE
  ? process.env.CODEX_MOBILE_MAC_LOCAL_BRIDGE === '1'
  : !NAS_LOCAL_MODE
const NAS_CODEX_HOME = process.env.CODEX_MOBILE_NAS_CODEX_HOME?.trim() || '/var/services/homes/appuser/.codex'
const NAS_STATE_DB = process.env.CODEX_MOBILE_NAS_STATE_DB?.trim() || `${NAS_CODEX_HOME}/state_5.sqlite`
const NAS_PROJECT_ENV = process.env.CODEX_MOBILE_NAS_PROJECT_ENV?.trim() || '/var/services/homes/appuser/project/nas-ai-task-hub/.env'
const NAS_PROJECT_DISPLAY_NAME = process.env.CODEX_MOBILE_NAS_PROJECT_NAME?.trim() || ''
const NAS_REMOTE_PATH = process.env.CODEX_MOBILE_NAS_PATH?.trim() || '/var/services/homes/appuser/.local/bin:/var/packages/Node.js_v20/target/usr/local/bin:/usr/local/bin:/usr/bin:/bin'
const NAS_MODEL_ALLOWLIST = (process.env.CODEX_MOBILE_NAS_MODEL_IDS?.trim() || '')
  .split(',')
  .map((value) => value.trim())
  .filter((value) => /^[A-Za-z0-9._:/-]{1,128}$/.test(value))
const NAS_CODEX_BINARY = (() => {
  const value = process.env.CODEX_MOBILE_NAS_CODEX_BINARY?.trim() || 'codex'
  return /^[A-Za-z0-9._/-]+$/.test(value) ? value : 'codex'
})()
const NAS_CLAUDE_HOME = process.env.CODEX_MOBILE_NAS_CLAUDE_HOME?.trim() || '/var/services/homes/appuser/.claude'
const NAS_CLAUDE_PROJECTS = path.posix.join(NAS_CLAUDE_HOME, 'projects')
const NAS_SESSION_METADATA = process.env.CODEX_MOBILE_NAS_SESSION_METADATA?.trim()
  || process.env.CODEX_MOBILE_NAS_CLAUDE_METADATA?.trim()
  || path.posix.join(NAS_CODEX_HOME, 'codex-mobile-claude-sessions.json')
const NAS_CLAUDE_BINARY = (() => {
  const value = process.env.CODEX_MOBILE_NAS_CLAUDE_BINARY?.trim() || 'claude'
  return /^(?:[A-Za-z0-9._-]+|\/[A-Za-z0-9._/-]+)$/.test(value) ? value : 'claude'
})()
const NAS_CLAUDE_MODEL_IDS = (process.env.CODEX_MOBILE_NAS_CLAUDE_MODELS?.trim() || 'sonnet,opus,haiku')
  .split(',')
  .map((value) => value.trim())
  .filter((value) => /^[A-Za-z0-9._:/-]{1,128}$/.test(value))
const NAS_CLAUDE_DEFAULT_MODEL = process.env.CODEX_MOBILE_NAS_CLAUDE_DEFAULT_MODEL?.trim() || NAS_CLAUDE_MODEL_IDS[0] || ''
const NAS_CLAUDE_EFFORTS = ['low', 'medium', 'high', 'max']
const NAS_PROJECT_ROOTS = (process.env.CODEX_MOBILE_NAS_PROJECT_ROOTS?.trim()
  || '/')
  .split(',')
  .map((value) => path.posix.normalize(value.trim()))
  .filter((value) => value.startsWith('/'))
const NAS_CLAUDE_WORKSPACE_ROOTS = (process.env.CODEX_MOBILE_NAS_CLAUDE_WORKSPACE_ROOTS?.trim()
  || NAS_PROJECT_ROOTS.join(','))
  .split(',')
  .map((value) => path.posix.normalize(value.trim()))
  .filter((value) => value.startsWith('/'))
const NAS_CLAUDE_PROJECTS_ROOT = path.posix.normalize(process.env.CODEX_MOBILE_NAS_CLAUDE_PROJECTS_ROOT?.trim()
  || '/var/services/homes/appuser/project')
const MAX_BRIDGE_PROMPT_CHARS = 20_000
const BRIDGE_WRITE_ENABLED = process.env.CODEX_MOBILE_ENABLE_LOCAL_WRITE !== '0'
const BRIDGE_TOKEN = process.env.CODEX_MOBILE_BRIDGE_TOKEN?.trim() || ''
const PUBLIC_HOSTNAME = process.env.CODEX_MOBILE_PUBLIC_HOSTNAME?.trim().toLowerCase() || ''
const PUBLIC_READ_DISABLED = process.env.CODEX_MOBILE_PUBLIC_READ_DISABLED === '1'
const UNIFIED_AUTH_ENABLED = process.env.CODEX_MOBILE_UNIFIED_AUTH_ENABLED
  ? process.env.CODEX_MOBILE_UNIFIED_AUTH_ENABLED === '1'
  : PUBLIC_HOSTNAME === 'codex.example.com'
// A phone on the same private network is a supported local-bridge client.
// Public deployments keep this disabled by default and rely on unified auth
// or an explicit bridge token instead.
const ALLOW_LAN_WRITE = process.env.CODEX_MOBILE_ALLOW_LAN_WRITE
  ? process.env.CODEX_MOBILE_ALLOW_LAN_WRITE === '1'
  : !PUBLIC_HOSTNAME && !UNIFIED_AUTH_ENABLED
const UNIFIED_AUTH_URL = process.env.CODEX_MOBILE_UNIFIED_AUTH_URL?.trim() || 'http://127.0.0.1:8191/sso/api/me'
const UNIFIED_LOGIN_URL = process.env.CODEX_MOBILE_UNIFIED_LOGIN_URL?.trim() || 'https://gantt.example.com/sso/login'
const UNIFIED_COOKIE_NAME = process.env.ACCOUNT_CENTER_COOKIE_NAME?.trim() || 'exampleuser_session'
const UNIFIED_AUTH_CACHE = new Map<string, { expiresAt: number; active: boolean }>()
const UNIFIED_AUTH_TIMEOUT_MS = Math.max(1_000, Number(process.env.CODEX_MOBILE_UNIFIED_AUTH_TIMEOUT_MS || 5_000))
const RUN_TIMEOUT_MS = Math.max(60_000, Number(process.env.CODEX_MOBILE_RUN_TIMEOUT_MS || 15 * 60 * 1000))
const BRIDGE_RUN_TIMEOUT_MS = RUN_TIMEOUT_MS
type ActiveRun = {
  child: ChildProcess
  deviceId: 'mac' | 'nas'
  provider: 'codex' | 'claude'
  threadId: string
}
const activeRuns = new Map<string, ActiveRun>()
const claudeRunStates = createClaudeRunStateStore()
const sessionOperationLocks = new Set<string>()

const sessionOperationKey = (deviceId: string, provider: string, threadId: string) =>
  `${deviceId}:${provider}:${threadId.toLowerCase()}`
const acquireSessionOperationLock = (deviceId: string, provider: string, threadId: string) => {
  const key = sessionOperationKey(deviceId, provider, threadId)
  if (sessionOperationLocks.has(key)) return false
  sessionOperationLocks.add(key)
  return true
}
const releaseSessionOperationLock = (deviceId: string, provider: string, threadId: string) => {
  sessionOperationLocks.delete(sessionOperationKey(deviceId, provider, threadId))
}
const withSessionOperationLock = async <T>(
  deviceId: string,
  provider: string,
  threadId: string,
  operation: () => Promise<T>,
): Promise<T> => {
  if (!acquireSessionOperationLock(deviceId, provider, threadId)) throw new Error('该会话正在执行其他操作，请稍后重试')
  try {
    return await operation()
  } finally {
    releaseSessionOperationLock(deviceId, provider, threadId)
  }
}
const NAS_RUN_TIMEOUT_MS = RUN_TIMEOUT_MS

const activeRunMatchesSession = (runs, deviceId, provider, threadId) =>
  Array.from(runs.values()).some((run) => run.deviceId === deviceId
    && run.provider === provider
    && run.threadId.toLowerCase() === threadId.toLowerCase())

const updateActiveRunThread = (runs, runId, child, threadId) => {
  const run = runs.get(runId)
  if (run?.child === child) run.threadId = threadId
}

const clearActiveRun = (runs, runId, child) => {
  const run = runs.get(runId)
  if (run && (!child || run.child === child)) runs.delete(runId)
}

const waitForRunClose = (runs, runId, timeoutMs = 5_000) => {
  const run = runs.get(runId)
  if (!run) return Promise.resolve(false)
  const { child } = run
  return new Promise((resolve) => {
    let settled = false
    const finish = (closed) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      child.removeListener('close', onClose)
      if (closed) clearActiveRun(runs, runId, child)
      resolve(closed)
    }
    const onClose = () => finish(true)
    const timer = setTimeout(() => finish(false), timeoutMs)
    timer.unref?.()
    child.once('close', onClose)
    if (child.exitCode === null && child.signalCode === null) child.kill('SIGTERM')
  })
}

const bridgeRunId = (value: unknown) =>
  typeof value === 'string' && /^[A-Za-z0-9._:-]{1,128}$/.test(value.trim())
    ? value.trim()
    : `run-${randomUUID()}`

const isSessionRunning = (deviceId: string, provider: string, threadId: string) =>
  activeRunMatchesSession(activeRuns, deviceId, provider, threadId)

type JsonRecord = Record<string, unknown>

const json = (res: Connect.ServerResponse, status: number, body: unknown) => {
  // Middleware can be torn down while an async SSH/health operation is still
  // finishing (for example during a Vite restart or a mobile disconnect).
  // Treat a closed response as a no-op instead of throwing a second
  // `ERR_HTTP_HEADERS_SENT` error that can take down the dev server.
  if (res.headersSent || res.writableEnded || res.destroyed) return false
  const payload = JSON.stringify(body)
  res.statusCode = status
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.setHeader('Cache-Control', 'no-store')
  res.setHeader('X-Content-Type-Options', 'nosniff')
  res.end(payload)
  return true
}

const unifiedToken = (cookieHeader: string) => {
  const item = cookieHeader.split(';').map((part) => part.trim()).find((part) => part.startsWith(`${UNIFIED_COOKIE_NAME}=`))
  return item ? item.slice(UNIFIED_COOKIE_NAME.length + 1) : ''
}

const unifiedAuthResponseActive = async (response: Response) => {
  if (response.status !== 200 || !response.headers.get('content-type')?.toLowerCase().includes('application/json')) return false
  try {
    const payload = await response.json()
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return false
    const user = 'user' in payload ? payload.user : null
    return Boolean(user && typeof user === 'object' && !Array.isArray(user))
  } catch {
    return false
  }
}

const unifiedSessionActive = async (req: Connect.IncomingMessage) => {
  const cookieHeader = String(req.headers.cookie || '')
  const token = unifiedToken(cookieHeader)
  if (!token) return false
  const key = token.slice(0, 96)
  const cached = UNIFIED_AUTH_CACHE.get(key)
  if (cached && cached.expiresAt > Date.now()) return cached.active
  let active = false
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), UNIFIED_AUTH_TIMEOUT_MS)
  try {
    const response = await fetch(UNIFIED_AUTH_URL, { redirect: 'manual', signal: controller.signal, headers: { Accept: 'application/json', Cookie: cookieHeader } })
    active = await unifiedAuthResponseActive(response)
  } catch {
    active = false
  } finally {
    clearTimeout(timer)
  }
  UNIFIED_AUTH_CACHE.set(key, { active, expiresAt: Date.now() + 15_000 })
  return active
}

const unifiedRequestAuthenticated = (req: Connect.IncomingMessage) =>
  Boolean((req as Connect.IncomingMessage & { __codexUnifiedAuthVerified?: boolean }).__codexUnifiedAuthVerified)

const unifiedLoginRedirect = (req: Connect.IncomingMessage) => {
  const requestedHost = String(req.headers.host || '').split(',', 1)[0].trim()
  const requestedHostname = requestedHost.split(':')[0].trim().toLowerCase()
  const isConfiguredPublicHost = Boolean(PUBLIC_HOSTNAME) && requestedHostname === PUBLIC_HOSTNAME
  // Account-center return URLs are allowlisted by hostname. A direct NAS/IP
  // request therefore returns to the public hostname after login instead of
  // producing an unusable or unsafe IP return URL.
  const host = isConfiguredPublicHost
    ? requestedHost
    : (PUBLIC_HOSTNAME || requestedHost || 'codex.example.com')
  const protocol = isConfiguredPublicHost
    ? String(req.headers['x-forwarded-proto'] || 'https').split(',', 1)[0].trim() || 'https'
    : 'https'
  const requestUri = String(req.url || '/')
  return `${UNIFIED_LOGIN_URL}?return_to=${encodeURIComponent(`${protocol}://${host}${requestUri}`)}`
}

const trimText = (value: unknown, limit = 12_000) => {
  if (typeof value !== 'string') return ''
  const text = value.trim()
  return text.length > limit ? `${text.slice(0, limit)}\n\n[内容已截断]` : text
}

const sessionTitle = (value: unknown, fallback: string) => {
  const raw = trimText(value, 2_000)
  if (!raw) return fallback
  const wrappedInput = raw.match(/<input>\s*([\s\S]*?)\s*<\/input>/i)?.[1]
  const cleaned = (wrappedInput || raw)
    .replace(/<codex_delegation>[\s\S]*?<\/codex_delegation>/gi, '')
    .replace(/<environment_context>[\s\S]*?<\/environment_context>/gi, '')
    .replace(/\s+/g, ' ')
    .trim()
  return trimText(cleaned || fallback, 160)
}

const cleanSessionContent = (value: unknown) => {
  let text = typeof value === 'string' ? value : ''
  if (!text.trim()) return ''
  // Rollouts contain transport-level context that is useful to Codex itself
  // but is not part of the user's conversation. Remove it before exposing a
  // transcript through the browser bridge.
  const input = text.match(/<input>\s*([\s\S]*?)\s*<\/input>/i)?.[1]
  if (input) text = input
  text = text
    .replace(/<environment_context>[\s\S]*?<\/environment_context>/gi, '')
    .replace(/<app-context>[\s\S]*?<\/app-context>/gi, '')
    .replace(/<skills_instructions>[\s\S]*?<\/skills_instructions>/gi, '')
    .replace(/<permissions instructions>[\s\S]*?<\/permissions instructions>/gi, '')
    .replace(/<world_state>[\s\S]*?<\/world_state>/gi, '')
    .replace(/<codex_delegation>\s*<source_thread_id>[\s\S]*?<\/source_thread_id>\s*/gi, '')
    .replace(/<\/codex_delegation>/gi, '')
    .trim()
  return trimText(text)
}

const parseTomlValue = (filePath: string, key: string) => {
  try {
    const source = readFileSync(filePath, 'utf8')
    const match = source.match(new RegExp(`^\\s*${key}\\s*=\\s*["']([^"']+)["']`, 'm'))
    return match?.[1]?.trim()
  } catch {
    return undefined
  }
}

const slug = (value: string) => value
  .toLowerCase()
  .replace(/[^a-z0-9]+/g, '-')
  .replace(/^-|-$/g, '')
  .slice(0, 48) || 'workspace'

const shortHash = (value: string) => {
  let hash = 2166136261
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return (hash >>> 0).toString(36)
}

type ProjectManifest = {
  id: string
  name: string
  rootPaths: string[]
  deviceId: 'mac' | 'nas'
  branch: string
  color: string
}

type ProjectCatalog = {
  mac: ProjectManifest[]
  nas: ProjectManifest[]
  assignments: Record<string, string>
}

const normalizeMatchPath = (value: string, deviceId: 'mac' | 'nas') => {
  let normalized = value.trim().replace(/\\/g, '/').replace(/\/+$/, '') || '/'
  if (deviceId === 'nas') {
    // Synology exposes the same home through both mount prefixes depending on
    // whether a path came from SQLite or the SSH-side Codex process.
    normalized = normalized.replace(/^\/volume1\/homes\/appuser(?=\/|$)/, '/var/services/homes/appuser')
  }
  return normalized
}

const pathWithin = (candidate: string, root: string, deviceId: 'mac' | 'nas') => {
  const value = normalizeMatchPath(candidate, deviceId)
  const prefix = normalizeMatchPath(root, deviceId)
  return value === prefix || value.startsWith(`${prefix}/`)
}

const projectCatalog = (): ProjectCatalog => {
  const catalog: ProjectCatalog = { mac: [], nas: [], assignments: {} }
  const globalStatePath = path.join(CODEX_HOME, '.codex-global-state.json')
  try {
    const raw = JSON.parse(readFileSync(globalStatePath, 'utf8')) as JsonRecord
    const localProjects = raw['local-projects'] && typeof raw['local-projects'] === 'object'
      ? raw['local-projects'] as JsonRecord
      : {}
    Object.values(localProjects).forEach((value) => {
      if (!value || typeof value !== 'object') return
      const item = value as JsonRecord
      const roots = Array.isArray(item.rootPaths)
        ? item.rootPaths.filter((root): root is string => typeof root === 'string' && root.trim().length > 0)
        : []
      if (!roots.length) return
      catalog.mac.push({
        id: typeof item.id === 'string' && item.id ? item.id : `local-${slug(roots[0])}`,
        name: typeof item.name === 'string' && item.name.trim() ? item.name.trim() : path.basename(roots[0]) || 'Codex',
        rootPaths: roots,
        deviceId: 'mac',
        branch: '本地会话',
        color: '#5972bd',
      })
    })
    const remoteProjects = Array.isArray(raw['remote-projects']) ? raw['remote-projects'] : []
    remoteProjects.forEach((value) => {
      if (!value || typeof value !== 'object') return
      const item = value as JsonRecord
      const remotePath = typeof item.remotePath === 'string' ? item.remotePath.trim() : ''
      if (!remotePath) return
      const hostId = typeof item.hostId === 'string' ? item.hostId : ''
      const hostAlias = hostId.split(':').pop() || NAS_SSH_TARGET
      const configuredLabel = typeof item.label === 'string' && item.label.trim() ? item.label.trim() : path.basename(remotePath) || 'NAS Codex 工作区'
      // The current Codex desktop sidebar renders this configured project as
      // “NAS AI Task”; keep an explicit env override for other installations.
      const displayName = NAS_PROJECT_DISPLAY_NAME || (configuredLabel === 'NAS AI Task Hub' ? 'NAS AI Task' : configuredLabel)
      catalog.nas.push({
        id: typeof item.id === 'string' && item.id ? item.id : `remote-${slug(remotePath)}`,
        name: displayName,
        rootPaths: [remotePath],
        deviceId: 'nas',
        branch: hostAlias,
        color: '#e76f45',
      })
    })
    const assignments = raw['thread-project-assignments']
    if (assignments && typeof assignments === 'object') {
      Object.entries(assignments as JsonRecord).forEach(([threadId, value]) => {
        if (!value || typeof value !== 'object') return
        const projectId = (value as JsonRecord).projectId
        if (typeof projectId === 'string' && projectId) catalog.assignments[threadId] = projectId
      })
    }
  } catch {
    // The bridge can still serve sessions when the desktop state file is not
    // available (for example, on a standalone NAS appuserment).
  }

  if (!catalog.mac.length) {
    const defaultRoot = path.join(HOME, 'Documents', 'Codex')
    if (existsSync(defaultRoot)) {
      catalog.mac.push({
        id: 'local-default-codex',
        name: 'Codex',
        rootPaths: [defaultRoot],
        deviceId: 'mac',
        branch: '本地会话',
        color: '#5972bd',
      })
    }
  }

  // The NAS host does not persist the desktop Electron project manifest. Keep
  // a deterministic fallback based on its configured remote workspace.
  if (!catalog.nas.length && NAS_PROJECT_ENV) {
    const configuredPath = NAS_PROJECT_ENV.replace(/\/\.env$/, '')
    catalog.nas.push({
      id: `nas-config-${slug(configuredPath)}`,
      name: NAS_PROJECT_DISPLAY_NAME || 'NAS AI Task',
      rootPaths: [configuredPath],
      deviceId: 'nas',
      branch: NAS_SSH_TARGET,
      color: '#e76f45',
    })
  }
  return catalog
}

const projectDatabasePath = () => {
  const candidates = [
    CODEX_STATE_DB,
    path.join(CODEX_HOME, 'state_5.sqlite'),
    path.join(CODEX_HOME, 'sqlite', 'state_5.sqlite'),
  ].filter(Boolean)
  return Array.from(new Set(candidates)).find((candidate) => existsSync(candidate))
}

const fallbackProjectId = (deviceId: 'mac' | 'nas', cwd: string) =>
  `${deviceId}-project-${slug(cwd || 'workspace')}-${shortHash(cwd || 'workspace')}`

const resolveManifest = (catalog: ProjectCatalog, deviceId: 'mac' | 'nas', threadId: string, cwd: string) => {
  const candidates = catalog[deviceId]
  const assignedId = catalog.assignments[threadId]
  const assigned = assignedId ? candidates.find((project) => project.id === assignedId) : undefined
  if (assigned) return assigned
  const matched = candidates
    .filter((project) => project.rootPaths.some((root) => pathWithin(cwd, root, deviceId)))
    .sort((left, right) => Math.max(...left.rootPaths.map((root) => normalizeMatchPath(root, deviceId).length)) - Math.max(...right.rootPaths.map((root) => normalizeMatchPath(root, deviceId).length)))
    .pop()
  // Codex may deliberately keep a thread projectless. When there is only one
  // configured workspace on a device, grouping that thread there is the least
  // surprising mobile representation and avoids inventing cwd-based projects.
  return matched || (candidates.length === 1 ? candidates[0] : undefined)
}

const fallbackProjectName = (cwd: string, deviceId: 'mac' | 'nas') => {
  if (!cwd) return deviceId === 'nas' ? (NAS_PROJECT_DISPLAY_NAME || 'NAS AI Task') : 'Codex 工作区'
  const base = path.basename(cwd) || cwd
  const parent = path.basename(path.dirname(cwd))
  return parent && parent !== base ? `${base} · ${parent}` : base
}

const projectPath = (cwd: string) => {
  if (!cwd) return '~'
  const relative = path.relative(HOME, cwd)
  return relative && !relative.startsWith('..') ? `~/${relative}` : cwd
}

const isoFromSeconds = (value: unknown) => {
  const number = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(number) || number <= 0) return new Date().toISOString()
  return new Date(number < 10_000_000_000 ? number * 1000 : number).toISOString()
}

const extractText = (content: unknown) => {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return ''
  return content.map((part) => {
    if (typeof part === 'string') return part
    if (!part || typeof part !== 'object') return ''
    const item = part as JsonRecord
    if (item.type === 'input_text' || item.type === 'output_text' || item.type === 'text') {
      return typeof item.text === 'string' ? item.text : ''
    }
    return ''
  }).filter(Boolean).join('\n')
}

type SessionMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  createdAt: string
  model?: string
  reasoning?: string
}

const readSessionMessages = (rolloutPath: string, model?: string, reasoning?: string): SessionMessage[] => {
  if (!rolloutPath || !existsSync(rolloutPath)) return []
  try {
    const lines = readFileSync(rolloutPath, 'utf8').split(/\r?\n/).filter((line) => line.trim())
    const messages: SessionMessage[] = []
    let previousKey = ''
    for (let index = 0; index < lines.length; index += 1) {
      const line = lines[index]
      let event: JsonRecord
      try {
        event = JSON.parse(line) as JsonRecord
      } catch {
        continue
      }
      const payload = event.payload && typeof event.payload === 'object' ? event.payload as JsonRecord : {}
      let role: 'user' | 'assistant' | undefined
      let content = ''
      if (event.type === 'response_item' && payload.type === 'message') {
        const candidate = payload.role
        if (candidate === 'user' || candidate === 'assistant') role = candidate
        content = extractText(payload.content)
      } else if (event.type === 'event_msg' && payload.type === 'agent_message') {
        role = 'assistant'
        content = typeof payload.message === 'string' ? payload.message : ''
      }
      content = cleanSessionContent(content)
      if (!role || !content) continue
      const messageKey = `${role}\u0000${content}`
      // Codex writes an agent_message event and then a response_item for the
      // same assistant turn. Keep one transcript entry for that pair.
      if (messageKey === previousKey) continue
      previousKey = messageKey
      messages.push({
        id: `${path.basename(rolloutPath)}-${index}`,
        role,
        content,
        createdAt: typeof event.timestamp === 'string' ? event.timestamp : new Date().toISOString(),
        model,
        reasoning,
      })
    }
    return messages.slice(-80)
  } catch {
    return []
  }
}

// The desktop sidebar keeps user-assigned thread names in a lightweight index
// alongside SQLite metadata. It contains no prompt content or credentials and
// is the durable title source when a custom name exists.
const readLocalSessionNames = () => {
  const names: Record<string, string> = {}
  const indexPath = path.join(CODEX_HOME, 'session_index.jsonl')
  try {
    readFileSync(indexPath, 'utf8').split(/\r?\n/).forEach((line) => {
      if (!line.trim()) return
      try {
        const value = JSON.parse(line) as JsonRecord
        const id = typeof value.id === 'string' ? value.id : ''
        const name = typeof value.thread_name === 'string' ? value.thread_name.trim() : ''
        if (isUuid(id) && name) names[id.toLowerCase()] = name
      } catch {
        // Ignore a partially-written index line while Codex updates it.
      }
    })
  } catch {
    // Older Codex installations may not have the index yet.
  }
  return names
}

const readCodexSessions = (includeMessages = true) => {
  const databasePath = projectDatabasePath()
  if (!databasePath || !existsSync(databasePath)) return { projects: [], threads: [], source: 'unavailable' }
  try {
    const db = new DatabaseSync(databasePath, { readOnly: true })
    const rows = db.prepare(`
      SELECT id, rollout_path, created_at, updated_at, cwd, title, first_user_message,
             model, reasoning_effort, archived, git_branch, preview
      FROM threads
      ORDER BY COALESCE(updated_at_ms, updated_at * 1000) DESC
      LIMIT 500
    `).all() as Array<Record<string, unknown>>
    const catalog = projectCatalog()
    const sessionNames = readLocalSessionNames()
    const projectMap = new Map<string, JsonRecord>()
    const threads: JsonRecord[] = []
    for (const row of rows) {
      const cwd = typeof row.cwd === 'string' ? row.cwd : ''
      const threadId = String(row.id || '')
      const manifest = resolveManifest(catalog, 'mac', threadId, cwd)
      const projectId = manifest ? `mac-project-${slug(manifest.id)}` : fallbackProjectId('mac', cwd)
      const projectName = manifest?.name || fallbackProjectName(cwd, 'mac')
      const projectRoot = manifest?.rootPaths[0] || cwd
      if (!projectMap.has(projectId)) {
        projectMap.set(projectId, {
          id: projectId,
          name: projectName,
          path: projectPath(projectRoot),
          branch: manifest?.branch || (typeof row.git_branch === 'string' && row.git_branch ? row.git_branch : '本地会话'),
          deviceId: 'mac',
          color: '#5972bd',
          openTasks: 0,
          updatedAt: isoFromSeconds(row.updated_at),
          source: 'codex-local',
        })
      }
      const rolloutPath = typeof row.rollout_path === 'string' ? row.rollout_path : ''
      const model = typeof row.model === 'string' ? row.model : undefined
      const reasoning = typeof row.reasoning_effort === 'string' ? row.reasoning_effort : undefined
      const firstMessage = cleanSessionContent(trimText(row.first_user_message || row.preview || row.title, includeMessages ? 8_000 : 320))
      const messages = includeMessages ? readSessionMessages(rolloutPath, model, reasoning) : []
      if (includeMessages && !messages.length && firstMessage) {
        messages.push({
          id: `${String(row.id)}-first`,
          role: 'user',
          content: firstMessage,
          createdAt: isoFromSeconds(row.created_at),
          model,
          reasoning,
        })
      }
      threads.push({
        id: `codex-${threadId}`,
        // Prefer the same custom name shown by the desktop sidebar.  Fallback
        // to SQLite's title/first message for sessions not present in the
        // legacy index (newer Codex versions may omit that file).
        title: sessionTitle(sessionNames[threadId] || row.title || firstMessage, '未命名会话'),
        projectId,
        deviceId: 'mac',
        updatedAt: isoFromSeconds(row.updated_at),
        messages,
        archived: Boolean(row.archived),
        source: 'codex-local',
        readOnly: false,
        cwd,
        model,
        reasoning,
      })
    }
    db.close()
    return { projects: Array.from(projectMap.values()), threads, source: 'codex-local', metadataOnly: !includeMessages }
  } catch (error) {
    return { projects: [], threads: [], source: 'error', error: error instanceof Error ? error.message : '读取会话失败' }
  }
}

/** Return the persisted cwd for one local thread. The bridge never accepts a
 * caller-provided cwd, which keeps resume scoped to a session Codex already
 * knows about. */
const readCodexSession = (sessionId: string) => {
  const databasePath = projectDatabasePath()
  if (!databasePath || !existsSync(databasePath)) return undefined
  try {
    const db = new DatabaseSync(databasePath, { readOnly: true })
    const row = db.prepare('SELECT id, cwd FROM threads WHERE id = ? LIMIT 1').get(sessionId) as Record<string, unknown> | undefined
    db.close()
    if (!row) return undefined
    return { id: String(row.id), cwd: typeof row.cwd === 'string' ? row.cwd : HOME }
  } catch {
    return undefined
  }
}

const requestedMacCwd = (value: unknown) => {
  if (typeof value !== 'string' || !value.trim()) return undefined
  const raw = value.trim()
  const expanded = raw === '~' ? HOME : raw.startsWith('~/') ? path.join(HOME, raw.slice(2)) : raw
  const resolved = path.resolve(expanded)
  if (!pathWithin(resolved, HOME, 'mac') || !existsSync(resolved)) return undefined
  return resolved
}

type SshResult = { code: number | null; stdout: string; stderr: string }

/** Execute a fixed SSH command without interpolating caller-controlled values. */
const runSsh = (args: string[], input?: string, timeoutMs = 15_000): Promise<SshResult> => new Promise((resolve) => {
  const child = spawn('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', NAS_SSH_TARGET, ...args], {
    stdio: ['pipe', 'pipe', 'pipe'],
    env: process.env,
  })
  let stdout = ''
  let stderr = ''
  const timer = setTimeout(() => child.kill('SIGTERM'), timeoutMs)
  child.stdout.on('data', (chunk: Buffer) => { stdout += chunk.toString() })
  child.stderr.on('data', (chunk: Buffer) => { stderr += chunk.toString() })
  child.on('close', (code) => { clearTimeout(timer); resolve({ code, stdout, stderr }) })
  child.on('error', (error) => { clearTimeout(timer); resolve({ code: null, stdout, stderr: `${stderr}${error.message}` }) })
  if (input) child.stdin.write(input)
  child.stdin.end()
})

const isUuid = (value: unknown): value is string => typeof value === 'string'
  && /^(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}|00000000-0000-0000-0000-000000000000|ffffffff-ffff-ffff-ffff-ffffffffffff)$/i.test(value)
const nasSessionIdForThread = (provider: string, threadId: unknown) => {
  if (typeof threadId !== 'string') return undefined
  const prefix = provider === 'claude' ? 'nas-claude-' : 'example-nas-'
  const sessionId = threadId.startsWith(prefix) ? threadId.slice(prefix.length) : ''
  return isUuid(sessionId) ? sessionId.toLowerCase() : undefined
}
const isNasRolloutPath = (value: unknown): value is string => typeof value === 'string'
  && /^(?:\/volume1\/homes\/appuser|\/var\/services\/homes\/appuser)\/\.codex\/sessions\/\d{4}\/\d{2}\/\d{2}\/[A-Za-z0-9._-]+\.jsonl$/.test(value)

// Keep this parser self-contained: the SSH index reader serializes it to the
// NAS Node process so local and remote transcript reads use identical rules.
const parseClaudeTranscript = (source, filePath, fallbackTimestamp) => {
  const validUuid = (value) => typeof value === 'string'
    && /^(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}|00000000-0000-0000-0000-000000000000|ffffffff-ffff-ffff-ffff-ffffffffffff)$/i.test(value)
  const fallbackId = String(filePath).split('/').pop().replace(/\.jsonl$/i, '')
  const messages = []
  const seen = new Set()
  let id = validUuid(fallbackId) ? fallbackId.toLowerCase() : ''
  let cwd = ''
  let title = ''
  let model = ''
  let updatedAt = ''
  const defaultTimestamp = typeof fallbackTimestamp === 'string' && Number.isFinite(Date.parse(fallbackTimestamp))
    ? fallbackTimestamp
    : new Date().toISOString()
  const lines = String(source || '').split(/\r?\n/)
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index]
    if (!line.trim()) continue
    let event
    try { event = JSON.parse(line) } catch { continue }
    if (!event || typeof event !== 'object' || Array.isArray(event) || event.isSidechain === true) continue
    if (!id && validUuid(event.sessionId || event.session_id)) id = String(event.sessionId || event.session_id).toLowerCase()
    if (typeof event.cwd === 'string' && event.cwd.trim()) cwd = event.cwd.trim()
    const timestamp = typeof event.timestamp === 'string' && Number.isFinite(Date.parse(event.timestamp))
      ? event.timestamp
      : ''
    if (timestamp && (!updatedAt || timestamp > updatedAt)) updatedAt = timestamp
    if (event.type === 'custom-title') {
      const candidate = typeof event.customTitle === 'string' ? event.customTitle : event.title
      if (typeof candidate === 'string' && candidate.trim()) title = candidate.trim().slice(0, 160)
      continue
    }
    if (event.type !== 'user' && event.type !== 'assistant') continue
    const message = event.message && typeof event.message === 'object' ? event.message : {}
    if (event.type === 'assistant' && typeof message.model === 'string') model = message.model
    const content = typeof message.content === 'string'
      ? message.content
      : Array.isArray(message.content)
        ? message.content.map((block) => block && typeof block === 'object' && block.type === 'text' && typeof block.text === 'string' ? block.text : '').filter(Boolean).join('')
        : ''
    const cleanContent = typeof content === 'string' ? content.trim().slice(0, 12_000) : ''
    if (!cleanContent) continue
    const messageId = typeof event.uuid === 'string' && event.uuid.trim() ? event.uuid : `${id || fallbackId}-${index}`
    if (seen.has(messageId)) continue
    seen.add(messageId)
    messages.push({
      id: messageId,
      role: event.type,
      content: cleanContent,
      createdAt: timestamp || defaultTimestamp,
      model: model || undefined,
    })
  }
  if (!id && validUuid(fallbackId)) id = fallbackId.toLowerCase()
  if (!title) title = messages.find((message) => message.role === 'user')?.content.replace(/\s+/g, ' ').slice(0, 160) || '未命名会话'
  return { id, cwd, title, model, updatedAt, messages: messages.slice(-80) }
}

const nasClaudePathAllowed = (value: unknown) => {
  if (typeof value !== 'string' || !value.trim()) return false
  return isWithinNasProjectRoots(value, NAS_CLAUDE_WORKSPACE_ROOTS)
}

const requestedNasClaudeCwd = (value: unknown) => {
  if (typeof value !== 'string' || !value.trim()) return undefined
  const raw = value.trim()
  const expanded = raw === '~'
    ? '/var/services/homes/appuser'
    : raw.startsWith('~/')
      ? `/var/services/homes/appuser/${raw.slice(2)}`
      : raw
  const normalized = path.posix.normalize(expanded)
  if (!nasClaudePathAllowed(normalized)) return undefined
  if (NAS_LOCAL_MODE) {
    return resolveWithinNasProjectRoots(normalized, NAS_CLAUDE_WORKSPACE_ROOTS)
  }
  return normalized
}

let cachedNasRows: { at: number; rows: Array<Record<string, unknown>> } | undefined
let nasRowsInFlight: Promise<Array<Record<string, unknown>>> | undefined
let nasRowsGeneration = 0

const invalidateNasCodexIndex = (rolloutPath?: string) => {
  nasRowsGeneration += 1
  cachedNasRows = undefined
  nasRowsInFlight = undefined
  cachedNasSessionNames = undefined
  if (rolloutPath) nasRolloutCache.delete(rolloutPath)
}

const nasSqliteRows = async () => {
  // A single page load can ask for the index, capabilities and a resume
  // validation in quick succession. Reuse a very short-lived read-only
  // snapshot so a remote SSH transport is not opened for every request.
  if (cachedNasRows && Date.now() - cachedNasRows.at < 5_000) return cachedNasRows.rows
  if (nasRowsInFlight) return nasRowsInFlight
  const generation = nasRowsGeneration
  const query = `SELECT id, rollout_path, created_at, updated_at, cwd, title, first_user_message, model, reasoning_effort, archived, git_branch, preview FROM threads ORDER BY COALESCE(updated_at_ms, updated_at * 1000) DESC LIMIT 500;`
  const inFlight = (async () => {
    let rows: Array<Record<string, unknown>>
    if (NAS_LOCAL_MODE) {
      const db = new DatabaseSync(NAS_STATE_DB, { readOnly: true })
      try { rows = db.prepare(query).all() as Array<Record<string, unknown>> } finally { db.close() }
    } else {
      const script = `set -eu\nexport PATH=${NAS_REMOTE_PATH}\nsqlite3 -json ${JSON.stringify(NAS_STATE_DB)} ${JSON.stringify(query)}\n`
      const result = await runSsh(['bash', '-s'], script)
      if (result.code !== 0) throw new Error(result.stderr.trim() || 'NAS SQLite 查询失败')
      try { rows = JSON.parse(result.stdout) as Array<Record<string, unknown>> } catch { throw new Error('NAS SQLite 返回格式无效') }
    }
    if (generation === nasRowsGeneration) cachedNasRows = { at: Date.now(), rows }
    return rows
  })()
  nasRowsInFlight = inFlight
  try {
    return await inFlight
  } finally {
    if (nasRowsInFlight === inFlight) nasRowsInFlight = undefined
  }
}

let cachedNasSessionNames: { at: number; names: Record<string, string> } | undefined
let nasSessionIndexWriteQueue = Promise.resolve()
let localSessionIndexWriteQueue = Promise.resolve()
let nasSessionNamesGeneration = 0

const normalizeSessionRenameTitle = (value) => {
  if (typeof value !== 'string') throw new Error('会话名称必须是文本')
  const title = value.trim()
  if (!title || title.length > 160 || /[\u0000-\u001f\u007f]/.test(title)) {
    throw new Error('会话名称不能为空，且不能超过 160 个字符')
  }
  return title
}

const updateCodexSessionIndexSource = (source, sessionId, title) => {
  if (!isUuid(sessionId)) throw new Error('NAS Codex 会话 ID 无效')
  const normalizedId = sessionId.toLowerCase()
  const normalizedTitle = normalizeSessionRenameTitle(title)
  const text = typeof source === 'string' ? source : ''
  const newline = text.includes('\r\n') ? '\r\n' : '\n'
  const hadTrailingNewline = /(?:\r\n|\n)$/.test(text)
  const lines = text.split(/\r?\n/)
  let found = false
  const updated = lines.map((line) => {
    if (!line.trim()) return line
    let record
    try { record = JSON.parse(line) } catch { return line }
    if (!record || typeof record !== 'object' || Array.isArray(record)
      || typeof record.id !== 'string' || record.id.toLowerCase() !== normalizedId) return line
    found = true
    return JSON.stringify({ ...record, thread_name: normalizedTitle })
  })
  if (!found) {
    while (updated.length && updated[updated.length - 1] === '') updated.pop()
    updated.push(JSON.stringify({ id: normalizedId, thread_name: normalizedTitle }))
    return `${updated.join(newline)}${newline}`
  }
  const result = updated.join(newline)
  return hadTrailingNewline ? `${result}${newline}` : result
}

const writeCodexSessionIndexFile = (filePath, sessionId, title, io, suffix) => {
  const source = io.existsSync(filePath) ? io.readFileSync(filePath, 'utf8') : ''
  const mode = io.existsSync(filePath) ? io.statSync(filePath).mode & 0o777 : 0o600
  const updated = updateCodexSessionIndexSource(source, sessionId, title)
  const temporaryPath = `${filePath}.${suffix}.tmp`
  try {
    io.writeFileSync(temporaryPath, updated, { encoding: 'utf8', mode })
    io.renameSync(temporaryPath, filePath)
  } catch (error) {
    try { if (io.existsSync(temporaryPath)) io.unlinkSync(temporaryPath) } catch { /* Keep the original write error. */ }
    throw error
  }
  return updated
}

const nasSessionIndexWriterProgram = () => `
const fs = require('node:fs');
const isUuid = (value) => typeof value === 'string' && /^(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}|00000000-0000-0000-0000-000000000000|ffffffff-ffff-ffff-ffff-ffffffffffff)$/i.test(value);
const normalizeSessionRenameTitle = ${normalizeSessionRenameTitle.toString()};
const updateCodexSessionIndexSource = ${updateCodexSessionIndexSource.toString()};
const writeIndex = ${writeCodexSessionIndexFile.toString()};
const io = {
  existsSync: fs.existsSync,
  readFileSync: fs.readFileSync,
  statSync: fs.statSync,
  writeFileSync: fs.writeFileSync,
  renameSync: fs.renameSync,
  unlinkSync: fs.unlinkSync,
};
const filePath = process.argv[1];
const sessionId = process.argv[2];
const title = normalizeSessionRenameTitle(process.argv[3]);
writeIndex(filePath, sessionId, title, io, process.pid + '-' + Date.now());
`

const writeNasCodexSessionName = async (sessionId, title) => {
  const normalizedTitle = normalizeSessionRenameTitle(title)
  if (!isUuid(sessionId)) throw new Error('NAS Codex 会话 ID 无效')
  const operation = nasSessionIndexWriteQueue.then(async () => {
    const indexPath = path.posix.join(NAS_CODEX_HOME, 'session_index.jsonl')
    if (NAS_LOCAL_MODE) {
      mkdirSync(path.dirname(indexPath), { recursive: true })
      writeCodexSessionIndexFile(indexPath, sessionId, normalizedTitle, {
        existsSync,
        readFileSync,
        statSync,
        writeFileSync,
        renameSync,
        unlinkSync,
      }, `${process.pid}-${randomUUID()}`)
    } else {
      const program = Buffer.from(nasSessionIndexWriterProgram()).toString('base64')
      const encodedPath = Buffer.from(indexPath).toString('base64')
      const encodedId = Buffer.from(sessionId.toLowerCase()).toString('base64')
      const encodedTitle = Buffer.from(normalizedTitle).toString('base64')
      const script = [
        'set -eu',
        `export PATH=${NAS_REMOTE_PATH}`,
        `PROGRAM=$(printf %s ${program} | base64 -d)`,
        `TARGET=$(printf %s ${encodedPath} | base64 -d)`,
        `SESSION_ID=$(printf %s ${encodedId} | base64 -d)`,
        `TITLE=$(printf %s ${encodedTitle} | base64 -d)`,
        'mkdir -p -- "$(dirname -- "$TARGET")"',
        'node -e "$PROGRAM" "$TARGET" "$SESSION_ID" "$TITLE"',
        '',
      ].join('\n')
      const result = await runSsh(['bash', '-s'], script, 15_000)
      if (result.code !== 0) throw new Error(result.stderr.trim() || 'NAS Codex 会话名称保存失败')
    }
    nasSessionNamesGeneration += 1
    cachedNasSessionNames = undefined
  })
  nasSessionIndexWriteQueue = operation.then(() => undefined, () => undefined)
  return operation
}

const writeLocalCodexSessionName = async (sessionId, title) => {
  const normalizedTitle = normalizeSessionRenameTitle(title)
  if (!isUuid(sessionId)) throw new Error('本机 Codex 会话 ID 无效')
  const operation = localSessionIndexWriteQueue.then(async () => {
    const indexPath = path.join(CODEX_HOME, 'session_index.jsonl')
    mkdirSync(path.dirname(indexPath), { recursive: true })
    writeCodexSessionIndexFile(indexPath, sessionId, normalizedTitle, {
      existsSync,
      readFileSync,
      statSync,
      writeFileSync,
      renameSync,
      unlinkSync,
    }, `${process.pid}-${randomUUID()}`)
  })
  localSessionIndexWriteQueue = operation.then(() => undefined, () => undefined)
  return operation
}

const nasSessionNames = async () => {
  if (cachedNasSessionNames && Date.now() - cachedNasSessionNames.at < 30_000) return cachedNasSessionNames.names
  const generation = nasSessionNamesGeneration
  const names: Record<string, string> = {}
  const source = NAS_LOCAL_MODE
    ? (() => { try { return readFileSync(path.join(NAS_CODEX_HOME, 'session_index.jsonl'), 'utf8') } catch { return '' } })()
    : (await runSsh(['cat', '--', `${NAS_CODEX_HOME}/session_index.jsonl`], undefined, 10_000)).stdout
  source.split(/\r?\n/).forEach((line) => {
    if (!line.trim()) return
    try {
      const value = JSON.parse(line) as JsonRecord
      const id = typeof value.id === 'string' ? value.id : ''
      const name = typeof value.thread_name === 'string' ? value.thread_name.trim() : ''
      if (isUuid(id) && name) names[id.toLowerCase()] = name
    } catch {
      // Ignore a partially-written index line while Codex is updating it.
    }
  })
  if (generation === nasSessionNamesGeneration) cachedNasSessionNames = { at: Date.now(), names }
  return names
}

const readNasModelConfig = async () => {
  const script = `set -eu
FILE=${JSON.stringify(NAS_PROJECT_ENV)}
if [ -r "$FILE" ]; then
  grep -E '^(CC_SWITCH_PROVIDER_MODEL|OLLAMA_MODEL|AI_HUB_MODEL_ALIASES_JSON)=' "$FILE" || true
fi
`
  const result = NAS_LOCAL_MODE
    ? { code: 0, stdout: (() => { try { return readFileSync(NAS_PROJECT_ENV, 'utf8').split(/\r?\n/).filter((line) => /^(CC_SWITCH_PROVIDER_MODEL|OLLAMA_MODEL|AI_HUB_MODEL_ALIASES_JSON)=/.test(line)).join('\n') } catch { return '' } })() }
    : await runSsh(['bash', '-s'], script)
  if (result.code !== 0) return { providerModel: '', ollamaModel: '', aliases: {} as Record<string, string> }
  let providerModel = ''
  let ollamaModel = ''
  let aliases: Record<string, string> = {}
  for (const line of result.stdout.split(/\r?\n/).filter(Boolean)) {
    const separator = line.indexOf('=')
    if (separator < 1) continue
    const key = line.slice(0, separator)
    const value = line.slice(separator + 1).trim()
    if (key === 'CC_SWITCH_PROVIDER_MODEL') providerModel = value
    if (key === 'OLLAMA_MODEL') ollamaModel = value
    if (key === 'AI_HUB_MODEL_ALIASES_JSON') {
      try {
        const parsed = JSON.parse(value) as unknown
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
          aliases = Object.entries(parsed as Record<string, unknown>).reduce<Record<string, string>>((out, [name, model]) => {
            if (typeof model === 'string' && /^[A-Za-z0-9._:/-]{1,128}$/.test(model)) out[name] = model
            return out
          }, {})
        }
      } catch {
        // A malformed alias map should not hide the configured models.
      }
    }
  }
  return {
    providerModel: /^[A-Za-z0-9._:/-]{1,128}$/.test(providerModel) ? providerModel : '',
    ollamaModel: /^[A-Za-z0-9._:/-]{1,128}$/.test(ollamaModel) ? ollamaModel : '',
    aliases,
  }
}

/**
 * The CC Switch OpenAI-compatible `/v1/models` endpoint intentionally returns
 * an empty list for this proxy.  The desktop picker is backed by CC Switch's
 * read-only `model_pricing` catalog instead, so use that catalog as a
 * capability source and never read auth/provider settings here.
 */
const readCcSwitchModelCatalog = () => {
  const details: Record<string, { id: string; label: string; provider: string; source: string }> = {}
  try {
    if (!existsSync(CC_SWITCH_DB)) return details
    const db = new DatabaseSync(CC_SWITCH_DB, { readOnly: true })
    const rows = db.prepare('SELECT model_id, display_name FROM model_pricing').all() as Array<Record<string, unknown>>
    db.close()
    for (const row of rows) {
      const id = typeof row.model_id === 'string' ? row.model_id.trim() : ''
      if (!id || !/^[A-Za-z0-9._:/-]{1,128}$/.test(id)) continue
      const displayName = typeof row.display_name === 'string' ? row.display_name.trim() : ''
      details[id] = {
        id,
        label: DESKTOP_MODEL_LABELS[id] || displayName || id,
        provider: 'CC Switch',
        source: 'CC Switch model_pricing',
      }
    }
  } catch {
    // A missing/locked CC Switch DB must never prevent the bridge from
    // returning the model configured in Codex config.toml.
  }
  return details
}

const mergeModelIds = (configuredModel: string, discovered: unknown, catalog: ReturnType<typeof readCcSwitchModelCatalog>) => {
  const ids = Array.isArray(discovered)
    ? discovered.map((item) => typeof item === 'string'
      ? item
      : (item && typeof item === 'object' && typeof (item as JsonRecord).id === 'string' ? (item as JsonRecord).id : '')).filter(Boolean)
    : []
  // Keep the same five entries and order shown by the Codex desktop picker
  // when the provider does not advertise `/v1/models`.
  const desktopIds = DESKTOP_MODEL_ORDER.filter((id) => catalog[id])
  return Array.from(new Set([...
    desktopIds,
    ...ids,
    configuredModel,
  ].filter((id): id is string => typeof id === 'string' && /^[A-Za-z0-9._:/-]{1,128}$/.test(id))))
}

const nasRolloutCache = new Map<string, { at: number; source: string }>()

const readNasRollout = async (rolloutPath: string) => {
  if (!rolloutPath || !isNasRolloutPath(rolloutPath)) return ''
  const cached = nasRolloutCache.get(rolloutPath)
  if (cached && Date.now() - cached.at < 30_000) return cached.source
  let source = ''
  if (NAS_LOCAL_MODE) {
    try { source = readFileSync(rolloutPath, 'utf8') } catch { source = '' }
  } else {
    const result = await runSsh(['cat', '--', rolloutPath], undefined, 20_000)
    source = result.code === 0 ? result.stdout : ''
  }
  // Do not retain unexpectedly large rollouts in the Vite process. Normal
  // Codex sessions are small enough for a short cache and benefit greatly on
  // a phone reopening the same conversation.
  if (source.length <= 4 * 1024 * 1024) nasRolloutCache.set(rolloutPath, { at: Date.now(), source })
  return source
}

const readNasSessionMessages = async (rolloutPath: string, model?: string, reasoning?: string): Promise<SessionMessage[]> => {
  const source = await readNasRollout(rolloutPath)
  if (!source) return []
  const messages: SessionMessage[] = []
  let previousKey = ''
  const lines = source.split(/\r?\n/).filter((line) => line.trim())
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index]
    let event: JsonRecord
    try { event = JSON.parse(line) as JsonRecord } catch { continue }
    const payload = event.payload && typeof event.payload === 'object' ? event.payload as JsonRecord : {}
    let role: 'user' | 'assistant' | undefined
    let content = ''
    if (event.type === 'response_item' && payload.type === 'message') {
      const candidate = payload.role
      if (candidate === 'user' || candidate === 'assistant') role = candidate
      content = extractText(payload.content)
    } else if (event.type === 'event_msg' && payload.type === 'agent_message') {
      role = 'assistant'; content = typeof payload.message === 'string' ? payload.message : ''
    }
    content = cleanSessionContent(content)
    if (!role || !content) continue
    const messageKey = `${role}\u0000${content}`
    if (messageKey === previousKey) continue
    previousKey = messageKey
    messages.push({ id: `${path.basename(rolloutPath)}-${index}`, role, content, createdAt: typeof event.timestamp === 'string' ? event.timestamp : new Date().toISOString(), model, reasoning })
  }
  return messages.slice(-80)
}

const nasProjectPath = (cwd: string) => cwd.replace(/^\/volume1\/homes\/appuser/, '~').replace(/^\/var\/services\/homes\/appuser/, '~')

const readNasCodexSessions = async (includeMessages = true) => {
  const [rows, sessionNames, lifecycle] = await Promise.all([
    nasSqliteRows(),
    nasSessionNames(),
    readClaudeArchiveMetadata(),
  ])
  const catalog = projectCatalog()
  const projectMap = new Map<string, JsonRecord>()
  const threads: JsonRecord[] = []
  for (const row of rows) {
    const id = String(row.id || '')
    if (!isUuid(id)) continue
    const cwd = typeof row.cwd === 'string' ? row.cwd : ''
    const manifest = resolveManifest(catalog, 'nas', id, cwd)
    const projectId = manifest ? `nas-project-${slug(manifest.id)}` : fallbackProjectId('nas', cwd)
    if (!projectMap.has(projectId)) projectMap.set(projectId, {
      id: projectId,
      name: manifest?.name || fallbackProjectName(cwd, 'nas'),
      path: nasProjectPath(manifest?.rootPaths[0] || cwd),
      branch: manifest?.branch || (typeof row.git_branch === 'string' && row.git_branch ? row.git_branch : 'NAS 会话'),
      deviceId: 'nas',
      color: '#e76f45',
      openTasks: 0,
      updatedAt: isoFromSeconds(row.updated_at),
      source: 'codex-nas',
    })
    const sessionMetadata = lifecycle[id.toLowerCase()]
    const model = sessionMetadata?.model ?? (typeof row.model === 'string' ? row.model : undefined)
    const reasoning = sessionMetadata?.reasoning ?? (typeof row.reasoning_effort === 'string' ? row.reasoning_effort : undefined)
    const rolloutPath = typeof row.rollout_path === 'string' ? row.rollout_path : ''
    const firstMessage = cleanSessionContent(trimText(row.first_user_message || row.preview || row.title, includeMessages ? 8_000 : 320))
    const messages = includeMessages ? await readNasSessionMessages(rolloutPath, model, reasoning) : []
    if (includeMessages && !messages.length && firstMessage) messages.push({ id: `${id}-first`, role: 'user', content: firstMessage, createdAt: isoFromSeconds(row.created_at), model, reasoning })
    threads.push({ id: `example-nas-${id}`, title: sessionTitle(sessionNames[id.toLowerCase()] || row.title || firstMessage, '未命名会话'), projectId, deviceId: 'nas', updatedAt: isoFromSeconds(row.updated_at), messages, archived: Boolean(row.archived), bucket: sessionMetadata?.trashed ? 'trash' : row.archived ? 'archived' : 'active', source: 'codex-nas', readOnly: false, cwd, model, reasoning })
  }
  return { projects: Array.from(projectMap.values()), threads, source: 'codex-nas', metadataOnly: !includeMessages }
}

const normalizeNasSessionMetadata = (source) => {
  const parsed = JSON.parse(source)
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('NAS 会话状态文件格式无效')
  return Object.entries(parsed).reduce((out, [id, value]) => {
    if (!isUuid(id)) throw new Error('NAS 会话状态文件包含无效会话 ID')
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('NAS 会话状态文件包含无效记录')
    if (Object.keys(value).some((key) => !['archived', 'trashed', 'model', 'reasoning', 'title'].includes(key))) throw new Error('NAS 会话状态文件包含未知字段')
    if (value.archived !== undefined && typeof value.archived !== 'boolean') throw new Error('NAS 会话状态文件包含无效 archived 状态')
    if (value.trashed !== undefined && typeof value.trashed !== 'boolean') throw new Error('NAS 会话状态文件包含无效 trashed 状态')
    const archived = value.archived === true
    const trashed = value.trashed === true
    if (value.model !== undefined && (typeof value.model !== 'string' || !/^[A-Za-z0-9._:/-]{1,128}$/.test(value.model))) throw new Error('NAS 会话状态文件包含无效 model')
    if (value.reasoning !== undefined && (typeof value.reasoning !== 'string' || !/^(none|minimal|low|medium|high|xhigh|max|ultra)$/.test(value.reasoning))) throw new Error('NAS 会话状态文件包含无效 reasoning')
    const model = value.model
    const reasoning = value.reasoning
    if (value.title !== undefined && (typeof value.title !== 'string' || !value.title.trim() || value.title.length > 160 || /[\u0000-\u001f\u007f]/.test(value.title))) throw new Error('NAS 会话状态文件包含无效 title')
    const title = value.title ? normalizeSessionRenameTitle(value.title) : ''
    if (archived || trashed || model || reasoning || title) out[id.toLowerCase()] = {
      ...(archived ? { archived: true } : {}),
      ...(trashed ? { trashed: true } : {}),
      ...(model ? { model } : {}),
      ...(reasoning ? { reasoning } : {}),
      ...(title ? { title } : {}),
    }
    return out
  }, {})
}

const updateNasSessionArchiveState = (metadata, sessionId, archived) => {
  if (!isUuid(sessionId)) throw new Error('NAS 会话 ID 无效')
  const key = sessionId.toLowerCase()
  const current = metadata[key] || {}
  const next = { ...current, ...(archived ? { archived: true } : {}) }
  if (!archived) delete next.archived
  if (Object.keys(next).length) metadata[key] = next
  else delete metadata[key]
  return metadata
}

const updateNasSessionTrashState = (metadata, sessionId, trashed) => {
  if (!isUuid(sessionId)) throw new Error('NAS 会话 ID 无效')
  const key = sessionId.toLowerCase()
  const current = metadata[key] || {}
  const next = { ...current, ...(trashed ? { trashed: true } : {}) }
  if (!trashed) delete next.trashed
  if (Object.keys(next).length) metadata[key] = next
  else delete metadata[key]
  return metadata
}

const updateNasSessionRunPreferences = (metadata, sessionId, preferences) => {
  if (!isUuid(sessionId)) throw new Error('NAS 会话 ID 无效')
  if (!preferences || !/^[A-Za-z0-9._:/-]{1,128}$/.test(preferences.model)
    || !/^(none|minimal|low|medium|high|xhigh|max|ultra)$/.test(preferences.reasoning)) throw new Error('模型或推理强度参数无效')
  const key = sessionId.toLowerCase()
  metadata[key] = { ...(metadata[key] || {}), model: preferences.model, reasoning: preferences.reasoning }
  return metadata
}

const updateNasSessionTitle = (metadata, sessionId, title) => {
  if (!isUuid(sessionId)) throw new Error('NAS 会话 ID 无效')
  const normalizedTitle = normalizeSessionRenameTitle(title)
  const key = sessionId.toLowerCase()
  metadata[key] = { ...(metadata[key] || {}), title: normalizedTitle }
  return metadata
}

const readClaudeArchiveMetadata = async () => {
  let source = '{}'
  if (NAS_LOCAL_MODE) {
    if (existsSync(NAS_SESSION_METADATA)) source = readFileSync(NAS_SESSION_METADATA, 'utf8')
  } else {
    const encodedPath = Buffer.from(NAS_SESSION_METADATA).toString('base64')
    const script = `set -eu\nTARGET=$(printf %s ${encodedPath} | base64 -d)\nif [ -e "$TARGET" ]; then cat -- "$TARGET"; else printf '{}'; fi\n`
    const result = await runSsh(['bash', '-s'], script, 10_000)
    if (result.code !== 0) throw new Error(result.stderr.trim() || '读取 NAS 会话状态失败')
    source = result.stdout
  }
  return normalizeNasSessionMetadata(source)
}

const claudeRemoteIndexProgram = () => `
const fs = require('node:fs');
const path = require('node:path');
const parse = ${parseClaudeTranscript.toString()};
const root = process.argv[1];
const includeMessages = process.argv[2] !== '0';
const roots = ${JSON.stringify(NAS_CLAUDE_WORKSPACE_ROOTS.map((value) => path.posix.normalize(value)))}.map((value) => path.resolve(value));
const validUuid = (value) => typeof value === 'string' && /^(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}|00000000-0000-0000-0000-000000000000|ffffffff-ffff-ffff-ffff-ffffffffffff)$/i.test(value);
const allowedCwd = (value) => {
  if (typeof value !== 'string' || !value) return false;
  const cwd = path.resolve(value);
  return roots.some((base) => cwd === base || cwd.startsWith(base + path.sep));
};
let sessions = [];
try {
  const projects = fs.readdirSync(root, { withFileTypes: true }).filter((entry) => entry.isDirectory()).slice(0, 300);
  for (const project of projects) {
    const projectPath = path.join(root, project.name);
    let files = [];
    try { files = fs.readdirSync(projectPath, { withFileTypes: true }).filter((entry) => entry.isFile() && entry.name.endsWith('.jsonl')); } catch { continue; }
    for (const file of files.slice(0, 500)) {
      const fullPath = path.join(projectPath, file.name);
      try {
        const stat = fs.statSync(fullPath);
        if (stat.size > 4 * 1024 * 1024) continue;
        const item = parse(fs.readFileSync(fullPath, 'utf8'), fullPath, stat.mtime.toISOString());
        if (!validUuid(item.id) || !allowedCwd(item.cwd)) continue;
        if (!item.updatedAt) item.updatedAt = stat.mtime.toISOString();
        if (!includeMessages) item.messages = [];
        sessions.push(item);
      } catch { /* Ignore unreadable or partially-written transcripts. */ }
    }
  }
} catch { /* A missing projects directory is an empty history. */ }
sessions.sort((left, right) => String(right.updatedAt).localeCompare(String(left.updatedAt)));
const limited = [];
let bytes = 0;
for (const item of sessions.slice(0, 500)) {
  const encoded = JSON.stringify(item);
  bytes += Buffer.byteLength(encoded);
  if (bytes > 8 * 1024 * 1024) break;
  limited.push(item);
}
process.stdout.write(JSON.stringify(limited));
`

const readNasClaudeSessions = async (includeMessages = true) => {
  let sessions = []
  if (NAS_LOCAL_MODE) {
    try {
      const projects = readdirSync(NAS_CLAUDE_PROJECTS, { withFileTypes: true }).filter((entry) => entry.isDirectory()).slice(0, 300)
      for (const project of projects) {
        const projectPath = path.join(NAS_CLAUDE_PROJECTS, project.name)
        let files = []
        try { files = readdirSync(projectPath, { withFileTypes: true }).filter((entry) => entry.isFile() && entry.name.endsWith('.jsonl')) } catch { continue }
        for (const file of files.slice(0, 500)) {
          const transcriptPath = path.join(projectPath, file.name)
          try {
            const stat = statSync(transcriptPath)
            if (stat.size > 4 * 1024 * 1024) continue
            const session = parseClaudeTranscript(readFileSync(transcriptPath, 'utf8'), transcriptPath, stat.mtime.toISOString())
            if (!isUuid(session.id) || !nasClaudePathAllowed(session.cwd)) continue
            if (!session.updatedAt) session.updatedAt = stat.mtime.toISOString()
            if (!includeMessages) session.messages = []
            sessions.push(session)
          } catch { /* Ignore unreadable or partially-written transcripts. */ }
        }
      }
    } catch { /* A missing projects directory is an empty history. */ }
    sessions.sort((left, right) => String(right.updatedAt).localeCompare(String(left.updatedAt)))
    sessions = sessions.slice(0, 500)
  } else {
    const program = Buffer.from(claudeRemoteIndexProgram()).toString('base64')
    const root = Buffer.from(NAS_CLAUDE_PROJECTS).toString('base64')
    const script = [
      'set -eu',
      `export PATH=${NAS_REMOTE_PATH}`,
      `PROGRAM=$(printf %s ${program} | base64 -d)`,
      `ROOT=$(printf %s ${root} | base64 -d)`,
      `node -e "$PROGRAM" "$ROOT" ${includeMessages ? '1' : '0'}`,
      '',
    ].join('\n')
    const result = await runSsh(['bash', '-s'], script, 30_000)
    if (result.code !== 0) throw new Error(result.stderr.trim() || '读取 NAS Claude 会话失败')
    try { sessions = JSON.parse(result.stdout) as typeof sessions } catch { throw new Error('NAS Claude 会话索引格式无效') }
  }
  const lifecycle = await readClaudeArchiveMetadata()
  const catalog = projectCatalog()
  const projectMap = new Map<string, JsonRecord>()
  const threads: JsonRecord[] = []
  for (const session of sessions) {
    if (!isUuid(session.id) || !nasClaudePathAllowed(session.cwd)) continue
    const id = session.id.toLowerCase()
    const manifest = resolveManifest(catalog, 'nas', id, session.cwd)
    const projectId = manifest ? `nas-claude-project-${slug(manifest.id)}` : `nas-claude-project-${slug(session.cwd)}`
    if (!projectMap.has(projectId)) projectMap.set(projectId, {
      id: projectId,
      name: manifest?.name || path.posix.basename(session.cwd) || 'Claude Code',
      path: nasProjectPath(manifest?.rootPaths[0] || session.cwd),
      branch: manifest?.branch || 'Claude Code',
      deviceId: 'nas',
      color: '#d28b54',
      openTasks: 0,
      updatedAt: session.updatedAt || new Date().toISOString(),
      source: 'claude-nas',
    })
    threads.push({
      id: `nas-claude-${id}`,
      title: lifecycle[id]?.title || session.title || '未命名会话',
      projectId,
      deviceId: 'nas',
      provider: 'claude',
      updatedAt: session.updatedAt || new Date().toISOString(),
      messages: includeMessages ? session.messages || [] : [],
      archived: Boolean(lifecycle[id]?.archived),
      bucket: lifecycle[id]?.trashed ? 'trash' : lifecycle[id]?.archived ? 'archived' : 'active',
      source: 'claude-nas',
      readOnly: false,
      cwd: session.cwd,
      model: lifecycle[id]?.model || session.model || undefined,
      reasoning: lifecycle[id]?.reasoning || undefined,
    })
  }
  return { projects: Array.from(projectMap.values()), threads, source: 'claude-nas', metadataOnly: !includeMessages }
}

const writeClaudeArchiveMetadata = async (metadata: Record<string, { archived?: boolean; trashed?: boolean; model?: string; reasoning?: string; title?: string }>) => {
  const encoded = Buffer.from(JSON.stringify(metadata, null, 2)).toString('base64')
  if (NAS_LOCAL_MODE) {
    mkdirSync(path.dirname(NAS_SESSION_METADATA), { recursive: true })
    const temporaryPath = `${NAS_SESSION_METADATA}.${process.pid}.${randomUUID()}.tmp`
    writeFileSync(temporaryPath, Buffer.from(encoded, 'base64'))
    renameSync(temporaryPath, NAS_SESSION_METADATA)
    return
  }
  const targetPath = NAS_SESSION_METADATA
  const temporaryPath = `${targetPath}.${process.pid}.${randomUUID()}.tmp`
  const encodedTarget = Buffer.from(targetPath).toString('base64')
  const encodedTemporary = Buffer.from(temporaryPath).toString('base64')
  const script = [
    'set -eu',
    `DATA=$(printf %s ${encoded} | base64 -d)`,
    `TARGET=$(printf %s ${encodedTarget} | base64 -d)`,
    `TEMPORARY=$(printf %s ${encodedTemporary} | base64 -d)`,
    'mkdir -p -- "$(dirname -- "$TARGET")"',
    'printf %s "$DATA" > "$TEMPORARY"',
    'mv -f -- "$TEMPORARY" "$TARGET"',
    '',
  ].join('\n')
  const result = await runSsh(['bash', '-s'], script, 15_000)
  if (result.code !== 0) throw new Error(result.stderr.trim() || '写入 NAS 会话状态失败')
}

let nasSessionMetadataWriteQueue = Promise.resolve()
const updateNasSessionMetadata = (update) => {
  const operation = nasSessionMetadataWriteQueue.then(async () => {
    const metadata = await readClaudeArchiveMetadata()
    update(metadata)
    await writeClaudeArchiveMetadata(metadata)
  })
  nasSessionMetadataWriteQueue = operation.then(() => undefined, () => undefined)
  return operation
}

const archiveNasClaudeSession = async (sessionId: string, archived: boolean) => {
  if (!isUuid(sessionId)) throw new Error('NAS Claude 会话 ID 无效')
  const threadId = `nas-claude-${sessionId.toLowerCase()}`
  await withSessionOperationLock('nas', 'claude', threadId, async () => {
    if (isSessionRunning('nas', 'claude', threadId)) throw new Error('会话仍在运行，请结束运行后再归档')
    const snapshot = await readNasClaudeSessions(false)
    if (!snapshot.threads.some((thread) => thread.id === threadId)) throw new Error('NAS 不存在该 Claude 会话')
    await updateNasSessionMetadata((metadata) => updateNasSessionArchiveState(metadata, sessionId, archived))
  })
}

const setNasSessionTrashed = async (provider, threadId, trashed) => {
  const match = provider === 'claude'
    ? threadId.match(/^nas-claude-([0-9a-f-]{36})$/i)
    : threadId.match(/^example-nas-([0-9a-f-]{36})$/i)
  if (!match || !isUuid(match[1])) throw new Error(`NAS ${provider === 'claude' ? 'Claude' : 'Codex'} 会话 ID 无效`)
  const sessionId = match[1].toLowerCase()
  return withSessionOperationLock('nas', provider, threadId, async () => {
    if (isSessionRunning('nas', provider, threadId)) throw new Error('会话仍在运行，请结束运行后再移动到废纸篓')
    const snapshot = provider === 'claude' ? await readNasClaudeSessions(false) : await readNasCodexSessions(false)
    if (!snapshot.threads.some((thread) => thread.id.toLowerCase() === threadId.toLowerCase())) throw new Error('NAS 不存在该会话')
    await updateNasSessionMetadata((metadata) => updateNasSessionTrashState(metadata, sessionId, trashed))
    return { threadId, trashed }
  })
}

const setNasSessionPreferences = async (provider, threadId, preferences) => {
  const sessionId = nasSessionIdForThread(provider, threadId)
  if (!sessionId) throw new Error('NAS 会话 ID 无效')
  return withSessionOperationLock('nas', provider, threadId, async () => {
    if (isSessionRunning('nas', provider, threadId)) throw new Error('会话仍在运行，请结束运行后再修改模型设置')
    const snapshot = provider === 'claude' ? await readNasClaudeSessions(false) : await readNasCodexSessions(false)
    const session = snapshot.threads.find((thread) => thread.id.toLowerCase() === threadId.toLowerCase())
    if (!session) throw new Error('NAS 不存在该会话')
    if (session.bucket === 'trash') throw new Error('请先从废纸篓恢复会话，再修改模型设置')
    if (provider === 'claude') {
      if (!NAS_CLAUDE_MODEL_IDS.includes(preferences.model) || !NAS_CLAUDE_EFFORTS.includes(preferences.reasoning)) {
        throw new Error('Claude 模型或强度不在 NAS allowlist 中')
      }
    } else {
      const capabilities = await capabilitiesFor('nas')
      if (!preferences.model || !isAllowedNasCodexPreference(capabilities, preferences.model, preferences.reasoning)) {
        throw new Error('Codex 模型或推理强度不在 NAS 能力列表中')
      }
    }
    await updateNasSessionMetadata((metadata) => updateNasSessionRunPreferences(metadata, sessionId, preferences))
    return { threadId, model: preferences.model, reasoning: preferences.reasoning }
  })
}

const renameSession = async (deviceId, provider, threadId, title) => {
  if (provider !== 'codex' && provider !== 'claude') throw new Error('不支持的 AI provider')
  const normalizedTitle = normalizeSessionRenameTitle(title)
  if (deviceId === 'mac') {
    const match = provider === 'codex' ? threadId.match(/^codex-([0-9a-f-]{36})$/i) : null
    if (!match || !isUuid(match[1]) || !MAC_LOCAL_BRIDGE_ENABLED) throw new Error('threadId 必须是可用的本机 Codex 会话')
    return withSessionOperationLock('mac', 'codex', threadId, async () => {
      if (isSessionRunning('mac', 'codex', threadId)) throw new Error('会话仍在运行，请结束运行后再重命名')
      const snapshot = readCodexSessions(false)
      if (!snapshot.threads.some((thread) => thread.id.toLowerCase() === threadId.toLowerCase())) {
        throw new Error('本机不存在该 Codex 会话')
      }
      await writeLocalCodexSessionName(match[1], normalizedTitle)
      return { deviceId, provider, threadId, title: normalizedTitle }
    })
  }
  if (deviceId !== 'nas') throw new Error('重命名仅支持本机 Codex 或 NAS Codex/Claude 会话')
  const sessionId = nasSessionIdForThread(provider, threadId)
  if (!sessionId) throw new Error(`threadId 必须是 NAS ${provider === 'claude' ? 'Claude' : 'Codex'} 会话`)
  return withSessionOperationLock('nas', provider, threadId, async () => {
    if (isSessionRunning('nas', provider, threadId)) throw new Error('会话仍在运行，请结束运行后再重命名')
    const snapshot = provider === 'claude' ? await readNasClaudeSessions(false) : await readNasCodexSessions(false)
    const session = snapshot.threads.find((thread) => thread.id.toLowerCase() === threadId.toLowerCase())
    if (!session) throw new Error('NAS 不存在该会话')
    if (session.bucket === 'trash') throw new Error('请先从废纸篓恢复会话，再重命名')
    if (provider === 'claude') {
      await updateNasSessionMetadata((metadata) => updateNasSessionTitle(metadata, sessionId, normalizedTitle))
    } else {
      await writeNasCodexSessionName(sessionId, normalizedTitle)
    }
    return { deviceId, provider, threadId, title: normalizedTitle }
  })
}

const deleteNasClaudeSession = async (sessionId: string) => {
  if (!isUuid(sessionId)) throw new Error('NAS Claude 会话 ID 无效')
  const threadId = `nas-claude-${sessionId.toLowerCase()}`
  await withSessionOperationLock('nas', 'claude', threadId, async () => deleteNasClaudeSessionLocked(sessionId))
}

const deleteNasClaudeSessionLocked = async (sessionId: string) => {
  if (!isUuid(sessionId)) throw new Error('NAS Claude 会话 ID 无效')
  const threadId = `nas-claude-${sessionId.toLowerCase()}`
  if (isSessionRunning('nas', 'claude', threadId)) throw new Error('该 NAS Claude 会话仍在运行，请结束运行后再删除')
  const lifecycle = await readClaudeArchiveMetadata()
  if (!lifecycle[sessionId.toLowerCase()]?.trashed) throw new Error('请先将 Claude 会话移入废纸篓，再永久删除')
  const snapshot = await readNasClaudeSessions(false)
  if (!snapshot.threads.some((thread) => thread.id === threadId)) throw new Error('NAS 不存在该 Claude 会话')
  if (NAS_LOCAL_MODE) {
    let deleted = 0
    for (const project of readdirSync(NAS_CLAUDE_PROJECTS, { withFileTypes: true }).filter((entry) => entry.isDirectory())) {
      const projectPath = path.join(NAS_CLAUDE_PROJECTS, project.name)
      let entries = []
      try { entries = readdirSync(projectPath, { withFileTypes: true }) } catch { continue }
      for (const entry of entries) {
        if (!entry.isFile() || entry.name.toLowerCase() !== `${sessionId.toLowerCase()}.jsonl`) continue
        const transcriptPath = path.join(projectPath, entry.name)
        try {
          if (!statSync(transcriptPath).isFile()) continue
          unlinkSync(transcriptPath)
          deleted += 1
        } catch { /* Keep scanning other project directories. */ }
      }
    }
    if (!deleted) throw new Error('NAS Claude transcript 已不存在')
  } else {
    const program = `
const fs = require('node:fs');
const path = require('node:path');
const root = process.argv[1];
const id = process.argv[2].toLowerCase() + '.jsonl';
let deleted = 0;
try {
  const rootReal = fs.realpathSync(root);
  for (const project of fs.readdirSync(root, { withFileTypes: true })) {
    if (!project.isDirectory()) continue;
    const candidateName = fs.readdirSync(path.join(root, project.name)).find((name) => name.toLowerCase() === id);
    if (!candidateName) continue;
    const candidate = path.join(root, project.name, candidateName);
    try {
      if (!fs.lstatSync(candidate).isFile()) continue;
      const resolved = fs.realpathSync(candidate);
      if (!resolved.startsWith(rootReal + path.sep)) continue;
      fs.unlinkSync(candidate);
      deleted += 1;
    } catch { /* Continue scanning other project directories. */ }
  }
} catch { /* Missing Claude projects is treated as no transcript. */ }
process.stdout.write(String(deleted));
`
    const encodedProgram = Buffer.from(program).toString('base64')
    const encodedRoot = Buffer.from(NAS_CLAUDE_PROJECTS).toString('base64')
    const encodedId = Buffer.from(sessionId).toString('base64')
    const script = [
      'set -eu',
      `export PATH=${NAS_REMOTE_PATH}`,
      `PROGRAM=$(printf %s ${encodedProgram} | base64 -d)`,
      `ROOT=$(printf %s ${encodedRoot} | base64 -d)`,
      `ID=$(printf %s ${encodedId} | base64 -d)`,
      'node -e "$PROGRAM" "$ROOT" "$ID"',
      '',
    ].join('\n')
    const result = await runSsh(['bash', '-s'], script, 15_000)
    if (result.code !== 0 || Number(result.stdout.trim()) < 1) throw new Error(result.stderr.trim() || 'NAS Claude transcript 删除失败')
  }
  await updateNasSessionMetadata((metadata) => { delete metadata[sessionId.toLowerCase()] })
}

const readNasSession = async (sessionId: string) => {
  const rows = await nasSqliteRows()
  const row = rows.find((item) => String(item.id || '') === sessionId)
  if (!row || !isUuid(String(row.id || ''))) return undefined
  const rolloutPath = typeof row.rollout_path === 'string' && isNasRolloutPath(row.rollout_path) ? row.rollout_path : ''
  const cwd = typeof row.cwd === 'string' && /^(?:\/volume1\/homes\/appuser|\/var\/services\/homes\/appuser)(?:\/|$)/.test(row.cwd) ? row.cwd : '/volume1/homes/appuser'
  const lifecycle = await readClaudeArchiveMetadata()
  return {
    id: String(row.id),
    cwd,
    rolloutPath,
    archived: Boolean(row.archived),
    trashed: Boolean(lifecycle[String(row.id).toLowerCase()]?.trashed),
    model: lifecycle[String(row.id).toLowerCase()]?.model ?? (typeof row.model === 'string' ? row.model : undefined),
    reasoning: lifecycle[String(row.id).toLowerCase()]?.reasoning ?? (typeof row.reasoning_effort === 'string' ? row.reasoning_effort : undefined),
  }
}

const requestedNasCwd = (value: unknown) => {
  if (typeof value !== 'string' || !value.trim()) return undefined
  const raw = value.trim()
  const expanded = raw === '~'
    ? '/var/services/homes/appuser'
    : raw.startsWith('~/')
      ? `/var/services/homes/appuser/${raw.slice(2)}`
      : raw
  const normalized = path.posix.normalize(expanded)
  if (!isWithinNasProjectRoots(normalized, NAS_PROJECT_ROOTS)) return undefined
  if (NAS_LOCAL_MODE) return resolveWithinNasProjectRoots(normalized, NAS_PROJECT_ROOTS)
  return normalized
}

const readNasDirectories = async (value: unknown) => {
  if (typeof value !== 'string' || !value.startsWith('/') || value.includes('\0')) throw new Error('目录路径必须是 NAS 上的绝对路径')
  const normalized = path.posix.normalize(value)
  if (!isWithinNasProjectRoots(normalized, NAS_PROJECT_ROOTS)) throw new Error('目录不在允许的 NAS 工作区范围内')
  if (NAS_LOCAL_MODE) {
    const resolved = resolveWithinNasProjectRoots(normalized, NAS_PROJECT_ROOTS)
    if (!resolved) throw new Error('目录不存在、不可访问或指向允许范围外')
    return listReadableDirectories(resolved)
  }
  const encodedPath = Buffer.from(normalized).toString('base64')
  const script = [
    'set -eu',
    `export PATH=${NAS_REMOTE_PATH}`,
    `PATH_B64=${encodedPath}`,
    `node -e 'const fs=require("node:fs");const path=require("node:path");const requested=Buffer.from(process.argv[1],"base64").toString();const current=fs.realpathSync(requested);fs.accessSync(current,fs.constants.R_OK|fs.constants.X_OK);const canWrite=(p)=>{try{fs.accessSync(p,fs.constants.W_OK|fs.constants.X_OK);return true}catch{return false}};const entries=fs.readdirSync(current,{withFileTypes:true}).filter((entry)=>entry.isDirectory()).flatMap((entry)=>{const target=path.posix.join(current,entry.name);try{fs.accessSync(target,fs.constants.R_OK|fs.constants.X_OK);return [{name:entry.name,path:target,type:"directory",writable:canWrite(target)}]}catch{return []}}).sort((a,b)=>a.name.localeCompare(b.name,undefined,{numeric:true,sensitivity:"base"})).slice(0,1000);const parent=path.posix.dirname(current);process.stdout.write(JSON.stringify({path:current,parentPath:parent===current?null:parent,writable:canWrite(current),entries}))' "$PATH_B64"`,
    '',
  ].join('\n')
  const result = await runSsh(['bash', '-s'], script, 15_000)
  if (result.code !== 0) throw new Error(result.stderr.trim() || '无法读取该 NAS 目录')
  return JSON.parse(result.stdout)
}

const archiveLocalCodexSession = async (sessionId: string, archived: boolean) => {
  const normalizedId = sessionId.toLowerCase()
  const threadId = `codex-${normalizedId}`
  await withSessionOperationLock('mac', 'codex', threadId, async () => {
    if (isSessionRunning('mac', 'codex', threadId)) throw new Error('会话仍在运行，请结束运行后再归档')
    const databasePath = projectDatabasePath()
    if (!databasePath || !existsSync(databasePath)) throw new Error('本机 Codex 状态库不存在')
    const db = new DatabaseSync(databasePath)
    try {
      const result = db.prepare('UPDATE threads SET archived = ? WHERE id = ?').run(archived ? 1 : 0, normalizedId)
      if (!result || result.changes !== undefined && result.changes < 1) throw new Error('本机不存在该 Codex 会话')
    } finally {
      db.close()
    }
  })
}

const archiveNasCodexSession = async (sessionId: string, archived: boolean) => {
  if (!isUuid(sessionId)) throw new Error('NAS 会话 ID 无效')
  const normalizedId = sessionId.toLowerCase()
  const threadId = `example-nas-${normalizedId}`
  await withSessionOperationLock('nas', 'codex', threadId, async () => {
    if (isSessionRunning('nas', 'codex', threadId)) throw new Error('会话仍在运行，请结束运行后再归档')
    const rows = await nasSqliteRows()
    if (!rows.some((row) => String(row.id || '').toLowerCase() === normalizedId)) throw new Error('NAS 不存在该 Codex 会话')
    const value = archived ? 1 : 0
    if (NAS_LOCAL_MODE) {
      const db = new DatabaseSync(NAS_STATE_DB)
      try {
        const result = db.prepare('UPDATE threads SET archived = ? WHERE id = ?').run(value, normalizedId)
        if (result?.changes !== undefined && result.changes < 1) throw new Error('NAS 不存在该 Codex 会话')
      } finally {
        db.close()
      }
    } else {
      const query = `UPDATE threads SET archived = ${value} WHERE id = '${normalizedId}'; SELECT changes();`
      const database = Buffer.from(NAS_STATE_DB).toString('base64')
      const encodedQuery = Buffer.from(query).toString('base64')
      const script = `set -eu\nexport PATH=${NAS_REMOTE_PATH}\nDB=$(printf %s ${database} | base64 -d)\nQUERY=$(printf %s ${encodedQuery} | base64 -d)\nsqlite3 "$DB" "$QUERY"\n`
      const result = await runSsh(['bash', '-s'], script, 15_000)
      if (result.code !== 0) throw new Error(result.stderr.trim() || 'NAS Codex 归档失败')
      const changes = Number(result.stdout.trim().split(/\s+/).at(-1) || 0)
      if (Number.isFinite(changes) && changes < 1) throw new Error('NAS 不存在该 Codex 会话')
    }
    cachedNasRows = undefined
  })
}

const readRequestBody = (req: Connect.IncomingMessage, limit = 64 * 1024): Promise<string> => new Promise((resolve, reject) => {
  let body = ''
  let size = 0
  req.on('data', (chunk: Buffer | string) => {
    const text = chunk.toString()
    size += Buffer.byteLength(text)
    if (size > limit) {
      reject(new Error('请求体过大'))
      req.destroy()
      return
    }
    body += text
  })
  req.on('end', () => resolve(body))
  req.on('error', reject)
})

const writeSse = (res: Connect.ServerResponse, payload: unknown) => {
  if (res.writableEnded || res.destroyed) return
  res.write(`data: ${JSON.stringify(payload)}\n\n`)
}

// Codex writes startup failures to stderr rather than JSONL stdout. Keep a
// short, single-line diagnostic so a failed remote run is actionable without
// exposing credentials or dumping a provider response into the transcript.
const processDiagnostic = (value: string) => sanitizeRunDiagnostic(value)
  .replace(/\s+/g, ' ')
  .trim()
  .slice(0, 600)

const NAS_RESUME_STDERR_LIMIT = 16 * 1024

const appendBoundedStderr = (current: Buffer, chunk: Buffer, limit = NAS_RESUME_STDERR_LIMIT) => {
  if (current.length >= limit) return current
  return Buffer.concat([current, chunk.subarray(0, limit - current.length)])
}

// A CLI diagnostic can include an auth header or a provider URL. Redact those
// forms before the generic one-line normalization so only a short, useful
// failure explanation is sent to the browser.
const nasResumeDiagnostic = (stderr: string, spawnError = '') => {
  const raw = [stderr, spawnError].filter(Boolean).join('\n')
  if (!raw) return ''
  const redacted = raw
    .replace(/\b(Bearer|Basic)\s+[^\s]+/gi, '$1 [redacted]')
    .replace(/([?&](?:api[_-]?key|access[_-]?token|token|secret|password)=)[^&\s]+/gi, '$1[redacted]')
    .replace(/((?:["']?(?:api[_-]?key|access[_-]?token|token|secret|password)["']?\s*[:=]\s*)["']?)[^"'{}\s,;]+/gi, '$1[redacted]')
  return processDiagnostic(redacted)
}

const isStrictSessionUuid = (value) =>
  typeof value === 'string' && /^(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}|00000000-0000-0000-0000-000000000000|ffffffff-ffff-ffff-ffff-ffffffffffff)$/i.test(value)

const buildNasCodexDeleteScript = (sessionId, codeHome, remotePath, binary) => {
  if (!isStrictSessionUuid(sessionId)) throw new Error('NAS Codex 会话 ID 无效')
  if (typeof binary !== 'string' || !/^[A-Za-z0-9._/-]+$/.test(binary)) throw new Error('NAS Codex CLI 路径无效')
  const encodedHome = Buffer.from(codeHome).toString('base64')
  const encodedPath = Buffer.from(remotePath).toString('base64')
  return [
    'set -eu',
    `CODEX_HOME=$(printf %s ${encodedHome} | base64 -d)`,
    `REMOTE_PATH=$(printf %s ${encodedPath} | base64 -d)`,
    'export CODEX_HOME REMOTE_PATH',
    'export PATH="$REMOTE_PATH"',
    `exec ${JSON.stringify(binary)} delete --force "${sessionId.toLowerCase()}"`,
    '',
  ].join('\n')
}

const invokeNasCodexDelete = (sessionId, config, runners) => {
  if (!isStrictSessionUuid(sessionId)) throw new Error('NAS Codex 会话 ID 无效')
  if (config.localMode) {
    return runners.spawn(config.binary, ['delete', '--force', sessionId.toLowerCase()], config.spawnOptions)
  }
  return runners.ssh(
    ['bash', '-s'],
    buildNasCodexDeleteScript(sessionId, config.codeHome, config.remotePath, config.binary),
    config.timeoutMs,
  )
}

const runCapturedProcess = (command, args, options, timeoutMs) => new Promise((resolve) => {
  let stdout = ''
  let stderr = Buffer.alloc(0)
  let settled = false
  let child
  let timer
  const finish = (code, extraStderr = '') => {
    if (settled) return
    settled = true
    if (timer) clearTimeout(timer)
    resolve({ code, stdout, stderr: `${stderr.toString('utf8')}${extraStderr}` })
  }
  try {
    child = spawn(command, args, options)
  } catch (error) {
    finish(null, error instanceof Error ? error.message : 'Codex CLI 启动失败')
    return
  }
  timer = setTimeout(() => {
    if (child.exitCode === null) child.kill('SIGTERM')
    finish(null, 'Codex 删除命令超时')
  }, timeoutMs)
  child.stdout?.on('data', (chunk) => {
    if (stdout.length < 16_384) stdout += chunk.toString().slice(0, 16_384 - stdout.length)
  })
  child.stderr?.on('data', (chunk) => { stderr = appendBoundedStderr(stderr, chunk) })
  child.on('error', (error) => finish(null, error instanceof Error ? error.message : 'Codex CLI 启动失败'))
  child.on('close', (code) => finish(code))
})

const readNasCodexDeleteRecord = async (sessionId) => {
  if (!isStrictSessionUuid(sessionId)) throw new Error('NAS Codex 会话 ID 无效')
  const query = `SELECT id, rollout_path FROM threads WHERE id = '${sessionId.toLowerCase()}' LIMIT 1;`
  if (NAS_LOCAL_MODE) {
    const db = new DatabaseSync(NAS_STATE_DB, { readOnly: true })
    try {
      return db.prepare(query).get() as Record<string, unknown> | undefined
    } finally {
      db.close()
    }
  }
  const encodedDb = Buffer.from(NAS_STATE_DB).toString('base64')
  const encodedQuery = Buffer.from(query).toString('base64')
  const script = [
    'set -eu',
    `DB=$(printf %s ${encodedDb} | base64 -d)`,
    `QUERY=$(printf %s ${encodedQuery} | base64 -d)`,
    'sqlite3 -readonly -json "$DB" "$QUERY"',
    '',
  ].join('\n')
  const result = await runSsh(['bash', '-s'], script, 15_000)
  if (result.code !== 0) throw new Error(result.stderr.trim() || '读取 NAS Codex 会话失败')
  try {
    const rows = JSON.parse(result.stdout) as Array<Record<string, unknown>>
    return rows[0]
  } catch {
    throw new Error('NAS Codex 会话索引格式无效')
  }
}

const runNasCodexDelete = (sessionId) => invokeNasCodexDelete(sessionId, {
  localMode: NAS_LOCAL_MODE,
  binary: NAS_CODEX_BINARY,
  codeHome: NAS_CODEX_HOME,
  remotePath: NAS_REMOTE_PATH,
  timeoutMs: 30_000,
  spawnOptions: {
    cwd: path.dirname(NAS_CODEX_HOME),
    env: { ...process.env, CODEX_HOME: NAS_CODEX_HOME, PATH: `${NAS_REMOTE_PATH}:${process.env.PATH || ''}` },
    stdio: ['ignore', 'pipe', 'pipe'],
  },
}, {
  spawn: (command, args, options) => runCapturedProcess(command, args, options, 30_000),
  ssh: runSsh,
})

const deleteNasCodexSession = async (sessionId) => {
  if (!isStrictSessionUuid(sessionId)) throw new Error('NAS Codex 会话 ID 无效')
  const normalizedId = sessionId.toLowerCase()
  const threadId = `example-nas-${normalizedId}`
  await withSessionOperationLock('nas', 'codex', threadId, async () => deleteNasCodexSessionLocked(normalizedId, threadId))
}

const deleteNasCodexSessionLocked = async (normalizedId, threadId) => {
  if (isSessionRunning('nas', 'codex', threadId)) throw new Error('该 NAS Codex 会话仍在运行，请结束运行后再删除')
  const row = await readNasCodexDeleteRecord(normalizedId)
  if (!row) throw new Error('NAS 不存在该 Codex 会话')
  const lifecycle = await readClaudeArchiveMetadata()
  if (!lifecycle[normalizedId]?.trashed) throw new Error('请先将 Codex 会话移入废纸篓，再永久删除')
  if (isSessionRunning('nas', 'codex', threadId)) throw new Error('该 NAS Codex 会话仍在运行，请结束运行后再删除')
  const result = await runNasCodexDelete(normalizedId)
  if (result.code !== 0) {
    const detail = nasResumeDiagnostic(result.stderr || '')
    throw new Error(`NAS Codex 删除失败${detail ? `：${detail}` : `（${result.code ?? 'unknown'}）`}`)
  }
  const rolloutPath = typeof row.rollout_path === 'string' ? row.rollout_path : undefined
  invalidateNasCodexIndex(rolloutPath)
  if (await readNasCodexDeleteRecord(normalizedId)) throw new Error('Codex CLI 已返回成功，但 NAS 会话索引仍存在该会话')
  await updateNasSessionMetadata((metadata) => { delete metadata[normalizedId] })
}

const startSseHeartbeat = (res: Connect.ServerResponse) => {
  const startedAt = Date.now()
  writeSse(res, { type: 'started', status: '已连接，正在启动任务…' })
  const timer = setInterval(() => {
    if (res.writableEnded || res.destroyed) return
    const elapsedSeconds = Math.floor((Date.now() - startedAt) / 1000)
    writeSse(res, { type: 'status', status: `模型仍在运行，已等待 ${elapsedSeconds} 秒…` })
  }, 15_000)
  timer.unref()
  return timer
}

const stopRunWhenResponseDisconnects = (
  res: Connect.ServerResponse,
  child: ChildProcess,
  terminateOnDisconnect = true,
) => {
  res.on('close', () => {
    // IncomingMessage emits `close` after a normal POST body has been read.
    // Only an unfinished response means the browser actually disconnected.
    if (terminateOnDisconnect && !res.writableEnded && child.exitCode === null) child.kill('SIGTERM')
  })
}

const isLoopbackAddress = (address?: string) => {
  if (!address) return false
  const normalized = address.replace(/^::ffff:/, '')
  return normalized === '127.0.0.1' || normalized === '::1'
}

const isLocalInterfaceAddress = (address?: string) => {
  if (!address) return false
  const normalized = address.replace(/^::ffff:/, '')
  return Object.values(networkInterfaces()).flatMap((items) => items ?? []).some((item) => item.address === normalized)
}

const isPrivateNetworkAddress = (address?: string) => {
  if (!address) return false
  const normalized = address.replace(/^::ffff:/, '').toLowerCase()
  if (normalized === '::1' || normalized === 'localhost') return true
  if (normalized.includes(':')) {
    // RFC 4193 ULA and link-local IPv6 are local-network addresses.
    return normalized.startsWith('fc') || normalized.startsWith('fd') || normalized.startsWith('fe80:')
  }
  const octets = normalized.split('.').map((part) => Number(part))
  if (octets.length !== 4 || octets.some((part) => !Number.isInteger(part) || part < 0 || part > 255)) return false
  const [first, second] = octets
  return first === 10
    || (first === 172 && second >= 16 && second <= 31)
    || (first === 192 && second === 168)
    || (first === 100 && second >= 64 && second <= 127)
}

const requestHost = (req: Connect.IncomingMessage) =>
  (req.headers.host || '').split(':')[0].trim().toLowerCase()

const isPublicHost = (req: Connect.IncomingMessage) => {
  if (!PUBLIC_HOSTNAME) return false
  return requestHost(req) === PUBLIC_HOSTNAME
}

/** A public request is read-only only when no authenticated account layer is
 * active.  The unified account middleware runs before the bridge and has
 * already verified the shared HttpOnly cookie for authenticated requests. */
const isPublicRequest = (req: Connect.IncomingMessage) => {
  if (!PUBLIC_READ_DISABLED || !PUBLIC_HOSTNAME || UNIFIED_AUTH_ENABLED) return false
  return isPublicHost(req)
}

/** Keep writes disabled for public hosts unless auth/token policy allows them. */
const canWriteBridge = (req: Connect.IncomingMessage) => {
  if (!BRIDGE_WRITE_ENABLED) return false
  if (BRIDGE_TOKEN) {
    const bearer = req.headers.authorization?.replace(/^Bearer\s+/i, '').trim()
    return req.headers['x-codex-mobile-token'] === BRIDGE_TOKEN || bearer === BRIDGE_TOKEN
  }
  // The unified account middleware runs before the bridge for every host. Do
  // not rely on a Cloudflare loopback socket as an authentication signal.
  if (UNIFIED_AUTH_ENABLED) return unifiedRequestAuthenticated(req)
  return isLoopbackAddress(req.socket.remoteAddress)
    || isLocalInterfaceAddress(req.socket.remoteAddress)
    || (ALLOW_LAN_WRITE && isPrivateNetworkAddress(req.socket.remoteAddress))
}

/** Spawn one bounded Codex resume process and translate JSONL events to SSE. */
const resumeCodexSession = (res: Connect.ServerResponse, payload: JsonRecord) => {
  const threadId = typeof payload.threadId === 'string' ? payload.threadId : ''
  const match = threadId.match(/^codex-([0-9a-f-]{36})$/i)
  const sessionId = match?.[1]
  const isDraft = /^draft-mac-[A-Za-z0-9._:-]{1,160}$/.test(threadId)
  const prompt = typeof payload.prompt === 'string' ? payload.prompt.trim() : ''
  if ((!sessionId && !isDraft) || !prompt || prompt.length > MAX_BRIDGE_PROMPT_CHARS) {
    json(res, 400, { error: 'threadId 必须是本机 Codex 会话或新建草稿，prompt 不能为空且不能超过 20000 字符' })
    return
  }
  const session = sessionId ? readCodexSession(sessionId) : undefined
  const cwd = sessionId
    ? (session?.cwd && existsSync(session.cwd) ? session.cwd : HOME)
    : requestedMacCwd(payload.cwd) ?? undefined
  if (sessionId && !session) {
    json(res, 404, { error: '本机不存在该 Codex 会话' })
    return
  }
  if (!cwd) {
    json(res, 400, { error: '新会话工作目录无效，必须是用户主目录下已存在的目录' })
    return
  }
  const requestedModel = typeof payload.model === 'string' ? payload.model.trim() : ''
  const requestedReasoning = typeof payload.reasoning === 'string' ? payload.reasoning.trim() : ''
  if ((requestedModel && !/^[A-Za-z0-9._:/-]{1,128}$/.test(requestedModel))
    || (requestedReasoning && !/^(none|minimal|low|medium|high|xhigh|max|ultra)$/.test(requestedReasoning))) {
    json(res, 400, { error: '模型或推理强度参数无效' })
    return
  }
  const model = requestedModel || undefined
  const reasoning = requestedReasoning || undefined
  const runId = bridgeRunId(payload.runId)
  if (activeRuns.has(runId)) {
    json(res, 409, { error: 'runId 已在使用中，请重新发送' })
    return
  }
  if (activeRuns.size >= 2) {
    json(res, 429, { error: '本机已有两个 Codex 运行，请等待一个完成后再试' })
    return
  }
  let operationLockHeld = Boolean(sessionId) && acquireSessionOperationLock('mac', 'codex', `codex-${sessionId}`)
  if (sessionId && !operationLockHeld) {
    json(res, 409, { error: '该会话正在执行其他操作，请稍后重试' })
    return
  }
  let releaseOperationLock = () => {
    if (!operationLockHeld) return
    releaseSessionOperationLock('mac', 'codex', `codex-${sessionId}`)
    operationLockHeld = false
  }
  const args = sessionId
    ? ['exec', 'resume', sessionId, prompt, '--json']
    : ['exec', '--json', '--skip-git-repo-check', '-C', cwd]
  if (model) args.push('-m', model)
  if (reasoning) args.push('-c', `model_reasoning_effort=${JSON.stringify(reasoning)}`)
  if (!sessionId) args.push(prompt)
  let child: ChildProcess
  try {
    child = spawn(CODEX_BINARY, args, { cwd, env: process.env, stdio: ['ignore', 'pipe', 'pipe'] })
  } catch (error) {
    releaseOperationLock()
    json(res, 502, { error: error instanceof Error ? error.message : 'Codex resume 启动失败' })
    return
  }
  activeRuns.set(runId, { child, deviceId: 'mac', provider: 'codex', threadId })
  const timeout = setTimeout(() => {
    if (child.exitCode === null) child.kill('SIGTERM')
  }, BRIDGE_RUN_TIMEOUT_MS)
  res.statusCode = 200
  res.setHeader('Content-Type', 'text/event-stream; charset=utf-8')
  res.setHeader('Cache-Control', 'no-cache, no-transform')
  res.setHeader('Connection', 'keep-alive')
  res.setHeader('X-Accel-Buffering', 'no')
  res.flushHeaders?.()
  const heartbeat = startSseHeartbeat(res)
  let buffer = ''
  let stderr = ''
  let emittedThreadId = ''
  let emittedStatus = ''
  const emittedSnapshots = new Map<string, string>()
  let streamFinished = false
  let streamErrorEmitted = false
  const emitStatus = (status: string) => {
    if (status && status !== emittedStatus) {
      emittedStatus = status
      writeSse(res, { type: 'status', status })
    }
  }
  const emitLine = (line: string) => {
    if (!line.trim()) return
    try {
      const event = JSON.parse(line) as unknown
      emitStatus(streamCodexProgressLabel(event))
      const upstreamError = streamCodexErrorMessage(event)
      if (upstreamError && !streamErrorEmitted) {
        streamErrorEmitted = true
        writeSse(res, { error: formatRunDiagnostic(upstreamError) })
      }
      const createdThreadId = streamCodexThreadIdFromEvent(event, isUuid)
      if (createdThreadId && createdThreadId !== emittedThreadId) {
        emittedThreadId = createdThreadId
        updateActiveRunThread(activeRuns, runId, child, `codex-${createdThreadId.toLowerCase()}`)
        writeSse(res, { threadId: createdThreadId })
      }
      const delta = codexTextDelta(event, emittedSnapshots)
      if (delta) writeSse(res, { delta })
      if (streamIsCodexTaskComplete(event) && !streamFinished) {
        streamFinished = true
        clearTimeout(timeout)
        clearInterval(heartbeat)
        if (stderr) writeSse(res, { type: 'log', log: formatRunDiagnostic(stderr) })
        writeSse(res, { type: 'done' })
        if (!res.writableEnded) res.end()
        // task_complete is the CLI's terminal event. Stop a wrapper process
        // that lingers after emitting it so a stalled child cannot consume a
        // run slot after the browser has already received the final answer.
        if (child.exitCode === null) child.kill('SIGTERM')
      }
    } catch {
      // Codex may print diagnostics to stdout in older versions; do not leak
      // arbitrary output into the chat transcript.
    }
  }
  child.stdout.on('data', (chunk: Buffer) => {
    buffer += chunk.toString()
    const lines = buffer.split(/\r?\n/)
    buffer = lines.pop() ?? ''
    lines.forEach(emitLine)
  })
  child.stderr.on('data', (chunk: Buffer) => {
    const raw = chunk.toString()
    if (stderr.length < 16_384) stderr += raw.slice(0, 16_384 - stderr.length)
    emitStatus('Codex 正在输出运行诊断…')
  })
  child.on('error', (error) => {
    emitStatus('启动进程失败')
    if (!res.writableEnded) writeSse(res, { error: error.message })
  })
  child.on('close', (code) => {
    releaseOperationLock()
    clearActiveRun(activeRuns, runId, child)
    if (streamFinished) return
    clearTimeout(timeout)
    clearInterval(heartbeat)
    if (buffer) emitLine(buffer)
    if (stderr) writeSse(res, { type: 'log', log: formatRunDiagnostic(stderr) })
    if (streamErrorEmitted) {
      writeSse(res, { type: 'done' })
      if (!res.writableEnded) res.end()
      return
    }
    if (code === 0) writeSse(res, { type: 'done' })
    else {
      const detail = processDiagnostic(stderr)
      writeSse(res, { error: `Codex resume 退出（${code ?? 'unknown'}）${detail ? `：${detail}` : ''}` })
    }
    if (!res.writableEnded) res.end()
  })
  stopRunWhenResponseDisconnects(res, child)
}

const resumeNasCodexSession = async (res: Connect.ServerResponse, payload: JsonRecord) => {
  const threadId = typeof payload.threadId === 'string' ? payload.threadId : ''
  const match = threadId.match(/^example-nas-([0-9a-f-]{36})$/i)
  const sessionId = match?.[1]
  const isDraft = /^draft-nas-[A-Za-z0-9._:-]{1,160}$/.test(threadId)
  const prompt = typeof payload.prompt === 'string' ? payload.prompt.trim() : ''
  if ((!sessionId && !isDraft) || !prompt || prompt.length > MAX_BRIDGE_PROMPT_CHARS) {
    json(res, 400, { error: 'threadId 必须是 NAS Codex 会话或新建草稿，prompt 不能为空且不能超过 20000 字符' })
    return
  }
  if (activeRuns.size >= 2) {
    json(res, 429, { error: '已有两个 Codex 运行，请等待一个完成后再试' })
    return
  }
  const operationLockHeld = Boolean(sessionId) && acquireSessionOperationLock('nas', 'codex', `example-nas-${sessionId}`)
  if (sessionId && !operationLockHeld) {
    json(res, 409, { error: '该会话正在执行其他操作，请稍后重试' })
    return
  }
  let responseClosed = res.destroyed || res.writableEnded
  const onResponseClose = () => { responseClosed = true }
  res.once('close', onResponseClose)
  try {
  const session = sessionId ? await readNasSession(sessionId) : undefined
  if (responseClosed || res.destroyed || res.writableEnded) return
  if (sessionId && isSessionRunning('nas', 'codex', `example-nas-${sessionId}`)) {
    json(res, 409, { error: '该会话已有运行中的任务，请等待完成后再续聊' })
    return
  }
  const cwd = session ? requestedNasCwd(session.cwd) : isDraft ? requestedNasCwd(payload.cwd) : undefined
  if (sessionId && !session) {
    json(res, 404, { error: 'NAS 不存在该 Codex 会话' })
    return
  }
  if (sessionId && (session.archived || session.trashed)) {
    json(res, 409, { error: '归档或废纸篓中的会话不能直接续聊，请先恢复会话' })
    return
  }
  if (!cwd) {
    json(res, 400, { error: '新会话工作目录无效，必须是 appuser 用户工作区下已存在的目录' })
    return
  }
  const requestedModel = typeof payload.model === 'string' ? payload.model.trim() : ''
  const requestedReasoning = typeof payload.reasoning === 'string' ? payload.reasoning.trim() : ''
  if ((requestedModel && !/^[A-Za-z0-9._:/-]{1,128}$/.test(requestedModel))
    || (requestedReasoning && !/^(none|minimal|low|medium|high|xhigh|max|ultra)$/.test(requestedReasoning))) {
    json(res, 400, { error: '模型或推理强度参数无效' })
    return
  }
  const capabilities = await capabilitiesFor('nas')
  const model = requestedModel || session?.model || capabilities.defaultModel || ''
  const reasoning = requestedReasoning || session?.reasoning || ''
  if (!isAllowedNasCodexPreference(capabilities, model, reasoning)) {
    json(res, 400, { error: 'Codex 模型或推理强度不在 NAS 能力列表中' })
    return
  }
  const runId = bridgeRunId(payload.runId)
  if (activeRuns.has(runId)) {
    json(res, 409, { error: 'runId 已在使用中，请重新发送' })
    return
  }
  const encodedPrompt = Buffer.from(prompt).toString('base64')
  const encodedCwd = Buffer.from(cwd).toString('base64')
  const encodedModel = Buffer.from(model).toString('base64')
  const encodedReasoning = Buffer.from(reasoning).toString('base64')
  const projectRootAssignments = NAS_PROJECT_ROOTS
    .map((root, index) => `ROOT_${index}=$(printf %s ${Buffer.from(root).toString('base64')} | base64 -d)`)
    .join('\n')
  const projectRootNames = NAS_PROJECT_ROOTS.map((_, index) => `"$ROOT_${index}"`).join(' ')
  const executionFlags = isDraft
    ? `--json --skip-git-repo-check --sandbox danger-full-access -C "$CWD" -c 'approval_policy="never"'`
    : `--json --skip-git-repo-check -c 'sandbox_mode="danger-full-access"' -c 'approval_policy="never"'`
  // The script is fixed; all variable values are base64-decoded inside quoted
  // shell variables, so prompt/model/cwd can never become shell syntax.
  const script = [
    'set -eu',
    `export PATH=${NAS_REMOTE_PATH}`,
    `ID=${sessionId}`,
    `PROMPT=$(printf %s ${encodedPrompt} | base64 -d)`,
    `CWD=$(printf %s ${encodedCwd} | base64 -d)`,
    `MODEL=$(printf %s ${encodedModel} | base64 -d)`,
    `REASONING=$(printf %s ${encodedReasoning} | base64 -d)`,
    projectRootAssignments,
    'RESOLVED_CWD=$(cd -- "$CWD" 2>/dev/null && pwd -P) || { echo "NAS Codex working directory does not exist" >&2; exit 64; }',
    'PROJECT_ALLOWED=0',
    `for ROOT in ${projectRootNames}; do if [ -d "$ROOT" ]; then REAL_ROOT=$(cd -- "$ROOT" && pwd -P); if [ "$REAL_ROOT" = / ]; then case "$RESOLVED_CWD" in /*) PROJECT_ALLOWED=1;; esac; else case "$RESOLVED_CWD" in "$REAL_ROOT"|"$REAL_ROOT"/*) PROJECT_ALLOWED=1;; esac; fi; fi; done`,
    '[ "$PROJECT_ALLOWED" = 1 ] || { echo "NAS Codex working directory is outside the project roots" >&2; exit 64; }',
    'CWD="$RESOLVED_CWD"',
    'cd -- "$CWD"',
    isDraft
      ? `if [ -n "$MODEL" ] && [ -n "$REASONING" ]; then exec ${NAS_CODEX_BINARY} exec ${executionFlags} -m "$MODEL" -c "model_reasoning_effort=\\\"$REASONING\\\"" "$PROMPT"; elif [ -n "$MODEL" ]; then exec ${NAS_CODEX_BINARY} exec ${executionFlags} -m "$MODEL" "$PROMPT"; else exec ${NAS_CODEX_BINARY} exec ${executionFlags} "$PROMPT"; fi`
      : `if [ -n "$MODEL" ] && [ -n "$REASONING" ]; then exec ${NAS_CODEX_BINARY} exec resume "$ID" "$PROMPT" ${executionFlags} -m "$MODEL" -c "model_reasoning_effort=\\\"$REASONING\\\""; elif [ -n "$MODEL" ]; then exec ${NAS_CODEX_BINARY} exec resume "$ID" "$PROMPT" ${executionFlags} -m "$MODEL"; else exec ${NAS_CODEX_BINARY} exec resume "$ID" "$PROMPT" ${executionFlags}; fi`,
    '',
  ].join('\n')
  const localArgs = sessionId
    ? ['exec', 'resume', sessionId, prompt, '--json', '--skip-git-repo-check']
    : ['exec', '--json', '--skip-git-repo-check']
  localArgs.push(...codexNasPermissionArgs(cwd, Boolean(sessionId)))
  if (model) localArgs.push('-m', model)
  if (reasoning) localArgs.push('-c', `model_reasoning_effort=${JSON.stringify(reasoning)}`)
  if (!sessionId) localArgs.push(prompt)
  const localEnv = { ...process.env, PATH: `${NAS_REMOTE_PATH}:${process.env.PATH || ''}` }
  if (activeRuns.size >= 2) {
    json(res, 429, { error: '已有两个 Codex 运行，请等待一个完成后再试' })
    return
  }
  const child = NAS_LOCAL_MODE
    ? spawn(NAS_CODEX_BINARY, localArgs, { cwd, stdio: ['ignore', 'pipe', 'pipe'], env: localEnv })
    : spawn('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', NAS_SSH_TARGET, 'bash', '-s'], { stdio: ['pipe', 'pipe', 'pipe'], env: process.env })
  activeRuns.set(runId, { child, deviceId: 'nas', provider: 'codex', threadId })
  const timeout = setTimeout(() => { if (child.exitCode === null) child.kill('SIGTERM') }, NAS_RUN_TIMEOUT_MS)
  res.statusCode = 200
  res.setHeader('Content-Type', 'text/event-stream; charset=utf-8')
  res.setHeader('Cache-Control', 'no-cache, no-transform')
  res.setHeader('Connection', 'keep-alive')
  res.setHeader('X-Accel-Buffering', 'no')
  res.flushHeaders?.()
  const heartbeat = startSseHeartbeat(res)
  let buffer = ''
  let stderr = Buffer.alloc(0)
  let spawnError = ''
  let emittedThreadId = ''
  let emittedStatus = ''
  const emittedSnapshots = new Map<string, string>()
  let streamFinished = false
  let streamErrorEmitted = false
  const emitStatus = (status: string) => {
    if (status && status !== emittedStatus) {
      emittedStatus = status
      writeSse(res, { type: 'status', status })
    }
  }
  const emitLine = (line: string) => {
    if (!line.trim()) return
    try {
      const event = JSON.parse(line) as unknown
      emitStatus(streamCodexProgressLabel(event))
      const upstreamError = streamCodexErrorMessage(event)
      if (upstreamError && !streamErrorEmitted) {
        streamErrorEmitted = true
        writeSse(res, { error: formatRunDiagnostic(upstreamError) })
      }
      const createdThreadId = streamCodexThreadIdFromEvent(event, isUuid)
      if (createdThreadId && createdThreadId !== emittedThreadId) {
        emittedThreadId = createdThreadId
        updateActiveRunThread(activeRuns, runId, child, `example-nas-${createdThreadId.toLowerCase()}`)
        writeSse(res, { threadId: createdThreadId })
      }
      const delta = codexTextDelta(event, emittedSnapshots)
      if (delta) writeSse(res, { delta })
      if (streamIsCodexTaskComplete(event) && !streamFinished) {
        streamFinished = true
        clearTimeout(timeout)
        clearInterval(heartbeat)
        const diagnosticLog = formatRunDiagnostic(stderr.toString('utf8'))
        if (diagnosticLog) writeSse(res, { type: 'log', log: diagnosticLog })
        writeSse(res, { type: 'done' })
        if (!res.writableEnded) res.end()
        if (child.exitCode === null) child.kill('SIGTERM')
      }
    } catch { /* Ignore non-JSON diagnostics. */ }
  }
  child.stdout.on('data', (chunk: Buffer) => { buffer += chunk.toString(); const lines = buffer.split(/\r?\n/); buffer = lines.pop() ?? ''; lines.forEach(emitLine) })
  child.stderr.on('data', (chunk: Buffer) => {
    stderr = appendBoundedStderr(stderr, chunk)
    emitStatus('NAS Codex 正在输出运行诊断…')
  })
  child.on('error', (error) => {
    spawnError = error instanceof Error ? error.message : 'NAS Codex resume 启动失败'
  })
  child.on('close', (code) => {
    clearActiveRun(activeRuns, runId, child)
    if (streamFinished) return
    clearTimeout(timeout); clearInterval(heartbeat); if (buffer) emitLine(buffer)
    const diagnosticLog = formatRunDiagnostic(stderr.toString('utf8') + (spawnError ? `\n${spawnError}` : ''))
    if (diagnosticLog) writeSse(res, { type: 'log', log: diagnosticLog })
    if (streamErrorEmitted) {
      writeSse(res, { type: 'done' })
      if (!res.writableEnded) res.end()
      return
    }
    if (code === 0) writeSse(res, { type: 'done' }); else {
      const detail = nasResumeDiagnostic(stderr.toString('utf8'), spawnError)
      const error = `NAS Codex resume 退出（${code ?? 'unknown'}）${detail ? `：${detail}` : ''}`
      writeSse(res, detail ? { error, diagnostic: detail } : { error })
    }
    if (!res.writableEnded) res.end()
  })
  if (!NAS_LOCAL_MODE) child.stdin.end(script)
  stopRunWhenResponseDisconnects(res, child)
  } finally {
    res.removeListener('close', onResponseClose)
    if (operationLockHeld) releaseSessionOperationLock('nas', 'codex', `example-nas-${sessionId}`)
  }
}

const resumeNasClaudeSession = async (res: Connect.ServerResponse, payload: JsonRecord) => {
  const threadId = typeof payload.threadId === 'string' ? payload.threadId : ''
  const match = threadId.match(/^nas-claude-([0-9a-f-]{36})$/i)
  const sessionId = match?.[1]?.toLowerCase()
  const isDraft = /^draft-nas-[A-Za-z0-9._:-]{1,160}$/.test(threadId)
    || /^draft-claude-[A-Za-z0-9._:-]{1,160}$/.test(threadId)
  const prompt = typeof payload.prompt === 'string' ? payload.prompt.trim() : ''
  if ((!sessionId && !isDraft) || !prompt || prompt.length > MAX_BRIDGE_PROMPT_CHARS) {
    json(res, 400, { error: 'threadId 必须是 NAS Claude 会话或新建草稿，prompt 不能为空且不能超过 20000 字符' })
    return
  }
  if (activeRuns.size >= 2) {
    json(res, 429, { error: '已有两个 AI 运行，请等待一个完成后再试' })
    return
  }
  const operationLockHeld = Boolean(sessionId) && acquireSessionOperationLock('nas', 'claude', `nas-claude-${sessionId}`)
  if (sessionId && !operationLockHeld) {
    json(res, 409, { error: '该会话正在执行其他操作，请稍后重试' })
    return
  }
  let responseClosed = res.destroyed || res.writableEnded
  const onResponseClose = () => { responseClosed = true }
  res.once('close', onResponseClose)
  try {
  const snapshot = sessionId ? await readNasClaudeSessions(false) : undefined
  if (responseClosed || res.destroyed || res.writableEnded) return
  if (sessionId && isSessionRunning('nas', 'claude', `nas-claude-${sessionId}`)) {
    json(res, 409, { error: '该会话已有运行中的任务，请等待完成后再续聊' })
    return
  }
  const session = snapshot?.threads.find((thread) => thread.id === `nas-claude-${sessionId}`)
  if (sessionId && !session) {
    json(res, 404, { error: 'NAS 不存在该 Claude 会话' })
    return
  }
  if (sessionId && (session.archived || session.bucket === 'trash')) {
    json(res, 409, { error: '归档或废纸篓中的会话不能直接续聊，请先恢复会话' })
    return
  }
  const cwd = sessionId ? requestedNasClaudeCwd(session?.cwd) : requestedNasClaudeCwd(payload.cwd)
  if (!cwd) {
    json(res, 400, { error: 'Claude 工作目录无效，必须是 NAS appuser 工作区 allowlist 中已存在的目录' })
    return
  }
  const projectsRoot = requestedNasClaudeCwd(NAS_CLAUDE_PROJECTS_ROOT)
  if (!projectsRoot) {
    json(res, 400, { error: 'Claude 项目访问根目录无效，必须是 NAS appuser 工作区 allowlist 中已存在的目录' })
    return
  }
  const requestedModel = typeof payload.model === 'string' ? payload.model.trim() : ''
  const model = requestedModel || (typeof session?.model === 'string' && NAS_CLAUDE_MODEL_IDS.includes(session.model)
    ? session.model
    : NAS_CLAUDE_DEFAULT_MODEL)
  const requestedEffort = typeof payload.effort === 'string'
    ? payload.effort.trim()
    : typeof payload.reasoning === 'string'
      ? payload.reasoning.trim()
      : ''
  const effort = requestedEffort || session?.reasoning || 'medium'
  if (!NAS_CLAUDE_MODEL_IDS.includes(model) || !NAS_CLAUDE_EFFORTS.includes(effort)) {
    json(res, 400, { error: 'Claude 模型或 effort 不在 NAS allowlist 中' })
    return
  }
  if (!nasClaudePathAllowed(cwd)) {
    json(res, 400, { error: 'Claude 工作目录不在 NAS appuser 工作区 allowlist 中' })
    return
  }
  const actualSessionId = sessionId || randomUUID()
  const responseThreadId = `nas-claude-${actualSessionId}`
  const runId = bridgeRunId(payload.runId)
  if (activeRuns.has(runId)) {
    json(res, 409, { error: 'runId 已在使用中，请重新发送' })
    return
  }
  if (activeRuns.size >= 2) {
    json(res, 429, { error: '已有两个 AI 运行，请等待一个完成后再试' })
    return
  }
  const inventoryRequest = isNasProjectInventoryRequest(prompt)
  const executionPrompt = inventoryRequest && NAS_LOCAL_MODE
    ? renderNasProjectInventoryPrompt(
      prompt,
      nasProjectDirectoryNames(readdirSync(projectsRoot, { withFileTypes: true })),
    )
    : prompt
  const claudeArgs = [
    '--print',
    '--output-format', 'stream-json',
    '--include-partial-messages',
    '--verbose',
    ...claudeNasPermissionArgs(),
    '--add-dir', projectsRoot,
    '--model', model,
    '--effort', effort,
    sessionId ? '--resume' : '--session-id',
    actualSessionId,
    NAS_LOCAL_MODE ? executionPrompt : prompt,
  ]
  let child: ChildProcess
  let remoteScript = ''
  if (NAS_LOCAL_MODE) {
    child = spawn(NAS_CLAUDE_BINARY, claudeArgs, {
      cwd,
      env: { ...process.env, PATH: `${NAS_REMOTE_PATH}:${process.env.PATH || ''}` },
      stdio: ['ignore', 'pipe', 'pipe'],
    })
  } else {
    const encoded = (value: string) => Buffer.from(value).toString('base64')
    const encodedPrompt = encoded(prompt)
    const encodedCwd = encoded(cwd)
    const encodedProjectsRoot = encoded(projectsRoot)
    const encodedModel = encoded(model)
    const encodedEffort = encoded(effort)
    const encodedSession = encoded(actualSessionId)
    const inventoryScript = inventoryRequest
      ? Buffer.from([
        'const fs = require("node:fs");',
        `const render = ${renderNasProjectInventoryPrompt.toString()};`,
        `const getNames = ${nasProjectDirectoryNames.toString()};`,
        'const [root, encodedPrompt] = process.argv.slice(1);',
        'const names = getNames(fs.readdirSync(root, { withFileTypes: true }));',
        'process.stdout.write(Buffer.from(render(Buffer.from(encodedPrompt, "base64").toString(), names)).toString("base64"));',
      ].join('\n')).toString('base64')
      : ''
    const rootAssignments = NAS_CLAUDE_WORKSPACE_ROOTS.map((root, index) => `ROOT_${index}=$(printf %s ${encoded(root)} | base64 -d)`).join('\n')
    const rootNames = NAS_CLAUDE_WORKSPACE_ROOTS.map((_, index) => `"$ROOT_${index}"`).join(' ')
    const runCommand = [
      JSON.stringify(NAS_CLAUDE_BINARY),
      `--print --output-format stream-json --include-partial-messages --verbose ${claudeNasPermissionArgs().map((value) => JSON.stringify(value)).join(' ')}`,
      '--add-dir "$PROJECTS_ROOT"',
      '--model "$MODEL" --effort "$EFFORT"',
      sessionId ? '--resume "$SESSION_ID"' : '--session-id "$SESSION_ID"',
      '"$PROMPT"',
    ].join(' ')
    remoteScript = [
      'set -eu',
      `export PATH=${NAS_REMOTE_PATH}`,
      `PROMPT_B64=${encodedPrompt}`,
      `CWD=$(printf %s ${encodedCwd} | base64 -d)`,
      `PROJECTS_ROOT=$(printf %s ${encodedProjectsRoot} | base64 -d)`,
      `MODEL=$(printf %s ${encodedModel} | base64 -d)`,
      `EFFORT=$(printf %s ${encodedEffort} | base64 -d)`,
      `SESSION_ID=$(printf %s ${encodedSession} | base64 -d)`,
      rootAssignments,
      'RESOLVED_CWD=$(cd -- "$CWD" 2>/dev/null && pwd -P) || { echo "Claude working directory does not exist" >&2; exit 64; }',
      'RESOLVED_PROJECTS_ROOT=$(cd -- "$PROJECTS_ROOT" 2>/dev/null && pwd -P) || { echo "Claude projects root does not exist" >&2; exit 64; }',
      'ALLOWED=0',
      'PROJECTS_ROOT_ALLOWED=0',
      `for ROOT in ${rootNames}; do if [ -d "$ROOT" ]; then REAL_ROOT=$(cd -- "$ROOT" && pwd -P); if [ "$REAL_ROOT" = / ]; then case "$RESOLVED_CWD" in /*) ALLOWED=1;; esac; else case "$RESOLVED_CWD" in "$REAL_ROOT"|"$REAL_ROOT"/*) ALLOWED=1;; esac; fi; fi; done`,
      `for ROOT in ${rootNames}; do if [ -d "$ROOT" ]; then REAL_ROOT=$(cd -- "$ROOT" && pwd -P); if [ "$REAL_ROOT" = / ]; then case "$RESOLVED_PROJECTS_ROOT" in /*) PROJECTS_ROOT_ALLOWED=1;; esac; else case "$RESOLVED_PROJECTS_ROOT" in "$REAL_ROOT"|"$REAL_ROOT"/*) PROJECTS_ROOT_ALLOWED=1;; esac; fi; fi; done`,
      '[ "$ALLOWED" = 1 ] || { echo "Claude working directory is outside the NAS workspace allowlist" >&2; exit 64; }',
      '[ "$PROJECTS_ROOT_ALLOWED" = 1 ] || { echo "Claude projects root is outside the NAS workspace allowlist" >&2; exit 64; }',
      ...(inventoryScript ? [
        `PROMPT_B64=$(node -e "$(printf %s ${inventoryScript} | base64 -d)" "$RESOLVED_PROJECTS_ROOT" "$PROMPT_B64")`,
      ] : []),
      'PROMPT=$(printf %s "$PROMPT_B64" | base64 -d)',
      'cd -- "$RESOLVED_CWD"',
      `exec ${runCommand}`,
      '',
    ].filter(Boolean).join('\n')
    child = spawn('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', NAS_SSH_TARGET, 'bash', '-s'], {
      stdio: ['pipe', 'pipe', 'pipe'],
      env: process.env,
    })
  }
  activeRuns.set(runId, { child, deviceId: 'nas', provider: 'claude', threadId: responseThreadId })
  claudeRunStates.start(runId, responseThreadId)
  const timeout = setTimeout(() => { if (child.exitCode === null) child.kill('SIGTERM') }, NAS_RUN_TIMEOUT_MS)
  res.statusCode = 200
  res.setHeader('Content-Type', 'text/event-stream; charset=utf-8')
  res.setHeader('Cache-Control', 'no-cache, no-transform')
  res.setHeader('Connection', 'keep-alive')
  res.setHeader('X-Accel-Buffering', 'no')
  res.flushHeaders?.()
  writeSse(res, { threadId: responseThreadId })
  const heartbeat = startSseHeartbeat(res)
  let buffer = ''
  let stderr = Buffer.alloc(0)
  let spawnError = ''
  let streamingDeltaSeen = false
  let emittedText = ''
  let emittedStatus = ''
  let emittedLog = false
  let streamFinished = false
  let resultSeen = false
  let resultError = ''
  const emitStatus = (status: string) => {
    if (status && status !== emittedStatus) {
      emittedStatus = status
      writeSse(res, { type: 'status', status })
    }
  }
  const emitSnapshot = (value: string) => {
    if (!value || streamingDeltaSeen) return
    const delta = value.startsWith(emittedText) ? value.slice(emittedText.length) : value
    if (delta) {
      claudeRunStates.append(runId, delta)
      writeSse(res, { delta })
    }
    emittedText = value.startsWith(emittedText) ? value : `${emittedText}${value}`
  }
  const emitLine = (line: string) => {
    if (!line.trim()) return
    try {
      const value = JSON.parse(line) as JsonRecord
      const event = value.event && typeof value.event === 'object' ? value.event as JsonRecord : undefined
      if (value.type === 'system') emitStatus('Claude 已连接，正在准备任务…')
      else if (value.type === 'stream_event') emitStatus('正在生成回复…')
      else if (value.type === 'assistant') emitStatus('正在整理回复…')
      else if (value.type === 'result') emitStatus('正在收尾…')
      const candidateSessionId = [value.session_id, value.sessionId].find(isUuid)
      if (candidateSessionId) {
        const resolvedThreadId = `nas-claude-${candidateSessionId.toLowerCase()}`
        updateActiveRunThread(activeRuns, runId, child, resolvedThreadId)
        claudeRunStates.updateThread(runId, resolvedThreadId)
        if (candidateSessionId.toLowerCase() !== actualSessionId) writeSse(res, { threadId: resolvedThreadId })
      }
      const delta = event?.delta && typeof event.delta === 'object' ? event.delta as JsonRecord : undefined
      const streamedText = value.type === 'stream_event' && delta?.type === 'text_delta' && typeof delta.text === 'string'
        ? delta.text
        : value.type === 'content_block_delta' && typeof (value.delta as JsonRecord | undefined)?.text === 'string'
          ? String((value.delta as JsonRecord).text)
          : ''
      if (streamedText) {
        streamingDeltaSeen = true
        emittedText += streamedText
        claudeRunStates.append(runId, streamedText)
        writeSse(res, { delta: streamedText })
      } else if (value.type === 'assistant') {
        const message = value.message && typeof value.message === 'object' ? value.message as JsonRecord : {}
        const content = Array.isArray(message.content)
          ? message.content.map((block) => block && typeof block === 'object' && (block as JsonRecord).type === 'text' && typeof (block as JsonRecord).text === 'string' ? (block as JsonRecord).text : '').join('')
          : typeof message.content === 'string' ? message.content : ''
        emitSnapshot(content)
      } else if (value.type === 'result' && typeof value.result === 'string') {
        resultSeen = isSuccessfulClaudeResultEvent(value) && Boolean(value.result.trim())
        if (!isSuccessfulClaudeResultEvent(value)) resultError = processDiagnostic(value.result || String(value.error || 'Claude 返回错误结果'))
        emitSnapshot(value.result)
      } else if (value.type === 'result') {
        if (!isSuccessfulClaudeResultEvent(value)) resultError = processDiagnostic(String(value.result || value.error || 'Claude 返回错误结果'))
      } else if (value.type === 'error') {
        const detail = typeof value.error === 'string' ? value.error : 'Claude 返回错误事件'
        resultError = processDiagnostic(detail)
      }
    } catch {
      // Ignore diagnostics and partial JSON lines; stderr remains the CLI error channel.
    }
  }
  child.stdout?.on('data', (chunk: Buffer) => {
    buffer += chunk.toString()
    const lines = buffer.split(/\r?\n/)
    buffer = lines.pop() ?? ''
    lines.forEach(emitLine)
  })
  child.stderr?.on('data', (chunk: Buffer) => { stderr = appendBoundedStderr(stderr, chunk) })
  child.on('error', (error) => {
    spawnError = error instanceof Error ? error.message : 'NAS Claude 启动失败'
  })
  child.on('close', (code) => {
    clearActiveRun(activeRuns, runId, child)
    if (streamFinished) return
    streamFinished = true
    clearTimeout(timeout)
    clearInterval(heartbeat)
    if (buffer) emitLine(buffer)
    const detail = nasResumeDiagnostic(stderr.toString('utf8'), spawnError)
    const error = claudeRunFailure({ code, resultSeen, resultError, diagnostic: detail, resuming: Boolean(sessionId) })
    if (!error) {
      claudeRunStates.finish(runId)
      writeSse(res, { type: 'done' })
    } else {
      claudeRunStates.finish(runId, error)
      writeSse(res, detail ? { error, diagnostic: detail } : { error })
    }
    if (!res.writableEnded) res.end()
  })
  if (!NAS_LOCAL_MODE) child.stdin.end(remoteScript)
  stopRunWhenResponseDisconnects(res, child, false)
  } finally {
    res.removeListener('close', onResponseClose)
    if (operationLockHeld) releaseSessionOperationLock('nas', 'claude', `nas-claude-${sessionId}`)
  }
}

const HEALTH_TIMEOUT_MS = Math.max(1_500, Number(process.env.CODEX_MOBILE_HEALTH_TIMEOUT_MS || 5_000))

const probe = async (url: string) => {
  const started = Date.now()
  let lastFailure: { statusCode: number; payload?: unknown; error?: string } = { statusCode: 0, error: '连接失败' }
  // Retry one server-side failure, but do not retry a refused or timed-out
  // host connection. A sleeping Mac should not hold the mobile shell for two
  // full timeout windows while the NAS is already available.
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const attemptStarted = Date.now()
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS)
    try {
      const response = await fetch(url, { signal: controller.signal, headers: { Accept: 'application/json' } })
      const body = await response.text()
      let payload: unknown = undefined
      try { payload = JSON.parse(body) } catch { /* health endpoints may return plain text */ }
      if (response.ok || attempt === 1 || response.status < 500) {
        return { ok: response.ok, statusCode: response.status, latency: Date.now() - attemptStarted, payload }
      }
      lastFailure = { statusCode: response.status, payload, error: `HTTP ${response.status}` }
    } catch (error) {
      lastFailure = { statusCode: 0, error: error instanceof Error ? error.message : '连接失败' }
      break
    } finally {
      clearTimeout(timer)
    }
    await new Promise((resolve) => setTimeout(resolve, 150))
  }
  return { ok: false, statusCode: lastFailure.statusCode, latency: Date.now() - started, payload: lastFailure.payload, error: lastFailure.error }
}

const claudeCapabilities = () => {
  const models = Array.from(new Set(NAS_CLAUDE_MODEL_IDS))
  const defaultModel = models.includes(NAS_CLAUDE_DEFAULT_MODEL) ? NAS_CLAUDE_DEFAULT_MODEL : models[0] || ''
  const modelDetails = Object.fromEntries(models.map((id) => [id, {
    id,
    label: id === 'sonnet' ? 'Claude Sonnet' : id === 'opus' ? 'Claude Opus' : id === 'haiku' ? 'Claude Haiku' : id,
    provider: 'Claude Code',
    source: 'NAS Claude CLI model allowlist',
    reasoningEfforts: NAS_CLAUDE_EFFORTS,
  }]))
  return {
    models,
    reasoningEfforts: NAS_CLAUDE_EFFORTS,
    defaultModel,
    defaultReasoning: 'medium',
    provider: 'Claude Code',
    source: 'NAS Claude CLI allowlist',
    modelDetails,
    modelAliases: {},
  }
}

const buildNasCodexCapabilities = ({ configuredModel, ollamaModel, defaultReasoning, aliases, catalog, explicitModelIds }) => {
  const validModelId = (id) => typeof id === 'string' && /^[A-Za-z0-9._:/-]{1,128}$/.test(id)
  const models = Array.from(new Set([
    ...explicitModelIds,
    configuredModel,
    ...Object.values(aliases),
  ].filter(validModelId)))
  const modelDetails = Object.fromEntries(models.map((id) => [id, {
    id,
    label: id === ollamaModel ? (id === 'qwen3:4b' ? 'Qwen 3 · 4B' : id) : catalog[id]?.label || DESKTOP_MODEL_LABELS[id] || id,
    aliases: id === 'gpt-5.6-sol' ? ['gpt-5.6'] : undefined,
    provider: id === ollamaModel ? 'Ollama' : 'CC Switch',
    source: id === ollamaModel
      ? 'NAS .env / Ollama'
      : catalog[id]
        ? 'NAS 配置模型（CC Switch 目录仅用于标签）'
        : 'NAS 配置 / 显式模型 allowlist',
    reasoningEfforts: id === ollamaModel ? ['low', 'medium', 'high'] : ['low', 'medium', 'high', 'ultra'],
  }]))
  const selectedDefault = models.includes(configuredModel) ? configuredModel : models[0] || ''
  return {
    models,
    reasoningEfforts: ['low', 'medium', 'high', 'ultra'],
    defaultModel: selectedDefault,
    defaultReasoning,
    provider: 'CC Switch / Ollama',
    source: 'NAS provider 配置、Ollama 配置与显式模型 allowlist',
    modelDetails,
    modelAliases: aliases,
  }
}

const isAllowedNasCodexPreference = (capabilities, model, reasoning) => {
  if (!model) return false
  const details = capabilities.modelDetails?.[model]
  const efforts = details?.reasoningEfforts?.length ? details.reasoningEfforts : capabilities.reasoningEfforts
  return capabilities.models.includes(model) && (!reasoning || efforts.includes(reasoning))
}

const capabilitiesFor = async (deviceId: string, provider = 'codex') => {
  if (provider === 'claude') return deviceId === 'nas' ? claudeCapabilities() : { ...claudeCapabilities(), models: [], defaultModel: '' }
  if (deviceId === 'mac') {
    const configPath = path.join(CODEX_HOME, 'config.toml')
    const configuredModel = parseTomlValue(configPath, 'model') || 'gpt-5.6-sol'
    const configuredReasoning = parseTomlValue(configPath, 'model_reasoning_effort') || 'ultra'
    const modelResponse = await probe(`${MAC_HEALTH_URL.replace(/\/(health|readyz|healthz)\/?$/, '')}/v1/models`)
    const discovered = modelResponse.payload && typeof modelResponse.payload === 'object'
      ? (modelResponse.payload as JsonRecord).models
      : undefined
    const catalog = readCcSwitchModelCatalog()
    const models = mergeModelIds(configuredModel, discovered, catalog)
    const catalogModels = DESKTOP_MODEL_ORDER.filter((id) => catalog[id])
    const details = Object.fromEntries(models.map((id) => {
      const catalogDetail = catalog[id]
      return [id, {
        id,
        label: catalogDetail?.label || DESKTOP_MODEL_LABELS[id] || id,
        aliases: id === 'gpt-5.6-sol' ? ['gpt-5.6'] : undefined,
        provider: catalogDetail?.provider || parseTomlValue(configPath, 'model_provider') || 'custom',
        source: catalogDetail ? 'CC Switch 本机模型目录' : 'Mac 本机 Codex 配置 / v1/models',
        reasoningEfforts: ['low', 'medium', 'high', 'ultra'],
      }]
    }))
    return {
      models,
      reasoningEfforts: ['low', 'medium', 'high', 'ultra'],
      defaultModel: configuredModel,
      defaultReasoning: configuredReasoning,
      provider: catalogModels.length ? 'CC Switch' : parseTomlValue(configPath, 'model_provider') || 'custom',
      source: catalogModels.length ? 'Mac Codex / CC Switch 本机模型目录' : 'Mac 本机 Codex 配置 / v1/models',
      modelDetails: details,
      modelAliases: {},
    }
  }
  const configPath = path.join('/Users/exampleuser/Documents/Codex/.codex-nas-proxy', 'nas-config.toml')
  const config = await readNasModelConfig()
  const configuredModel = config.providerModel || parseTomlValue(configPath, 'model') || ''
  const ollamaModel = config.ollamaModel || ''
  const reasoning = parseTomlValue(configPath, 'model_reasoning_effort') || 'ultra'
  const modelAliases = config.aliases
  const catalog = readCcSwitchModelCatalog()
  // The pricing catalog is display metadata only. Provider config, Ollama
  // config and an operator-maintained allowlist define what can be selected.
  return buildNasCodexCapabilities({
    configuredModel,
    ollamaModel,
    defaultReasoning: reasoning,
    aliases: modelAliases,
    catalog,
    explicitModelIds: NAS_MODEL_ALLOWLIST,
  })
}

const localBridgePlugin = (): Plugin => ({
  name: 'codex-mobile-local-bridge',
  configureServer(server) {
    if (!BRIDGE_ENABLED) return
    server.middlewares.use(async (req, res, next) => {
      const requestUrl = new URL(req.url || '/', 'http://localhost')
      if (!requestUrl.pathname.startsWith('/__codex_mobile/')) {
        if (requestUrl.pathname === '/healthz') {
          json(res, 200, { status: 'ok', service: 'codex-mobile', timestamp: new Date().toISOString() })
          return
        }
        next()
        return
      }
      try {
        if (requestUrl.pathname === '/__codex_mobile/health') {
          const deviceId = requestUrl.searchParams.get('deviceId') || 'mac'
          const target = deviceId === 'nas' ? NAS_HEALTH_URL : MAC_HEALTH_URL
          const result = await probe(target)
          const reportedStatus = result.payload && typeof result.payload === 'object'
            ? String((result.payload as JsonRecord).status || (result.payload as JsonRecord).state || '').toLowerCase()
            : ''
          const status = result.ok
            ? 'online'
            : reportedStatus === 'sleeping'
              ? 'sleeping'
              : reportedStatus === 'offline'
                ? 'offline'
                : 'unreachable'
          json(res, 200, {
            deviceId,
            status,
            statusSource: 'live',
            latency: result.ok ? result.latency : undefined,
            lastProbeAt: new Date().toISOString(),
            lastSeen: result.ok ? new Date().toISOString() : undefined,
            probeError: result.ok
              ? undefined
              : status === 'unreachable'
                ? deviceId === 'mac'
                  ? 'NAS 无法访问 Mac Host Agent；这不代表 Mac 已关机'
                  : '探针无法到达 NAS；这不代表 NAS 已关机'
                : result.error || `HTTP ${result.statusCode}`,
            details: result.payload,
          })
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/capabilities') {
          const deviceId = requestUrl.searchParams.get('deviceId') || 'mac'
          const provider = requestUrl.searchParams.get('provider') || 'codex'
          if (provider !== 'codex' && provider !== 'claude') {
            json(res, 400, { error: '不支持的 AI provider' })
            return
          }
          if (provider === 'claude' && deviceId !== 'nas') {
            json(res, 400, { error: 'Claude Code 当前只连接 NAS' })
            return
          }
          if (deviceId === 'mac' && !MAC_LOCAL_BRIDGE_ENABLED) {
            json(res, 200, { models: [], reasoningEfforts: [], defaultModel: '', defaultReasoning: '', source: 'mac-host-agent-unavailable' })
            return
          }
          json(res, 200, await capabilitiesFor(deviceId, provider))
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/directories' && req.method === 'GET') {
          if ((requestUrl.searchParams.get('deviceId') || 'nas') !== 'nas') {
            json(res, 400, { error: '目录浏览当前只支持 NAS' })
            return
          }
          try {
            const directoryPath = requestUrl.searchParams.get('path') || '/'
            json(res, 200, await readNasDirectories(directoryPath))
          } catch (error) {
            const message = error instanceof Error ? error.message : '读取 NAS 目录失败'
            const clientError = /绝对路径|不在允许|不存在、不可访问/.test(message)
            json(res, clientError ? 400 : 502, { error: message })
          }
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/sessions') {
          if (isPublicRequest(req)) {
            json(res, 403, { error: '公网访问已关闭会话历史，请先启用 Cloudflare Access 或认证移动网关' })
            return
          }
          const deviceId = requestUrl.searchParams.get('deviceId') || 'mac'
          const provider = requestUrl.searchParams.get('provider') || 'codex'
          const includeMessages = requestUrl.searchParams.get('includeMessages') !== '0'
          if (provider !== 'codex' && provider !== 'claude') {
            json(res, 400, { error: '不支持的 AI provider' })
            return
          }
          if (provider === 'claude') {
            if (deviceId !== 'nas') {
              json(res, 400, { error: 'Claude Code 当前只连接 NAS' })
              return
            }
            try { json(res, 200, await readNasClaudeSessions(includeMessages)) } catch (error) {
              json(res, 502, { projects: [], threads: [], source: 'error', error: error instanceof Error ? error.message : '读取 NAS Claude 会话失败' })
            }
            return
          }
          if (deviceId === 'nas') {
            try { json(res, 200, await readNasCodexSessions(includeMessages)) } catch (error) { json(res, 502, { projects: [], threads: [], source: 'error', error: error instanceof Error ? error.message : '读取 NAS 会话失败' }) }
            return
          }
          if (deviceId !== 'mac') { json(res, 200, { projects: [], threads: [], source: 'none' }); return }
          if (!MAC_LOCAL_BRIDGE_ENABLED) {
            json(res, 200, { projects: [], threads: [], source: 'mac-host-agent-unavailable', error: 'Mac Host Agent 尚未接入 NAS' })
            return
          }
          json(res, 200, readCodexSessions(includeMessages))
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/sessions/rename' && req.method === 'POST') {
          if (!canWriteBridge(req)) {
            json(res, 403, { error: '当前浏览器未获得桥接写入权限' })
            return
          }
          let payload: JsonRecord
          try {
            const raw = await readRequestBody(req, 16 * 1024)
            const parsed = JSON.parse(raw) as unknown
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('请求体必须是 JSON 对象')
            payload = parsed as JsonRecord
          } catch (error) {
            json(res, 400, { error: error instanceof Error ? error.message : '请求体无效' })
            return
          }
          const deviceId = typeof payload.deviceId === 'string' ? payload.deviceId : ''
          const provider = typeof payload.provider === 'string' ? payload.provider : ''
          const threadId = typeof payload.threadId === 'string' ? payload.threadId : ''
          try {
            const result = await renameSession(deviceId, provider, threadId, payload.title)
            json(res, 200, { ok: true, ...result })
          } catch (error) {
            const message = error instanceof Error ? error.message : '重命名会话失败'
            json(res, /仍在运行|正在执行其他操作/.test(message) ? 409 : 400, { error: message })
          }
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/sessions/archive' && req.method === 'POST') {
          if (!canWriteBridge(req)) {
            json(res, 403, { error: '当前浏览器未获得桥接写入权限' })
            return
          }
          let payload: JsonRecord
          try {
            const raw = await readRequestBody(req, 16 * 1024)
            const parsed = JSON.parse(raw) as unknown
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('请求体必须是 JSON 对象')
            payload = parsed as JsonRecord
          } catch (error) {
            json(res, 400, { error: error instanceof Error ? error.message : '请求体无效' })
            return
          }
          const deviceId = typeof payload.deviceId === 'string' ? payload.deviceId : ''
          const threadId = typeof payload.threadId === 'string' ? payload.threadId : ''
          const provider = payload.provider === 'claude' || threadId.startsWith('nas-claude-') ? 'claude' : 'codex'
          const archived = payload.archived !== false
          if (provider === 'claude') {
            const match = threadId.match(/^nas-claude-([0-9a-f-]{36})$/i)
            if (deviceId !== 'nas' || !match) {
              json(res, 400, { error: 'threadId 必须是 NAS Claude 会话' })
              return
            }
            await archiveNasClaudeSession(match[1], archived)
            json(res, 200, { ok: true, deviceId, provider, threadId, archived })
            return
          }
          if (deviceId === 'mac') {
            const match = threadId.match(/^codex-([0-9a-f-]{36})$/i)
            if (!match || !MAC_LOCAL_BRIDGE_ENABLED) {
              json(res, 400, { error: 'threadId 必须是本机 Codex 会话' })
              return
            }
            await archiveLocalCodexSession(match[1], archived)
            json(res, 200, { ok: true, deviceId, threadId, archived })
            return
          }
          if (deviceId === 'nas') {
            const match = threadId.match(/^example-nas-([0-9a-f-]{36})$/i)
            if (!match) {
              json(res, 400, { error: 'threadId 必须是 NAS Codex 会话' })
              return
            }
            await archiveNasCodexSession(match[1], archived)
            json(res, 200, { ok: true, deviceId, threadId, archived })
            return
          }
          json(res, 400, { error: '不支持的设备' })
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/sessions/preferences' && req.method === 'POST') {
          if (!canWriteBridge(req)) {
            json(res, 403, { error: '当前浏览器未获得桥接写入权限' })
            return
          }
          let payload: JsonRecord
          try {
            const raw = await readRequestBody(req, 16 * 1024)
            const parsed = JSON.parse(raw) as unknown
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('请求体必须是 JSON 对象')
            payload = parsed as JsonRecord
          } catch (error) {
            json(res, 400, { error: error instanceof Error ? error.message : '请求体无效' })
            return
          }
          const deviceId = typeof payload.deviceId === 'string' ? payload.deviceId : ''
          const threadId = typeof payload.threadId === 'string' ? payload.threadId : ''
          const provider = payload.provider === 'claude' || threadId.startsWith('nas-claude-') ? 'claude' : 'codex'
          const model = typeof payload.model === 'string' ? payload.model : ''
          const reasoning = typeof payload.reasoning === 'string' ? payload.reasoning : ''
          if (deviceId !== 'nas' || payload.provider !== undefined && payload.provider !== 'claude' && payload.provider !== 'codex') {
            json(res, 400, { error: '模型偏好只支持 NAS Codex 或 Claude 会话' })
            return
          }
          try {
            const result = await setNasSessionPreferences(provider, threadId, { model, reasoning })
            json(res, 200, { ok: true, deviceId, provider, ...result })
          } catch (error) {
            json(res, 400, { error: error instanceof Error ? error.message : '保存模型偏好失败' })
          }
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/sessions/trash' && req.method === 'POST') {
          if (!canWriteBridge(req)) {
            json(res, 403, { error: '当前浏览器未获得桥接写入权限' })
            return
          }
          let payload: JsonRecord
          try {
            const raw = await readRequestBody(req, 16 * 1024)
            const parsed = JSON.parse(raw) as unknown
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('请求体必须是 JSON 对象')
            payload = parsed as JsonRecord
          } catch (error) {
            json(res, 400, { error: error instanceof Error ? error.message : '请求体无效' })
            return
          }
          const deviceId = typeof payload.deviceId === 'string' ? payload.deviceId : ''
          const threadId = typeof payload.threadId === 'string' ? payload.threadId : ''
          const provider = payload.provider === 'claude' || threadId.startsWith('nas-claude-') ? 'claude' : 'codex'
          if (deviceId !== 'nas' || payload.trashed !== true && payload.trashed !== false) {
            json(res, 400, { error: '废纸篓只支持 NAS 会话，且需要明确 trashed 状态' })
            return
          }
          try {
            const result = await setNasSessionTrashed(provider, threadId, payload.trashed)
            json(res, 200, { ok: true, deviceId, provider, ...result })
          } catch (error) {
            json(res, 400, { error: error instanceof Error ? error.message : '更新废纸篓状态失败' })
          }
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/sessions/delete' && req.method === 'POST') {
          if (!canWriteBridge(req)) {
            json(res, 403, { error: '当前浏览器未获得桥接写入权限' })
            return
          }
          let payload: JsonRecord
          try {
            const raw = await readRequestBody(req, 16 * 1024)
            const parsed = JSON.parse(raw) as unknown
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('请求体必须是 JSON 对象')
            payload = parsed as JsonRecord
          } catch (error) {
            json(res, 400, { error: error instanceof Error ? error.message : '请求体无效' })
            return
          }
          const deviceId = typeof payload.deviceId === 'string' ? payload.deviceId : ''
          const threadId = typeof payload.threadId === 'string' ? payload.threadId : ''
          const provider = payload.provider === 'claude'
            || (payload.provider === undefined && threadId.startsWith('nas-claude-'))
            ? 'claude'
            : payload.provider === undefined || payload.provider === 'codex'
              ? 'codex'
              : ''
          if (!provider || deviceId !== 'nas') {
            json(res, 400, { error: '删除仅支持 NAS Codex 或 Claude 会话' })
            return
          }
          if (provider === 'claude') {
            const match = threadId.match(/^nas-claude-([0-9a-f-]{36})$/i)
            if (!match) {
              json(res, 400, { error: 'threadId 必须是 NAS Claude 会话' })
              return
            }
            await deleteNasClaudeSession(match[1])
            json(res, 200, { ok: true, deviceId, provider, threadId, deleted: true })
            return
          }
          const match = threadId.match(/^example-nas-(.+)$/i)
          if (!match || !isStrictSessionUuid(match[1])) {
            json(res, 400, { error: 'threadId 必须是有效的 NAS Codex UUID 会话' })
            return
          }
          await deleteNasCodexSession(match[1])
          json(res, 200, { ok: true, deviceId, provider, threadId, deleted: true })
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/messages' && req.method === 'POST') {
          let payload: JsonRecord
          try {
            const raw = await readRequestBody(req)
            const parsed = JSON.parse(raw) as unknown
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('请求体必须是 JSON 对象')
            payload = parsed as JsonRecord
          } catch (error) {
            json(res, 400, { error: error instanceof Error ? error.message : '请求体无效' })
            return
          }
          const deviceId = typeof payload.deviceId === 'string' ? payload.deviceId : ''
          const provider = typeof payload.provider === 'string' ? payload.provider : 'codex'
          if (!canWriteBridge(req)) {
            json(res, 403, {
              error: BRIDGE_WRITE_ENABLED
                ? '本机桥接写入仅允许本机访问；远程访问请配置 CODEX_MOBILE_BRIDGE_TOKEN'
                : '本机桥接写入已关闭，请设置 CODEX_MOBILE_ENABLE_LOCAL_WRITE=1 后重启服务',
            })
            return
          }
          if (provider === 'claude') {
            if (deviceId !== 'nas') { json(res, 400, { error: 'Claude Code 当前只连接 NAS' }); return }
            await resumeNasClaudeSession(res, payload)
            return
          }
          if (provider !== 'codex') { json(res, 400, { error: '不支持的 AI provider' }); return }
          if (deviceId === 'nas') { await resumeNasCodexSession(res, payload); return }
          if (deviceId !== 'mac') { json(res, 400, { error: '不支持的设备' }); return }
          if (!MAC_LOCAL_BRIDGE_ENABLED) {
            json(res, 503, { error: 'Mac Host Agent 尚未接入 NAS，当前只能操作 Synology NAS' })
            return
          }
          resumeCodexSession(res, payload)
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/runs/cancel' && req.method === 'POST') {
          if (!canWriteBridge(req)) {
            json(res, 403, { error: '当前浏览器未获得桥接写入权限' })
            return
          }
          let payload: JsonRecord = {}
          try {
            const raw = await readRequestBody(req, 8 * 1024)
            const parsed = JSON.parse(raw) as unknown
            if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) payload = parsed as JsonRecord
          } catch {
            // Cancellation is best effort; a closed stream still terminates the
            // associated child process.
          }
          const runId = typeof payload.runId === 'string' ? payload.runId : ''
          if (runId) await waitForRunClose(activeRuns, runId)
          res.statusCode = 204
          res.end()
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/runs/status' && req.method === 'GET') {
          if (!canWriteBridge(req)) {
            json(res, 403, { error: '当前浏览器未获得桥接写入权限' })
            return
          }
          const runId = requestUrl.searchParams.get('runId') || ''
          const activeRun = runId ? activeRuns.get(runId) : undefined
          if (activeRun?.provider === 'claude') {
            json(res, 200, { ...claudeRunStates.get(runId), active: true, provider: 'claude' })
            return
          }
          const finishedClaudeRun = runId ? claudeRunStates.get(runId) : undefined
          if (finishedClaudeRun) {
            json(res, 200, { ...finishedClaudeRun, active: false, provider: 'claude' })
            return
          }
          json(res, 200, { active: Boolean(runId && activeRuns.has(runId)) })
          return
        }
        if (requestUrl.pathname === '/__codex_mobile/bridge-info') {
          const authenticatedRequest = UNIFIED_AUTH_ENABLED && unifiedRequestAuthenticated(req)
          json(res, 200, {
            enabled: true,
            readOnlySessions: isPublicRequest(req),
            writeEnabled: BRIDGE_WRITE_ENABLED,
            // When unified auth is enabled, every non-health request has
            // already passed the shared account-center session check.
            localWriteEnabled: BRIDGE_WRITE_ENABLED,
            remoteWriteEnabled: BRIDGE_WRITE_ENABLED && (Boolean(BRIDGE_TOKEN) || authenticatedRequest),
            remoteWriteRequiresToken: !authenticatedRequest,
            requestWriteAllowed: canWriteBridge(req),
            resume: { mac: MAC_LOCAL_BRIDGE_ENABLED, nas: true },
            write: { mac: BRIDGE_WRITE_ENABLED && MAC_LOCAL_BRIDGE_ENABLED, nas: BRIDGE_WRITE_ENABLED },
            note: authenticatedRequest
              ? '当前请求已由 Gantt 统一账号保护；登录后可读取会话并续接运行'
              : isPublicRequest(req)
                ? '公网 Host 当前只开放页面、健康和能力接口；会话历史需先接入 Cloudflare Access 或认证移动网关'
                : NAS_LOCAL_MODE
                  ? 'NAS 本机通过受限的 Codex CLI resume；会话使用本机 SQLite 与 rollout 只读读取'
                  : 'Mac 和 NAS 均通过受限的 Codex CLI resume；NAS 通过 SSH 访问远端 SQLite 与 CLI',
          })
          return
        }
        json(res, 404, { error: 'unknown local bridge endpoint' })
      } catch (error) {
        const message = error instanceof Error ? error.message : '本地桥接失败'
        console.error('[codex-mobile] bridge request failed:', error)
        if (!res.headersSent && !res.writableEnded) {
          json(res, 500, { error: message })
        } else if (!res.writableEnded && !res.destroyed) {
          writeSse(res, { error: message })
          res.end()
        }
      }
    })
  },
})

const unifiedAuthPlugin = (): Plugin => ({
  name: 'codex-mobile-unified-auth',
  configureServer(server) {
    if (!UNIFIED_AUTH_ENABLED) return
    server.middlewares.use(async (req, res, next) => {
      if (res.writableEnded || res.destroyed) return
      const requestUrl = new URL(req.url || '/', 'http://localhost')
      const pathName = requestUrl.pathname
      // Browsers fetch manifests and icons without credentials in several PWA
      // modes. Keep only these non-sensitive shell resources public so their
      // redirects cannot replace the app with the account-center login HTML.
      const publicShellAsset = pathName === '/manifest.webmanifest' || pathName === '/icon.svg'
      if (pathName === '/healthz' || pathName === '/__codex_mobile/health' || publicShellAsset) {
        next()
        return
      }
      if (await unifiedSessionActive(req)) {
        if (res.writableEnded || res.destroyed) return
        ;(req as Connect.IncomingMessage & { __codexUnifiedAuthVerified?: boolean }).__codexUnifiedAuthVerified = true
        next()
        return
      }
      const loginUrl = unifiedLoginRedirect(req)
      if (pathName.startsWith('/__codex_mobile/')) {
        json(res, 401, { error: 'unified_auth_required', loginUrl })
        return
      }
      if (req.method === 'GET' || req.method === 'HEAD') {
        res.statusCode = 302
        res.setHeader('Location', loginUrl)
        res.setHeader('Cache-Control', 'no-store')
        res.end()
        return
      }
      json(res, 401, { error: 'unified_auth_required', loginUrl })
    })
  },
})

export default defineConfig({
  plugins: [react(), unifiedAuthPlugin(), localBridgePlugin()],
  server: {
    host: true,
    port: 4173,
    allowedHosts: ['codex.example.com'],
  },
})

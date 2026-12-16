import { mergeMessageHistory } from './types'
import { gatewayWriteErrorMessage, isGatewayWriteAcknowledged } from './gateway-write-contract.mjs'
import { providerForSnapshotThread, providerForThread } from './session-provider.mjs'
import { readSseEvents } from './sse-stream.mjs'
import { recoverClaudeRun as recoverClaudeRunState } from './claude-run-recovery.mjs'
import type {
  AppState,
  CodexAdapter,
  DeviceCapabilities,
  DeviceModelDetails,
  DeviceProbeResult,
  DirectoryListing,
  Message,
  Project,
  RunStatus,
  SendMessageInput,
  SessionBucket,
  SessionProvider,
  SessionRefreshOptions,
  SessionSnapshot,
  Thread,
} from './types'

const STORAGE_KEY = 'codex-mobile-state-v2'
const LEGACY_STORAGE_KEY = 'codex-mobile-state-v1'

const now = new Date()
const ago = (minutes: number) => new Date(now.getTime() - minutes * 60_000).toISOString()

const seedState: AppState = {
  activeDeviceId: 'nas',
  activeProjectId: 'task-hub',
  activeThreadId: 'thread-relay',
  devices: [
    {
      id: 'mac',
      name: 'MacBook Pro',
      kind: 'mac',
      status: 'online',
      statusSource: 'demo',
      lastSeen: '尚未探测',
      latency: 18,
      lastProbeAt: now.toISOString(),
      location: '书房 · macOS 15.4',
      version: 'Host 0.4.2',
      sessionCount: 2,
      capabilities: {
        models: ['gpt-5.6-sol'],
        reasoningEfforts: ['low', 'medium', 'high', 'ultra'],
        defaultModel: 'gpt-5.6-sol',
        defaultReasoning: 'ultra',
        provider: 'CC Switch',
        source: 'demo',
        modelDetails: {
          'gpt-5.6-sol': {
            id: 'gpt-5.6-sol',
            label: 'GPT-5.6 Sol',
            provider: 'CC Switch',
            source: 'demo',
            reasoningEfforts: ['low', 'medium', 'high', 'ultra'],
          },
        },
      },
    },
    {
      id: 'nas',
      name: 'Synology NAS',
      kind: 'nas',
      status: 'online',
      statusSource: 'demo',
      lastSeen: '尚未探测',
      latency: 31,
      lastProbeAt: now.toISOString(),
      location: '家庭机柜 · DSM 7.2',
      version: 'Host 0.4.2',
      sessionCount: 3,
      capabilities: {
        models: ['gpt-5.6-sol', 'qwen3:4b'],
        reasoningEfforts: ['low', 'medium', 'high', 'ultra'],
        defaultModel: 'gpt-5.6-sol',
        defaultReasoning: 'ultra',
        provider: 'CC Switch',
        source: 'demo',
        modelDetails: {
          'gpt-5.6-sol': {
            id: 'gpt-5.6-sol',
            label: 'GPT-5.6 Sol',
            provider: 'CC Switch',
            source: 'demo',
            reasoningEfforts: ['low', 'medium', 'high', 'ultra'],
          },
          'qwen3:4b': {
            id: 'qwen3:4b',
            label: 'Qwen 3 · 4B',
            provider: 'Ollama',
            source: 'demo',
            reasoningEfforts: ['low', 'medium', 'high', 'ultra'],
          },
        },
      },
    },
  ],
  projects: [
    {
      id: 'task-hub',
      name: 'nas-ai-task-hub',
      path: '~/Projects/nas-ai-task-hub',
      branch: 'feat/mobile-gateway',
      source: 'demo',
      deviceId: 'nas',
      color: '#e76f45',
      openTasks: 4,
      updatedAt: ago(7),
    },
    {
      id: 'mobile-shell',
      name: 'codex-mobile',
      path: '~/Projects/codex-mobile',
      branch: 'main',
      source: 'demo',
      deviceId: 'nas',
      color: '#277f7a',
      openTasks: 2,
      updatedAt: ago(32),
    },
    {
      id: 'gantt',
      name: 'gantt-build',
      path: '~/Projects/gantt-build',
      branch: 'release/2026-08',
      source: 'demo',
      deviceId: 'mac',
      color: '#6d73c7',
      openTasks: 7,
      updatedAt: ago(84),
    },
    {
      id: 'mobile-shell-mac',
      name: 'codex-mobile',
      path: '~/Documents/Codex/codex-mobile',
      branch: 'main',
      source: 'demo',
      deviceId: 'mac',
      color: '#277f7a',
      openTasks: 2,
      updatedAt: ago(28),
    },
    {
      id: 'idea-workbench-mac',
      name: 'idea-workbench',
      path: '~/Documents/Codex/idea-workbench',
      branch: 'main',
      source: 'demo',
      deviceId: 'mac',
      color: '#9c6b9f',
      openTasks: 5,
      updatedAt: ago(140),
    },
    {
      id: 'model-hub',
      name: 'local-ai-model-hub',
      path: '~/Projects/local-ai-model-hub',
      branch: 'main',
      source: 'demo',
      deviceId: 'nas',
      color: '#c28a38',
      openTasks: 3,
      updatedAt: ago(180),
    },
  ],
  threads: [
    {
      id: 'thread-relay',
      title: '接通手机到 NAS 的消息中继',
      projectId: 'task-hub',
      deviceId: 'nas',
      updatedAt: ago(5),
      pinned: true,
      source: 'demo',
      readOnly: false,
      messages: [
        {
          id: 'm-relay-1',
          role: 'user',
          content: '先检查一下移动端网关的现状，重点看认证和断线重连。',
          createdAt: ago(12),
        },
        {
          id: 'm-relay-2',
          role: 'assistant',
          content:
            '我检查了 `nas-ai-task-hub`。任务队列和幂等键已经具备，下一步可以在网关层补上设备会话与 SSE 事件游标。\n\n我建议先从一个只读的 `/v1/mobile/capabilities` 开始，让手机端动态获取模型与 reasoning 选项。',
          createdAt: ago(10),
          model: 'gpt-5.6-sol',
          reasoning: 'medium',
        },
        {
          id: 'm-relay-3',
          role: 'user',
          content: '可以，先把 capabilities 接口和本地持久化骨架做出来。',
          createdAt: ago(7),
        },
        {
          id: 'm-relay-4',
          role: 'assistant',
          content:
            '收到。我会把设备、项目和会话都保留在 adapter 边界内，后续替换为真实 API 时，移动端不需要改界面。',
          createdAt: ago(5),
          model: 'gpt-5.6-sol',
          reasoning: 'medium',
        },
      ],
    },
    {
      id: 'thread-auth',
      title: '移动端配对与短期令牌',
      projectId: 'task-hub',
      deviceId: 'nas',
      updatedAt: ago(72),
      unread: 2,
      source: 'demo',
      readOnly: false,
      messages: [
        {
          id: 'm-auth-1',
          role: 'user',
          content: '给我列一下首次配对时需要的安全边界。',
          createdAt: ago(90),
        },
        {
          id: 'm-auth-2',
          role: 'assistant',
          content: '建议使用一次性二维码、设备级短期令牌，以及可撤销的刷新令牌。移动端不保存任何 Provider 凭据。',
          createdAt: ago(72),
          model: 'gpt-5.6-sol',
          reasoning: 'high',
        },
      ],
    },
    {
      id: 'thread-ui',
      title: '整理移动端三栏布局',
      projectId: 'mobile-shell',
      deviceId: 'nas',
      updatedAt: ago(33),
      source: 'demo',
      readOnly: false,
      messages: [
        {
          id: 'm-ui-1',
          role: 'user',
          content: '移动端优先，平板上再展开上下文面板。',
          createdAt: ago(45),
        },
        {
          id: 'm-ui-2',
          role: 'assistant',
          content: '已按 760px 和 1120px 两个断点安排布局，手机使用抽屉，平板保留轻量上下文栏。',
          createdAt: ago(33),
          model: 'gpt-5.6-sol',
          reasoning: 'medium',
        },
      ],
    },
    {
      id: 'thread-offline',
      title: 'Mac 关机时的任务策略',
      projectId: 'gantt',
      deviceId: 'mac',
      updatedAt: ago(96),
      source: 'demo',
      readOnly: false,
      messages: [
        {
          id: 'm-offline-1',
          role: 'user',
          content: '电脑睡眠时，手机发送的任务应该怎么处理？',
          createdAt: ago(110),
        },
        {
          id: 'm-offline-2',
          role: 'assistant',
          content: '可以将任务暂存到 NAS，并在 Mac 恢复在线后提示你是否迁移；默认不自动在另一台设备执行。',
          createdAt: ago(96),
          model: 'gpt-5.6-sol',
          reasoning: 'high',
        },
      ],
    },
    {
      id: 'thread-mac-mobile',
      title: '同步 Mac 上的移动端改动',
      projectId: 'mobile-shell-mac',
      deviceId: 'mac',
      updatedAt: ago(33),
      source: 'demo',
      readOnly: false,
      messages: [
        {
          id: 'm-mac-mobile-1',
          role: 'user',
          content: 'Mac 上的版本和 NAS 上的版本如何保持可审阅？',
          createdAt: ago(48),
        },
        {
          id: 'm-mac-mobile-2',
          role: 'assistant',
          content: '两台设备各自保留工作区和执行日志，移动端只同步线程摘要、运行事件与文件变更。合并前仍以 Git diff 和主机上的审批记录为准。',
          createdAt: ago(33),
          model: 'gpt-5.6-sol',
          reasoning: 'high',
        },
      ],
    },
  ],
}

const cloneState = (state: AppState): AppState => JSON.parse(JSON.stringify(state)) as AppState

const emptyCapabilities = (source: string): DeviceCapabilities => ({
  models: [],
  reasoningEfforts: [],
  defaultModel: '',
  defaultReasoning: '',
  provider: source,
  source,
})

type JsonRecord = Record<string, unknown>

const isRecord = (value: unknown): value is JsonRecord =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const asString = (value: unknown, fallback = ''): string =>
  typeof value === 'string' && value.trim() ? value : fallback

const optionalString = (value: unknown): string | undefined =>
  typeof value === 'string' && value.trim() ? value : undefined

const normalizeSessionProvider = (value: unknown): SessionProvider | undefined => {
  if (typeof value !== 'string') return undefined
  const normalized = value.trim().toLowerCase()
  if (normalized === 'codex' || normalized === 'claude') return normalized
  if (normalized === 'claude-code' || normalized === 'claude code') return 'claude'
  return undefined
}

const normalizeSessionBucket = (value: unknown): SessionBucket | undefined => {
  if (value === 'active' || value === 'archived' || value === 'trash') return value
  return undefined
}

const asNumber = (value: unknown): number | undefined => {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : undefined
  }
  return undefined
}

const asStringArray = (value: unknown): string[] => {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
}

const pathSlug = (value: string) => value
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

const asModelIdArray = (value: unknown): string[] => {
  if (!Array.isArray(value)) return []
  return value.map((item) => {
    if (typeof item === 'string') return item
    if (!isRecord(item)) return ''
    return asString(item.id ?? item.name ?? item.model, '')
  }).filter((item) => item.length > 0)
}

const normalizeModelDetails = (value: unknown): Record<string, DeviceModelDetails> | undefined => {
  if (Array.isArray(value)) {
    const details: Record<string, DeviceModelDetails> = {}
    value.forEach((item, index) => {
      if (!isRecord(item)) return
      const id = asString(item.id ?? item.name ?? item.model, `model-${index}`)
      details[id] = {
        id,
        label: optionalString(item.label ?? item.displayName),
        provider: optionalString(item.provider),
        source: optionalString(item.source),
        reasoningEfforts: asStringArray(item.reasoningEfforts ?? item.reasoning_efforts),
        aliases: asStringArray(item.aliases),
      }
    })
    return Object.keys(details).length > 0 ? details : undefined
  }
  if (!isRecord(value)) return undefined
  const details: Record<string, DeviceModelDetails> = {}
  Object.entries(value).forEach(([key, item]) => {
    if (typeof item === 'string') {
      details[key] = { id: key, label: item }
      return
    }
    if (!isRecord(item)) return
    const id = asString(item.id ?? item.name ?? item.model, key)
    details[key] = {
      id,
      label: optionalString(item.label ?? item.displayName),
      provider: optionalString(item.provider),
      source: optionalString(item.source),
      reasoningEfforts: asStringArray(item.reasoningEfforts ?? item.reasoning_efforts),
      aliases: asStringArray(item.aliases),
    }
  })
  return Object.keys(details).length > 0 ? details : undefined
}

const normalizeCapabilities = (payload: unknown, fallback?: DeviceCapabilities): DeviceCapabilities => {
  const root = isRecord(payload) ? payload : {}
  const nested = isRecord(root.capabilities)
    ? root.capabilities
    : isRecord(root.data)
      ? root.data
      : root
  const value = { ...root, ...(isRecord(nested) ? nested : {}) }
  const fallbackModels = fallback?.models ?? []
  const fallbackReasoning = fallback?.reasoningEfforts ?? []
  const models = asModelIdArray(value.models ?? value.model_ids ?? value.availableModels)
  const reasoningEfforts = asStringArray(value.reasoningEfforts ?? value.reasoning_efforts ?? value.reasoning)
  const initialModels = models.length > 0 ? models : [...fallbackModels]
  const initialReasoning = reasoningEfforts.length > 0 ? reasoningEfforts : [...fallbackReasoning]
  const defaultModel = asString(value.defaultModel ?? value.default_model, fallback?.defaultModel ?? initialModels[0] ?? '')
  const defaultReasoning = asString(
    value.defaultReasoning ?? value.default_reasoning,
    fallback?.defaultReasoning ?? initialReasoning[0] ?? '',
  )
  // Keep the configured defaults selectable even if a provider's discovery
  // endpoint omits them from its list.
  const resolvedModels = [...new Set(defaultModel ? [...initialModels, defaultModel] : initialModels)]
  const resolvedReasoning = [...new Set(defaultReasoning ? [...initialReasoning, defaultReasoning] : initialReasoning)]
  const modelDetails = normalizeModelDetails(value.modelDetails ?? value.model_details)
    ?? fallback?.modelDetails
  const aliasesValue = value.modelAliases ?? value.model_aliases
  const modelAliases = isRecord(aliasesValue)
    ? Object.entries(aliasesValue).reduce<Record<string, string>>((result, [key, item]) => {
      if (typeof item === 'string') result[key] = item
      return result
    }, {})
    : fallback?.modelAliases
  return {
    models: resolvedModels,
    reasoningEfforts: resolvedReasoning,
    defaultModel,
    defaultReasoning,
    provider: optionalString(value.provider ?? value.modelProvider ?? value.model_provider) ?? fallback?.provider,
    source: optionalString(value.source) ?? fallback?.source,
    modelDetails,
    modelAliases,
  }
}

const normalizeMessage = (value: unknown, index: number): Message | undefined => {
  if (!isRecord(value)) return undefined
  const roleValue = asString(value.role ?? value.type, 'assistant')
  const role = roleValue === 'user' || roleValue === 'system' ? roleValue : 'assistant'
  const content = asString(value.content ?? value.text ?? value.message, '')
  if (!content) return undefined
  return {
    id: asString(value.id ?? value.messageId, `message-${index}`),
    role,
    content,
    createdAt: asString(value.createdAt ?? value.created_at ?? value.timestamp, new Date().toISOString()),
    model: optionalString(value.model),
    reasoning: optionalString(value.reasoning ?? value.reasoningEffort),
    runId: optionalString(value.runId ?? value.run_id),
    threadId: optionalString(value.threadId ?? value.thread_id),
  }
}

const normalizeProject = (value: unknown, deviceId: string, index: number): Project | undefined => {
  if (!isRecord(value)) return undefined
  const path = asString(value.path ?? value.cwd ?? value.directory, '')
  const id = asString(value.id ?? value.projectId, `project-${deviceId}-${index}`)
  const name = asString(value.name ?? value.title, path.split('/').filter(Boolean).pop() ?? id)
  return {
    id,
    name,
    path,
    branch: asString(value.branch ?? value.gitBranch, '—'),
    source: optionalString(value.source),
    deviceId: asString(value.deviceId, deviceId),
    color: asString(value.color, deviceId === 'mac' ? '#6d73c7' : '#e76f45'),
    openTasks: asNumber(value.openTasks ?? value.open_tasks) ?? 0,
    updatedAt: asString(value.updatedAt ?? value.updated_at ?? value.timestamp, new Date().toISOString()),
  }
}

const normalizeThread = (value: unknown, deviceId: string, index: number): Thread | undefined => {
  if (!isRecord(value)) return undefined
  const application = isRecord(value.application) ? value.application : {}
  const cwd = optionalString(value.cwd ?? value.path ?? value.directory)
  const id = asString(value.id ?? value.threadId ?? value.sessionId, `thread-${deviceId}-${index}`)
  const title = asString(
    value.title ?? value.name ?? value.firstUserMessage ?? value.first_user_message ?? value.preview,
    id,
  )
  const rawMessages = Array.isArray(value.messages)
    ? value.messages
    : Array.isArray(value.events)
      ? value.events
      : []
  const messages = mergeMessageHistory(
    rawMessages.map(normalizeMessage).filter((item): item is Message => Boolean(item)),
    [],
  )
  const explicitProjectId = optionalString(value.projectId ?? value.project_id)
  const inferredProjectId = explicitProjectId
    ?? `project-${deviceId}-${pathSlug(cwd ?? 'workspace')}-${shortHash(cwd ?? 'workspace')}`
  const archived = typeof value.archived === 'boolean' ? value.archived : undefined
  const bucket = normalizeSessionBucket(value.bucket ?? value.sessionBucket ?? value.session_bucket)
    ?? (archived ? 'archived' : 'active')
  return {
    id,
    title,
    projectId: inferredProjectId,
    deviceId: asString(value.deviceId, deviceId),
    updatedAt: asString(value.updatedAt ?? value.updated_at ?? value.timestamp, new Date().toISOString()),
    messages,
    unread: asNumber(value.unread),
    pinned: typeof value.pinned === 'boolean' ? value.pinned : undefined,
    provider: normalizeSessionProvider(value.provider ?? value.agent ?? value.runtime),
    bucket,
    source: optionalString(value.source ?? value.threadSource),
    applicationId: optionalString(value.applicationId ?? value.application_id ?? value.appId ?? value.app_id ?? application.id),
    applicationName: optionalString(value.applicationName ?? value.application_name ?? value.appName ?? value.app_name ?? application.name),
    readOnly: typeof value.readOnly === 'boolean' ? value.readOnly : value.read_only === true ? true : undefined,
    archived: archived ?? (bucket === 'archived' ? true : undefined),
    cwd,
    model: optionalString(value.model),
    reasoning: optionalString(value.reasoning ?? value.reasoningEffort),
  }
}

const normalizeSessionSnapshot = (payload: unknown, deviceId: string, provider: SessionProvider = 'codex'): SessionSnapshot => {
  const root = isRecord(payload) ? payload : {}
  const nested = isRecord(root.snapshot)
    ? root.snapshot
    : isRecord(root.data)
      ? root.data
      : root
  const source = isRecord(nested) ? nested : root
  const rawThreads = Array.isArray(payload)
    ? payload
    : Array.isArray(source.threads)
      ? source.threads
      : Array.isArray(source.sessions)
        ? source.sessions
        : Array.isArray(source.items)
          ? source.items
          : Array.isArray(root.threads)
            ? root.threads
            : Array.isArray(root.sessions)
              ? root.sessions
              : []
  // The bridge owns the device scope for this endpoint. Ignore a stale or
  // client-supplied deviceId in an old cached payload so a NAS rollout can
  // never appear under the Mac selector (or vice versa).
  const snapshotSource = optionalString(source.source ?? root.source)
  const threads = rawThreads
    .map((item, index) => normalizeThread(item, deviceId, index))
    .filter((item): item is Thread => Boolean(item))
    .map((thread) => ({
      ...thread,
      deviceId,
      // Provider-scoped endpoints may omit the field. Trust the request scope
      // before falling back to the legacy ID convention so arbitrary Claude
      // session IDs are not silently filtered out or treated as Codex.
      provider: providerForSnapshotThread(thread.id, thread.provider, snapshotSource, provider),
    }))
    .filter((thread) => thread.provider === provider)
  const rawProjects = Array.isArray(source.projects)
    ? source.projects
    : Array.isArray(root.projects)
      ? root.projects
      : []
  const projects = rawProjects
    .map((item, index) => normalizeProject(item, deviceId, index))
    .filter((item): item is Project => Boolean(item))
    .map((project) => ({ ...project, deviceId }))
  return {
    deviceId,
    provider,
    threads,
    sessions: threads,
    projects: projects.length > 0 ? projects : undefined,
    fetchedAt: asString(source.fetchedAt ?? source.fetched_at ?? source.timestamp
      ?? root.fetchedAt ?? root.fetched_at ?? root.timestamp, new Date().toISOString()),
    // Some gateways wrap only `threads` in `data` while keeping status fields
    // at the response root. Preserve both shapes so a real gateway snapshot
    // is not downgraded to an anonymous/demo source.
    source: snapshotSource,
    error: optionalString(source.error ?? source.sessionError ?? source.session_error
      ?? root.error ?? root.sessionError ?? root.session_error),
    sessionCount: asNumber(source.sessionCount ?? source.session_count ?? source.total
      ?? root.sessionCount ?? root.session_count ?? root.total) ?? threads.length,
    metadataOnly: source.metadataOnly === true
      || source.metadata_only === true
      || source.messagesIncluded === false
      || source.messages_included === false
      || root.metadataOnly === true
      || root.metadata_only === true
      || root.messagesIncluded === false
      || root.messages_included === false,
  }
}

const normalizeDevice = (value: unknown, index: number): AppState['devices'][number] => {
  const item = isRecord(value) ? value : {}
  const rawId = typeof item.id === 'string' ? item.id.toLowerCase() : ''
  const rawName = typeof item.name === 'string' ? item.name.toLowerCase() : ''
  const nameSuggestsMac = /mac|macbook|apple/.test(rawId) || /mac|macbook|apple/.test(rawName)
  const nameSuggestsNas = /nas|synology|ds\d+/.test(rawId) || /nas|synology|ds\d+/.test(rawName)
  const kind = nameSuggestsMac && !nameSuggestsNas
    ? 'mac'
    : nameSuggestsNas && !nameSuggestsMac
      ? 'nas'
      : item.kind === 'nas' ? 'nas' : 'mac'
  const statusValue = asString(item.status, 'offline')
  const fallback = seedState.devices.find((device) => device.kind === kind) ?? seedState.devices[index % seedState.devices.length]
  const statusSource = (item.statusSource === 'live' || item.statusSource === 'cached' || item.statusSource === 'demo')
    ? item.statusSource
    : fallback.statusSource
  // Migrate the original v1 mock snapshot, which marked the Mac as sleeping
  // and advertised pre-5.6 model ids. A live/cached payload is never changed.
  const legacyDemo = item.statusSource === undefined && statusValue === 'sleeping'
  const status = legacyDemo
    ? fallback.status
    : statusValue === 'online' || statusValue === 'offline' || statusValue === 'sleeping' || statusValue === 'unreachable'
      ? statusValue
      : 'offline'
  const rawModels = isRecord(item.capabilities) ? asStringArray(item.capabilities.models) : []
  const staleDemoModels = rawModels.some((model) => model === 'codex-5.2' || model === 'gpt-5.2-codex' || model === 'qwen3-coder:32b' || model === 'o4-mini')
  return {
    ...fallback,
    ...item,
    // Mobile routing only has two canonical targets. Older snapshots could
    // carry a swapped/stale id while retaining the correct kind/name, which
    // made clicking the Mac card select NAS sessions. Derive the id from the
    // normalized kind instead of trusting that cached identifier.
    id: kind,
    name: asString(item.name, fallback.name),
    kind,
    status,
    lastSeen: asString(item.lastSeen ?? item.last_seen, fallback.lastSeen),
    latency: asNumber(item.latency ?? item.latencyMs ?? item.latency_ms),
    location: asString(item.location, fallback.location),
    version: asString(item.version, fallback.version),
    statusSource,
    lastProbeAt: asString(item.lastProbeAt ?? item.last_probe_at, fallback.lastProbeAt),
    probeError: optionalString(item.probeError ?? item.probe_error),
    sessionError: optionalString(item.sessionError ?? item.session_error),
    sessionCount: asNumber(item.sessionCount ?? item.session_count) ?? fallback.sessionCount,
    capabilities: staleDemoModels ? fallback.capabilities : normalizeCapabilities(item.capabilities, fallback.capabilities),
  }
}

const normalizeAppState = (payload: unknown): AppState => {
  const value = isRecord(payload) && isRecord(payload.state) ? payload.state : isRecord(payload) ? payload : {}
  const devices = Array.isArray(value.devices)
    ? value.devices.map(normalizeDevice)
    : cloneState(seedState).devices
  const projectValues = Array.isArray(value.projects) ? value.projects : undefined
  const threadValues = Array.isArray(value.threads) ? value.threads : undefined
  const hasProjects = Boolean(projectValues)
  const hasThreads = Boolean(threadValues)
  const projects = projectValues
    ? projectValues.map((item: unknown, index: number) => normalizeProject(item, devices[0]?.id ?? 'nas', index)).filter((item): item is Project => Boolean(item))
    : cloneState(seedState).projects
  const threads = threadValues
    ? threadValues.map((item: unknown, index: number) => normalizeThread(item, devices[0]?.id ?? 'nas', index)).filter((item): item is Thread => Boolean(item))
    : cloneState(seedState).threads
  const fallback = cloneState(seedState)
  const canonicalProjects = projects.map((project) => {
    const source = project.source ?? ''
    const path = project.path.toLowerCase()
    const isNas = source === 'codex-nas'
      || project.id.startsWith('nas-')
      || path.startsWith('/volume1/')
      || path.startsWith('/var/services/homes/appuser')
      || path.includes('nas-ai-task-hub')
    const isMac = source === 'codex-local'
      || project.id.startsWith('mac-')
      || path.startsWith('/users/')
      || path.includes('/documents/codex')
    return isNas && !isMac ? { ...project, deviceId: 'nas' as const } : isMac && !isNas ? { ...project, deviceId: 'mac' as const } : project
  })
  const projectById = new Map(canonicalProjects.map((project) => [project.id, project]))
  const canonicalThreads = threads.map((thread) => {
    const source = thread.source ?? ''
    const cwd = (thread.cwd ?? '').toLowerCase()
    const isNas = source === 'codex-nas'
      || thread.id.startsWith('example-nas-')
      || cwd.startsWith('/volume1/')
      || cwd.startsWith('/var/services/homes/appuser')
      || cwd.includes('nas-ai-task-hub')
    const isMac = source === 'codex-local'
      || /^codex-[0-9a-f-]{36}$/i.test(thread.id)
      || cwd.startsWith('/users/')
      || cwd.includes('/documents/codex')
    const projectDevice = projectById.get(thread.projectId)?.deviceId
    const deviceId = isNas && !isMac ? 'nas' : isMac && !isNas ? 'mac' : projectDevice ?? thread.deviceId
    return { ...thread, deviceId }
  })
  const normalizedDevices = devices.length ? devices : fallback.devices
  const requestedDeviceId = asString(value.activeDeviceId ?? value.active_device_id, '').toLowerCase()
  const requestedThreadId = asString(value.activeThreadId ?? value.active_thread_id, '')
  const requestedProjectId = asString(value.activeProjectId ?? value.active_project_id, '')
  const requestedThread = canonicalThreads.find((thread) => thread.id === requestedThreadId)
  const deviceHint = /nas|synology|ds\d+/.test(requestedDeviceId)
    ? 'nas'
    : /mac|macbook|apple/.test(requestedDeviceId)
      ? 'mac'
      : ''
  const activeDeviceId = normalizedDevices.find((device) => device.id.toLowerCase() === requestedDeviceId)?.id
    ?? normalizedDevices.find((device) => device.kind === requestedDeviceId)?.id
    ?? normalizedDevices.find((device) => device.name.toLowerCase() === requestedDeviceId)?.id
    ?? normalizedDevices.find((device) => device.kind === deviceHint)?.id
    ?? requestedThread?.deviceId
    ?? normalizedDevices[0]?.id
    ?? fallback.activeDeviceId
  const activeThread = requestedThread?.deviceId === activeDeviceId
    ? requestedThread
    : canonicalThreads.find((thread) => thread.deviceId === activeDeviceId)
  const requestedProject = canonicalProjects.find((project) => project.id === requestedProjectId && project.deviceId === activeDeviceId)
  const activeProject = requestedProject
    ?? canonicalProjects.find((project) => project.id === activeThread?.projectId && project.deviceId === activeDeviceId)
    ?? canonicalProjects.find((project) => project.deviceId === activeDeviceId)
  return {
    devices: normalizedDevices,
    projects: hasProjects ? canonicalProjects : fallback.projects,
    threads: hasThreads ? canonicalThreads : fallback.threads,
    activeDeviceId,
    activeProjectId: activeProject?.id ?? `${activeDeviceId}-workspace-unavailable`,
    activeThreadId: activeThread?.id ?? `${activeDeviceId}-workspace-unavailable-thread`,
  }
}

/**
 * Return a usable UI snapshot without waiting for a host probe.  The bridge
 * refresh is deliberately asynchronous; keeping this read synchronous lets
 * the shell render from the last known workspace while Mac/NAS connectivity
 * is checked in the background.
 */
export const getCachedAppState = (): AppState => {
  if (typeof window === 'undefined') return cloneState(seedState)
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)
      ?? window.localStorage.getItem(LEGACY_STORAGE_KEY)
    if (stored) return normalizeAppState(JSON.parse(stored) as unknown)
  } catch {
    // Private browsing or malformed old state should not block the shell.
  }
  return cloneState(seedState)
}

const responseByPrompt = (prompt: string, projectName: string) => {
  const normalized = prompt.toLowerCase()
  if (normalized.includes('capabilit') || prompt.includes('模型')) {
    return `我会先在 **${projectName}** 中补齐 capabilities 读取，再把设备状态和模型选项做成可缓存的快照。\n\n这次运行不会修改代码，完成后会把接口契约和需要联调的字段列出来。`
  }
  if (prompt.includes('测试') || normalized.includes('test')) {
    return `我会在 **${projectName}** 里先运行相关测试，优先检查移动端网关的鉴权、超时和重试路径。\n\n如果发现失败，我会附上最小复现和建议的修复顺序。`
  }
  return `已在 **${projectName}** 的工作区排队处理。\n\n我会先读取当前分支和最近的改动，再按你的要求给出可审阅的变更。运行结束后，你可以在这里查看摘要和下一步。`
}

const draftThreadId = (deviceId: string) => {
  const suffix = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`
  return `draft-${deviceId}-${suffix}`
}

const makeDraftThread = (input: { deviceId: string; projectId: string; cwd?: string; title?: string; provider?: SessionProvider }): Thread => ({
  id: draftThreadId(input.deviceId),
  title: input.title?.trim() || '新会话',
  projectId: input.projectId,
  deviceId: input.deviceId,
  updatedAt: new Date().toISOString(),
  messages: [],
  source: 'draft',
  readOnly: false,
  provider: input.provider ?? 'codex',
  bucket: 'active',
  cwd: input.cwd,
})

export class MockCodexAdapter implements CodexAdapter {
  private canceledRuns = new Set<string>()

  async loadState(): Promise<AppState> {
    return getCachedAppState()
  }

  async saveState(state: AppState): Promise<void> {
    if (typeof window === 'undefined') return
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state))
    } catch {
      // Keep the in-memory experience working if storage is unavailable.
    }
  }

  async getCapabilities(deviceId: string, provider: SessionProvider = 'codex'): Promise<DeviceCapabilities> {
    if (provider === 'claude') return emptyCapabilities('claude-unavailable-in-demo')
    const device = seedState.devices.find((item) => item.id === deviceId)
    return cloneState({ ...seedState, devices: device ? [device] : seedState.devices }).devices[0].capabilities
  }

  async probeDevice(deviceId: string): Promise<DeviceProbeResult> {
    const device = seedState.devices.find((item) => item.id === deviceId) ?? seedState.devices[0]
    const checkedAt = new Date().toISOString()
    return {
      deviceId,
      status: device.status,
      statusSource: 'demo',
      checkedAt,
      latency: device.latency,
      lastSeen: '尚未探测',
      capabilities: cloneState({ ...seedState, devices: [device] }).devices[0].capabilities,
      sessionCount: seedState.threads.filter((thread) => thread.deviceId === deviceId).length,
    }
  }

  async refreshSessions(deviceId: string, options: SessionRefreshOptions = {}): Promise<SessionSnapshot> {
    const provider = options.provider ?? 'codex'
    const threads = seedState.threads
      .filter((thread) => thread.deviceId === deviceId && (thread.provider ?? 'codex') === provider)
      .map((thread) => JSON.parse(JSON.stringify(thread)) as Thread)
    const projects = seedState.projects
      .filter((project) => project.deviceId === deviceId)
      .map((project) => JSON.parse(JSON.stringify(project)) as Project)
    return {
      deviceId,
      provider,
      threads,
      sessions: threads,
      projects,
      fetchedAt: new Date().toISOString(),
      source: 'demo',
      sessionCount: threads.length,
    }
  }

  async sendMessage(input: SendMessageInput): Promise<Message> {
    const runId = input.runId ?? `run-${Date.now()}`
    const thread = seedState.threads.find((item) => item.id === input.threadId)
    const project = seedState.projects.find((item) => item.id === thread?.projectId) ?? seedState.projects[0]
    const response = responseByPrompt(input.prompt, project.name)
    const chunks = response.split(/(\s+)/).filter(Boolean)
    input.onStatus?.('正在生成回复…')

    return new Promise<Message>((resolve, reject) => {
      let index = 0
      let assembled = ''
      const finish = () => {
        if (this.canceledRuns.has(runId)) return
        resolve({
          id: `message-${Date.now()}`,
          role: 'assistant',
          content: assembled,
          createdAt: new Date().toISOString(),
          model: input.model,
          reasoning: input.reasoning,
          runId,
        })
      }
      const timer = setInterval(() => {
        if (this.canceledRuns.has(runId) || input.signal?.aborted) {
          clearInterval(timer)
          reject(new DOMException('Run canceled', 'AbortError'))
          return
        }
        const chunk = chunks[index]
        if (chunk) {
          assembled += chunk
          input.onToken?.(chunk)
        }
        index += 1
        if (index >= chunks.length) {
          clearInterval(timer)
          finish()
        }
      }, 34)
      input.signal?.addEventListener('abort', () => {
        clearInterval(timer)
        reject(new DOMException('Run canceled', 'AbortError'))
      }, { once: true })
    })
  }

  async cancelRun(runId: string): Promise<void> {
    this.canceledRuns.add(runId)
  }

  async createThread(input: { deviceId: string; projectId: string; cwd?: string; title?: string; provider?: SessionProvider }): Promise<Thread> {
    return makeDraftThread(input)
  }

  async archiveThread(_deviceId: string, _threadId: string, _archived: boolean): Promise<void> {
    // Mock mode has no host database. The live bridge owns archive persistence.
  }
}

type GatewayStateResponse = AppState

type GatewayMessageResponse = {
  message?: Message
  content?: string
  id?: string
  createdAt?: string
  model?: string
  reasoning?: string
  threadId?: string
}

class GatewayHttpError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'GatewayHttpError'
    this.status = status
  }
}

type UnifiedAuthError = { error?: string; loginUrl?: string }
let unifiedAuthNavigationStarted = false

const isUnifiedLoginUrl = (value: string) => {
  try {
    return new URL(value, window.location.origin).pathname === '/sso/login'
  } catch {
    return false
  }
}

export const handleUnifiedAuthResponse = async (response: Response) => {
  let loginUrl = response.redirected && isUnifiedLoginUrl(response.url) ? response.url : ''
  if (response.status === 401) {
    const payload = await response.clone().json().catch(() => null) as UnifiedAuthError | null
    if (payload?.error === 'unified_auth_required' && payload.loginUrl && isUnifiedLoginUrl(payload.loginUrl)) {
      loginUrl = payload.loginUrl
    }
  }
  if (!loginUrl) return false
  if (!unifiedAuthNavigationStarted) {
    unifiedAuthNavigationStarted = true
    window.location.assign(loginUrl)
  }
  return true
}

/** Bound ordinary bridge requests so a stalled host cannot hold the shell in a
 * pending state forever. Streaming run requests intentionally use their own
 * AbortController and do not go through this helper. */
const fetchWithTimeout = async (url: string, init: RequestInit = {}, timeoutMs = 15_000) => {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), timeoutMs)
  const forwardAbort = () => controller.abort()
  if (init.signal) {
    if (init.signal.aborted) controller.abort()
    else init.signal.addEventListener('abort', forwardAbort, { once: true })
  }
  try {
    return await fetch(url, { ...init, signal: controller.signal })
  } finally {
    window.clearTimeout(timer)
    init.signal?.removeEventListener('abort', forwardAbort)
  }
}

const isNotFound = (error: unknown): boolean =>
  error instanceof GatewayHttpError && (error.status === 404 || error.status === 405)

const normalizeProbeResult = (payload: unknown, deviceId: string): DeviceProbeResult => {
  const root = isRecord(payload) ? payload : {}
  const value = isRecord(root.probe)
    ? root.probe
    : isRecord(root.health)
      ? root.health
      : root
  const deviceValue = isRecord(value.device) ? value.device : value
  const statusValue = asString(deviceValue.status ?? deviceValue.state, '')
  const status = statusValue === 'offline' || statusValue === 'sleeping' || statusValue === 'unreachable'
    ? statusValue
    : deviceValue.online === false
      ? 'offline'
      : deviceValue.reachable === false || deviceValue.ok === false
        ? 'unreachable'
        : 'online'
  const sourceValue = asString(deviceValue.statusSource ?? deviceValue.status_source ?? root.statusSource, 'live')
  const statusSource = sourceValue === 'demo' || sourceValue === 'cached' ? sourceValue : 'live'
  const checkedAt = asString(deviceValue.checkedAt ?? deviceValue.checked_at ?? deviceValue.lastProbeAt ?? deviceValue.timestamp, new Date().toISOString())
  const capabilitiesPayload = deviceValue.capabilities ?? root.capabilities
  const probeError = optionalString(deviceValue.probeError ?? deviceValue.error)
  return {
    deviceId,
    status,
    statusSource,
    checkedAt,
    lastProbeAt: checkedAt,
    latency: asNumber(deviceValue.latency ?? deviceValue.latencyMs ?? deviceValue.latency_ms),
    lastSeen: optionalString(deviceValue.lastSeen ?? deviceValue.last_seen),
    probeError,
    error: probeError,
    capabilities: capabilitiesPayload ? normalizeCapabilities(capabilitiesPayload) : undefined,
    sessionCount: asNumber(deviceValue.sessionCount ?? deviceValue.session_count ?? root.sessionCount),
  }
}

const normalizeDirectoryListing = (payload: unknown): DirectoryListing => {
  const value = isRecord(payload) ? payload : {}
  const entries = Array.isArray(value.entries) ? value.entries.flatMap((entry) => {
    if (!isRecord(entry)) return []
    const path = asString(entry.path, '')
    const name = asString(entry.name, '')
    return path.startsWith('/') && name && (entry.type === undefined || entry.type === 'directory')
      ? [{ name, path, type: 'directory' as const, writable: typeof entry.writable === 'boolean' ? entry.writable : undefined }]
      : []
  }) : []
  const roots = Array.isArray(value.roots) ? value.roots.flatMap((root) => {
    if (!isRecord(root)) return []
    const path = asString(root.path, '')
    const name = asString(root.name, path)
    return path.startsWith('/') ? [{ name, path }] : []
  }) : undefined
  return {
    path: asString(value.path, '/'),
    parentPath: value.parentPath === null ? null : optionalString(value.parentPath),
    writable: typeof value.writable === 'boolean' ? value.writable : undefined,
    entries,
    roots,
  }
}

/**
 * Browser-facing adapter for the small mobile BFF. The BFF owns device
 * credentials and fans requests out to the Mac/NAS agents; the browser only
 * carries its secure session cookie.
 */
export class GatewayCodexAdapter implements CodexAdapter {
  private readonly baseUrl: string

  constructor(baseUrl: string) {
    this.baseUrl = baseUrl.replace(/\/$/, '')
  }

  private async request<T>(path: string, init: RequestInit = {}, timeoutMs = 15_000): Promise<T> {
    const response = await fetchWithTimeout(`${this.baseUrl}${path}`, {
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        ...(init.headers ?? {}),
      },
      ...init,
    }, timeoutMs)
    if (await handleUnifiedAuthResponse(response)) {
      throw new GatewayHttpError(401, '登录已过期，正在重新进入统一登录。')
    }
    if (!response.ok) {
      const payload = await response.json().catch(() => null) as { error?: string } | null
      throw new GatewayHttpError(response.status, payload?.error ?? `网关请求失败：${response.status}`)
    }
    if (response.status === 204) return undefined as T
    return (await response.json()) as T
  }

  /**
   * Lifecycle/preferences writes must be acknowledged by the gateway before
   * the UI commits its optimistic state. An empty 204 is accepted by
   * `request`, while JSON responses must explicitly contain `{ok:true}` so a
   * proxy cannot report a failed persistence operation as successful.
   */
  private async requestWrite(path: string, init: RequestInit = {}): Promise<void> {
    const payload = await this.request<unknown>(path, init)
    if (!isGatewayWriteAcknowledged(payload)) {
      throw new GatewayHttpError(502, gatewayWriteErrorMessage(payload) ?? '网关未确认写入已持久化')
    }
  }

  async loadState(): Promise<AppState> {
    const raw = await this.request<GatewayStateResponse>('/mobile/state')
    // App owns staged session hydration: it loads metadata first, then full
    // transcripts in the background. Fetching them here duplicated those
    // requests and made the initial gateway snapshot wait on every host.
    return normalizeAppState(raw)
  }

  async saveState(state: AppState): Promise<void> {
    // The server is canonical in gateway mode. A 404 keeps this adapter
    // compatible with read-only deployments while message writes still work.
    try {
      await this.request('/mobile/state', {
        method: 'PUT',
        body: JSON.stringify(state),
      })
    } catch (error) {
      if (!isNotFound(error)) throw error
    }
  }

  async getCapabilities(deviceId: string, provider: SessionProvider = 'codex'): Promise<DeviceCapabilities> {
    return normalizeCapabilities(await this.request<unknown>(`/mobile/capabilities?deviceId=${encodeURIComponent(deviceId)}&provider=${encodeURIComponent(provider)}`))
  }

  async listDirectories(deviceId: string, path: string): Promise<DirectoryListing> {
    const query = new URLSearchParams({ deviceId, path })
    return normalizeDirectoryListing(await this.request<unknown>(`/mobile/directories?${query}`))
  }

  async probeDevice(deviceId: string): Promise<DeviceProbeResult> {
    const encodedId = encodeURIComponent(deviceId)
    try {
      return normalizeProbeResult(await this.request<unknown>(`/mobile/devices/${encodedId}/health`), deviceId)
    } catch (error) {
      if (!isNotFound(error)) throw error
      // Keep compatibility with the first gateway draft, which used a
      // query-based health route.
      return normalizeProbeResult(await this.request<unknown>(`/mobile/health?deviceId=${encodedId}`), deviceId)
    }
  }

  async refreshSessions(deviceId: string, options: SessionRefreshOptions = {}): Promise<SessionSnapshot> {
    const encodedId = encodeURIComponent(deviceId)
    const provider = options.provider ?? 'codex'
    const suffix = `&provider=${encodeURIComponent(provider)}${options.includeMessages === false ? '&includeMessages=0' : ''}`
    const timeoutMs = options.includeMessages === false ? 12_000 : 60_000
    try {
      return normalizeSessionSnapshot(
        await this.request<unknown>(`/mobile/sessions?deviceId=${encodedId}${suffix}`, {}, timeoutMs),
        deviceId,
        provider,
      )
    } catch (error) {
      if (!isNotFound(error)) throw error
      // Some agents scope sessions under the device path. Accept that shape
      // while retaining `/mobile/sessions` as the canonical contract.
      return normalizeSessionSnapshot(
        await this.request<unknown>(`/mobile/devices/${encodedId}/sessions?includeMessages=${options.includeMessages === false ? '0' : '1'}&provider=${encodeURIComponent(provider)}`, {}, timeoutMs),
        deviceId,
        provider,
      )
    }
  }

  async sendMessage(input: SendMessageInput): Promise<Message> {
    const response = await fetch(`${this.baseUrl}/mobile/messages`, {
      method: 'POST',
      credentials: 'include',
      signal: input.signal,
      headers: {
        Accept: 'text/event-stream, application/json',
        'Content-Type': 'application/json',
        'X-Run-ID': input.runId ?? `run-${Date.now()}`,
      },
      body: JSON.stringify({
        runId: input.runId,
        deviceId: input.deviceId,
        provider: input.provider,
        threadId: input.threadId,
        prompt: input.prompt,
        model: input.model,
        reasoning: input.reasoning,
        cwd: input.cwd,
        attachments: input.attachments?.map(({ id, name, size, type }) => ({ id, name, size, type })),
      }),
    })
    if (await handleUnifiedAuthResponse(response)) {
      throw new GatewayHttpError(401, '登录已过期，正在重新进入统一登录。')
    }
    if (!response.ok) {
      const payload = await response.json().catch(() => null) as { error?: string } | null
      throw new Error(payload?.error ?? `发送失败：${response.status}`)
    }

    const contentType = response.headers.get('content-type') ?? ''
    if (!contentType.includes('text/event-stream') || !response.body) {
      const payload = await response.json() as GatewayMessageResponse
      const finalMessage = payload.message ?? {
        id: payload.id ?? `message-${Date.now()}`,
        role: 'assistant' as const,
        content: payload.content ?? '',
        createdAt: payload.createdAt ?? new Date().toISOString(),
        model: payload.model ?? input.model,
        reasoning: payload.reasoning ?? input.reasoning,
        runId: input.runId,
        threadId: payload.threadId,
      }
      if (!finalMessage.content.trim()) {
        throw new Error('任务已结束，但没有收到 AI 回复内容。请重试或稍后查看会话历史。')
      }
      input.onToken?.(finalMessage.content)
      return finalMessage
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let assembled = ''
    let finalMessage: Message | undefined
    let responseThreadId: string | undefined

    const consumeEvent = (rawEvent: string) => {
      const data = rawEvent
        .split(/\r?\n/)
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).trim())
        .join('\n')
      if (!data || data === '[DONE]') return
      const payload = JSON.parse(data) as { type?: string; text?: string; delta?: string; message?: Message; threadId?: string }
      if ('error' in payload && typeof (payload as { error?: unknown }).error === 'string') {
        throw new Error((payload as { error: string }).error)
      }
      if (payload.message) {
        responseThreadId = payload.message.threadId ?? payload.threadId ?? responseThreadId
        finalMessage = { ...payload.message, threadId: responseThreadId }
        return
      }
      if (payload.threadId) {
        responseThreadId = payload.threadId
        return
      }
      const delta = payload.text ?? payload.delta ?? ''
      if (delta) {
        assembled += delta
        input.onToken?.(delta)
      }
      if (typeof (payload as { status?: unknown }).status === 'string') {
        input.onStatus?.((payload as { status: string }).status)
      }
      if (typeof (payload as { log?: unknown }).log === 'string') {
        input.onLog?.((payload as { log: string }).log)
      }
    }

    while (true) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done })
      const events = buffer.split(/\r?\n\r?\n/)
      buffer = events.pop() ?? ''
      events.forEach(consumeEvent)
      if (done) break
    }
    if (buffer.trim()) consumeEvent(buffer)
    const content = finalMessage?.content || assembled
    if (!content.trim()) {
      throw new Error('任务已结束，但没有收到 AI 回复内容。请重试或稍后查看会话历史。')
    }
    return finalMessage
      ? { ...finalMessage, content, threadId: finalMessage.threadId ?? responseThreadId }
      : {
      id: `message-${Date.now()}`,
      role: 'assistant',
      content: assembled,
      createdAt: new Date().toISOString(),
      model: input.model,
      reasoning: input.reasoning,
      runId: input.runId,
      threadId: responseThreadId,
    }
  }

  async cancelRun(runId: string): Promise<void> {
    await this.request('/mobile/runs/cancel', {
      method: 'POST',
      body: JSON.stringify({ runId }),
    })
  }

  async createThread(input: { deviceId: string; projectId: string; cwd?: string; title?: string; provider?: SessionProvider }): Promise<Thread> {
    try {
      const payload = await this.request<unknown>('/mobile/sessions', {
        method: 'POST',
        body: JSON.stringify(input),
      })
      const snapshot = normalizeSessionSnapshot(payload, input.deviceId, input.provider ?? 'codex')
      return snapshot.threads[0] ?? makeDraftThread(input)
    } catch (error) {
      if (!isNotFound(error)) throw error
      return makeDraftThread(input)
    }
  }

  async archiveThread(deviceId: string, threadId: string, archived: boolean, provider?: SessionProvider): Promise<void> {
    await this.requestWrite('/mobile/sessions/archive', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, archived, provider: providerForThread(threadId, provider) }),
    })
  }

  async renameThread(deviceId: string, threadId: string, title: string, provider?: SessionProvider): Promise<void> {
    await this.requestWrite('/mobile/sessions/rename', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, title, provider: providerForThread(threadId, provider) }),
    })
  }

  async trashThread(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void> {
    await this.requestWrite('/mobile/sessions/trash', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, trashed: true, provider: providerForThread(threadId, provider) }),
    })
  }

  async restoreTrashThread(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void> {
    await this.requestWrite('/mobile/sessions/trash', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, trashed: false, provider: providerForThread(threadId, provider) }),
    })
  }

  async saveSessionPreferences(deviceId: string, threadId: string, preferences: { model: string; reasoning: string }, provider?: SessionProvider): Promise<void> {
    await this.requestWrite('/mobile/sessions/preferences', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, provider: providerForThread(threadId, provider), ...preferences }),
    })
  }

  async deleteThread(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void> {
    await this.requestWrite('/mobile/sessions/delete', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, provider: providerForThread(threadId, provider) }),
    })
  }
}

/**
 * Same-origin bridge for a development machine. A Vite middleware (or another
 * local service) exposes sanitized host data without putting Codex credentials
 * in the browser; Mac writes are delegated to the guarded host endpoint.
 */
export class LocalBridgeCodexAdapter implements CodexAdapter {
  private readonly baseUrl: string
  private readonly fallback: MockCodexAdapter

  constructor(baseUrl = '', fallback = new MockCodexAdapter()) {
    this.baseUrl = baseUrl.replace(/\/$/, '')
    this.fallback = fallback
  }

  private async request<T>(path: string, init: RequestInit = {}, timeoutMs = 15_000): Promise<T> {
    const response = await fetchWithTimeout(`${this.baseUrl}${path}`, {
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        ...(init.headers ?? {}),
      },
      ...init,
    }, timeoutMs)
    if (await handleUnifiedAuthResponse(response)) {
      throw new GatewayHttpError(401, '登录已过期，正在重新进入统一登录。')
    }
    if (!response.ok) {
      const payload = await response.json().catch(() => null) as { error?: string } | null
      throw new GatewayHttpError(response.status, payload?.error ?? `本地桥接请求失败：${response.status}`)
    }
    if (response.status === 204) return undefined as T
    return (await response.json()) as T
  }

  private async bridgeProbe(deviceId: string): Promise<DeviceProbeResult> {
    const encodedId = encodeURIComponent(deviceId)
    return normalizeProbeResult(
      await this.request<unknown>(`/__codex_mobile/health?deviceId=${encodedId}`),
      deviceId,
    )
  }

  async listDirectories(deviceId: string, path: string): Promise<DirectoryListing> {
    const query = new URLSearchParams({ deviceId, path })
    return normalizeDirectoryListing(await this.request<unknown>(`/__codex_mobile/directories?${query}`))
  }

  async loadState(): Promise<AppState> {
    let state = await this.fallback.loadState()
    const results = await Promise.all(state.devices.map(async (device) => {
      // Health and capabilities are deliberately kept separate from the
      // session index.  A NAS rollout can require several SSH round trips;
      // waiting for it here made a first visit look frozen and disabled the
      // composer.  Session metadata/history is refreshed by App in the
      // background after this fast shell snapshot resolves.
      const [probeResult, capabilitiesResult] = await Promise.allSettled([
        this.bridgeProbe(device.id),
        this.request<unknown>(`/__codex_mobile/capabilities?deviceId=${encodeURIComponent(device.id)}`),
      ])
      let probe: DeviceProbeResult | undefined
      let capabilities: DeviceCapabilities | undefined
      if (probeResult.status === 'fulfilled') {
        probe = probeResult.value
      } else {
        const cachedProbe = await this.fallback.probeDevice(device.id)
        const message = probeResult.reason instanceof Error ? probeResult.reason.message : '本地桥接探测失败'
        probe = {
          ...cachedProbe,
          // A rejected probe means the bridge could not establish a network
          // check; it is not proof that the host went offline. Preserve the
          // last known status and mark it cached so a transient NAS restart
          // cannot poison the next first paint.
          status: cachedProbe.status,
          statusSource: 'cached',
          checkedAt: new Date().toISOString(),
          lastProbeAt: new Date().toISOString(),
          lastSeen: cachedProbe.lastSeen,
          latency: cachedProbe.latency,
          probeError: message,
          error: message,
        }
      }
      if (capabilitiesResult.status === 'fulfilled') {
        capabilities = normalizeCapabilities(capabilitiesResult.value, device.capabilities)
      }
      return { device, probe, capabilities }
    }))

    results.forEach(({ device, probe, capabilities }) => {
      if (probe) {
        state = {
          ...state,
          devices: state.devices.map((item) => item.id === device.id
            ? {
                ...item,
                status: probe.status,
                statusSource: probe.statusSource,
                latency: probe.latency,
                lastSeen: probe.lastSeen ?? item.lastSeen,
                lastProbeAt: probe.checkedAt,
                probeError: probe.probeError,
                sessionCount: probe.sessionCount ?? item.sessionCount,
                capabilities: probe.capabilities ?? item.capabilities,
              }
            : item),
        }
      }
      if (capabilities) {
        state = {
          ...state,
          devices: state.devices.map((item) => item.id === device.id ? { ...item, capabilities } : item),
        }
      }
    })
    return state
  }

  async saveState(state: AppState): Promise<void> {
    // The host remains canonical; localStorage only keeps the UI cache usable
    // while the bridge is unavailable.
    await this.fallback.saveState(state)
  }

  async getCapabilities(deviceId: string, provider: SessionProvider = 'codex'): Promise<DeviceCapabilities> {
    try {
      const device = (await this.fallback.loadState()).devices.find((item) => item.id === deviceId)
      return normalizeCapabilities(
        await this.request<unknown>(`/__codex_mobile/capabilities?deviceId=${encodeURIComponent(deviceId)}&provider=${encodeURIComponent(provider)}`),
        provider === 'codex' ? device?.capabilities : emptyCapabilities('claude-capabilities-unavailable'),
      )
    } catch {
      return provider === 'codex'
        ? this.fallback.getCapabilities(deviceId)
        : emptyCapabilities('claude-capabilities-unavailable')
    }
  }

  async probeDevice(deviceId: string): Promise<DeviceProbeResult> {
    try {
      return await this.bridgeProbe(deviceId)
    } catch (error) {
      const cachedProbe = await this.fallback.probeDevice(deviceId)
      return {
        ...cachedProbe,
        status: 'unreachable',
        statusSource: 'cached',
        checkedAt: new Date().toISOString(),
        lastProbeAt: new Date().toISOString(),
        lastSeen: undefined,
        latency: undefined,
        probeError: error instanceof Error ? error.message : '本地桥接探测失败',
        error: error instanceof Error ? error.message : '本地桥接探测失败',
      }
    }
  }

  async refreshSessions(deviceId: string, options: SessionRefreshOptions = {}): Promise<SessionSnapshot> {
    try {
      const includeMessages = options.includeMessages !== false
      const provider = options.provider ?? 'codex'
      const snapshot = normalizeSessionSnapshot(
        await this.request<unknown>(
          `/__codex_mobile/sessions?deviceId=${encodeURIComponent(deviceId)}&provider=${encodeURIComponent(provider)}&includeMessages=${includeMessages ? '1' : '0'}`,
          {},
          includeMessages ? 60_000 : 12_000,
        ),
        deviceId,
        provider,
      )
      // Keep the cached transcript when a host has no session index.
      if ((snapshot.source === 'none' || snapshot.source === 'unavailable') && snapshot.threads.length === 0 && !snapshot.projects?.length) {
        const cached = await this.fallback.refreshSessions(deviceId, options)
        return { ...cached, provider, source: 'error', error: '主机没有可用的会话索引' }
      }
      // The local Vite bridge exposes guarded Codex CLI resume endpoints for
      // both the Mac and NAS SQLite-backed session indexes.
      if ((snapshot.source === 'codex-local' && deviceId === 'mac')
        || (snapshot.source === 'codex-nas' && deviceId === 'nas')
        || (snapshot.source === 'claude-nas' && provider === 'claude' && deviceId === 'nas')) {
        snapshot.threads = snapshot.threads.map((thread) => ({ ...thread, readOnly: false }))
        snapshot.sessions = snapshot.threads
      }
      return snapshot
    } catch (error) {
      // Preserve the cached UI, but carry the failure explicitly so callers
      // can show that the visible history is stale instead of presenting it
      // as a fresh host snapshot.
      const cached = await this.fallback.refreshSessions(deviceId, options)
      return {
        ...cached,
        provider: options.provider ?? 'codex',
        source: 'error',
        error: error instanceof Error ? error.message : '会话历史暂不可用',
      }
    }
  }

  async sendMessage(input: SendMessageInput): Promise<Message> {
    const response = await fetch(`${this.baseUrl}/__codex_mobile/messages`, {
      method: 'POST',
      credentials: 'same-origin',
      signal: input.signal,
      headers: {
        Accept: 'text/event-stream, application/json',
        'Content-Type': 'application/json',
        'X-Run-ID': input.runId ?? `run-${Date.now()}`,
      },
      body: JSON.stringify({
        runId: input.runId,
        deviceId: input.deviceId,
        provider: input.provider,
        threadId: input.threadId,
        prompt: input.prompt,
        model: input.model,
        reasoning: input.reasoning,
        cwd: input.cwd,
        attachments: input.attachments?.map(({ id, name, size, type }) => ({ id, name, size, type })),
      }),
    })
    if (await handleUnifiedAuthResponse(response)) {
      throw new GatewayHttpError(401, '登录已过期，正在重新进入统一登录。')
    }
    if (!response.ok) {
      const payload = await response.json().catch(() => null) as { error?: string } | null
      throw new Error(payload?.error ?? `本地桥接发送失败：${response.status}`)
    }
    const contentType = response.headers.get('content-type') ?? ''
    if (!contentType.includes('text/event-stream') || !response.body) {
      const payload = await response.json() as GatewayMessageResponse
      const message = payload.message ?? {
        id: payload.id ?? `message-${Date.now()}`,
        role: 'assistant',
        content: payload.content ?? '',
        createdAt: payload.createdAt ?? new Date().toISOString(),
        model: payload.model ?? input.model,
        reasoning: payload.reasoning ?? input.reasoning,
        runId: input.runId,
        threadId: payload.threadId,
      }
      if (!message.content.trim()) {
        throw new Error('任务已结束，但没有收到 AI 回复内容。请重试或稍后查看会话历史。')
      }
      return message
    }
    const reader = response.body.getReader()
    let assembled = ''
    let responseThreadId: string | undefined
    let streamError: Error | undefined
    let doneReceived = false
    let transportFailure: unknown
    const consumeEvent = (rawEvent: string) => {
      const data = rawEvent.split(/\r?\n/).filter((line) => line.startsWith('data:')).map((line) => line.slice(5).trim()).join('\n')
      if (!data || data === '[DONE]') return
      try {
        const payload = JSON.parse(data) as { delta?: string; text?: string; message?: Message; error?: string; threadId?: string; status?: string; log?: string; type?: string }
        if (payload.error) {
          streamError = new Error(payload.error)
          return
        }
        if (payload.type === 'done') {
          doneReceived = true
          return
        }
        if (payload.status) input.onStatus?.(payload.status)
        if (payload.log) input.onLog?.(payload.log)
        if (payload.message) {
          assembled = payload.message.content
          responseThreadId = payload.message.threadId ?? payload.threadId ?? responseThreadId
          return
        }
        if (payload.threadId) {
          responseThreadId = payload.threadId
          return
        }
        const delta = payload.delta ?? payload.text ?? ''
        if (delta) {
          assembled += delta
          input.onToken?.(delta)
        }
      } catch (error) {
        if (error instanceof Error) throw error
      }
    }
    try {
      await readSseEvents(reader, consumeEvent, () => streamError)
    } catch (error) {
      if (streamError || input.provider !== 'claude' || !input.runId || input.signal?.aborted) throw error
      transportFailure = error
    }
    if (streamError) throw streamError
    if (input.provider === 'claude' && input.runId && (!doneReceived || transportFailure)) {
      const recovered = await this.recoverClaudeRun(input.runId, assembled, responseThreadId, input)
      assembled = recovered.text
      responseThreadId = recovered.threadId ?? responseThreadId
      if (recovered.error) throw Object.assign(new Error(recovered.error), { partialText: assembled, threadId: responseThreadId })
      if (!recovered.done) throw Object.assign(new Error('Claude 连接已中断，无法确认任务已完成；部分输出已保留。'), { partialText: assembled, threadId: responseThreadId })
    }
    if (!assembled.trim()) {
      throw new Error('任务已结束，但没有收到 AI 回复内容。请重试或稍后查看会话历史。')
    }
    return {
      id: `message-${Date.now()}`,
      role: 'assistant',
      content: assembled,
      createdAt: new Date().toISOString(),
      model: input.model,
      reasoning: input.reasoning,
      runId: input.runId,
      threadId: responseThreadId,
    }
  }

  async cancelRun(runId: string): Promise<void> {
    try {
      await this.request('/__codex_mobile/runs/cancel', {
        method: 'POST',
        body: JSON.stringify({ runId }),
      })
    } catch {
      await this.fallback.cancelRun(runId)
    }
  }

  async recoverClaudeRun(runId: string, currentText: string, currentThreadId: string | undefined, input: SendMessageInput): Promise<{ text: string; threadId?: string; done: boolean; error?: string }> {
    return recoverClaudeRunState({
      runId,
      currentText,
      currentThreadId,
      getRunStatus: (id) => this.getRunStatus(id),
      onToken: input.onToken,
      signal: input.signal,
      sleep: (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds)),
    })
  }

  async getRunStatus(runId: string): Promise<RunStatus> {
    const payload = await this.request<RunStatus>(
      `/__codex_mobile/runs/status?runId=${encodeURIComponent(runId)}`,
      {},
      5_000,
    )
    return payload
  }

  async createThread(input: { deviceId: string; projectId: string; cwd?: string; title?: string; provider?: SessionProvider }): Promise<Thread> {
    return makeDraftThread(input)
  }

  async archiveThread(deviceId: string, threadId: string, archived: boolean, provider?: SessionProvider): Promise<void> {
    await this.request('/__codex_mobile/sessions/archive', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, archived, provider: providerForThread(threadId, provider) }),
    })
  }

  async renameThread(deviceId: string, threadId: string, title: string, provider?: SessionProvider): Promise<void> {
    await this.request('/__codex_mobile/sessions/rename', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, title, provider: providerForThread(threadId, provider) }),
    })
  }

  async trashThread(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void> {
    await this.request('/__codex_mobile/sessions/trash', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, trashed: true, provider: providerForThread(threadId, provider) }),
    })
  }

  async restoreTrashThread(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void> {
    await this.request('/__codex_mobile/sessions/trash', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, trashed: false, provider: providerForThread(threadId, provider) }),
    })
  }

  async saveSessionPreferences(deviceId: string, threadId: string, preferences: { model: string; reasoning: string }, provider?: SessionProvider): Promise<void> {
    await this.request('/__codex_mobile/sessions/preferences', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, provider: providerForThread(threadId, provider), ...preferences }),
    })
  }

  async deleteThread(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void> {
    await this.request('/__codex_mobile/sessions/delete', {
      method: 'POST',
      body: JSON.stringify({ deviceId, threadId, provider: providerForThread(threadId, provider) }),
    })
  }
}

export const createAdapter = (): CodexAdapter => {
  const gatewayUrl = import.meta.env.VITE_MOBILE_GATEWAY_URL?.trim()
  if (gatewayUrl) return new GatewayCodexAdapter(gatewayUrl)
  const localBridgeEnabled = import.meta.env.VITE_MOBILE_LOCAL_BRIDGE?.trim().toLowerCase()
  // Vite's development middleware is same-origin and enabled by default in
  // this workspace, so development builds should discover it automatically.
  // Production builds remain opt-in through the explicit VITE flag.
  if (localBridgeEnabled === '1' || localBridgeEnabled === 'true' || localBridgeEnabled === 'yes'
    || (import.meta.env.DEV && localBridgeEnabled !== '0' && localBridgeEnabled !== 'false' && localBridgeEnabled !== 'no')) {
    return new LocalBridgeCodexAdapter()
  }
  return new MockCodexAdapter()
}

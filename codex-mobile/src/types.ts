export type DeviceKind = 'mac' | 'nas'
export type SessionProvider = 'codex' | 'claude'
export type SessionBucket = 'active' | 'archived' | 'trash'
/**
 * `unreachable` means the probe path could not reach the host. It is kept
 * separate from `offline`/`sleeping`, which are explicit states reported by a
 * reachable host agent.
 */
export type DeviceStatus = 'online' | 'offline' | 'sleeping' | 'unreachable'
/** Where a device status was obtained from.  `demo` is intentionally explicit
 * so a local prototype never presents seeded data as a live host signal. */
export type DeviceStatusSource = 'live' | 'cached' | 'demo'
export type MessageRole = 'user' | 'assistant' | 'system'

export interface DeviceModelDetails {
  /** Stable model identifier (normally the same value used in `models`). */
  id: string
  label?: string
  provider?: string
  source?: string
  reasoningEfforts?: string[]
  aliases?: string[]
}

export interface DeviceCapabilities {
  models: string[]
  reasoningEfforts: string[]
  defaultModel: string
  defaultReasoning: string
  /** Provider name reported by the host, for example `CC Switch`. */
  provider?: string
  /** Origin of this capability snapshot (`host`, `gateway`, `config`, `demo`). */
  source?: string
  /** Optional per-model metadata. Older gateways may omit this field. */
  modelDetails?: Record<string, DeviceModelDetails>
  /** Optional aliases advertised by a provider or gateway. */
  modelAliases?: Record<string, string>
}

export interface Device {
  id: string
  name: string
  kind: DeviceKind
  status: DeviceStatus
  lastSeen: string
  latency?: number
  location: string
  version: string
  capabilities: DeviceCapabilities
  /** Optional for backwards compatibility with v1 persisted state. */
  statusSource?: DeviceStatusSource
  lastProbeAt?: string
  probeError?: string
  /** Session history can fail independently from the health probe. */
  sessionError?: string
  sessionCount?: number
}

export interface Project {
  id: string
  name: string
  path: string
  branch: string
  /** Origin of the project metadata, e.g. Codex desktop or a demo snapshot. */
  source?: string
  deviceId: string
  color: string
  openTasks: number
  updatedAt: string
}

export interface DirectoryEntry {
  name: string
  path: string
  type: 'directory'
  writable?: boolean
}

export interface DirectoryListing {
  path: string
  parentPath?: string | null
  entries: DirectoryEntry[]
  writable?: boolean
  roots?: Array<{ name: string; path: string }>
}

export interface Message {
  id: string
  role: MessageRole
  content: string
  createdAt: string
  model?: string
  reasoning?: string
  runId?: string
  /** Set when a new-session run returns the host-created Codex UUID. */
  threadId?: string
}

/**
 * Merge an optimistic browser transcript with the host rollout. The browser
 * assigns temporary `message-*` ids while a run is in flight, whereas a
 * rollout reader derives stable ids from the JSONL filename and line number.
 * Pair equivalent messages by role/content and a small time window so a
 * refresh replaces the temporary entry instead of rendering it twice. The
 * index-based matching preserves intentional repeated prompts.
 */
export const mergeMessageHistory = (
  current: Message[],
  incoming: Message[],
  metadataOnly = false,
): Message[] => {
  if (metadataOnly) return current
  const timeWindowMs = 10 * 60 * 1000
  const isTemporaryId = (id: string) => /^message-\d/.test(id)
  const equivalent = (left: Message, right: Message) => {
    if (left.role !== right.role) return false
    // Two temporary messages can represent two intentional repeated sends;
    // two host messages should already have stable rollout ids. Only pair a
    // temporary browser id with a non-temporary host id.
    if (isTemporaryId(left.id) === isTemporaryId(right.id)) return false
    const leftContent = left.content.trim()
    const rightContent = right.content.trim()
    if (!leftContent || leftContent !== rightContent) return false
    const leftTime = Date.parse(left.createdAt)
    const rightTime = Date.parse(right.createdAt)
    return !Number.isFinite(leftTime) || !Number.isFinite(rightTime)
      ? left.id.startsWith('message-') || right.id.startsWith('message-')
      : Math.abs(leftTime - rightTime) <= timeWindowMs
  }
  const mergePair = (left: Message, right: Message) => {
    const leftTime = Date.parse(left.createdAt)
    const rightTime = Date.parse(right.createdAt)
    const rightIsRicher = right.content.length >= left.content.length
      || (Number.isFinite(rightTime) && Number.isFinite(leftTime) && rightTime >= leftTime)
    const preferred = rightIsRicher ? right : left
    return {
      ...left,
      ...right,
      ...preferred,
      runId: right.runId ?? left.runId,
    }
  }
  // Collapse a duplicate that was already persisted by an earlier refresh.
  // The same source category is intentionally left untouched so repeated
  // prompts remain distinct.
  const merged: Message[] = []
  current.forEach((message) => {
    const matchIndex = merged.findIndex((candidate) => candidate.id === message.id || equivalent(candidate, message))
    if (matchIndex < 0) merged.push(message)
    else merged[matchIndex] = mergePair(merged[matchIndex], message)
  })
  const matched = new Set<number>()
  incoming.forEach((message) => {
    let matchIndex = merged.findIndex((candidate, index) => !matched.has(index) && candidate.id === message.id)
    if (matchIndex < 0) {
      matchIndex = merged.findIndex((candidate, index) => !matched.has(index) && equivalent(candidate, message))
    }
    if (matchIndex < 0) {
      merged.push(message)
      return
    }
    merged[matchIndex] = mergePair(merged[matchIndex], message)
    matched.add(matchIndex)
  })
  return merged.sort((left, right) => {
    const leftTime = Date.parse(left.createdAt)
    const rightTime = Date.parse(right.createdAt)
    if (Number.isFinite(leftTime) && Number.isFinite(rightTime) && leftTime !== rightTime) return leftTime - rightTime
    return left.createdAt.localeCompare(right.createdAt)
  })
}

/** A small, text-only attachment prepared by the browser composer. */
export interface MessageAttachment {
  id: string
  name: string
  size: number
  type: string
  content?: string
}

export interface Thread {
  id: string
  title: string
  projectId: string
  deviceId: string
  updatedAt: string
  messages: Message[]
  /** AI runtime owning this conversation; omitted in older Codex-only snapshots. */
  provider?: SessionProvider
  /** Sidebar lifecycle grouping. `archived` remains for older consumers. */
  bucket?: SessionBucket
  unread?: number
  pinned?: boolean
  /** Origin of this thread, e.g. `codex`, `gateway`, `cached`, or `demo`. */
  source?: string
  /** Registered external application that created this thread, when present. */
  applicationId?: string
  applicationName?: string
  /** True when the host only exposed a read-only history snapshot. */
  readOnly?: boolean
  archived?: boolean
  /** Host working directory associated with the thread. */
  cwd?: string
  /** Thread-level defaults when the host does not repeat them per message. */
  model?: string
  reasoning?: string
}

export interface AppState {
  devices: Device[]
  projects: Project[]
  threads: Thread[]
  activeDeviceId: string
  activeProjectId: string
  activeThreadId: string
}

export interface SendMessageInput {
  runId?: string
  deviceId: string
  provider?: SessionProvider
  threadId: string
  prompt: string
  model: string
  reasoning: string
  cwd?: string
  attachments?: MessageAttachment[]
  signal?: AbortSignal
  onToken?: (token: string) => void
  /** Human-readable progress emitted while the host process is running. */
  onStatus?: (status: string) => void
  /** Sanitized process diagnostics emitted while the host process is running. */
  onLog?: (log: string) => void
}

export interface DeviceProbeResult {
  deviceId: string
  status: DeviceStatus
  statusSource: DeviceStatusSource
  checkedAt: string
  /** Alias retained for bridges that call the timestamp `lastProbeAt`. */
  lastProbeAt?: string
  latency?: number
  lastSeen?: string
  probeError?: string
  /** Short alias used by generic health clients. */
  error?: string
  capabilities?: DeviceCapabilities
  sessionCount?: number
}

export interface SessionSnapshot {
  deviceId: string
  provider?: SessionProvider
  threads: Thread[]
  /** Alias accepted from APIs that call threads “sessions”. */
  sessions?: Thread[]
  projects?: Project[]
  fetchedAt: string
  source?: string
  /** Non-fatal session-index error; cached data may still be displayed. */
  error?: string
  sessionCount?: number
  /** True when the host returned thread metadata without reading rollouts. */
  metadataOnly?: boolean
}

export interface SessionRefreshOptions {
  /** Skip rollout files for a fast index refresh. */
  includeMessages?: boolean
  provider?: SessionProvider
}

export interface RunStatus {
  active: boolean
  done?: boolean
  provider?: SessionProvider
  threadId?: string
  text?: string
  error?: string
  truncated?: boolean
  updatedAt?: number
}

export interface CodexAdapter {
  loadState(): Promise<AppState>
  saveState(state: AppState): Promise<void>
  getCapabilities(deviceId: string, provider?: SessionProvider): Promise<DeviceCapabilities>
  listDirectories?(deviceId: string, path: string): Promise<DirectoryListing>
  probeDevice(deviceId: string): Promise<DeviceProbeResult>
  refreshSessions(deviceId: string, options?: SessionRefreshOptions): Promise<SessionSnapshot>
  sendMessage(input: SendMessageInput): Promise<Message>
  cancelRun(runId: string): Promise<void>
  getRunStatus?(runId: string): Promise<RunStatus>
  createThread?(input: { deviceId: string; projectId: string; cwd?: string; title?: string; provider?: SessionProvider }): Promise<Thread>
  archiveThread?(deviceId: string, threadId: string, archived: boolean, provider?: SessionProvider): Promise<void>
  trashThread?(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void>
  restoreTrashThread?(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void>
  saveSessionPreferences?(deviceId: string, threadId: string, preferences: { model: string; reasoning: string }, provider?: SessionProvider): Promise<void>
  restoreThread?(deviceId: string, threadId: string): Promise<void>
  renameThread?(deviceId: string, threadId: string, title: string, provider?: SessionProvider): Promise<void>
  deleteThread?(deviceId: string, threadId: string, provider?: SessionProvider): Promise<void>
}

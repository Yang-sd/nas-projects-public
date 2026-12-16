import { useEffect, useMemo, useState } from 'react'
import type { KeyboardEvent } from 'react'
import {
  Archive,
  Check,
  Code2,
  ChevronDown,
  FolderClosed,
  Laptop2,
  LoaderCircle,
  MessageSquarePlus,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  RotateCcw,
  Server,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import './session-sidebar.css'

export type SessionProvider = 'codex' | 'claude'
export type SessionBucket = 'active' | 'archived' | 'trash'

export interface SessionSidebarSession {
  id: string
  title: string
  provider: SessionProvider
  bucket: SessionBucket
  updatedAt?: string | number
  preview?: string
  searchText?: string
  workingDirectory?: string
  deviceName?: string
  deviceId?: string
  applicationName?: string
  isRunning?: boolean
  canRename?: boolean
  canDelete?: boolean
}

export interface SessionSidebarDevice {
  id: string
  name: string
  kind: 'mac' | 'nas'
  status?: string
}

export interface SessionSidebarProps {
  sessions: SessionSidebarSession[]
  activeSessionId?: string | null
  activeProvider: SessionProvider
  devices: SessionSidebarDevice[]
  activeDeviceId: string
  onDeviceChange: (deviceId: string) => void
  activeBucket: SessionBucket
  searchValue: string
  onProviderChange: (provider: SessionProvider) => void
  onBucketChange: (bucket: SessionBucket) => void
  onSearchChange: (value: string) => void
  onNewConversation: (provider: SessionProvider) => void
  onSelectSession: (session: SessionSidebarSession) => void
  onArchiveSession: (session: SessionSidebarSession) => void
  onRestoreSession: (session: SessionSidebarSession) => void
  onRenameSession: (session: SessionSidebarSession) => void
  onDeleteSession: (session: SessionSidebarSession) => void
  loading?: boolean
  collapsed?: boolean
  onCollapsedChange?: (collapsed: boolean) => void
  className?: string
}

const buckets: Array<{ id: SessionBucket; label: string }> = [
  { id: 'active', label: '会话' },
  { id: 'archived', label: '已归档' },
  { id: 'trash', label: '废纸篓' },
]

const providerLabels: Record<SessionProvider, string> = {
  codex: 'Codex',
  claude: 'Claude',
}

const formatUpdatedAt = (updatedAt?: string | number) => {
  if (updatedAt === undefined || updatedAt === '') return ''
  const date = new Date(updatedAt)
  if (Number.isNaN(date.getTime())) return String(updatedAt)

  const elapsed = Math.max(0, Date.now() - date.getTime())
  if (elapsed < 60_000) return '刚刚'
  if (elapsed < 60 * 60_000) return `${Math.floor(elapsed / 60_000)} 分钟前`
  if (elapsed < 24 * 60 * 60_000) return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  return date.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' })
}

export function SessionSidebar({
  sessions,
  activeSessionId,
  activeProvider,
  devices,
  activeDeviceId,
  onDeviceChange,
  activeBucket,
  searchValue,
  onProviderChange,
  onBucketChange,
  onSearchChange,
  onNewConversation,
  onSelectSession,
  onArchiveSession,
  onRestoreSession,
  onRenameSession,
  onDeleteSession,
  loading = false,
  collapsed = false,
  onCollapsedChange,
  className = '',
}: SessionSidebarProps) {
  const [openMenuSessionId, setOpenMenuSessionId] = useState<string | null>(null)
  const searchTerm = searchValue.trim().toLocaleLowerCase()

  const providerSessions = useMemo(
    () => sessions.filter((session) => session.provider === activeProvider && session.deviceId === activeDeviceId),
    [sessions, activeProvider, activeDeviceId],
  )
  const bucketCounts = useMemo(
    () => buckets.reduce<Record<SessionBucket, number>>((counts, bucket) => {
      counts[bucket.id] = providerSessions.filter((session) => session.bucket === bucket.id).length
      return counts
    }, { active: 0, archived: 0, trash: 0 }),
    [providerSessions],
  )
  const visibleSessions = useMemo(() => providerSessions
    .filter((session) => session.bucket === activeBucket)
    .filter((session) => {
      if (!searchTerm) return true
      return [session.title, session.preview, session.searchText, session.workingDirectory]
        .some((value) => value?.toLocaleLowerCase().includes(searchTerm))
    })
    .sort((left, right) => {
      const leftTime = left.updatedAt === undefined ? 0 : new Date(left.updatedAt).getTime()
      const rightTime = right.updatedAt === undefined ? 0 : new Date(right.updatedAt).getTime()
      return (Number.isFinite(rightTime) ? rightTime : 0) - (Number.isFinite(leftTime) ? leftTime : 0)
    }), [providerSessions, activeBucket, searchTerm])

  const closeMenuOnEscape = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      setOpenMenuSessionId(null)
      event.stopPropagation()
    }
  }

  useEffect(() => {
    if (!openMenuSessionId) return undefined

    const closeMenuOnOutsideInteraction = (event: Event) => {
      const target = event.target
      if (!(target instanceof Element)) return
      if (target.closest('.session-sidebar__menu, .session-sidebar__menu-trigger')) return
      setOpenMenuSessionId(null)
    }

    document.addEventListener('pointerdown', closeMenuOnOutsideInteraction, true)
    document.addEventListener('click', closeMenuOnOutsideInteraction, true)
    return () => {
      document.removeEventListener('pointerdown', closeMenuOnOutsideInteraction, true)
      document.removeEventListener('click', closeMenuOnOutsideInteraction, true)
    }
  }, [openMenuSessionId])

  const rootClassName = [
    'session-sidebar',
    collapsed ? 'session-sidebar--collapsed' : '',
    className,
  ].filter(Boolean).join(' ')

  return (
    <aside className={rootClassName} aria-label="会话侧栏" aria-busy={loading}>
      <header className="session-sidebar__header">
        <div className="session-sidebar__brand" aria-hidden="true">
          <span className="session-sidebar__brand-mark"><Code2 size={17} strokeWidth={2.1} /></span>
          <span className="session-sidebar__brand-copy">AI 工作台</span>
        </div>
        {onCollapsedChange ? (
          <button
            type="button"
            className="session-sidebar__icon-button session-sidebar__collapse-button"
            title={collapsed ? '展开侧栏' : '收起侧栏'}
            aria-label={collapsed ? '展开侧栏' : '收起侧栏'}
            onClick={() => onCollapsedChange(!collapsed)}
          >
            {collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}
          </button>
        ) : null}
      </header>

      <label className="session-sidebar__workspace-select">
        <span className="session-sidebar__workspace-icon" aria-hidden="true">
          {devices.find((device) => device.id === activeDeviceId)?.kind === 'nas' ? <Server size={16} /> : <Laptop2 size={16} />}
        </span>
        <span className="session-sidebar__workspace-copy">
          <span>当前工作区</span>
          <span className="session-sidebar__workspace-name">{devices.find((device) => device.id === activeDeviceId)?.name ?? '未选择工作区'}</span>
          <select value={activeDeviceId} onChange={(event) => onDeviceChange(event.currentTarget.value)} aria-label="选择工作区">
            {devices.map((device) => <option key={device.id} value={device.id}>{device.name}</option>)}
          </select>
        </span>
        <ChevronDown size={14} aria-hidden="true" />
        <span className={`session-sidebar__workspace-status status-${devices.find((device) => device.id === activeDeviceId)?.status ?? 'unknown'}`} aria-hidden="true" />
      </label>

      <div className="session-sidebar__providers" role="group" aria-label="AI 服务">
        <button
          type="button"
          className={`session-sidebar__provider${activeProvider === 'codex' ? ' is-active' : ''}`}
          aria-pressed={activeProvider === 'codex'}
          title="Codex 会话"
          onClick={() => onProviderChange('codex')}
        >
          <Code2 size={16} aria-hidden="true" />
          <span className="session-sidebar__provider-label">Codex</span>
        </button>
        <button
          type="button"
          className={`session-sidebar__provider${activeProvider === 'claude' ? ' is-active' : ''}`}
          aria-pressed={activeProvider === 'claude'}
          title="Claude 会话"
          onClick={() => onProviderChange('claude')}
        >
          <Sparkles size={16} aria-hidden="true" />
          <span className="session-sidebar__provider-label">Claude</span>
        </button>
      </div>

      <button
        type="button"
        className="session-sidebar__new-button"
        title={`新建 ${providerLabels[activeProvider]} 会话`}
        onClick={() => onNewConversation(activeProvider)}
      >
        <MessageSquarePlus size={17} aria-hidden="true" />
        <span>新建会话</span>
      </button>

      <div className="session-sidebar__search-wrap">
        <Search size={15} aria-hidden="true" />
        <input
          className="session-sidebar__search"
          type="search"
          value={searchValue}
          aria-label={`搜索 ${providerLabels[activeProvider]} 会话`}
          placeholder="搜索会话"
          onChange={(event) => onSearchChange(event.currentTarget.value)}
        />
        {searchValue ? (
          <button
            type="button"
            className="session-sidebar__clear-search"
            aria-label="清除搜索"
            title="清除搜索"
            onClick={() => onSearchChange('')}
          >
            <X size={14} />
          </button>
        ) : null}
      </div>

      <nav className="session-sidebar__buckets" aria-label="会话分类">
        {buckets.map((bucket) => (
          <button
            key={bucket.id}
            type="button"
            className={`session-sidebar__bucket${activeBucket === bucket.id ? ' is-active' : ''}`}
            aria-pressed={activeBucket === bucket.id}
            onClick={() => {
              onBucketChange(bucket.id)
              setOpenMenuSessionId(null)
            }}
          >
            <span>{bucket.label}</span>
            <span className="session-sidebar__bucket-count">{bucketCounts[bucket.id]}</span>
          </button>
        ))}
      </nav>

      <div className="session-sidebar__list-heading">
        <span>{activeBucket === 'active' ? '最近会话' : buckets.find((bucket) => bucket.id === activeBucket)?.label}</span>
        <span className="session-sidebar__provider-caption">{providerLabels[activeProvider]}</span>
      </div>

      <div className="session-sidebar__list" onKeyDown={closeMenuOnEscape}>
        {loading ? (
          <div className="session-sidebar__loading" role="status" aria-live="polite">
            <LoaderCircle size={16} className="session-sidebar__spinner" aria-hidden="true" />
            <span>正在加载会话</span>
          </div>
        ) : visibleSessions.length ? visibleSessions.map((session) => {
          const menuOpen = openMenuSessionId === session.id
          return (
            <article
              className={`session-sidebar__session${activeSessionId === session.id ? ' is-selected' : ''}`}
              key={session.id}
            >
              <button
                type="button"
                className="session-sidebar__session-select"
                aria-current={activeSessionId === session.id ? 'page' : undefined}
                onClick={() => {
                  setOpenMenuSessionId(null)
                  onSelectSession(session)
                }}
              >
                <span className="session-sidebar__session-topline">
                  <span className="session-sidebar__session-title">{session.title || '新会话'}</span>
                  <span className="session-sidebar__session-origin" title={session.applicationName ? `来源应用：${session.applicationName}` : undefined}>{session.applicationName ? `来自 ${session.applicationName}` : `${providerLabels[session.provider]} · ${session.deviceName || '未知设备'}`}</span>
                  {session.isRunning ? <span className="session-sidebar__running-dot" title="正在运行" aria-label="正在运行" /> : null}
                </span>
                {session.preview ? <span className="session-sidebar__session-preview">{session.preview}</span> : null}
                <span className="session-sidebar__session-meta">
                  {session.workingDirectory ? (
                    <span className="session-sidebar__directory"><FolderClosed size={12} aria-hidden="true" />{session.workingDirectory}</span>
                  ) : <span className="session-sidebar__provider-meta">{providerLabels[session.provider]}</span>}
                  {formatUpdatedAt(session.updatedAt) ? <time>{formatUpdatedAt(session.updatedAt)}</time> : null}
                </span>
              </button>
              <button
                type="button"
                className={`session-sidebar__menu-trigger${menuOpen ? ' is-open' : ''}`}
                title={`会话操作：${session.title || '新会话'}`}
                aria-label={`会话操作：${session.title || '新会话'}`}
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                disabled={session.isRunning}
                aria-describedby={session.isRunning ? `session-running-${session.id}` : undefined}
                onClick={() => setOpenMenuSessionId(menuOpen ? null : session.id)}
              >
                <MoreHorizontal size={17} aria-hidden="true" />
              </button>
              {session.isRunning ? <span id={`session-running-${session.id}`} className="session-sidebar__visually-hidden">会话运行中，暂不可修改会话</span> : null}
              {menuOpen ? (
                <div className="session-sidebar__menu" role="menu" aria-label={`${session.title || '新会话'}的操作`}>
                  {activeBucket === 'active' ? (
                    <button type="button" role="menuitem" onClick={() => { setOpenMenuSessionId(null); onArchiveSession(session) }}>
                      <Archive size={15} aria-hidden="true" /><span>归档会话</span>
                    </button>
                  ) : (
                    <button type="button" role="menuitem" onClick={() => { setOpenMenuSessionId(null); onRestoreSession(session) }}>
                      <RotateCcw size={15} aria-hidden="true" /><span>恢复会话</span>
                    </button>
                  )}
                  {session.canRename ? (
                    <button type="button" role="menuitem" onClick={() => { setOpenMenuSessionId(null); onRenameSession(session) }}>
                      <Pencil size={15} aria-hidden="true" /><span>重命名会话</span>
                    </button>
                  ) : null}
                  {session.canDelete ? (
                    <button
                      type="button"
                      className="is-danger"
                      role="menuitem"
                      onClick={() => { setOpenMenuSessionId(null); onDeleteSession(session) }}
                    >
                      <Trash2 size={15} aria-hidden="true" />
                      <span>{activeBucket === 'trash' ? '永久删除' : '删除会话'}</span>
                    </button>
                  ) : null}
                </div>
              ) : null}
            </article>
          )
        }) : (
          <div className="session-sidebar__empty" role="status">
            {searchTerm ? <Search size={17} aria-hidden="true" /> : <Check size={17} aria-hidden="true" />}
            <span>{searchTerm ? '没有匹配的会话' : activeBucket === 'active' ? '暂无会话' : '此分类为空'}</span>
          </div>
        )}
      </div>

      <footer className="session-sidebar__footer">
        <span className="session-sidebar__footer-status">
          {activeProvider === 'codex' ? <Code2 size={14} aria-hidden="true" /> : <Sparkles size={14} aria-hidden="true" />}
          {providerLabels[activeProvider]} 工作区
        </span>
      </footer>
    </aside>
  )
}

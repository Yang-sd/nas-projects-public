import type {
  Chapter,
  ChapterResponse,
  Project,
  ProjectResponse,
  ProjectsResponse,
  Provider,
  MemoryGraph,
  ResearchSource,
  AIJob,
  AICandidateEnvelope,
  RevisionResponse,
  TTSJob,
  OutlineResponse,
} from './types'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (init?.body && !headers.has('content-type')) headers.set('content-type', 'application/json')
  let response: Response
  try { response = await fetch(path, { ...init, headers, cache: 'no-store' }) }
  catch { throw new Error('无法连接小说服务，请检查网络后重试。') }
  if (response.status === 401) throw new Error('登录已过期，请先保留未保存的修改，再重新登录。')
  const text = await response.text()
  let payload: unknown = {}
  if (text) {
    try { payload = JSON.parse(text) } catch { throw new Error(`服务响应异常（${response.status}），请稍后重试。`) }
  }
  if (!response.ok) {
    const message = typeof payload === 'object' && payload !== null && 'message' in payload
      ? String(payload.message)
      : `请求失败（${response.status}）`
    if (response.status === 409 && message.includes('project_version_conflict')) {
      throw new Error('这本书已有新版本，当前编辑内容仍保留。请先复制未保存的修改，再刷新核对。')
    }
    if (response.status === 409 && /chapter_revision_changed|chapter_ordinal_changed|note_rewrite_target_changed/.test(message)) {
      throw new Error('候选稿对应的章节已变化，请核对正文后重新生成。')
    }
    throw new Error(message)
  }
  return payload as T
}

export const api = {
  listProjects: () => request<ProjectsResponse>('/v1/projects?archived=false'),
  createProject: (payload: Record<string, unknown>) => request<ProjectResponse>('/v1/projects', { method: 'POST', body: JSON.stringify(payload) }),
  getProject: (id: string) => request<ProjectResponse>(`/v1/projects/${encodeURIComponent(id)}?view=workspace`),
  getMemoryGraph: (id: string) => request<{ memory: MemoryGraph }>(`/v1/projects/${encodeURIComponent(id)}/memory-graph`),
  listResearchSources: (id: string) => request<{ items: ResearchSource[] }>(`/v1/projects/${encodeURIComponent(id)}/research-sources`),
  createResearchSource: (project: Project, source: Omit<ResearchSource, 'id'>) =>
    request<ProjectResponse>(`/v1/projects/${encodeURIComponent(project.id)}/research-sources`, { method: 'POST', body: JSON.stringify({ ...source, expectedVersion: project.version }) }),
  updateResearchSource: (project: Project, source: ResearchSource) =>
    request<ProjectResponse>(`/v1/projects/${encodeURIComponent(project.id)}/research-sources/${encodeURIComponent(source.id)}`, { method: 'PUT', body: JSON.stringify({ ...source, expectedVersion: project.version }) }),
  getChapter: (projectId: string, chapterId: string) =>
    request<ChapterResponse>(`/v1/projects/${encodeURIComponent(projectId)}/chapters/${encodeURIComponent(chapterId)}`),
  getProviders: async () => {
    const response = await request<{ items?: Provider[]; providers?: Provider[] }>('/v1/ai/providers')
    return { items: response.items || response.providers || [] }
  },
  listAIRuns: (projectId: string) =>
    request<{ items: Record<string, unknown>[] }>(`/v1/projects/${encodeURIComponent(projectId)}/ai/runs`),
  listAIReviews: (projectId: string, chapterId?: string) =>
    request<{ items: Record<string, unknown>[] }>(`/v1/projects/${encodeURIComponent(projectId)}/ai/reviews${chapterId ? `?chapterId=${encodeURIComponent(chapterId)}` : ''}`),
  listLogicChecks: (projectId: string, chapterId?: string) =>
    request<{ items: Record<string, unknown>[] }>(`/v1/projects/${encodeURIComponent(projectId)}/ai/logic-checks${chapterId ? `?chapterId=${encodeURIComponent(chapterId)}` : ''}`),
  qualityCheck: (projectId: string, chapterId: string) =>
    request<{ report: Record<string, unknown> }>(`/v1/projects/${encodeURIComponent(projectId)}/chapters/${encodeURIComponent(chapterId)}/quality-check`, { method: 'POST', body: JSON.stringify({}) }),
  listRevisions: (projectId: string, chapterId: string) =>
    request<RevisionResponse>(`/v1/projects/${encodeURIComponent(projectId)}/chapters/${encodeURIComponent(chapterId)}/revisions`),
  saveRevision: (project: Project, chapter: Chapter, content: string) =>
    request<ChapterResponse>(`/v1/projects/${encodeURIComponent(project.id)}/chapters/${encodeURIComponent(chapter.id)}/revisions`, {
      method: 'POST',
      body: JSON.stringify({ content, source: 'human', expectedVersion: project.version }),
    }),
  lockChapter: (project: Project, chapter: Chapter, statePatch?: Record<string, unknown> | null) =>
    request<ChapterResponse>(`/v1/projects/${encodeURIComponent(project.id)}/chapters/${encodeURIComponent(chapter.id)}/${chapter.status === 'locked' ? 'unlock' : 'lock'}`, {
      method: 'POST',
      body: JSON.stringify(chapter.status === 'locked' ? { expectedVersion: project.version } : {
        expectedVersion: project.version,
        stateConfirmed: true,
        statePatch: statePatch || {},
      }),
    }),
  saveNotes: (project: Project, chapter: Chapter, notes: NotePayload[]) =>
    request<ChapterResponse>(`/v1/projects/${encodeURIComponent(project.id)}/chapters/${encodeURIComponent(chapter.id)}/notes`, {
      method: 'PUT',
      body: JSON.stringify({ notes, expectedVersion: project.version }),
    }),
  startAI: (project: Project, payload: Record<string, unknown>) =>
    request<{ job?: AIJob } | AICandidateEnvelope>(`/v1/projects/${encodeURIComponent(project.id)}/ai/generate`, {
      method: 'POST', body: JSON.stringify({ ...payload, expectedVersion: project.version, async: true }),
    }),
  startNoteRewrite: (project: Project, payload: Record<string, unknown>) =>
    request<{ job?: AIJob } | AICandidateEnvelope>(`/v1/projects/${encodeURIComponent(project.id)}/ai/generate`, {
      method: 'POST', body: JSON.stringify({ ...payload, task: 'note_rewrite', expectedVersion: project.version, async: true }),
    }),
  pendingCandidate: (projectId: string, runId: string) =>
    request<AICandidateEnvelope>(`/v1/projects/${encodeURIComponent(projectId)}/ai/runs/${encodeURIComponent(runId)}/candidate`),
  getAIJob: (projectId: string, jobId: string) =>
    request<{ job: AIJob }>(`/v1/projects/${encodeURIComponent(projectId)}/ai/jobs/${encodeURIComponent(jobId)}`),
  acceptAI: (project: Project, envelope: AICandidateEnvelope) =>
    request<{ project: Project; chapter?: Chapter; run?: { statePatchCandidate?: Record<string, unknown> } }>(`/v1/projects/${encodeURIComponent(project.id)}/ai/accept`, {
      method: 'POST', body: JSON.stringify({ runId: envelope.run.id, expectedVersion: project.version, chapterId: (envelope.candidate.chapterId as string | undefined) || null }),
    }),
  rejectAI: (project: Project, envelope: AICandidateEnvelope) =>
    request<{ project: Project }>(`/v1/projects/${encodeURIComponent(project.id)}/ai/reject`, {
      method: 'POST', body: JSON.stringify({ runId: envelope.run.id, expectedVersion: project.version }),
    }),
  getTTSVoices: () => request<{ items: { id: string; label: string; description?: string }[]; defaultVoice?: string }>('/v1/tts/voices'),
  listTTS: (projectId: string, chapterId: string) =>
    request<{ items: TTSJob[] }>(`/v1/projects/${encodeURIComponent(projectId)}/chapters/${encodeURIComponent(chapterId)}/tts`),
  startTTS: (project: Project, chapter: Chapter, voice?: string) =>
    request<{ job: TTSJob }>(`/v1/projects/${encodeURIComponent(project.id)}/chapters/${encodeURIComponent(chapter.id)}/tts`, {
      method: 'POST', body: JSON.stringify({ revision: chapter.currentRevision || null, voice }),
    }),
  getTTSJob: (projectId: string, chapterId: string, jobId: string) =>
    request<{ job: TTSJob }>(`/v1/projects/${encodeURIComponent(projectId)}/chapters/${encodeURIComponent(chapterId)}/tts/jobs/${encodeURIComponent(jobId)}`),
  saveBrief: (project: Project, creativeBrief: Record<string, unknown>) =>
    request<ProjectResponse>(`/v1/projects/${encodeURIComponent(project.id)}/creative-brief`, { method: 'PUT', body: JSON.stringify({ creativeBrief, expectedVersion: project.version }) }),
  getOutline: (projectId: string) =>
    request<OutlineResponse>(`/v1/projects/${encodeURIComponent(projectId)}/outline`),
  outlineTemplates: (id: string) =>
    request<{items: {id: string, name: string, beats: string[]}[]}>(`/v1/projects/${encodeURIComponent(id)}/outline/templates`),
  applyTemplate: (project: Project, templateId: string) =>
    request<OutlineResponse>(`/v1/projects/${encodeURIComponent(project.id)}/outline/template`, {
      method: 'POST', body: JSON.stringify({ templateId, expectedVersion: project.version }),
    }),
  moveOutlineNode: (project: Project, node: string, order: number) =>
    request<OutlineResponse>(`/v1/projects/${encodeURIComponent(project.id)}/outline/nodes/${encodeURIComponent(node)}/order`, {
      method: 'PUT', body: JSON.stringify({ order, expectedVersion: project.version }),
    }),
  addOutlineNode: (project: Project, payload: Record<string, unknown>) =>
    request<OutlineResponse>(`/v1/projects/${encodeURIComponent(project.id)}/outline/nodes`, {
      method: 'POST', body: JSON.stringify({ ...payload, expectedVersion: project.version }),
    }),
  updateOutlineNode: (project: Project, nodeId: string, payload: Record<string, unknown>) =>
    request<OutlineResponse>(`/v1/projects/${encodeURIComponent(project.id)}/outline/nodes/${encodeURIComponent(nodeId)}`, {
      method: 'PUT', body: JSON.stringify({ ...payload, expectedVersion: project.version }),
    }),
  deleteOutlineNode: (project: Project, nodeId: string) =>
    request<OutlineResponse>(`/v1/projects/${encodeURIComponent(project.id)}/outline/nodes/${encodeURIComponent(nodeId)}`, {
      method: 'DELETE', body: JSON.stringify({ expectedVersion: project.version }),
    }),
  setOutlineStatus: (project: Project, nodeId: string, status: string) =>
    request<OutlineResponse>(`/v1/projects/${encodeURIComponent(project.id)}/outline/nodes/${encodeURIComponent(nodeId)}/status`, {
      method: 'PUT', body: JSON.stringify({ status, expectedVersion: project.version }),
    }),
}

export interface NotePayload {
  id: string
  start: number
  end: number
  quote: string
  text: string
}

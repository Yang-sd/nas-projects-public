export interface Note {
  id: string
  start: number
  end: number
  quote: string
  text: string
  createdAt?: string
  updatedAt?: string
}

export interface Revision {
  number: number
  content: string
  source: string
  model?: string | null
  promptVersion?: string | null
  createdAt?: string
}

export interface Chapter {
  id: string
  ordinal: number
  title: string
  summary: string
  status: 'draft' | 'locked'
  revisionCount: number
  currentRevision: number
  snapshot?: {stateAfter?: Record<string, unknown>} | null
  currentRevisionSource?: string
  currentRevisionModel?: string | null
  wordCount?: number
  content?: string
  revisions?: Revision[]
  notes: Note[]
}

export interface Project {
  id: string
  title: string
  premise: string
  targetWords: number
  version: number
  updatedAt?: string
  chapterCount?: number
  lockedChapterCount?: number
  profile?: Record<string, unknown>
  creativeBrief?: Record<string, unknown>
  storyState?: Record<string, unknown>
  storyBible?: Record<string, unknown>
  outline?: Record<string, unknown>
  chapters: Chapter[]
  aiRuns?: Record<string, unknown>[]
  aiReviewReports?: Record<string, unknown>[]
  logicCheckReports?: Record<string, unknown>[]
}

export interface MemoryNode {
  id: string
  type: string
  label: string
  status?: string
  isProtagonist?: boolean
  age?: string | number
  personality?: string
  skills?: unknown[]
  knowledge?: unknown[]
  lastChapterId?: string
}

export interface MemoryEdge {
  id: string
  source: string
  target: string
  label: string
  status?: string
  strength?: string | number
  chapterId?: string
}

export interface MemoryGraph {
  protagonistId?: string | null
  nodes: MemoryNode[]
  edges: MemoryEdge[]
  changes: Record<string, unknown>[]
  counts: Record<string, number>
  updatedAt?: string | null
}

export interface ResearchSource {
  id: string
  query?: string
  title?: string
  url?: string
  publisher?: string
  excerpt?: string
  facts?: string[]
  confidence?: 'low' | 'medium' | 'high' | string
  status?: 'candidate' | 'confirmed' | 'rejected' | string
  usedBy?: string[]
  fetchedAt?: string
  createdAt?: string
  updatedAt?: string
}

export interface Provider {
  id: string
  label?: string
  available?: boolean
  models?: string[]
  efforts?: string[]
  defaultModel?: string
  defaultEffort?: string
}

export interface AIJob {
  id: string
  status: 'queued' | 'running' | 'completed' | 'failed' | string
  stage?: string
  message?: string
  preview?: string
  attempt?: number
  maxAttempts?: number
}

export interface AIRun {
  id: string
  task?: string
  provider?: string
  model?: string | null
  projectVersion?: number
  chapterId?: string | null
  createdAt?: string
  status?: string
}

export interface AICandidateEnvelope {
  task: string
  run: AIRun
  candidate: Record<string, unknown>
  reviews?: Record<string, unknown>[]
  optimization?: Record<string, unknown> | null
}

export interface TTSegment {
  index: number
  text?: string
  duration?: number
  audioUrl?: string
}

export interface TTSJob {
  sourceRevision?: number
  id: string
  status: 'queued' | 'running' | 'completed' | 'failed' | string
  stage?: string
  message?: string
  segmentIndex?: number
  segmentCount?: number
  manifest?: { segments?: TTSegment[] }
}

export interface ProjectsResponse {
  items: Project[]
}

export interface ProjectResponse {
  project: Project
}

export interface ChapterResponse {
  chapter: Chapter
}

export interface RevisionResponse {
  items: Revision[]
}

export type OutlineNodeType = 'book' | 'volume' | 'chapter' | 'scene'
export type OutlineNodeStatus = 'planned' | 'in_progress' | 'done' | 'locked'

export interface OutlineNode {
  id: string
  type: OutlineNodeType
  title: string
  parentId: string | null
  order: number
  status: OutlineNodeStatus
  goal?: string
  conflict?: string
  turningPoint?: string
  result?: string
  informationDelta?: string
  emotion?: string
  pov?: string
  location?: string
  time?: string
  characters?: string[]
  endingHook?: string
}

export interface OutlineProgress {
  total: number
  done: number
  percent: number
}

export interface OutlineResponse {
  outline?: unknown
  nodes: OutlineNode[]
  progress: OutlineProgress
  template?: Record<string, unknown> | null
  version: number
  node?: OutlineNode
}

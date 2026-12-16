export interface ApiResponse<T> {
  ok: boolean;
  data: T;
  error: { code: string; message: string; details?: unknown } | null;
  meta: Record<string, unknown>;
}

export interface DashboardSummary {
  faces: number;
  uploads: number;
  creations: number;
  activeTasks: number;
}

export interface StorageStatus {
  root: string;
  totalBytes: number;
  usedBytes: number;
  freeBytes: number;
  directories: string[];
}

export interface SystemStatus {
  environment: string;
  database: string;
  gpuDevice: string;
  maxUploadMb: number;
  activeEngine: EngineMode;
  engines: EngineCapability[];
  storage: StorageStatus;
}

export interface BenchmarkSummary {
  reportName: string;
  runId: string;
  createdAt: string;
  engineVersion: string;
  pipelineVersion: string;
  datasetCaseId: string | null;
  runs: number;
  successCount: number;
  failureCount: number;
  p50Ms: number;
  p95Ms: number;
  peakRssBytes: number;
  gateStatus: "passed" | "failed" | "not_evaluated";
  provider: string;
  device: string;
  modelIds: string[];
  difficultyTags: string[];
  inputMaxSide: number | null;
  failureCodes: Record<string, number>;
  stageP95Ms: Record<string, number>;
  sampleUrl: string | null;
}

export type EngineMode = "preview" | "landmark_preview" | "high_quality";
export type PerformancePreset = "fast" | "balanced" | "quality";

export interface EngineCapability {
  id: EngineMode;
  version: string;
  label: string;
  available: boolean;
  reason: string | null;
  device: string;
  estimatedMs: { min: number; max: number } | null;
}

export interface TaskProvenance {
  schemaVersion: number;
  pipelineVersion: string;
  engineMode: EngineMode;
  engineVersion: string;
  provider: string;
  device: string;
  models: Array<{
    id: string;
    kind: string;
    sha256?: string;
    actualSha256?: string | null;
    license?: string;
    licenseUrl?: string;
    verified: boolean;
    error?: string;
  }>;
  licenseDecision: string;
}

export type CreationMediaType = "image" | "video" | "gif";

export interface CreationItem {
  id: string;
  name: string;
  mediaType: CreationMediaType;
  mimeType: string;
  width: number;
  height: number;
  sizeBytes: number;
  createdAt: string;
  updatedAt: string;
  thumbnailUrl: string | null;
  mediaUrl: string | null;
  favorite: boolean;
  shareEnabled: boolean;
  shareToken: string | null;
  faceName: string;
  engineVersion: string;
  provenance: TaskProvenance | Record<string, never>;
  cacheHit: boolean;
  durationMs: number | null;
}

export interface CreationCounts {
  all: number;
  image: number;
  video: number;
  gif: number;
  favorites: number;
}

export interface CreationListResult {
  items: CreationItem[];
  total: number;
  counts: CreationCounts;
  nextCursor: number | null;
}

export interface AssetItem {
  id: string;
  name: string;
  purpose: "source" | "face_source" | "creation_output";
  mediaType: CreationMediaType;
  mimeType: string;
  sizeBytes: number;
  width: number;
  height: number;
  status: string;
  createdAt: string;
  updatedAt: string;
  deletedAt: string | null;
  thumbnailUrl: string | null;
  mediaUrl: string | null;
}

export interface AssetCounts {
  all: number;
  image: number;
  video: number;
  gif: number;
  trash: number;
}

export interface AssetListResult {
  items: AssetItem[];
  total: number;
  counts: AssetCounts;
  nextCursor: number | null;
}

export interface FaceCandidate {
  index: number;
  box: { x: number; y: number; width: number; height: number };
  score: number;
}

export interface FaceCandidateResult {
  assetId: string;
  width: number;
  height: number;
  candidates: FaceCandidate[];
  strategyVersion: string;
  detectorVersion: string;
  attemptedSides: number[];
  retryReasons: string[];
}

export interface FaceItem {
  id: string;
  name: string;
  status: string;
  createdAt: string;
  updatedAt: string;
  isDefault: boolean;
  previewUrl: string | null;
  sourceUrl: string | null;
  width: number;
  height: number;
  sizeBytes: number;
  crop: { x: number; y: number; width: number; height: number };
}

export interface UploadResult {
  asset: AssetItem;
  face: FaceItem | null;
}

export type SwapTaskStatus = "queued" | "processing" | "completed" | "failed" | "cancelled";

export interface SwapTaskItem {
  id: string;
  status: SwapTaskStatus;
  stage: string | null;
  progress: number;
  attempt: number;
  errorCode: string | null;
  errorMessage: string | null;
  engineVersion: string;
  provenance: TaskProvenance;
  settings: {
    strength: number;
    blend: number;
    outputFormat: "png" | "jpeg" | "webp" | "mp4" | "gif";
    processMaxSide: number;
    engineMode: EngineMode;
    performancePreset: PerformancePreset;
    targetFaceIndices?: number[] | "all";
  };
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  source: {
    id: string;
    name: string;
    previewUrl: string | null;
    width: number;
    height: number;
  };
  face: {
    id: string;
    name: string;
    previewUrl: string | null;
  };
  result: null | {
    creationId: string;
    name: string;
    mediaUrl: string;
    thumbnailUrl: string;
    mimeType: string;
    width: number;
    height: number;
    sizeBytes: number;
  };
  cacheHit: boolean;
  performance: {
    durationMs: number | null;
    stages: Array<{
      stage: string;
      durationMs: number;
      startedAt: string;
      finishedAt: string;
      details: Record<string, unknown>;
    }>;
  };
}

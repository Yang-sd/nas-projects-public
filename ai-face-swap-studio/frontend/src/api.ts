import type {
  ApiResponse,
  AssetItem,
  AssetListResult,
  BenchmarkSummary,
  CreationItem,
  CreationListResult,
  CreationMediaType,
  DashboardSummary,
  FaceCandidateResult,
  FaceItem,
  EngineMode,
  PerformancePreset,
  SystemStatus,
  SwapTaskItem,
  UploadResult,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

interface RequestOptions extends RequestInit {
  body?: string;
}

async function requestEnvelope<T>(path: string, options: RequestOptions = {}): Promise<ApiResponse<T>> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      Accept: "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });
  const payload = (await response.json()) as ApiResponse<T>;
  if (!response.ok || !payload.ok) {
    throw new Error(payload.error?.message || `Request failed (${response.status})`);
  }
  return payload;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return (await requestEnvelope<T>(path, options)).data;
}

export function getDashboard(): Promise<DashboardSummary> {
  return request<DashboardSummary>("/dashboard");
}

export function getSystemStatus(): Promise<SystemStatus> {
  return request<SystemStatus>("/system/status");
}

export async function getCreations(params: {
  search?: string;
  mediaType?: "all" | CreationMediaType;
  favorite?: boolean;
  sort?: "newest" | "oldest" | "name";
  cursor?: number;
  limit?: number;
}): Promise<CreationListResult> {
  const search = new URLSearchParams();
  if (params.search) search.set("search", params.search);
  if (params.mediaType && params.mediaType !== "all") search.set("media_type", params.mediaType);
  if (params.favorite) search.set("favorite", "true");
  if (params.sort) search.set("sort", params.sort);
  search.set("cursor", String(params.cursor || 0));
  search.set("limit", String(params.limit || 8));
  const payload = await requestEnvelope<Omit<CreationListResult, "nextCursor">>(`/creations?${search}`);
  return { ...payload.data, nextCursor: (payload.meta.nextCursor as number | null) ?? null };
}

export function getCreation(id: string): Promise<CreationItem> {
  return request<CreationItem>(`/creations/${id}`);
}

export function getSharedCreation(token: string): Promise<CreationItem> {
  return request<CreationItem>(`/shared/${token}`);
}

export function setCreationFavorite(id: string, favorite: boolean): Promise<{ id: string; favorite: boolean }> {
  return request(`/creations/${id}/favorite`, {
    method: "PATCH",
    body: JSON.stringify({ favorite }),
  });
}

export function deleteCreation(id: string): Promise<{ deleted: string[] }> {
  return request(`/creations/${id}`, { method: "DELETE" });
}

export function batchDeleteCreations(ids: string[]): Promise<{ deleted: string[] }> {
  return request("/creations/batch-delete", {
    method: "POST",
    body: JSON.stringify({ ids }),
  });
}

export function createCreationShare(id: string): Promise<{ token: string; path: string }> {
  return request(`/creations/${id}/share`, { method: "POST" });
}

export function revokeCreationShare(id: string): Promise<{ revoked: boolean }> {
  return request(`/creations/${id}/share`, { method: "DELETE" });
}

export async function exportCreations(format: "json" | "csv", ids: string[]): Promise<void> {
  const response = await fetch(`${API_BASE}/creations/export/${format}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: ids.length ? JSON.stringify({ ids }) : "null",
  });
  if (!response.ok) throw new Error(`导出失败 (${response.status})`);
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `creations-${new Date().toISOString().slice(0, 10)}.${format}`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export async function getAssets(params: {
  search?: string;
  mediaType?: "all" | CreationMediaType;
  sort?: "newest" | "oldest" | "name" | "size";
  trash?: boolean;
  cursor?: number;
  limit?: number;
}): Promise<AssetListResult> {
  const search = new URLSearchParams();
  if (params.search) search.set("search", params.search);
  if (params.mediaType && params.mediaType !== "all") search.set("media_type", params.mediaType);
  if (params.sort) search.set("sort", params.sort);
  if (params.trash) search.set("trash", "true");
  search.set("cursor", String(params.cursor || 0));
  search.set("limit", String(params.limit || 12));
  const payload = await requestEnvelope<Omit<AssetListResult, "nextCursor">>(`/assets?${search}`);
  return { ...payload.data, nextCursor: (payload.meta.nextCursor as number | null) ?? null };
}

export function getFaceCandidates(assetId: string): Promise<FaceCandidateResult> {
  return request(`/assets/${encodeURIComponent(assetId)}/face-candidates`);
}

export function getAsset(id: string): Promise<AssetItem> {
  return request<AssetItem>(`/assets/${id}`);
}

export function deleteAsset(id: string): Promise<{ deleted: string[] }> {
  return request(`/assets/${id}`, { method: "DELETE" });
}

export function restoreAsset(id: string): Promise<{ restored: string[] }> {
  return request(`/assets/${id}/restore`, { method: "POST" });
}

export function batchDeleteAssets(ids: string[]): Promise<{ deleted: string[] }> {
  return request("/assets/batch-delete", {
    method: "POST",
    body: JSON.stringify({ ids }),
  });
}

export function uploadAsset(
  file: File,
  purpose: "source" | "face_source",
  onProgress: (progress: number) => void,
): Promise<UploadResult> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const query = new URLSearchParams({ name: file.name, purpose });
    xhr.open("POST", `${API_BASE}/assets/upload?${query}`);
    xhr.setRequestHeader("Accept", "application/json");
    xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onerror = () => reject(new Error("网络连接中断"));
    xhr.onload = () => {
      try {
        const payload = JSON.parse(xhr.responseText) as ApiResponse<UploadResult>;
        if (xhr.status < 200 || xhr.status >= 300 || !payload.ok) {
          reject(new Error(payload.error?.message || `上传失败 (${xhr.status})`));
          return;
        }
        onProgress(100);
        resolve(payload.data);
      } catch {
        reject(new Error("上传响应无法解析"));
      }
    };
    xhr.send(file);
  });
}

export async function getFaces(params: { search?: string; sort?: "newest" | "oldest" | "name" } = {}): Promise<{ items: FaceItem[]; total: number }> {
  const search = new URLSearchParams();
  if (params.search) search.set("search", params.search);
  if (params.sort) search.set("sort", params.sort);
  return request(`/faces?${search}`);
}

export function getFace(id: string): Promise<FaceItem> {
  return request<FaceItem>(`/faces/${id}`);
}

export function renameFace(id: string, name: string): Promise<FaceItem> {
  return request(`/faces/${id}`, { method: "PATCH", body: JSON.stringify({ name }) });
}

export function setDefaultFace(id: string): Promise<FaceItem> {
  return request(`/faces/${id}/default`, { method: "POST" });
}

export function deleteFace(id: string): Promise<{ deleted: string[] }> {
  return request(`/faces/${id}`, { method: "DELETE" });
}

export function submitSwapTasks(payload: {
  sourceAssetIds: string[];
  faceProfileId: string;
  strength: number;
  blend: number;
  outputFormat: "png" | "jpeg" | "webp" | "mp4" | "gif";
  engineMode: EngineMode;
  performancePreset?: PerformancePreset;
  targetFaceIndices?: number[] | "all";
}): Promise<{ tasks: SwapTaskItem[] }> {
  return request("/swap-tasks", {
    method: "POST",
    body: JSON.stringify({
      source_asset_ids: payload.sourceAssetIds,
      face_profile_id: payload.faceProfileId,
      strength: payload.strength,
      blend: payload.blend,
      output_format: payload.outputFormat,
      engine_mode: payload.engineMode,
      performance_preset: payload.performancePreset || "balanced",
      target_face_indices: payload.targetFaceIndices,
    }),
  });
}

export function estimateImagePerformance(payload: {
  width: number;
  height: number;
  faces: number;
  outputFormat: "png" | "jpeg" | "webp";
  preset: PerformancePreset;
}): Promise<{
  status: "pass" | "warning" | "reject";
  errorCode: string | null;
  recovery: string | null;
  processMaxSide?: number;
  p50Ms?: number;
  p95Ms?: number;
  peakRssBytes?: number;
  queueDepth?: number;
  queueDelayP50Ms?: number;
  queueDelayP95Ms?: number;
  totalP50Ms?: number;
  totalP95Ms?: number;
}> {
  const query = new URLSearchParams({
    width: String(payload.width),
    height: String(payload.height),
    faces: String(payload.faces),
    output_format: payload.outputFormat,
    preset: payload.preset,
  });
  return request(`/performance/estimate?${query}`);
}

export function getSwapTask(id: string): Promise<SwapTaskItem> {
  return request<SwapTaskItem>(`/swap-tasks/${id}`);
}

export function retrySwapTask(id: string): Promise<SwapTaskItem> {
  return request<SwapTaskItem>(`/swap-tasks/${id}/retry`, { method: "POST" });
}

export function cancelSwapTask(id: string): Promise<SwapTaskItem> {
  return request<SwapTaskItem>(`/swap-tasks/${id}/cancel`, { method: "POST" });
}

export function runImageTool(tool: string, payload: { assetId: string; threshold: number; rotate: number; scale: number; crop: number }): Promise<{ id: string; tool: string; mediaUrl: string; width: number; height: number; sizeBytes: number }> {
  return request(`/tools/${tool}`, { method: "POST", body: JSON.stringify({ asset_id: payload.assetId, threshold: payload.threshold, rotate: payload.rotate, scale: payload.scale, crop: payload.crop }) });
}

export function getResources(): Promise<{ cpuPercent: number; memoryPercent: number; diskPercent: number; queueDepth: number; processing: number; concurrencyLimit: number; gpu: { available: boolean; device: string; message: string } }> { return request("/resources"); }
export function getBenchmarks(): Promise<{ items: BenchmarkSummary[] }> { return request("/benchmarks"); }
export function getPreferences(): Promise<{ theme: "light" | "dark" | "system"; language: "zh-CN" | "en"; watermarkEnabled: boolean }> { return request("/preferences"); }
export function updatePreferences(value: { theme: "light" | "dark" | "system"; language: "zh-CN" | "en"; watermarkEnabled: boolean }) { return request("/preferences", { method: "PUT", body: JSON.stringify({ theme: value.theme, language: value.language, watermark_enabled: value.watermarkEnabled }) }); }
export async function exportWorkspace(): Promise<void> { const response = await fetch(`${API_BASE}/data/export`); if (!response.ok) throw new Error("导出失败"); const blob = await response.blob(); const url = URL.createObjectURL(blob); const anchor = document.createElement("a"); anchor.href = url; anchor.download = "face-studio-export.zip"; anchor.click(); URL.revokeObjectURL(url); }
export function cleanupWorkspace(): Promise<{ filesRemoved: number; expiredTaskCount: number }> { return request("/maintenance/cleanup", { method: "POST" }); }

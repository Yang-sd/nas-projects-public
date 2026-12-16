import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  CircleStop,
  Clock3,
  Download,
  Image as ImageIcon,
  Images,
  LoaderCircle,
  RefreshCw,
  ScanFace,
  Sparkles,
  Star,
  Upload,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import {
  cancelSwapTask,
  getAssets,
  getFaceCandidates,
  getFaces,
  estimateImagePerformance,
  getSystemStatus,
  getSwapTask,
  retrySwapTask,
  submitSwapTasks,
} from "../api";
import AssetUploader from "../components/AssetUploader";
import { Button, buttonClassName } from "../components/Button";
import { EmptyState, ErrorState, Skeleton } from "../components/Feedback";
import { useToast } from "../components/ToastProvider";
import type {
  AssetItem,
  FaceCandidate,
  EngineCapability,
  EngineMode,
  FaceItem,
  PerformancePreset,
  SwapTaskItem,
  SwapTaskStatus,
} from "../types";

const statusLabels: Record<SwapTaskStatus, string> = {
  queued: "等待中",
  processing: "处理中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};
const stageLabels: Record<string, string> = {
  queued: "等待 worker",
  preparing: "读取与预处理",
  detecting: "定位人脸区域",
  aligning: "对齐五点关键位置",
  harmonizing: "协调肤色与光照",
  blending: "融合人脸",
  saving: "保存结果",
  cache: "复用缓存结果",
  completed: "处理完成",
  failed: "处理失败",
  cancelled: "任务已取消",
};
const swapPreferencesKey = "face-studio-swap-preferences";

interface SwapPreferences {
  strength: number;
  blend: number;
  outputFormat: "png" | "jpeg" | "webp";
  engineMode: EngineMode;
  performancePreset: PerformancePreset;
}

function loadSwapPreferences(): SwapPreferences {
  const fallback: SwapPreferences = {
    strength: 82,
    blend: 68,
    outputFormat: "png",
    engineMode: "preview",
    performancePreset: "balanced",
  };
  try {
    const value = JSON.parse(localStorage.getItem(swapPreferencesKey) || "null");
    if (!value || typeof value !== "object") return fallback;
    return {
      strength: Number.isInteger(value.strength) ? Math.max(0, Math.min(100, value.strength)) : fallback.strength,
      blend: Number.isInteger(value.blend) ? Math.max(0, Math.min(100, value.blend)) : fallback.blend,
      outputFormat: ["png", "jpeg", "webp"].includes(value.outputFormat) ? value.outputFormat : fallback.outputFormat,
      engineMode: ["preview", "landmark_preview", "high_quality"].includes(value.engineMode) ? value.engineMode : fallback.engineMode,
      performancePreset: ["fast", "balanced", "quality"].includes(value.performancePreset) ? value.performancePreset : fallback.performancePreset,
    };
  } catch {
    return fallback;
  }
}

function formatBytes(bytes: number) {
  if (bytes < 1024 ** 2) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}

function formatDuration(milliseconds: number | null) {
  if (milliseconds === null) return "未记录耗时";
  if (milliseconds < 1000) return `${Math.round(milliseconds)} ms`;
  return `${(milliseconds / 1000).toFixed(2)} s`;
}

function formatEstimate(estimate: EngineCapability["estimatedMs"]) {
  if (!estimate) return "暂无估时";
  if (estimate.max < 1000) return `${estimate.min}-${estimate.max} ms`;
  return `${(estimate.min / 1000).toFixed(1)}-${(estimate.max / 1000).toFixed(1)} s`;
}

function TaskStatusIcon({ status }: { status: SwapTaskStatus }) {
  if (status === "completed") return <Check size={15} />;
  if (status === "failed") return <AlertTriangle size={15} />;
  if (status === "cancelled") return <XCircle size={15} />;
  if (status === "processing") return <LoaderCircle className="spin" size={15} />;
  return <Clock3 size={15} />;
}

export default function FaceSwapPage() {
  const { taskId } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [sources, setSources] = useState<AssetItem[]>([]);
  const [faces, setFaces] = useState<FaceItem[]>([]);
  const [initialPreferences] = useState(loadSwapPreferences);
  const [selectedSources, setSelectedSources] = useState<Set<string>>(new Set());
  const [selectedFace, setSelectedFace] = useState("");
  const [strength, setStrength] = useState(initialPreferences.strength);
  const [blend, setBlend] = useState(initialPreferences.blend);
  const [outputFormat, setOutputFormat] = useState<"png" | "jpeg" | "webp">(initialPreferences.outputFormat);
  const [engineMode, setEngineMode] = useState<EngineMode>(initialPreferences.engineMode);
  const [performancePreset, setPerformancePreset] = useState<PerformancePreset>(initialPreferences.performancePreset);
  const [targetFaceSelection, setTargetFaceSelection] = useState<number[] | "all" | null>(null);
  const [faceCandidates, setFaceCandidates] = useState<FaceCandidate[]>([]);
  const [candidateSourceId, setCandidateSourceId] = useState("");
  const [candidateLoading, setCandidateLoading] = useState(false);
  const [candidateError, setCandidateError] = useState("");
  const [engines, setEngines] = useState<EngineCapability[]>([
    { id: "preview", version: "preview-v3", label: "Preview", available: true, reason: null, device: "CPU", estimatedMs: { min: 400, max: 1200 } },
  ]);
  const [tasks, setTasks] = useState<SwapTaskItem[]>([]);
  const [activeTaskId, setActiveTaskId] = useState(taskId || "");
  const [compare, setCompare] = useState(52);
  const [loadingLibrary, setLoadingLibrary] = useState(true);
  const [libraryError, setLibraryError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [performanceEstimate, setPerformanceEstimate] = useState<{
    status: "pass" | "warning" | "reject";
    errorCode: string | null;
    recovery: string | null;
    p50Ms?: number;
    p95Ms?: number;
    queueDepth?: number;
    queueDelayP50Ms?: number;
    queueDelayP95Ms?: number;
    totalP50Ms?: number;
    totalP95Ms?: number;
  } | null>(null);

  const loadLibrary = useCallback(async () => {
    setLoadingLibrary(true);
    try {
      const [assetResult, faceResult] = await Promise.all([
        getAssets({ mediaType: "image", sort: "newest", limit: 20 }),
        getFaces({ sort: "newest" }),
      ]);
      setSources(assetResult.items.filter((item) => ["image/png", "image/jpeg", "image/webp"].includes(item.mimeType)));
      setFaces(faceResult.items);
      setSelectedSources((current) => current.size ? current : new Set(assetResult.items[0] ? [assetResult.items[0].id] : []));
      setSelectedFace((current) => current || faceResult.items.find((item) => item.isDefault)?.id || faceResult.items[0]?.id || "");
      setLibraryError("");
    } catch (caught) {
      setLibraryError(caught instanceof Error ? caught.message : "无法加载素材库");
    } finally {
      setLoadingLibrary(false);
    }
  }, []);

  useEffect(() => { void loadLibrary(); }, [loadLibrary]);
  useEffect(() => {
    localStorage.setItem(swapPreferencesKey, JSON.stringify({ strength, blend, outputFormat, engineMode, performancePreset }));
  }, [blend, engineMode, outputFormat, performancePreset, strength]);
  useEffect(() => {
    let active = true;
    getSystemStatus()
      .then((system) => {
        if (!active) return;
        setEngines(system.engines);
        setEngineMode((current) => {
          const currentAvailable = system.engines.some(
            (engine) => engine.id === current && engine.available,
          );
          return currentAvailable ? current : system.activeEngine;
        });
      })
      .catch(() => undefined);
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (!taskId) return;
    getSwapTask(taskId)
      .then((task) => {
        setTasks((current) => current.some((item) => item.id === task.id) ? current : [task, ...current]);
        setActiveTaskId(task.id);
        setSelectedSources(new Set([task.source.id]));
        setSelectedFace(task.face.id);
        setStrength(task.settings.strength);
        setBlend(task.settings.blend);
        setEngineMode(task.settings.engineMode || "preview");
        setPerformancePreset(task.settings.performancePreset || "balanced");
        setTargetFaceSelection(
          task.settings.targetFaceIndices === "all"
            ? "all"
            : Array.isArray(task.settings.targetFaceIndices) && task.settings.targetFaceIndices.length
              ? task.settings.targetFaceIndices
              : null,
        );
        if (["png", "jpeg", "webp"].includes(task.settings.outputFormat)) {
          setOutputFormat(task.settings.outputFormat as "png" | "jpeg" | "webp");
        }
      })
      .catch((caught) => setSubmitError(caught instanceof Error ? caught.message : "无法加载任务"));
  }, [taskId]);

  const hasActiveTasks = tasks.some((task) => task.status === "queued" || task.status === "processing");
  useEffect(() => {
    if (!hasActiveTasks) return;
    const timer = window.setInterval(() => {
      const activeIds = tasks.filter((task) => task.status === "queued" || task.status === "processing").map((task) => task.id);
      void Promise.all(activeIds.map(getSwapTask)).then((updates) => {
        setTasks((current) => current.map((task) => updates.find((item) => item.id === task.id) || task));
      }).catch(() => undefined);
    }, 650);
    return () => window.clearInterval(timer);
  }, [hasActiveTasks, tasks]);

  const activeTask = tasks.find((task) => task.id === activeTaskId) || tasks[0] || null;
  const selectedFaceItem = faces.find((face) => face.id === selectedFace);
  const selectedSourceItems = useMemo(
    () => sources.filter((source) => selectedSources.has(source.id)),
    [selectedSources, sources],
  );
  const candidateSource = selectedSourceItems[0] || null;
  useEffect(() => {
    if (engineMode !== "landmark_preview" || !candidateSource) {
      setFaceCandidates([]);
      setCandidateSourceId("");
      setCandidateError("");
      return;
    }
    if (candidateSource.id === candidateSourceId) return;
    let active = true;
    setCandidateLoading(true);
    setCandidateError("");
    getFaceCandidates(candidateSource.id)
      .then((result) => {
        if (!active) return;
        setFaceCandidates(result.candidates);
        setCandidateSourceId(candidateSource.id);
        setTargetFaceSelection(result.candidates.length ? [0] : null);
      })
      .catch((caught) => {
        if (!active) return;
        setFaceCandidates([]);
        setCandidateSourceId(candidateSource.id);
        setTargetFaceSelection(null);
        setCandidateError(caught instanceof Error ? caught.message : "无法检测目标人脸");
      })
      .finally(() => { if (active) setCandidateLoading(false); });
    return () => { active = false; };
  }, [candidateSource, candidateSourceId, engineMode]);
  const selectedEngine = engines.find((engine) => engine.id === engineMode);
  const highQualityEngine = engines.find((engine) => engine.id === "high_quality");
  useEffect(() => {
    const largestSource = selectedSourceItems.reduce<AssetItem | null>(
      (largest, source) => !largest || source.width * source.height > largest.width * largest.height ? source : largest,
      null,
    );
    if (engineMode !== "landmark_preview" || !largestSource) {
      setPerformanceEstimate(null);
      return;
    }
    let active = true;
    estimateImagePerformance({
      width: largestSource.width,
      height: largestSource.height,
      faces: targetFaceSelection === "all"
        ? Math.max(1, faceCandidates.length)
        : Array.isArray(targetFaceSelection) ? targetFaceSelection.length : 1,
      outputFormat,
      preset: performancePreset,
    }).then((value) => { if (active) setPerformanceEstimate(value); })
      .catch(() => { if (active) setPerformanceEstimate(null); });
    return () => { active = false; };
  }, [engineMode, outputFormat, performancePreset, selectedSourceItems, targetFaceSelection]);
  const canSubmit = selectedSources.size > 0
    && Boolean(selectedFace)
    && !submitting
    && Boolean(selectedEngine?.available)
    && (engineMode !== "landmark_preview" || (Array.isArray(targetFaceSelection) && targetFaceSelection.length > 0) || targetFaceSelection === "all")
    && performanceEstimate?.status !== "reject";

  const toggleSource = (id: string) => setSelectedSources((current) => {
    const next = new Set(current);
    if (next.has(id)) next.delete(id); else if (next.size < 8) next.add(id);
    if (engineMode === "landmark_preview") {
      setTargetFaceSelection(null);
      setCandidateSourceId("");
    }
    return next;
  });

  const submit = async () => {
    if (!canSubmit) return;
    setSubmitting(true); setSubmitError("");
    try {
      const result = await submitSwapTasks({
        sourceAssetIds: Array.from(selectedSources),
        faceProfileId: selectedFace,
        strength,
        blend,
        outputFormat,
        engineMode,
        performancePreset,
        targetFaceIndices: engineMode === "landmark_preview" ? targetFaceSelection || undefined : undefined,
      });
      setTasks(result.tasks);
      setActiveTaskId(result.tasks[0].id);
      navigate(`/face-swap/tasks/${result.tasks[0].id}`);
      showToast(`已提交 ${result.tasks.length} 个换脸任务`, "success");
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "任务提交失败";
      setSubmitError(message); showToast(message, "error");
    } finally { setSubmitting(false); }
  };

  const retry = async (task: SwapTaskItem) => {
    try { const updated = await retrySwapTask(task.id); setTasks((current) => current.map((item) => item.id === updated.id ? updated : item)); showToast("任务已重新排队", "success"); }
    catch (caught) { showToast(caught instanceof Error ? caught.message : "重试失败", "error"); }
  };
  const cancel = async (task: SwapTaskItem) => {
    try { const updated = await cancelSwapTask(task.id); setTasks((current) => current.map((item) => item.id === updated.id ? updated : item)); showToast("任务已取消", "success"); }
    catch (caught) { showToast(caught instanceof Error ? caught.message : "取消失败", "error"); }
  };

  const progressSummary = useMemo(() => {
    if (!tasks.length) return "准备好后提交任务";
    const completed = tasks.filter((task) => task.status === "completed").length;
    return `${completed} / ${tasks.length} 已完成`;
  }, [tasks]);

  return (
    <div className="page-stack face-swap-page">
      <section className="swap-workflow-intro">
        <div>
          <span className="swap-kicker">FACE STUDIO 工作台</span>
          <h1>选择换脸工作流</h1>
          <p>在一个工作区中选择素材、调整参数、查看处理队列与最终结果。</p>
        </div>
        <a className="swap-intro-action" href="#photo-workspace"><Sparkles size={17} />开始我的换脸<ArrowUpRight size={16} /></a>
      </section>

      <nav className="swap-workflow-grid" aria-label="换脸工作流">
        <a className="swap-flow-card is-active" href="#photo-workspace"><span>01 / 图片</span><strong>图片 AI 换脸</strong><small>单张图片快速生成结果。</small><ArrowUpRight size={15} /></a>
        <a className="swap-flow-card" href="#source-library"><span>02 / 批量图片</span><strong>批量照片换脸</strong><small>一次选择最多 8 张图片。</small><ArrowUpRight size={15} /></a>
        <Link className="swap-flow-card" to="/media-swap"><span>03 / 动态媒体</span><strong>视频与 GIF</strong><small>逐帧处理动态素材。</small><ArrowUpRight size={15} /></Link>
        <Link className="swap-flow-card" to="/my-faces"><span>04 / 身份参考</span><strong>目标人脸库</strong><small>维护可复用的人脸资料。</small><ArrowUpRight size={15} /></Link>
        <Link className="swap-flow-card" to="/my-creations"><span>05 / 输出</span><strong>创作历史</strong><small>查看、对比和下载结果。</small><ArrowUpRight size={15} /></Link>
      </nav>

      {libraryError && <ErrorState message={libraryError} onRetry={() => void loadLibrary()} />}
      <section className="deep-photo-workspace" id="photo-workspace">
        <header className="deep-workspace-heading">
          <div><span className="swap-kicker">图片工作流</span><h2>图片 AI 换脸</h2><p>选择源照片和身份参考，系统会在本地创建换脸任务。</p></div>
          <div className={`workspace-readiness ${canSubmit ? "is-ready" : ""}`}><i /><div><strong>{canSubmit ? "素材已就绪" : "等待选择素材"}</strong><small>{activeTask?.engineVersion || selectedEngine?.version || "preview-v3"}</small></div></div>
        </header>
        <div className="swap-inputs" id="source-library">
          <section className="source-picker">
            <header className="builder-section-header"><div><span>主图</span><div><h2>源照片</h2><p>最多 8 张，自动创建批量任务</p></div></div><strong>{selectedSources.size} 已选择</strong></header>
            {loadingLibrary ? <div className="picker-skeleton"><Skeleton /><Skeleton /><Skeleton /></div> : sources.length ? <div className="source-choice-grid">{sources.map((source) => <button className={selectedSources.has(source.id) ? "is-selected" : ""} key={source.id} onClick={() => toggleSource(source.id)}><img src={source.thumbnailUrl || ""} alt={source.name} /><span className="choice-check">{selectedSources.has(source.id) ? <Check size={14} /> : <ImageIcon size={14} />}</span><div><strong>{source.name}</strong><small>{source.width} × {source.height}</small></div></button>)}</div> : <EmptyState compact icon={Images} title="没有可用图片" action={<Link className={buttonClassName("secondary", "compact")} to="/my-uploads">打开素材库</Link>} />}
            <details className="inline-uploader"><summary><Upload size={14} />上传源照片</summary><AssetUploader purpose="source" onUploaded={() => { showToast("图片预处理完成", "success"); void loadLibrary(); }} /></details>
          </section>

          <section className="face-picker">
            <header className="builder-section-header"><div><span>身份</span><div><h2>目标人脸</h2><p>所有源图使用同一个人脸资料</p></div></div>{selectedFaceItem?.isDefault && <strong><Star size={12} fill="currentColor" />默认</strong>}</header>
            {loadingLibrary ? <div className="picker-skeleton"><Skeleton /><Skeleton /><Skeleton /></div> : faces.length ? <div className="face-choice-grid">{faces.map((face) => <button className={selectedFace === face.id ? "is-selected" : ""} key={face.id} onClick={() => setSelectedFace(face.id)}>{face.previewUrl ? <img src={face.previewUrl} alt={face.name} /> : <ScanFace size={30} />}<div><strong>{face.name}</strong><small>{face.status === "ready" ? "检测完成" : face.status}</small></div>{selectedFace === face.id && <span><Check size={14} /></span>}</button>)}</div> : <EmptyState compact icon={ScanFace} title="没有可用人脸" action={<Link className={buttonClassName("secondary", "compact")} to="/my-faces">打开人脸库</Link>} />}
            <details className="inline-uploader"><summary><Upload size={14} />上传目标人脸</summary><AssetUploader purpose="face_source" onUploaded={() => { showToast("人脸检测完成", "success"); void loadLibrary(); }} /></details>
          </section>
        </div>
      </section>

      <div className="swap-output-grid">
        <section className="swap-preview-panel">
          <header className="preview-panel-heading"><div><span className="swap-kicker">输出</span><h2>实时预览队列</h2><p>{progressSummary}</p></div>{tasks.length > 0 && <strong>{tasks.length} 个任务</strong>}</header>
          {tasks.length > 0 ? (
            <div className="task-workbench">
              <aside className="task-list-panel"><header><div><span className="eyebrow">TASK QUEUE</span><h2>本次任务</h2></div><strong>{tasks.length}</strong></header><div className="task-list">{tasks.map((task, index) => <button className={`${activeTask?.id === task.id ? "is-active" : ""} is-${task.status}`} key={task.id} onClick={() => { setActiveTaskId(task.id); navigate(`/face-swap/tasks/${task.id}`); }}><span><TaskStatusIcon status={task.status} /></span><div><strong>{index + 1}. {task.source.name}</strong><small>{statusLabels[task.status]} · {task.progress}%</small></div></button>)}</div></aside>
              <div className="task-detail-panel">
                {activeTask && <>
                  <header className="task-detail-header"><div><span className={`task-status-badge is-${activeTask.status}`}><TaskStatusIcon status={activeTask.status} />{statusLabels[activeTask.status]}</span><h2>{activeTask.source.name}</h2><p>{stageLabels[activeTask.stage || "queued"] || activeTask.stage} · {activeTask.provenance?.provider || activeTask.engineVersion} · {activeTask.provenance?.pipelineVersion || "legacy"}</p></div><div>{activeTask.cacheHit && <span className="cache-badge"><RefreshCw size={12} />缓存命中</span>}{(activeTask.status === "queued" || activeTask.status === "processing") && <Button size="compact" onClick={() => void cancel(activeTask)}><CircleStop size={15} />取消</Button>}</div></header>
                  {(activeTask.status === "queued" || activeTask.status === "processing") && <div className="processing-panel"><div className="processing-visual"><ScanFace size={34} /><span className="processing-ring" /></div><strong>{stageLabels[activeTask.stage || "queued"]}</strong><div className="task-progress"><i style={{ width: `${activeTask.progress}%` }} /></div><small>{activeTask.progress}% · 第 {activeTask.attempt} 次处理</small></div>}
                  {activeTask.status === "failed" && <div className="task-error-panel"><AlertTriangle size={28} /><div><strong>处理失败</strong><p>{activeTask.errorMessage || "任务未能完成"}</p><code>{activeTask.errorCode}</code></div><Button onClick={() => void retry(activeTask)}><RefreshCw size={15} />重新处理</Button></div>}
                  {activeTask.status === "cancelled" && <EmptyState compact icon={CircleStop} title="任务已取消" action={<Button onClick={() => void retry(activeTask)}><RefreshCw size={15} />重新排队</Button>} />}
                  {activeTask.status === "completed" && activeTask.result && <div className="result-workspace"><div className="compare-stage checkerboard"><img src={activeTask.source.previewUrl || ""} alt="换脸前" /><img className="compare-after" src={activeTask.result.mediaUrl} alt="换脸后" style={{ clipPath: `inset(0 ${100 - compare}% 0 0)` }} /><span className="compare-divider" style={{ left: `${compare}%` }}><i /></span><b className="before-label">原图</b><b className="after-label">结果</b></div><div className="compare-controls"><label>对比<input type="range" min="0" max="100" value={compare} onChange={(event) => setCompare(Number(event.target.value))} /></label><span>{activeTask.result.width} × {activeTask.result.height} · {formatBytes(activeTask.result.sizeBytes)} · {formatDuration(activeTask.performance.durationMs)}</span><a className={buttonClassName("primary")} href={activeTask.result.mediaUrl} download><Download size={16} />下载结果</a></div></div>}
                </>}
              </div>
            </div>
          ) : <div className="swap-preview-empty"><span><ScanFace size={34} /></span><strong>等待生成预览</strong><p>选择源照片和目标人脸后，任务会显示在这里。</p></div>}
        </section>
        <aside className="swap-settings">
          <div className="settings-heading"><span>控制</span><div><h2>生成设置</h2><p>{selectedSourceItems.length} 张图片将使用相同设置</p></div></div>
          <fieldset className="format-options engine-options"><legend>处理模式</legend>{engines.map((engine) => <button type="button" className={engineMode === engine.id ? "is-active" : ""} key={engine.id} disabled={!engine.available} title={engine.reason || engine.version} onClick={() => { setEngineMode(engine.id); if (engine.id === "landmark_preview") setTargetFaceSelection(null); }}>{engine.id === "preview" ? "快速预览" : engine.id === "landmark_preview" ? "关键点" : "高质量"}</button>)}</fieldset>
          <div className="engine-summary"><span>{selectedEngine?.version || "preview-v3"}</span><span>{selectedEngine?.device || "CPU"}</span><strong>{performanceEstimate?.totalP50Ms && performanceEstimate.totalP95Ms ? `${formatDuration(performanceEstimate.totalP50Ms)}-${formatDuration(performanceEstimate.totalP95Ms)}` : performanceEstimate?.p50Ms && performanceEstimate.p95Ms ? `${formatDuration(performanceEstimate.p50Ms)}-${formatDuration(performanceEstimate.p95Ms)}` : formatEstimate(selectedEngine?.estimatedMs || null)}</strong></div>
          {Boolean(performanceEstimate?.queueDepth) && <div className="queue-estimate"><Clock3 size={14} /><span>{performanceEstimate?.queueDepth} 个活动任务 · 排队约 {formatDuration(performanceEstimate?.queueDelayP50Ms || 0)}-{formatDuration(performanceEstimate?.queueDelayP95Ms || 0)}</span></div>}
          <fieldset className="format-options performance-preset-options"><legend>性能预设</legend>{(["fast", "balanced", "quality"] as const).map((preset) => <button type="button" className={performancePreset === preset ? "is-active" : ""} key={preset} title={preset === "fast" ? "1K · 最多 4 张脸" : preset === "balanced" ? "2K · 最多 8 张脸" : "4K · 最多 8 张脸"} onClick={() => setPerformancePreset(preset)}>{preset === "fast" ? "快速" : preset === "balanced" ? "均衡" : "精细"}</button>)}</fieldset>
          {engineMode === "landmark_preview" && <fieldset className="target-face-fieldset"><legend>目标范围</legend>
            {candidateLoading && <p className="target-face-hint">正在定位目标人脸…</p>}
            {!candidateLoading && candidateSource && faceCandidates.length > 0 && <div className="target-face-canvas" aria-label="点击选择目标人脸">
              <img src={candidateSource.thumbnailUrl || candidateSource.mediaUrl || ""} alt={candidateSource.name} />
              {faceCandidates.map((candidate) => {
                const selected = targetFaceSelection === "all" || (Array.isArray(targetFaceSelection) && targetFaceSelection.includes(candidate.index));
                return <button type="button" key={candidate.index} className={selected ? "is-selected" : ""} style={{ left: `${candidate.box.x * 100}%`, top: `${candidate.box.y * 100}%`, width: `${candidate.box.width * 100}%`, height: `${candidate.box.height * 100}%` }} aria-label={`选择人脸 ${candidate.index + 1}`} onClick={() => {
                  setTargetFaceSelection((current) => {
                    const currentIndices = current === "all" ? faceCandidates.map((item) => item.index) : Array.isArray(current) ? current : [];
                    const next = currentIndices.includes(candidate.index) ? currentIndices.filter((index) => index !== candidate.index) : [...currentIndices, candidate.index].slice(0, 8);
                    return next.length ? next : null;
                  });
                }}><span>{candidate.index + 1}</span></button>;
              })}
            </div>}
            <div className="target-face-actions"><button type="button" className={Array.isArray(targetFaceSelection) && targetFaceSelection.length === 1 && targetFaceSelection[0] === 0 ? "is-active" : ""} disabled={!faceCandidates.length} onClick={() => setTargetFaceSelection([0])}>最大脸</button><button type="button" className={targetFaceSelection === "all" ? "is-active" : ""} disabled={!faceCandidates.length || faceCandidates.length > 8} title={faceCandidates.length > 8 ? "单张图片最多处理 8 张人脸" : undefined} onClick={() => setTargetFaceSelection("all")}>全部脸</button><small>{Array.isArray(targetFaceSelection) ? `已选 ${targetFaceSelection.length} 张` : targetFaceSelection === "all" ? `已选 ${faceCandidates.length} 张` : "请选择人脸"}</small></div>
            {candidateError && <p className="target-face-error">{candidateError}</p>}
          </fieldset>}
          {performanceEstimate?.status === "reject" && <div className="inline-error"><AlertTriangle size={15} />{performanceEstimate.recovery || performanceEstimate.errorCode}</div>}
          {highQualityEngine && !highQualityEngine.available && <div className="engine-blocked"><AlertTriangle size={14} /><span>高质量模式：等待已授权模型</span></div>}
          <label className="range-field"><span>换脸强度<b>{strength}%</b></span><input type="range" min="0" max="100" value={strength} onChange={(event) => setStrength(Number(event.target.value))} /></label>
          <label className="range-field"><span>边缘融合<b>{blend}%</b></span><input type="range" min="0" max="100" value={blend} onChange={(event) => setBlend(Number(event.target.value))} /></label>
          <fieldset className="format-options"><legend>结果格式</legend>{(["png", "jpeg", "webp"] as const).map((format) => <button type="button" className={outputFormat === format ? "is-active" : ""} key={format} onClick={() => setOutputFormat(format)}>{format.toUpperCase()}</button>)}</fieldset>
          <div className="batch-summary"><div><Images size={15} /><span>任务数量</span><strong>{selectedSources.size}</strong></div><div><ScanFace size={15} /><span>目标人脸</span><strong>{selectedFaceItem?.name || "未选择"}</strong></div></div>
          {submitError && <div className="inline-error"><AlertTriangle size={15} />{submitError}</div>}
          <Button variant="primary" loading={submitting} disabled={!canSubmit} onClick={() => void submit()}><Sparkles size={17} />生成换脸结果</Button>
        </aside>
      </div>
    </div>
  );
}

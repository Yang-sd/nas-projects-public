import { AlertTriangle, Check, CircleStop, Clock3, Download, Film, Image as ImageIcon, LoaderCircle, ScanFace, Upload } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { cancelSwapTask, getAssets, getFaces, getSwapTask, submitSwapTasks } from "../api";
import AssetUploader from "../components/AssetUploader";
import { Button, buttonClassName } from "../components/Button";
import { EmptyState, ErrorState } from "../components/Feedback";
import PageHeader from "../components/PageHeader";
import { useToast } from "../components/ToastProvider";
import type { AssetItem, FaceItem, SwapTaskItem } from "../types";

function remainingText(task: SwapTaskItem, now: number) {
  if (!task.startedAt || task.progress <= 0 || task.progress >= 100) return "正在估算";
  const elapsed = Math.max(1, (now - new Date(task.startedAt).getTime()) / 1000);
  const seconds = Math.max(1, Math.round((elapsed / task.progress) * (100 - task.progress)));
  return `预计剩余 ${seconds < 60 ? `${seconds} 秒` : `${Math.ceil(seconds / 60)} 分钟`}`;
}

export default function MediaSwapPage() {
  const { taskId } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [media, setMedia] = useState<AssetItem[]>([]);
  const [faces, setFaces] = useState<FaceItem[]>([]);
  const [selectedMedia, setSelectedMedia] = useState("");
  const [selectedFace, setSelectedFace] = useState("");
  const [task, setTask] = useState<SwapTaskItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now());

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [assets, faceResult] = await Promise.all([getAssets({ sort: "newest", limit: 30 }), getFaces({ sort: "newest" })]);
      const mediaItems = assets.items.filter((item) => item.mediaType === "video" || item.mediaType === "gif");
      setMedia(mediaItems); setFaces(faceResult.items);
      setSelectedMedia((current) => current || mediaItems[0]?.id || "");
      setSelectedFace((current) => current || faceResult.items.find((item) => item.isDefault)?.id || faceResult.items[0]?.id || "");
      setError("");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "无法加载媒体素材"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (taskId) void getSwapTask(taskId).then(setTask).catch((caught) => setError(caught instanceof Error ? caught.message : "无法加载任务")); }, [taskId]);
  useEffect(() => {
    if (!task || !["queued", "processing"].includes(task.status)) return;
    const timer = window.setInterval(() => { setNow(Date.now()); void getSwapTask(task.id).then(setTask); }, 700);
    return () => window.clearInterval(timer);
  }, [task]);

  const source = media.find((item) => item.id === selectedMedia);
  const face = faces.find((item) => item.id === selectedFace);
  const submit = async () => {
    if (!source || !face) return;
    try {
      const result = await submitSwapTasks({ sourceAssetIds: [source.id], faceProfileId: face.id, strength: 82, blend: 68, outputFormat: source.mediaType === "gif" ? "gif" : "mp4", engineMode: "preview" });
      setTask(result.tasks[0]); navigate(`/media-swap/tasks/${result.tasks[0].id}`); showToast("媒体任务已加入队列", "success");
    } catch (caught) { showToast(caught instanceof Error ? caught.message : "提交失败", "error"); }
  };
  const cancel = async () => { if (task) setTask(await cancelSwapTask(task.id)); };
  const progressLabel = useMemo(() => task ? remainingText(task, now) : "等待提交", [now, task]);

  return <div className="page-stack media-swap-page">
    <PageHeader eyebrow="FRAME PIPELINE" title="Video & GIF Face Swap" description="MP4、MOV、AVI 与 GIF 逐帧处理" />
    {error && <ErrorState message={error} onRetry={() => void load()} />}
    <div className="media-swap-grid">
      <section className="media-source-panel"><header><span>01</span><div><h2>视频或 GIF</h2><p>选择一个待处理媒体</p></div></header>{loading ? null : media.length ? <div className="media-choice-list">{media.map((item) => <button className={selectedMedia === item.id ? "is-selected" : ""} key={item.id} onClick={() => setSelectedMedia(item.id)}>{item.mediaType === "video" ? <video src={item.mediaUrl || ""} muted /> : <img src={item.thumbnailUrl || ""} alt={item.name} />}<div><strong>{item.name}</strong><small>{item.mediaType.toUpperCase()}</small></div>{selectedMedia === item.id && <Check size={15} />}</button>)}</div> : <EmptyState compact icon={Film} title="还没有视频或 GIF" />}<details className="inline-uploader"><summary><Upload size={14} />上传媒体</summary><AssetUploader purpose="source" onUploaded={() => void load()} /></details></section>
      <section className="media-face-panel"><header><span>02</span><div><h2>目标人脸</h2><p>应用到每一个媒体帧</p></div></header><div className="media-face-list">{faces.map((item) => <button className={selectedFace === item.id ? "is-selected" : ""} key={item.id} onClick={() => setSelectedFace(item.id)}><img src={item.previewUrl || ""} alt={item.name} /><strong>{item.name}</strong>{selectedFace === item.id && <Check size={14} />}</button>)}</div></section>
      <aside className="media-submit-panel"><span>03</span><h2>任务概览</h2><dl><div><dt>媒体</dt><dd>{source?.name || "未选择"}</dd></div><div><dt>格式</dt><dd>{source?.mediaType === "gif" ? "GIF" : "MP4"}</dd></div><div><dt>人脸</dt><dd>{face?.name || "未选择"}</dd></div></dl><Button variant="primary" disabled={!source || !face} onClick={() => void submit()}><ScanFace size={16} />开始逐帧换脸</Button></aside>
    </div>
    {task && <section className="media-task-panel"><header><div><span className={`task-status-badge is-${task.status}`}>{task.status === "completed" ? <Check size={14} /> : task.status === "failed" ? <AlertTriangle size={14} /> : <LoaderCircle className="spin" size={14} />}{task.status}</span><h2>{task.source.name}</h2></div>{["queued", "processing"].includes(task.status) && <Button size="compact" onClick={() => void cancel()}><CircleStop size={14} />取消</Button>}</header>{["queued", "processing"].includes(task.status) && <div className="media-progress"><Film size={30} /><strong>{task.stage === "frames" ? "逐帧处理中" : task.stage === "encoding" ? "正在合成视频" : "等待处理"}</strong><div className="task-progress"><i style={{ width: `${task.progress}%` }} /></div><span>{task.progress}% · <Clock3 size={12} />{progressLabel}</span></div>}{task.status === "completed" && task.result && <div className="media-result"><div className="checkerboard">{task.result.mimeType === "image/gif" ? <img src={task.result.mediaUrl} alt="GIF 结果" /> : <video src={task.result.mediaUrl} controls playsInline />}</div><aside><h3>处理完成</h3><p>{task.result.width} × {task.result.height}</p><a className={buttonClassName("primary")} href={task.result.mediaUrl} download><Download size={16} />下载结果</a></aside></div>}</section>}
  </div>;
}

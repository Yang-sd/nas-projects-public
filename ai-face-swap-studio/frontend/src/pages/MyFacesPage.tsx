import { Check, ChevronDown, CircleUserRound, Edit3, Search, Star, Trash2, Upload, X } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { deleteFace, getFace, getFaces, renameFace, setDefaultFace } from "../api";
import AssetUploader from "../components/AssetUploader";
import { Button, IconButton } from "../components/Button";
import { EmptyState, ErrorState, Skeleton } from "../components/Feedback";
import PageHeader from "../components/PageHeader";
import { useToast } from "../components/ToastProvider";
import type { FaceItem } from "../types";

function formatDate(value: string) { return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", year: "numeric" }).format(new Date(value)); }

function Dialog({ title, children, onClose, className = "" }: { title: string; children: ReactNode; onClose: () => void; className?: string }) {
  useEffect(() => { const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose(); document.addEventListener("keydown", onKey); return () => document.removeEventListener("keydown", onKey); }, [onClose]);
  return <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}><section className={`modal-panel ${className}`} role="dialog" aria-modal="true" aria-label={title}><header className="modal-header"><h2>{title}</h2><IconButton label="关闭" onClick={onClose}><X size={18} /></IconButton></header>{children}</section></div>;
}

export default function MyFacesPage() {
  const { resourceId } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [items, setItems] = useState<FaceItem[]>([]);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"newest" | "oldest" | "name">("newest");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [detail, setDetail] = useState<FaceItem | null>(null);
  const [renameTarget, setRenameTarget] = useState<FaceItem | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<FaceItem | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try { const result = await getFaces({ search: query, sort }); setItems(result.items); setError(""); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "无法加载人脸资料"); }
    finally { setLoading(false); }
  }, [query, sort]);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 220); return () => window.clearTimeout(timer); }, [load]);
  useEffect(() => { if (!resourceId) { setDetail(null); return; } getFace(resourceId).then(setDetail).catch((caught) => showToast(caught instanceof Error ? caught.message : "无法加载人脸资料", "error")); }, [resourceId, showToast]);

  const makeDefault = async (face: FaceItem) => {
    try { await setDefaultFace(face.id); showToast(`${face.name} 已设为默认`, "success"); void load(); setDetail((current) => current?.id === face.id ? { ...current, isDefault: true } : current); }
    catch (caught) { showToast(caught instanceof Error ? caught.message : "设置失败", "error"); }
  };
  const saveName = async () => {
    if (!renameTarget || !renameValue.trim()) return;
    try { const updated = await renameFace(renameTarget.id, renameValue.trim()); setItems((current) => current.map((item) => item.id === updated.id ? updated : item)); setDetail((current) => current?.id === updated.id ? updated : current); setRenameTarget(null); showToast("名称已更新", "success"); }
    catch (caught) { showToast(caught instanceof Error ? caught.message : "重命名失败", "error"); }
  };
  const remove = async () => {
    if (!deleteTarget) return;
    try { await deleteFace(deleteTarget.id); showToast("人脸资料已删除", "success"); setDeleteTarget(null); navigate("/my-faces"); void load(); }
    catch (caught) { showToast(caught instanceof Error ? caught.message : "删除失败", "error"); }
  };

  const defaultFace = items.find((item) => item.isDefault);
  return <div className="page-stack resource-page faces-page">
    <PageHeader eyebrow="FACE LIBRARY" title="My Faces" description={`${items.length} 个人脸资料${defaultFace ? ` · 默认：${defaultFace.name}` : ""}`} actions={<Button variant="primary" onClick={() => document.querySelector<HTMLInputElement>('.asset-uploader input')?.click()}><Upload size={16} />添加人脸</Button>} />
    <AssetUploader purpose="face_source" onUploaded={() => { showToast("人脸检测完成", "success"); void load(); }} />
    <div className="face-toolbar"><label className="search-field"><Search size={16} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索人脸名称" /></label><label className="compact-select">排序<select value={sort} onChange={(event) => setSort(event.target.value as typeof sort)}><option value="newest">最新优先</option><option value="oldest">最早优先</option><option value="name">按名称</option></select><ChevronDown size={14} /></label></div>
    {loading && <div className="face-grid">{Array.from({ length: 4 }, (_, index) => <div className="face-card" key={index}><Skeleton className="face-skeleton" /><Skeleton className="skeleton-line" /></div>)}</div>}
    {!loading && error && <ErrorState message={error} onRetry={() => void load()} />}
    {!loading && !error && items.length === 0 && <EmptyState icon={CircleUserRound} title="还没有人脸资料" description="添加一张清晰正脸照片后即可在换脸创作中复用。" />}
    {!loading && !error && items.length > 0 && <div className="face-grid">{items.map((face) => <article className={`face-card ${face.isDefault ? "is-default" : ""}`} key={face.id}><button className="face-preview" onClick={() => navigate(`/my-faces/${face.id}`)}>{face.previewUrl ? <img src={face.previewUrl} alt={face.name} /> : <CircleUserRound size={42} />}{face.isDefault && <span><Star size={12} fill="currentColor" />默认</span>}</button><div className="face-card-copy"><strong>{face.name}</strong><small><Check size={12} />检测完成 · {formatDate(face.createdAt)}</small></div><div className="face-actions"><IconButton label="重命名" onClick={() => { setRenameTarget(face); setRenameValue(face.name); }}><Edit3 size={15} /></IconButton><IconButton label="设为默认" active={face.isDefault} disabled={face.isDefault} onClick={() => void makeDefault(face)}><Star size={15} fill={face.isDefault ? "currentColor" : "none"} /></IconButton><IconButton label="删除" onClick={() => setDeleteTarget(face)}><Trash2 size={15} /></IconButton></div></article>)}</div>}
    {resourceId && detail && <Dialog title="人脸资料" onClose={() => navigate("/my-faces")} className="face-detail-modal"><div className="face-detail"><div className="face-detail-preview checkerboard">{detail.previewUrl ? <img src={detail.previewUrl} alt={detail.name} /> : <CircleUserRound size={60} />}</div><aside>{detail.isDefault && <span className="default-badge"><Star size={12} fill="currentColor" />默认人脸</span>}<h3>{detail.name}</h3><p><Check size={13} />人脸检测完成</p><dl className="detail-data"><div><dt>源图尺寸</dt><dd>{detail.width} × {detail.height}</dd></div><div><dt>添加日期</dt><dd>{formatDate(detail.createdAt)}</dd></div><div><dt>裁剪区域</dt><dd>{Math.round(detail.crop.width * 100)}% × {Math.round(detail.crop.height * 100)}%</dd></div></dl><div className="detail-actions"><Button onClick={() => { setRenameTarget(detail); setRenameValue(detail.name); }}><Edit3 size={15} />重命名</Button><Button disabled={detail.isDefault} onClick={() => void makeDefault(detail)}><Star size={15} />设为默认</Button><Button variant="danger" onClick={() => { setDeleteTarget(detail); navigate("/my-faces"); }}><Trash2 size={15} />删除</Button></div></aside></div></Dialog>}
    {renameTarget && <Dialog title="重命名人脸" onClose={() => setRenameTarget(null)} className="confirm-modal"><div className="rename-form"><label>人脸名称<input className="text-input" value={renameValue} maxLength={80} autoFocus onChange={(event) => setRenameValue(event.target.value)} onKeyDown={(event) => event.key === "Enter" && void saveName()} /></label></div><footer><Button onClick={() => setRenameTarget(null)}>取消</Button><Button variant="primary" disabled={!renameValue.trim()} onClick={() => void saveName()}>保存名称</Button></footer></Dialog>}
    {deleteTarget && <Dialog title="删除人脸资料" onClose={() => setDeleteTarget(null)} className="confirm-modal"><div className="confirm-copy"><span><Trash2 size={22} /></span><h3>确定删除 {deleteTarget.name}？</h3><p>已生成的作品不会受影响，后续创作将无法再选择此人脸。</p></div><footer><Button onClick={() => setDeleteTarget(null)}>取消</Button><Button variant="danger" onClick={() => void remove()}>确认删除</Button></footer></Dialog>}
  </div>;
}

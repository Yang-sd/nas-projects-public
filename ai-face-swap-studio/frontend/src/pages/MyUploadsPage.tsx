import {
  Check,
  ChevronDown,
  FileImage,
  Film,
  Grid2X2,
  Image as ImageIcon,
  List,
  RotateCcw,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { batchDeleteAssets, deleteAsset, getAsset, getAssets, restoreAsset } from "../api";
import AssetUploader from "../components/AssetUploader";
import { Button, IconButton } from "../components/Button";
import { EmptyState, ErrorState, Skeleton } from "../components/Feedback";
import PageHeader from "../components/PageHeader";
import { useToast } from "../components/ToastProvider";
import type { AssetCounts, AssetItem, CreationMediaType } from "../types";

type Filter = "all" | CreationMediaType | "trash";
type Sort = "newest" | "oldest" | "name" | "size";
type View = "grid" | "list";
const emptyCounts: AssetCounts = { all: 0, image: 0, video: 0, gif: 0, trash: 0 };

function formatBytes(bytes: number) {
  if (bytes < 1024 ** 2) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}

function AssetMedia({ asset, preview = false }: { asset: AssetItem; preview?: boolean }) {
  if (asset.mediaType === "video" && asset.mediaUrl) return <video src={asset.mediaUrl} controls={preview} muted={!preview} playsInline />;
  return asset.thumbnailUrl ? <img src={asset.thumbnailUrl} alt={asset.name} /> : <span className="asset-placeholder"><FileImage size={30} /></span>;
}

function Dialog({ title, children, onClose, className = "" }: { title: string; children: ReactNode; onClose: () => void; className?: string }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}><section className={`modal-panel ${className}`} role="dialog" aria-modal="true" aria-label={title}><header className="modal-header"><h2>{title}</h2><IconButton label="关闭" onClick={onClose}><X size={18} /></IconButton></header>{children}</section></div>;
}

export default function MyUploadsPage() {
  const { resourceId } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [items, setItems] = useState<AssetItem[]>([]);
  const [counts, setCounts] = useState(emptyCounts);
  const [total, setTotal] = useState(0);
  const [nextCursor, setNextCursor] = useState<number | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("newest");
  const [view, setView] = useState<View>("grid");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [detail, setDetail] = useState<AssetItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<{ ids: string[]; label: string } | null>(null);

  useEffect(() => { const timer = window.setTimeout(() => setDebouncedQuery(query), 250); return () => window.clearTimeout(timer); }, [query]);
  const load = useCallback(async (cursor = 0) => {
    cursor ? setLoadingMore(true) : setLoading(true);
    try {
      const result = await getAssets({ search: debouncedQuery, mediaType: filter === "trash" ? "all" : filter, trash: filter === "trash", sort, cursor, limit: 12 });
      setItems((current) => cursor ? [...current, ...result.items] : result.items);
      setCounts(result.counts); setTotal(result.total); setNextCursor(result.nextCursor);
      if (!cursor) setSelected(new Set());
      setError("");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "无法加载素材"); }
    finally { setLoading(false); setLoadingMore(false); }
  }, [debouncedQuery, filter, sort]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!resourceId) { setDetail(null); return; }
    getAsset(resourceId).then(setDetail).catch((caught) => showToast(caught instanceof Error ? caught.message : "无法加载素材", "error"));
  }, [resourceId, showToast]);

  const remove = async () => {
    if (!deleteTarget) return;
    try {
      if (deleteTarget.ids.length === 1) await deleteAsset(deleteTarget.ids[0]); else await batchDeleteAssets(deleteTarget.ids);
      showToast(`已移入回收站 ${deleteTarget.ids.length} 项`, "success");
      setDeleteTarget(null); setSelected(new Set()); navigate("/my-uploads"); void load();
    } catch (caught) { showToast(caught instanceof Error ? caught.message : "删除失败", "error"); }
  };
  const restore = async (asset: AssetItem) => {
    try { await restoreAsset(asset.id); showToast("素材已恢复", "success"); navigate("/my-uploads"); void load(); }
    catch (caught) { showToast(caught instanceof Error ? caught.message : "恢复失败", "error"); }
  };
  const toggle = (id: string) => setSelected((current) => { const next = new Set(current); next.has(id) ? next.delete(id) : next.add(id); return next; });
  const tabs: { value: Filter; label: string; count: number }[] = [
    { value: "all", label: "全部", count: counts.all }, { value: "image", label: "图片", count: counts.image },
    { value: "video", label: "视频", count: counts.video }, { value: "gif", label: "GIF", count: counts.gif },
    { value: "trash", label: "回收站", count: counts.trash },
  ];

  return <div className="page-stack resource-page">
    <PageHeader eyebrow="SOURCE LIBRARY" title="My Uploads" description={`${counts.all} 个可用素材 · ${formatBytes(items.reduce((sum, item) => sum + item.sizeBytes, 0))} 当前显示`} actions={<Button variant="primary" onClick={() => document.querySelector<HTMLInputElement>('.asset-uploader input')?.click()}><Upload size={16} />上传素材</Button>} />
    <AssetUploader purpose="source" onUploaded={() => { showToast("素材上传完成", "success"); void load(); }} />
    <section className="resource-controls">
      <div className="creation-tabs">{tabs.map((tab) => <button className={filter === tab.value ? "is-active" : ""} key={tab.value} onClick={() => setFilter(tab.value)}>{tab.label}<span>{tab.count}</span></button>)}</div>
      <div className="creation-toolbar"><label className="search-field"><Search size={16} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索文件名" /></label><label className="compact-select">排序<select value={sort} onChange={(event) => setSort(event.target.value as Sort)}><option value="newest">最新优先</option><option value="oldest">最早优先</option><option value="name">按名称</option><option value="size">按大小</option></select><ChevronDown size={14} /></label><div className="segmented-control"><IconButton label="网格视图" active={view === "grid"} onClick={() => setView("grid")}><Grid2X2 size={16} /></IconButton><IconButton label="列表视图" active={view === "list"} onClick={() => setView("list")}><List size={16} /></IconButton></div></div>
    </section>
    {loading && <div className="asset-grid">{Array.from({ length: 4 }, (_, index) => <div className="asset-card" key={index}><Skeleton className="asset-card-skeleton" /></div>)}</div>}
    {!loading && error && <ErrorState message={error} onRetry={() => void load()} />}
    {!loading && !error && items.length === 0 && <EmptyState icon={filter === "trash" ? Trash2 : ImageIcon} title={filter === "trash" ? "回收站为空" : "没有匹配的素材"} description={filter === "trash" ? "删除的源素材会暂存在这里。" : "上传图片、GIF 或视频后即可用于换脸创作。"} />}
    {!loading && !error && items.length > 0 && view === "grid" && <div className="asset-grid">{items.map((asset) => <article className={`asset-card ${selected.has(asset.id) ? "is-selected" : ""}`} key={asset.id}><button className="asset-preview" onClick={() => navigate(`/my-uploads/${asset.id}`)}><AssetMedia asset={asset} /><span>{asset.mediaType === "video" ? <Film size={13} /> : <ImageIcon size={13} />}{asset.mediaType.toUpperCase()}</span></button><button className={`card-select ${selected.has(asset.id) ? "is-selected" : ""}`} onClick={() => toggle(asset.id)}>{selected.has(asset.id) && <Check size={14} />}</button><div className="asset-card-copy"><strong>{asset.name}</strong><small>{formatBytes(asset.sizeBytes)} · {formatDate(asset.createdAt)}</small></div>{filter === "trash" ? <IconButton label="恢复" onClick={() => void restore(asset)}><RotateCcw size={16} /></IconButton> : <IconButton label="删除" onClick={() => setDeleteTarget({ ids: [asset.id], label: asset.name })}><Trash2 size={16} /></IconButton>}</article>)}</div>}
    {!loading && !error && items.length > 0 && view === "list" && <div className="asset-list">{items.map((asset) => <article className={selected.has(asset.id) ? "is-selected" : ""} key={asset.id}><button className={`selection-box ${selected.has(asset.id) ? "is-selected" : ""}`} onClick={() => toggle(asset.id)}>{selected.has(asset.id) && <Check size={13} />}</button><button className="asset-list-preview" onClick={() => navigate(`/my-uploads/${asset.id}`)}><AssetMedia asset={asset} /></button><button className="asset-list-name" onClick={() => navigate(`/my-uploads/${asset.id}`)}><strong>{asset.name}</strong><small>{asset.mimeType}</small></button><span>{asset.width ? `${asset.width} × ${asset.height}` : "—"}</span><span>{formatBytes(asset.sizeBytes)}</span><span>{formatDate(asset.createdAt)}</span>{filter === "trash" ? <IconButton label="恢复" onClick={() => void restore(asset)}><RotateCcw size={16} /></IconButton> : <IconButton label="删除" onClick={() => setDeleteTarget({ ids: [asset.id], label: asset.name })}><Trash2 size={16} /></IconButton>}</article>)}</div>}
    {nextCursor !== null && <div className="load-more"><Button loading={loadingMore} onClick={() => void load(nextCursor)}>加载更多</Button></div>}
    {selected.size > 0 && filter !== "trash" && <div className="batch-bar"><strong>已选择 {selected.size} 项</strong><span /><Button size="compact" variant="danger" onClick={() => setDeleteTarget({ ids: Array.from(selected), label: `${selected.size} 项素材` })}><Trash2 size={15} />移到回收站</Button><IconButton label="取消选择" onClick={() => setSelected(new Set())}><X size={16} /></IconButton></div>}
    {resourceId && detail && <Dialog title="素材预览" onClose={() => navigate("/my-uploads")} className="asset-detail-modal"><div className="asset-detail-layout"><div className="asset-detail-media checkerboard"><AssetMedia asset={detail} preview /></div><aside><span className="eyebrow">{detail.mediaType.toUpperCase()}</span><h3>{detail.name}</h3><dl className="detail-data"><div><dt>尺寸</dt><dd>{detail.width ? `${detail.width} × ${detail.height}` : "未知"}</dd></div><div><dt>文件大小</dt><dd>{formatBytes(detail.sizeBytes)}</dd></div><div><dt>格式</dt><dd>{detail.mimeType}</dd></div><div><dt>上传时间</dt><dd>{formatDate(detail.createdAt)}</dd></div></dl>{detail.deletedAt ? <Button onClick={() => void restore(detail)}><RotateCcw size={16} />恢复素材</Button> : <Button variant="danger" onClick={() => { setDeleteTarget({ ids: [detail.id], label: detail.name }); navigate("/my-uploads"); }}><Trash2 size={16} />移到回收站</Button>}</aside></div></Dialog>}
    {deleteTarget && <Dialog title="移到回收站" onClose={() => setDeleteTarget(null)} className="confirm-modal"><div className="confirm-copy"><span><Trash2 size={22} /></span><h3>确定移除{deleteTarget.label}？</h3><p>素材可以从回收站恢复，不会立即删除磁盘文件。</p></div><footer><Button onClick={() => setDeleteTarget(null)}>取消</Button><Button variant="danger" onClick={() => void remove()}>确认移除</Button></footer></Dialog>}
  </div>;
}

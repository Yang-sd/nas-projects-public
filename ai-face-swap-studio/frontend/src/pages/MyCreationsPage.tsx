import {
  Check,
  ChevronDown,
  Clock3,
  Download,
  ExternalLink,
  FileJson,
  Film,
  Grid2X2,
  Heart,
  Image as ImageIcon,
  Images,
  List,
  MoreHorizontal,
  Search,
  Share2,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import {
  batchDeleteCreations,
  createCreationShare,
  deleteCreation,
  exportCreations,
  getCreation,
  getCreations,
  revokeCreationShare,
  setCreationFavorite,
} from "../api";
import { Button, IconButton, buttonClassName } from "../components/Button";
import { EmptyState, ErrorState, Skeleton } from "../components/Feedback";
import PageHeader from "../components/PageHeader";
import { useToast } from "../components/ToastProvider";
import type { CreationCounts, CreationItem, CreationMediaType } from "../types";

type MediaFilter = "all" | CreationMediaType;
type SortMode = "newest" | "oldest" | "name";
type ViewMode = "grid" | "timeline";

const emptyCounts: CreationCounts = { all: 0, image: 0, video: 0, gif: 0, favorites: 0 };
const mediaLabels: Record<CreationMediaType, string> = { image: "图片", video: "视频", gif: "GIF" };

function formatDate(value: string, full = false) {
  const date = new Date(value);
  return new Intl.DateTimeFormat("zh-CN", full
    ? { year: "numeric", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit" }
    : { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}

function formatBytes(bytes: number) {
  if (bytes < 1024 ** 2) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}

function Highlight({ text, query }: { text: string; query: string }) {
  const normalized = query.trim();
  if (!normalized) return text;
  const index = text.toLocaleLowerCase().indexOf(normalized.toLocaleLowerCase());
  if (index < 0) return text;
  return <>{text.slice(0, index)}<mark>{text.slice(index, index + normalized.length)}</mark>{text.slice(index + normalized.length)}</>;
}

function MediaPreview({ item, className = "" }: { item: CreationItem; className?: string }) {
  if (item.mediaType === "video" && item.mediaUrl) {
    return <video className={className} src={item.mediaUrl} muted playsInline preload="metadata" />;
  }
  return item.thumbnailUrl
    ? <img className={className} src={item.thumbnailUrl} alt={item.name} />
    : <span className={`creation-media-placeholder ${className}`}><ImageIcon size={34} /></span>;
}

function FullMedia({ item }: { item: CreationItem }) {
  if (item.mediaType === "video" && item.mimeType.startsWith("video/") && item.mediaUrl) {
    return <video src={item.mediaUrl} poster={item.thumbnailUrl || undefined} controls playsInline />;
  }
  return <MediaPreview item={item} />;
}

function CreationSkeletons() {
  return (
    <div className="creation-grid" aria-label="正在加载作品" aria-busy="true">
      {Array.from({ length: 8 }, (_, index) => (
        <div className="creation-card creation-card-skeleton" key={index}>
          <Skeleton className="creation-preview-skeleton" />
          <div className="creation-card-copy"><Skeleton className="skeleton-line wide" /><Skeleton className="skeleton-line" /></div>
        </div>
      ))}
    </div>
  );
}

interface CreationCardProps {
  item: CreationItem;
  query: string;
  selected: boolean;
  menuOpen: boolean;
  onOpen: () => void;
  onSelect: () => void;
  onMenu: () => void;
  onFavorite: () => void;
  onDelete: () => void;
  onExport: () => void;
}

function CreationCard({ item, query, selected, menuOpen, onOpen, onSelect, onMenu, onFavorite, onDelete, onExport }: CreationCardProps) {
  return (
    <article className={`creation-card ${selected ? "is-selected" : ""}`}>
      <button className="creation-preview" onClick={onOpen} aria-label={`打开 ${item.name}`}>
        <MediaPreview item={item} />
        <span className="media-kind"><Film size={12} />{mediaLabels[item.mediaType]}</span>
      </button>
      <button
        className={`card-select ${selected ? "is-selected" : ""}`}
        onClick={onSelect}
        aria-label={selected ? "取消选择" : "选择作品"}
        aria-pressed={selected}
      >
        {selected && <Check size={14} />}
      </button>
      <IconButton className="card-favorite" size="small" label={item.favorite ? "取消收藏" : "收藏"} active={item.favorite} onClick={onFavorite}>
        <Heart size={15} fill={item.favorite ? "currentColor" : "none"} />
      </IconButton>
      <div className="creation-card-copy">
        <button className="creation-title" onClick={onOpen}><Highlight text={item.name} query={query} /></button>
        <div className="creation-meta"><span>{formatDate(item.createdAt)}</span><span>{item.width} × {item.height}</span></div>
      </div>
      <div className="card-menu-wrap">
        <IconButton size="small" label="更多操作" active={menuOpen} onClick={onMenu}><MoreHorizontal size={16} /></IconButton>
        {menuOpen && (
          <div className="context-menu">
            <button onClick={onOpen}><ExternalLink size={14} />查看详情</button>
            <button onClick={onExport}><Download size={14} />导出信息</button>
            <a href={item.mediaUrl || "#"} download><ImageIcon size={14} />下载文件</a>
            <button className="danger" onClick={onDelete}><Trash2 size={14} />删除</button>
          </div>
        )}
      </div>
    </article>
  );
}

function Dialog({ title, children, onClose, className = "" }: { title: string; children: ReactNode; onClose: () => void; className?: string }) {
  useEffect(() => {
    const previous = document.body.style.overflow;
    const onKeyDown = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    document.body.style.overflow = "hidden";
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previous;
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [onClose]);

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className={`modal-panel ${className}`} role="dialog" aria-modal="true" aria-label={title}>
        <header className="modal-header"><h2>{title}</h2><IconButton label="关闭" onClick={onClose}><X size={18} /></IconButton></header>
        {children}
      </section>
    </div>
  );
}

function CreationDetail({ item, loading, error, onClose, onFavorite, onDelete, onShare, onRevokeShare }: {
  item: CreationItem | null;
  loading: boolean;
  error: string;
  onClose: () => void;
  onFavorite: () => void;
  onDelete: () => void;
  onShare: () => void;
  onRevokeShare: () => void;
}) {
  const { showToast } = useToast();
  const shareUrl = item?.shareToken ? `${window.location.origin}/shared/${item.shareToken}` : "";
  const copyShare = async () => {
    await navigator.clipboard.writeText(shareUrl);
    showToast("分享链接已复制", "success");
  };

  return (
    <Dialog title="作品详情" onClose={onClose} className="creation-detail-modal">
      {loading && <div className="detail-loading"><Skeleton className="detail-preview-skeleton" /><Skeleton className="skeleton-line wide" /></div>}
      {error && <ErrorState message={error} />}
      {item && (
        <div className="creation-detail-layout">
          <div className="detail-media checkerboard"><FullMedia item={item} /></div>
          <aside className="detail-inspector">
            <div className="detail-heading"><span className="media-kind static">{mediaLabels[item.mediaType]}</span><h3>{item.name}</h3><p>{formatDate(item.createdAt, true)}</p></div>
            <dl className="detail-data">
              <div><dt>尺寸</dt><dd>{item.width} × {item.height}</dd></div>
              <div><dt>文件大小</dt><dd>{formatBytes(item.sizeBytes)}</dd></div>
              <div><dt>使用人脸</dt><dd>{item.faceName}</dd></div>
              <div><dt>格式</dt><dd>{item.mimeType}</dd></div>
            </dl>
            {item.shareEnabled && shareUrl && (
              <div className="share-box"><span>只读分享已开启</span><div><input value={shareUrl} readOnly aria-label="分享链接" /><Button size="compact" onClick={copyShare}>复制</Button></div></div>
            )}
            <div className="detail-actions">
              <Button onClick={onFavorite}><Heart size={16} fill={item.favorite ? "currentColor" : "none"} />{item.favorite ? "已收藏" : "收藏"}</Button>
              {item.shareEnabled ? <Button onClick={onRevokeShare}><X size={16} />关闭分享</Button> : <Button onClick={onShare}><Share2 size={16} />创建分享</Button>}
              <a className={buttonClassName("primary")} href={item.mediaUrl || "#"} download><Download size={16} />下载作品</a>
              <Button variant="danger" onClick={onDelete}><Trash2 size={16} />删除</Button>
            </div>
          </aside>
        </div>
      )}
    </Dialog>
  );
}

export default function MyCreationsPage() {
  const { resourceId } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [items, setItems] = useState<CreationItem[]>([]);
  const [counts, setCounts] = useState(emptyCounts);
  const [total, setTotal] = useState(0);
  const [nextCursor, setNextCursor] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [mediaFilter, setMediaFilter] = useState<MediaFilter>("all");
  const [favoriteOnly, setFavoriteOnly] = useState(false);
  const [sort, setSort] = useState<SortMode>("newest");
  const [view, setView] = useState<ViewMode>("grid");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [menuOpen, setMenuOpen] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<{ ids: string[]; label: string } | null>(null);
  const [detail, setDetail] = useState<CreationItem | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query), 260);
    return () => window.clearTimeout(timer);
  }, [query]);

  const load = useCallback(async (cursor = 0) => {
    cursor ? setLoadingMore(true) : setLoading(true);
    if (!cursor) setError("");
    try {
      const result = await getCreations({ search: debouncedQuery, mediaType: mediaFilter, favorite: favoriteOnly, sort, cursor, limit: 8 });
      setItems((current) => cursor ? [...current, ...result.items] : result.items);
      setCounts(result.counts);
      setTotal(result.total);
      setNextCursor(result.nextCursor);
      if (!cursor) setSelected(new Set());
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "无法加载作品");
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }, [debouncedQuery, favoriteOnly, mediaFilter, sort]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!menuOpen) return;
    const close = () => setMenuOpen(null);
    window.addEventListener("pointerdown", close);
    return () => window.removeEventListener("pointerdown", close);
  }, [menuOpen]);

  useEffect(() => {
    if (!resourceId) {
      setDetail(null);
      return;
    }
    setDetailLoading(true);
    setDetailError("");
    getCreation(resourceId)
      .then(setDetail)
      .catch((caught) => setDetailError(caught instanceof Error ? caught.message : "无法加载作品详情"))
      .finally(() => setDetailLoading(false));
  }, [resourceId]);

  const updateItem = (id: string, change: Partial<CreationItem>) => {
    setItems((current) => current.map((item) => item.id === id ? { ...item, ...change } : item));
    setDetail((current) => current?.id === id ? { ...current, ...change } : current);
  };

  const toggleFavorite = async (item: CreationItem) => {
    const favorite = !item.favorite;
    updateItem(item.id, { favorite });
    try {
      await setCreationFavorite(item.id, favorite);
      setCounts((current) => ({ ...current, favorites: current.favorites + (favorite ? 1 : -1) }));
      showToast(favorite ? "已加入收藏" : "已取消收藏", "success");
      if (favoriteOnly && !favorite) setItems((current) => current.filter((value) => value.id !== item.id));
    } catch (caught) {
      updateItem(item.id, { favorite: !favorite });
      showToast(caught instanceof Error ? caught.message : "收藏操作失败", "error");
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      if (deleteTarget.ids.length === 1) await deleteCreation(deleteTarget.ids[0]);
      else await batchDeleteCreations(deleteTarget.ids);
      const deleted = new Set(deleteTarget.ids);
      setItems((current) => current.filter((item) => !deleted.has(item.id)));
      setSelected(new Set());
      setTotal((value) => Math.max(0, value - deleted.size));
      setCounts((current) => ({ ...current, all: Math.max(0, current.all - deleted.size) }));
      if (resourceId && deleted.has(resourceId)) navigate("/my-creations");
      setDeleteTarget(null);
      showToast(`已删除 ${deleted.size} 项作品`, "success");
      void load();
    } catch (caught) {
      showToast(caught instanceof Error ? caught.message : "删除失败", "error");
    }
  };

  const share = async (item: CreationItem) => {
    try {
      const result = await createCreationShare(item.id);
      updateItem(item.id, { shareEnabled: true, shareToken: result.token });
      showToast("只读分享链接已创建", "success");
    } catch (caught) {
      showToast(caught instanceof Error ? caught.message : "创建分享失败", "error");
    }
  };

  const revokeShare = async (item: CreationItem) => {
    try {
      await revokeCreationShare(item.id);
      updateItem(item.id, { shareEnabled: false });
      showToast("分享已关闭", "success");
    } catch (caught) {
      showToast(caught instanceof Error ? caught.message : "关闭分享失败", "error");
    }
  };

  const runExport = async (format: "json" | "csv", ids = Array.from(selected)) => {
    try {
      await exportCreations(format, ids);
      showToast(`已导出 ${ids.length || total} 项作品信息`, "success");
    } catch (caught) {
      showToast(caught instanceof Error ? caught.message : "导出失败", "error");
    }
  };

  const toggleSelected = (id: string) => setSelected((current) => {
    const next = new Set(current);
    next.has(id) ? next.delete(id) : next.add(id);
    return next;
  });
  const allVisibleSelected = items.length > 0 && items.every((item) => selected.has(item.id));
  const toggleAll = () => setSelected(allVisibleSelected ? new Set() : new Set(items.map((item) => item.id)));

  const timelineGroups = useMemo(() => {
    const groups = new Map<string, CreationItem[]>();
    items.forEach((item) => {
      const key = new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long", day: "numeric" }).format(new Date(item.createdAt));
      groups.set(key, [...(groups.get(key) || []), item]);
    });
    return Array.from(groups.entries());
  }, [items]);

  const renderCard = (item: CreationItem) => (
    <CreationCard
      key={item.id}
      item={item}
      query={debouncedQuery}
      selected={selected.has(item.id)}
      menuOpen={menuOpen === item.id}
      onOpen={() => navigate(`/my-creations/${item.id}`)}
      onSelect={() => toggleSelected(item.id)}
      onMenu={() => setMenuOpen((current) => current === item.id ? null : item.id)}
      onFavorite={() => void toggleFavorite(item)}
      onDelete={() => setDeleteTarget({ ids: [item.id], label: item.name })}
      onExport={() => void runExport("json", [item.id])}
    />
  );

  const tabs: { value: MediaFilter; label: string; count: number }[] = [
    { value: "all", label: "全部", count: counts.all },
    { value: "image", label: "图片", count: counts.image },
    { value: "video", label: "视频", count: counts.video },
    { value: "gif", label: "GIF", count: counts.gif },
  ];

  return (
    <div className="page-stack creations-page">
      <PageHeader
        eyebrow="OUTPUT LIBRARY"
        title="My Creations"
        description={`${counts.all} 项创作 · ${counts.favorites} 项收藏`}
        actions={<Link className={buttonClassName("primary")} to="/face-swap"><Sparkles size={17} />新建创作</Link>}
      />

      <section className="creation-controls" aria-label="作品筛选">
        <div className="creation-tabs" role="tablist">
          {tabs.map((tab) => <button role="tab" aria-selected={mediaFilter === tab.value} className={mediaFilter === tab.value ? "is-active" : ""} key={tab.value} onClick={() => setMediaFilter(tab.value)}>{tab.label}<span>{tab.count}</span></button>)}
        </div>
        <div className="creation-toolbar">
          <label className="search-field"><Search size={16} /><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索作品名称" /></label>
          <button className={`favorite-filter ${favoriteOnly ? "is-active" : ""}`} onClick={() => setFavoriteOnly((value) => !value)} aria-pressed={favoriteOnly}><Heart size={15} fill={favoriteOnly ? "currentColor" : "none"} />收藏<span>{counts.favorites}</span></button>
          <label className="compact-select">排序<select value={sort} onChange={(event) => setSort(event.target.value as SortMode)}><option value="newest">最新优先</option><option value="oldest">最早优先</option><option value="name">按名称</option></select><ChevronDown size={14} /></label>
          <div className="segmented-control" aria-label="视图方式"><IconButton label="网格视图" active={view === "grid"} onClick={() => setView("grid")}><Grid2X2 size={16} /></IconButton><IconButton label="时间线视图" active={view === "timeline"} onClick={() => setView("timeline")}><List size={17} /></IconButton></div>
        </div>
      </section>

      {!loading && items.length > 0 && (
        <div className="selection-row"><button onClick={toggleAll}><span className={`selection-box ${allVisibleSelected ? "is-selected" : ""}`}>{allVisibleSelected && <Check size={13} />}</span>{allVisibleSelected ? "取消全选" : "选择当前页"}</button><span>显示 {items.length} / {total} 项</span></div>
      )}
      {loading && <CreationSkeletons />}
      {!loading && error && <ErrorState message={error} onRetry={() => void load()} />}
      {!loading && !error && items.length === 0 && (
        <EmptyState icon={debouncedQuery || favoriteOnly || mediaFilter !== "all" ? Search : Images} title={debouncedQuery || favoriteOnly || mediaFilter !== "all" ? "没有匹配的作品" : "还没有创作结果"} description={debouncedQuery || favoriteOnly || mediaFilter !== "all" ? "调整关键词或筛选条件后再试。" : "完成第一次换脸后，结果会自动出现在这里。"} action={debouncedQuery || favoriteOnly || mediaFilter !== "all" ? <Button onClick={() => { setQuery(""); setFavoriteOnly(false); setMediaFilter("all"); }}>清除筛选</Button> : <Link className={buttonClassName("primary")} to="/face-swap">开始第一项创作</Link>} />
      )}
      {!loading && !error && items.length > 0 && view === "grid" && <div className="creation-grid">{items.map(renderCard)}</div>}
      {!loading && !error && items.length > 0 && view === "timeline" && (
        <div className="creation-timeline">
          {timelineGroups.map(([date, group]) => <section key={date}><header><Clock3 size={15} /><strong>{date}</strong><span>{group.length} 项</span></header><div className="creation-grid">{group.map(renderCard)}</div></section>)}
        </div>
      )}
      {nextCursor !== null && !loading && <div className="load-more"><Button loading={loadingMore} onClick={() => void load(nextCursor)}>加载更多</Button></div>}

      {selected.size > 0 && (
        <div className="batch-bar" role="toolbar" aria-label="批量操作"><strong>已选择 {selected.size} 项</strong><span /><Button size="compact" onClick={() => void runExport("json")}><FileJson size={15} />JSON</Button><Button size="compact" onClick={() => void runExport("csv")}><Download size={15} />CSV</Button><Button size="compact" variant="danger" onClick={() => setDeleteTarget({ ids: Array.from(selected), label: `${selected.size} 项作品` })}><Trash2 size={15} />删除</Button><IconButton size="small" label="取消选择" onClick={() => setSelected(new Set())}><X size={16} /></IconButton></div>
      )}

      {deleteTarget && (
        <Dialog title="删除作品" onClose={() => setDeleteTarget(null)} className="confirm-modal"><div className="confirm-copy"><span><Trash2 size={22} /></span><h3>确定删除{deleteTarget.label}？</h3><p>作品会从列表中移除。原始上传素材和人脸资料不会受影响。</p></div><footer><Button onClick={() => setDeleteTarget(null)}>取消</Button><Button variant="danger" onClick={() => void confirmDelete()}>确认删除</Button></footer></Dialog>
      )}
      {resourceId && (
        <CreationDetail item={detail} loading={detailLoading} error={detailError} onClose={() => navigate("/my-creations")} onFavorite={() => detail && void toggleFavorite(detail)} onDelete={() => { if (detail) setDeleteTarget({ ids: [detail.id], label: detail.name }); navigate("/my-creations"); }} onShare={() => detail && void share(detail)} onRevokeShare={() => detail && void revokeShare(detail)} />
      )}
    </div>
  );
}

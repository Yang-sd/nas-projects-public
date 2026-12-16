import { Download, LockKeyhole, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import { getSharedCreation } from "../api";
import { buttonClassName } from "../components/Button";
import { ErrorState, Skeleton } from "../components/Feedback";
import type { CreationItem } from "../types";

export default function SharedCreationPage() {
  const { token = "" } = useParams();
  const [item, setItem] = useState<CreationItem | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    getSharedCreation(token).then(setItem).catch((caught) => setError(caught instanceof Error ? caught.message : "分享链接不可用"));
  }, [token]);

  return (
    <main className="shared-page">
      <header className="shared-header"><span className="brand-mark"><Sparkles size={18} /></span><div><strong>AI Face Swap Studio</strong><small><LockKeyhole size={11} />只读分享</small></div></header>
      {error && <ErrorState message={error} />}
      {!error && !item && <div className="shared-loading"><Skeleton className="detail-preview-skeleton" /><Skeleton className="skeleton-line" /></div>}
      {item && <div className="shared-layout"><div className="shared-preview checkerboard">{item.mediaType === "video" && item.mimeType.startsWith("video/") ? <video src={item.mediaUrl || ""} poster={item.thumbnailUrl || undefined} controls playsInline /> : <img src={item.mediaUrl || item.thumbnailUrl || ""} alt={item.name} />}</div><aside><span className="eyebrow">SHARED CREATION</span><h1>{item.name}</h1><p>{item.width} × {item.height} · {item.mimeType}</p><a className={buttonClassName("primary")} href={item.mediaUrl || "#"} download><Download size={16} />下载作品</a></aside></div>}
    </main>
  );
}

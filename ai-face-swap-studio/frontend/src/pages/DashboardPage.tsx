import { ArrowRight, ContactRound, Images, ScanFace, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { getDashboard } from "../api";
import { buttonClassName } from "../components/Button";
import { EmptyState, ErrorState, Skeleton } from "../components/Feedback";
import PageHeader from "../components/PageHeader";
import type { DashboardSummary } from "../types";

const emptySummary: DashboardSummary = { faces: 0, uploads: 0, creations: 0, activeTasks: 0 };

export default function DashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary>(emptySummary);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadDashboard = useCallback(() => {
    setLoading(true);
    setError("");
    getDashboard()
      .then(setSummary)
      .catch((reason: Error) => setError(reason.message || "无法读取工作区摘要"))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const metrics = [
    { label: "Faces", value: summary.faces, icon: ContactRound },
    { label: "Uploads", value: summary.uploads, icon: Images },
    { label: "Creations", value: summary.creations, icon: Sparkles },
    { label: "Active tasks", value: summary.activeTasks, icon: ScanFace },
  ];

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="LOCAL CREATIVE WORKSPACE"
        title="AI Face Swap Studio"
        description={error ? "API 暂时不可用" : "本地工作区已就绪"}
        actions={<Link className={buttonClassName("primary")} to="/face-swap"><ScanFace size={17} />开始换脸</Link>}
      />

      {error && <ErrorState message={error} onRetry={loadDashboard} />}

      <section className="metric-grid" aria-label="资源摘要" aria-busy={loading}>
        {metrics.map(({ label, value, icon: Icon }) => (
          <article className="metric-card" key={label}>
            <span className="metric-icon"><Icon size={18} /></span>
            <span>{label}</span>
            <strong>{loading ? <Skeleton className="metric-skeleton" /> : value}</strong>
          </article>
        ))}
      </section>

      <section className="dashboard-grid">
        <div className="workflow-section">
          <div className="section-heading"><div><span className="eyebrow">GET STARTED</span><h2>创建准备</h2></div><span className="section-count">0 / 3</span></div>
          <Link className="workflow-row" to="/my-faces"><span><ContactRound size={19} /></span><div><strong>添加目标人脸</strong><small>My Faces</small></div><ArrowRight size={17} /></Link>
          <Link className="workflow-row" to="/my-uploads"><span><Images size={19} /></span><div><strong>上传源图片</strong><small>My Uploads</small></div><ArrowRight size={17} /></Link>
          <Link className="workflow-row" to="/face-swap"><span><ScanFace size={19} /></span><div><strong>创建换脸任务</strong><small>Face Swap</small></div><ArrowRight size={17} /></Link>
        </div>

        <div className="recent-section">
          <div className="section-heading"><div><span className="eyebrow">RECENT</span><h2>最近任务</h2></div></div>
          <EmptyState
            compact
            icon={Sparkles}
            title="暂无创作记录"
            action={<Link className="state-link" to="/face-swap">开始第一项创作</Link>}
          />
        </div>
      </section>
    </div>
  );
}


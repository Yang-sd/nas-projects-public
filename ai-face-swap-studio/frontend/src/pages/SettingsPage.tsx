import { Database, Download, Gauge, HardDrive, Image as ImageIcon, Languages, Save, SlidersHorizontal, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, NavLink, useParams } from "react-router-dom";

import { cleanupWorkspace, exportWorkspace, getBenchmarks, getPreferences, getResources, getSystemStatus, updatePreferences } from "../api";
import { Button } from "../components/Button";
import { EmptyState, ErrorState, LoadingState } from "../components/Feedback";
import { Field, SelectInput, TextInput } from "../components/FormControls";
import PageHeader from "../components/PageHeader";
import { useToast } from "../components/ToastProvider";
import type { BenchmarkSummary, SystemStatus } from "../types";

const sections = [
  { id: "output", label: "Output" },
  { id: "storage", label: "Storage" },
  { id: "performance", label: "Performance" },
  { id: "data", label: "Data" },
  { id: "appearance", label: "Appearance" },
];

interface OutputSettings {
  format: string;
  quality: string;
  pattern: string;
}

const defaultOutput: OutputSettings = { format: "jpeg", quality: "92", pattern: "{source}-swap-{date}" };

function formatDuration(milliseconds: number) {
  return milliseconds < 1000 ? `${Math.round(milliseconds)} ms` : `${(milliseconds / 1000).toFixed(2)} s`;
}

function formatBytes(bytes: number) {
  return bytes ? `${(bytes / 1024 ** 2).toFixed(0)} MB` : "-";
}

function loadOutputSettings(): OutputSettings {
  try {
    const value = JSON.parse(localStorage.getItem("face-studio-output-settings") || "null");
    return value && typeof value === "object" ? { ...defaultOutput, ...value } : defaultOutput;
  } catch {
    return defaultOutput;
  }
}

export default function SettingsPage() {
  const { section = "output" } = useParams();
  const { showToast } = useToast();
  const [system, setSystem] = useState<SystemStatus | null>(null);
  const [storageLoading, setStorageLoading] = useState(false);
  const [storageError, setStorageError] = useState("");
  const [output, setOutput] = useState<OutputSettings>(loadOutputSettings);
  const [preferences, setPreferences] = useState<{ theme: "light" | "dark" | "system"; language: "zh-CN" | "en"; watermarkEnabled: boolean }>({ theme: "system", language: "zh-CN", watermarkEnabled: false });
  const [resources, setResources] = useState<{ cpuPercent: number; memoryPercent: number; diskPercent: number; queueDepth: number } | null>(null);
  const [benchmarks, setBenchmarks] = useState<BenchmarkSummary[]>([]);
  const [benchmarkLoading, setBenchmarkLoading] = useState(false);
  const [benchmarkError, setBenchmarkError] = useState("");
  const [engineFilter, setEngineFilter] = useState("");
  const [deviceFilter, setDeviceFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [difficultyFilter, setDifficultyFilter] = useState("");

  const benchmarkOptions = useMemo(() => ({
    engines: [...new Set(benchmarks.map((item) => item.engineVersion))].sort(),
    devices: [...new Set(benchmarks.map((item) => item.device).filter(Boolean))].sort(),
    difficulties: [...new Set(benchmarks.flatMap((item) => item.difficultyTags))].sort(),
  }), [benchmarks]);
  const filteredBenchmarks = useMemo(() => benchmarks.filter((item) => (
    (!engineFilter || item.engineVersion === engineFilter)
    && (!deviceFilter || item.device === deviceFilter)
    && (!statusFilter || item.gateStatus === statusFilter)
    && (!difficultyFilter || item.difficultyTags.includes(difficultyFilter))
  )), [benchmarks, deviceFilter, difficultyFilter, engineFilter, statusFilter]);
  const selectedBenchmark = filteredBenchmarks[0] || null;
  const trend = filteredBenchmarks.slice(0, 12).reverse();
  const trendMaximum = Math.max(1, ...trend.map((item) => item.p95Ms));
  const stages = Object.entries(selectedBenchmark?.stageP95Ms || {})
    .sort((left, right) => right[1] - left[1])
    .slice(0, 8);
  const stageMaximum = Math.max(1, ...stages.map(([, value]) => value));
  const failures = Object.entries(filteredBenchmarks.reduce<Record<string, number>>((result, item) => {
    Object.entries(item.failureCodes).forEach(([code, count]) => { result[code] = (result[code] || 0) + count; });
    return result;
  }, {})).sort((left, right) => right[1] - left[1]);

  const loadStorage = useCallback(() => {
    setStorageLoading(true);
    setStorageError("");
    getSystemStatus()
      .then(setSystem)
      .catch((reason: Error) => setStorageError(reason.message || "无法读取存储状态"))
      .finally(() => setStorageLoading(false));
  }, []);
  const loadBenchmarks = useCallback(() => {
    setBenchmarkLoading(true);
    setBenchmarkError("");
    getBenchmarks()
      .then((value) => setBenchmarks(value.items))
      .catch((reason: Error) => setBenchmarkError(reason.message || "无法读取性能报告"))
      .finally(() => setBenchmarkLoading(false));
  }, []);

  useEffect(() => {
    if (section === "storage") loadStorage();
    if (section === "performance") loadBenchmarks();
  }, [loadBenchmarks, loadStorage, section]);
  useEffect(() => { if (section === "appearance") void getPreferences().then(setPreferences); if (section === "storage") void getResources().then(setResources); }, [section]);

  if (!sections.some((item) => item.id === section)) {
    return <Navigate to="/settings/output" replace />;
  }

  function saveOutput() {
    localStorage.setItem("face-studio-output-settings", JSON.stringify(output));
    showToast("输出设置已保存", "success");
  }
  async function savePreferences() { await updatePreferences(preferences); if (preferences.theme !== "system") document.documentElement.dataset.theme = preferences.theme; showToast("偏好设置已保存", "success"); }

  return (
    <div className="page-stack settings-page">
      <PageHeader eyebrow="WORKSPACE" title="Settings" description="本地工作区设置" />
      <nav className="settings-tabs" aria-label="设置分类">
        {sections.map((item) => <NavLink key={item.id} to={`/settings/${item.id}`}>{item.label}</NavLink>)}
      </nav>

      {section === "output" && (
        <section className="settings-form">
          <div className="settings-section-title"><SlidersHorizontal size={19} /><div><h2>输出设置</h2><p>应用于新创建的任务</p></div></div>
          <div className="form-grid">
            <Field label="图片格式" htmlFor="output-format">
              <SelectInput id="output-format" value={output.format} onChange={(event) => setOutput({ ...output, format: event.target.value })}>
                <option value="jpeg">JPEG</option><option value="png">PNG</option><option value="webp">WebP</option>
              </SelectInput>
            </Field>
            <Field label="输出质量" htmlFor="output-quality" hint="1 - 100">
              <TextInput id="output-quality" type="number" min="1" max="100" value={output.quality} onChange={(event) => setOutput({ ...output, quality: event.target.value })} />
            </Field>
            <Field label="文件命名" htmlFor="output-pattern" wide>
              <TextInput id="output-pattern" type="text" value={output.pattern} onChange={(event) => setOutput({ ...output, pattern: event.target.value })} />
            </Field>
          </div>
          <div className="form-actions"><Button variant="primary" onClick={saveOutput}><Save size={16} />保存</Button></div>
        </section>
      )}

      {section === "storage" && (
        <section className="settings-form">
          <div className="settings-section-title"><HardDrive size={19} /><div><h2>存储</h2><p>{system?.storage.root || "本地运行目录"}</p></div></div>
          {storageLoading ? <LoadingState rows={2} /> : storageError ? <ErrorState message={storageError} onRetry={loadStorage} /> : (
            <><div className="storage-details"><div><span>数据库</span><strong>{system?.database || "-"}</strong></div><div><span>可用空间</span><strong>{system ? `${(system.storage.freeBytes / 1024 ** 3).toFixed(1)} GB` : "-"}</strong></div><div><span>上传限制</span><strong>{system ? `${system.maxUploadMb} MB` : "-"}</strong></div></div>{resources && <div className="resource-meters"><span>CPU <b>{resources.cpuPercent}%</b></span><span>内存 <b>{resources.memoryPercent}%</b></span><span>磁盘 <b>{resources.diskPercent}%</b></span><span>队列 <b>{resources.queueDepth}</b></span></div>}</>
          )}
        </section>
      )}

      {section === "performance" && (
        <section className="settings-form">
          <div className="settings-section-title"><Gauge size={19} /><div><h2>性能基准</h2><p>已加载 {benchmarks.length} 份本地可复现实验</p></div></div>
          {benchmarkLoading ? <LoadingState rows={3} /> : benchmarkError ? <ErrorState message={benchmarkError} onRetry={loadBenchmarks} /> : benchmarks.length ? (
            <div className="benchmark-workspace">
              <div className="performance-controls">
                <SelectInput aria-label="筛选引擎" value={engineFilter} onChange={(event) => setEngineFilter(event.target.value)}><option value="">全部引擎</option>{benchmarkOptions.engines.map((value) => <option value={value} key={value}>{value}</option>)}</SelectInput>
                <SelectInput aria-label="筛选设备" value={deviceFilter} onChange={(event) => setDeviceFilter(event.target.value)}><option value="">全部设备</option>{benchmarkOptions.devices.map((value) => <option value={value} key={value}>{value}</option>)}</SelectInput>
                <SelectInput aria-label="筛选门槛状态" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}><option value="">全部状态</option><option value="passed">通过</option><option value="failed">失败</option><option value="not_evaluated">未评估</option></SelectInput>
                <SelectInput aria-label="筛选困难场景" value={difficultyFilter} onChange={(event) => setDifficultyFilter(event.target.value)}><option value="">全部场景</option>{benchmarkOptions.difficulties.map((value) => <option value={value} key={value}>{value}</option>)}</SelectInput>
              </div>
              <div className="benchmark-analysis">
                <section><h3>p95 历史</h3><div className="trend-chart" role="img" aria-label="最近基准 p95 趋势">{trend.map((item) => <span key={item.runId} style={{ height: `${Math.max(4, item.p95Ms / trendMaximum * 100)}%` }} title={`${item.engineVersion}: ${formatDuration(item.p95Ms)}`} />)}</div></section>
                <section><h3>阶段 p95</h3>{stages.length ? <div className="stage-chart">{stages.map(([stage, value]) => <div key={stage}><span>{stage}</span><i style={{ width: `${Math.max(3, value / stageMaximum * 100)}%` }} /><b>{formatDuration(value)}</b></div>)}</div> : <p>当前报告没有阶段数据</p>}</section>
                <section><h3>失败分布</h3>{failures.length ? <ul className="failure-list">{failures.map(([code, count]) => <li key={code}><code>{code}</code><b>{count}</b></li>)}</ul> : <p>筛选范围内无失败</p>}</section>
              </div>
              <div className="benchmark-list" role="table" aria-label="性能基准报告">
                <div className="benchmark-head" role="row"><span>引擎</span><span>p50</span><span>p95</span><span>峰值内存</span><span>成功</span><span>状态</span><span>样本</span></div>
                {filteredBenchmarks.map((item) => <div className="benchmark-row" data-status={item.gateStatus} role="row" key={item.runId}><div><strong>{item.engineVersion}</strong><small>{item.provider} · {item.inputMaxSide ? `${item.inputMaxSide}px` : item.pipelineVersion} · {new Date(item.createdAt).toLocaleString("zh-CN")}</small></div><span>{formatDuration(item.p50Ms)}</span><span>{formatDuration(item.p95Ms)}</span><span>{formatBytes(item.peakRssBytes)}</span><span>{item.successCount}/{item.runs}</span><span>{item.gateStatus === "passed" ? "通过" : item.gateStatus === "failed" ? "失败" : "未评估"}</span><span>{item.sampleUrl ? <a className="sample-link" href={item.sampleUrl} target="_blank" rel="noreferrer" aria-label="打开匿名样本" title="打开匿名样本"><ImageIcon size={15} /></a> : "-"}</span></div>)}
                {!filteredBenchmarks.length && <div className="benchmark-filter-empty">当前筛选没有报告</div>}
              </div>
            </div>
          ) : <EmptyState compact icon={Gauge} title="尚未采集性能基准" />}
        </section>
      )}

      {section === "data" && (
        <section className="settings-form">
          <div className="settings-section-title"><Database size={19} /><div><h2>数据管理</h2><p>元数据与媒体文件分开保存</p></div></div>
          <div className="data-actions"><Button onClick={() => void exportWorkspace()}><Download size={15} />导出工作区</Button><Button variant="danger" onClick={() => void cleanupWorkspace().then((value) => showToast(`已清理 ${value.filesRemoved} 个临时文件`, "success"))}><Trash2 size={15} />清理临时文件</Button></div>
        </section>
      )}
      {section === "appearance" && <section className="settings-form"><div className="settings-section-title"><Languages size={19} /><div><h2>界面与来源标记</h2><p>保存到本地工作区</p></div></div><div className="form-grid"><Field label="主题"><SelectInput value={preferences.theme} onChange={(event) => setPreferences({ ...preferences, theme: event.target.value as typeof preferences.theme })}><option value="system">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option></SelectInput></Field><Field label="语言"><SelectInput value={preferences.language} onChange={(event) => setPreferences({ ...preferences, language: event.target.value as typeof preferences.language })}><option value="zh-CN">简体中文</option><option value="en">English</option></SelectInput></Field><label className="setting-toggle"><input type="checkbox" checked={preferences.watermarkEnabled} onChange={(event) => setPreferences({ ...preferences, watermarkEnabled: event.target.checked })} /><span>结果添加来源标记</span></label></div><div className="form-actions"><Button variant="primary" onClick={() => void savePreferences()}><Save size={15} />保存</Button></div></section>}
    </div>
  );
}

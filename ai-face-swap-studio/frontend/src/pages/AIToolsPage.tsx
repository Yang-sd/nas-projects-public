import { Crop, Download, Eraser, ImageMinus, Palette, Play, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { getAssets, runImageTool } from "../api";
import { Button, buttonClassName } from "../components/Button";
import { EmptyState } from "../components/Feedback";
import PageHeader from "../components/PageHeader";
import { useToast } from "../components/ToastProvider";
import type { AssetItem } from "../types";

const tools = [
  { id: "remove-background", title: "Remove Background", description: "智能识别并移除近似背景", icon: ImageMinus },
  { id: "erase-background", title: "Erase Background", description: "输出带透明通道的 PNG", icon: Eraser },
  { id: "cartoonize", title: "Cartoonize Images", description: "色彩量化与轮廓风格转换", icon: Palette },
  { id: "edit", title: "Edit Image", description: "裁剪、旋转和缩放", icon: Crop },
  { id: "video-generator", title: "Video Generator", description: "模型与队列尚未启用", icon: Play, disabled: true },
];

export default function AIToolsPage() {
  const { tool } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [assets, setAssets] = useState<AssetItem[]>([]);
  const [assetId, setAssetId] = useState("");
  const [threshold, setThreshold] = useState(42);
  const [rotate, setRotate] = useState(0);
  const [scale, setScale] = useState(100);
  const [crop, setCrop] = useState(100);
  const [result, setResult] = useState<{ mediaUrl: string; width: number; height: number } | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => { void getAssets({ mediaType: "image", limit: 30 }).then((value) => { const supported = value.items.filter((item) => item.mediaType === "image"); setAssets(supported); setAssetId((current) => current || supported[0]?.id || ""); }); }, []);
  const active = tools.find((item) => item.id === tool);
  const run = async () => {
    if (!tool || !assetId || active?.disabled) return;
    setLoading(true);
    try { const value = await runImageTool(tool, { assetId, threshold, rotate, scale, crop }); setResult(value); showToast("工具处理完成", "success"); }
    catch (caught) { showToast(caught instanceof Error ? caught.message : "处理失败", "error"); }
    finally { setLoading(false); }
  };
  if (!tool) return <div className="page-stack ai-tools-page"><PageHeader eyebrow="LOCAL IMAGE LAB" title="AI Tools" description="本地图片处理工具" /><div className="tool-grid">{tools.map((item) => { const Icon = item.icon; return <button className={item.disabled ? "is-disabled" : ""} key={item.id} disabled={item.disabled} onClick={() => navigate(`/ai-tools/${item.id}`)}><span><Icon size={22} /></span><div><h2>{item.title}</h2><p>{item.description}</p></div>{item.disabled && <b>暂未启用</b>}</button>; })}</div></div>;
  if (!active) return <EmptyState icon={Sparkles} title="工具不存在" />;
  const source = assets.find((item) => item.id === assetId);
  return <div className="page-stack ai-tool-workspace"><PageHeader eyebrow="AI TOOLS" title={active.title} description={active.description} actions={<Button onClick={() => navigate("/ai-tools")}>返回工具列表</Button>} /><div className="tool-workbench"><aside><h2>源图片</h2><div className="tool-source-list">{assets.map((item) => <button className={assetId === item.id ? "is-selected" : ""} key={item.id} onClick={() => { setAssetId(item.id); setResult(null); }}><img src={item.thumbnailUrl || ""} alt={item.name} /><span>{item.name}</span></button>)}</div><div className="tool-parameters">{["remove-background", "erase-background"].includes(tool) && <label>背景阈值 <b>{threshold}</b><input type="range" min="0" max="120" value={threshold} onChange={(event) => setThreshold(Number(event.target.value))} /></label>}{tool === "edit" && <><label>裁剪 <b>{crop}%</b><input type="range" min="20" max="100" value={crop} onChange={(event) => setCrop(Number(event.target.value))} /></label><label>旋转 <b>{rotate}°</b><input type="range" min="-180" max="180" value={rotate} onChange={(event) => setRotate(Number(event.target.value))} /></label><label>缩放 <b>{scale}%</b><input type="range" min="10" max="200" value={scale} onChange={(event) => setScale(Number(event.target.value))} /></label></>}<Button variant="primary" loading={loading} disabled={!assetId || active.disabled} onClick={() => void run()}><Sparkles size={16} />执行处理</Button></div></aside><div className="tool-preview checkerboard">{result ? <img src={result.mediaUrl} alt="处理结果" /> : source ? <img src={source.mediaUrl || ""} alt={source.name} /> : <ImageMinus size={42} />}</div><aside className="tool-result-panel"><h2>{result ? "处理结果" : "等待处理"}</h2>{result && <><p>{result.width} × {result.height}</p><a className={buttonClassName("primary")} href={result.mediaUrl} download><Download size={16} />下载 PNG</a></>}</aside></div></div>;
}

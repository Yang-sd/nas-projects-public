import { ContactRound, Images, Search, Sparkles, Upload } from "lucide-react";
import { Link } from "react-router-dom";

import { Button, buttonClassName } from "../components/Button";
import { EmptyState } from "../components/Feedback";
import { SelectInput } from "../components/FormControls";
import PageHeader from "../components/PageHeader";

type LibraryType = "faces" | "uploads" | "creations";

const config = {
  faces: { eyebrow: "FACE LIBRARY", title: "My Faces", description: "0 个人脸资料", action: "添加人脸", empty: "还没有人脸资料", icon: ContactRound, target: "/my-uploads" },
  uploads: { eyebrow: "SOURCE LIBRARY", title: "My Uploads", description: "0 个源素材", action: "上传图片", empty: "还没有上传素材", icon: Images, target: "/my-faces" },
  creations: { eyebrow: "OUTPUT LIBRARY", title: "My Creations", description: "0 项创作", action: "开始创作", empty: "还没有创作结果", icon: Sparkles, target: "/face-swap" },
};

export default function LibraryPage({ type }: { type: LibraryType }) {
  const page = config[type];
  const action = type === "creations"
    ? <Link className={buttonClassName("primary")} to="/face-swap"><Sparkles size={17} />{page.action}</Link>
    : <Button variant="primary" disabled title="上传功能将在后续节点接入"><Upload size={17} />{page.action}</Button>;

  return (
    <div className="page-stack">
      <PageHeader eyebrow={page.eyebrow} title={page.title} description={page.description} actions={action} />
      <div className="library-toolbar">
        <label className="search-field"><Search size={16} /><input type="search" placeholder={`搜索 ${page.title}`} /></label>
        <SelectInput aria-label="排序"><option>最新优先</option><option>最早优先</option><option>按名称</option></SelectInput>
      </div>
      <EmptyState
        className="library-state"
        icon={page.icon}
        title={page.empty}
        action={type === "creations"
          ? <Link className={buttonClassName("secondary")} to={page.target}>开始第一项创作</Link>
          : <Button disabled title="上传功能将在后续节点接入"><Upload size={16} />{page.action}</Button>}
      />
    </div>
  );
}

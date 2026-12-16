import { ArrowLeft, FileQuestion } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { buttonClassName } from "../components/Button";
import { EmptyState } from "../components/Feedback";

const backRoutes = { task: "/face-swap", face: "/my-faces", upload: "/my-uploads", creation: "/my-creations" };
const titles = { task: "任务详情", face: "人脸详情", upload: "素材详情", creation: "创作详情" };

export default function DetailPage({ type }: { type: keyof typeof backRoutes }) {
  const params = useParams();
  const resourceId = params.taskId || params.resourceId || "unknown";
  return (
    <EmptyState
      className="detail-state"
      icon={FileQuestion}
      title={titles[type]}
      description={`当前记录不存在或尚未创建：${resourceId}`}
      action={<Link className={buttonClassName("secondary")} to={backRoutes[type]}><ArrowLeft size={16} />返回</Link>}
    />
  );
}


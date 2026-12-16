import { ArrowLeft, SearchX } from "lucide-react";
import { Link } from "react-router-dom";

import { buttonClassName } from "../components/Button";
import { EmptyState } from "../components/Feedback";

export default function NotFoundPage() {
  return (
    <EmptyState
      className="detail-state"
      icon={SearchX}
      title="页面不存在"
      action={<Link className={buttonClassName("secondary")} to="/dashboard"><ArrowLeft size={16} />返回 Dashboard</Link>}
    />
  );
}


import { Activity, ChevronRight, CircleHelp, Menu, Moon, Sun, Upload } from "lucide-react";
import { Link } from "react-router-dom";

import type { SystemStatus } from "../types";
import { buttonClassName, IconButton } from "./Button";
import { useTheme } from "./ThemeProvider";
import { useToast } from "./ToastProvider";

interface TopbarProps {
  pageTitle: string;
  system: SystemStatus | null;
  systemError: boolean;
  onOpenDrawer: () => void;
}

export default function Topbar({ pageTitle, system, systemError, onOpenDrawer }: TopbarProps) {
  const { theme, toggleTheme } = useTheme();
  const { showToast } = useToast();
  const serviceText = systemError ? "服务离线" : system ? "服务正常" : "连接中";

  return (
    <header className="topbar">
      <IconButton className="menu-button" label="打开导航" onClick={onOpenDrawer}><Menu size={19} /></IconButton>
      <div className="breadcrumbs"><span>Local workspace</span><ChevronRight size={15} /><strong>{pageTitle}</strong></div>
      <div className="topbar-actions">
        <span className={`service-status ${systemError ? "is-error" : system ? "is-ready" : "is-loading"}`}><Activity size={14} />{serviceText}</span>
        <Link className={buttonClassName("secondary", "compact")} to="/my-uploads"><Upload size={16} />上传</Link>
        <IconButton label={theme === "dark" ? "切换浅色主题" : "切换深色主题"} active={theme === "dark"} onClick={toggleTheme}>
          {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
        </IconButton>
        <IconButton label="帮助" onClick={() => showToast("帮助中心尚未配置", "info")}><CircleHelp size={18} /></IconButton>
      </div>
    </header>
  );
}


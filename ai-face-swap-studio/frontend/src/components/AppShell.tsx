import { useEffect, useMemo, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";

import { getSystemStatus } from "../api";
import type { SystemStatus } from "../types";
import Sidebar from "./Sidebar";
import Topbar from "./Topbar";

const routeTitles: Record<string, string> = {
  dashboard: "Dashboard",
  "face-swap": "Face Swap",
  "media-swap": "Video & GIF",
  "ai-tools": "AI Tools",
  "my-faces": "My Faces",
  "my-uploads": "My Uploads",
  "my-creations": "My Creations",
  settings: "Settings",
};

function formatBytes(bytes: number) {
  if (bytes < 1024 ** 3) return `${Math.max(0, bytes / 1024 ** 2).toFixed(0)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

export default function AppShell() {
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [system, setSystem] = useState<SystemStatus | null>(null);
  const [systemError, setSystemError] = useState(false);
  const rootSegment = location.pathname.split("/").filter(Boolean)[0] || "dashboard";
  const pageTitle = routeTitles[rootSegment] || "Workspace";

  useEffect(() => {
    setDrawerOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!drawerOpen) return;
    const previousOverflow = document.body.style.overflow;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDrawerOpen(false);
    };
    document.body.style.overflow = "hidden";
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [drawerOpen]);

  useEffect(() => {
    let active = true;
    getSystemStatus()
      .then((value) => {
        if (active) setSystem(value);
      })
      .catch(() => {
        if (active) setSystemError(true);
      });
    return () => {
      active = false;
    };
  }, []);

  const storageText = useMemo(() => {
    if (systemError) return "API 离线";
    if (!system) return "连接中";
    return `${formatBytes(system.storage.freeBytes)} 可用`;
  }, [system, systemError]);

  return (
    <div className="app-shell">
      <Sidebar open={drawerOpen} onClose={() => setDrawerOpen(false)} storageText={storageText} storageError={systemError} />
      {drawerOpen && <button className="drawer-backdrop" aria-label="关闭导航" onClick={() => setDrawerOpen(false)} />}
      <div className="app-main">
        <Topbar pageTitle={pageTitle} system={system} systemError={systemError} onOpenDrawer={() => setDrawerOpen(true)} />
        <main className="page-content"><Outlet /></main>
      </div>
    </div>
  );
}

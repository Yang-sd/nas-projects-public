import {
  ContactRound,
  HardDrive,
  Images,
  Film,
  LayoutDashboard,
  ScanFace,
  Settings,
  Sparkles,
  X,
} from "lucide-react";
import { NavLink, useLocation } from "react-router-dom";

import { IconButton } from "./Button";

const navigation = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard, group: "工作台" },
  { to: "/face-swap", label: "Face Swap", icon: ScanFace, group: "工作台", primary: true },
  { to: "/media-swap", label: "Video & GIF", icon: Film, group: "工作台" },
  { to: "/ai-tools", label: "AI Tools", icon: Sparkles, group: "工作台" },
  { to: "/my-faces", label: "My Faces", icon: ContactRound, group: "资源库" },
  { to: "/my-uploads", label: "My Uploads", icon: Images, group: "资源库" },
  { to: "/my-creations", label: "My Creations", icon: Sparkles, group: "资源库" },
];

interface SidebarProps {
  open: boolean;
  onClose: () => void;
  storageText: string;
  storageError: boolean;
}

export default function Sidebar({ open, onClose, storageText, storageError }: SidebarProps) {
  const location = useLocation();
  return (
    <aside className={`sidebar ${open ? "is-open" : ""}`} aria-label="主导航">
      <div className="brand-row">
        <span className="brand-mark" aria-hidden="true"><ScanFace size={22} /></span>
        <span><strong>Face Studio</strong><small>LOCAL CREATIVE LAB</small></span>
        <IconButton className="mobile-only" label="关闭导航" onClick={onClose}><X size={18} /></IconButton>
      </div>

      {["工作台", "资源库"].map((group) => (
        <nav className="nav-group" aria-label={group} key={group}>
          <span className="nav-label">{group}</span>
          {navigation.filter((item) => item.group === group).map((item) => {
            const Icon = item.icon;
            return (
              <NavLink className={({ isActive }) => `nav-item ${isActive ? "is-active" : ""} ${item.primary ? "is-primary" : ""}`} to={item.to} key={item.to}>
                <Icon size={18} strokeWidth={1.8} />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>
      ))}

      <div className="sidebar-spacer" />
      <NavLink className={`nav-item ${location.pathname.startsWith("/settings") ? "is-active" : ""}`} to="/settings/output">
        <Settings size={18} strokeWidth={1.8} />
        <span>Settings</span>
      </NavLink>
      <div className={`storage-chip ${storageError ? "is-error" : ""}`}>
        <HardDrive size={15} />
        <span>{storageText}</span>
      </div>
    </aside>
  );
}

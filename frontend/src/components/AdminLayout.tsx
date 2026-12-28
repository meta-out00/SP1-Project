import { useEffect, useState } from "react";
import {
  Activity,
  Boxes,
  CircleHelp,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Network,
  ShieldCheck,
} from "lucide-react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "../api/client";

const navigation = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/providers", label: "Providers", icon: Network },
  { to: "/models", label: "Models", icon: Boxes },
  { to: "/roles", label: "Roles & Access", icon: ShieldCheck },
  { to: "/api-keys", label: "API Keys", icon: KeyRound },
  { to: "/usage-logs", label: "Usage Logs", icon: Activity },
];

const pageNames: Record<string, string> = {
  "/": "Overview",
  "/providers": "Providers",
  "/models": "Models",
  "/roles": "Roles & Access",
  "/api-keys": "API Keys",
  "/usage-logs": "Usage Logs",
};

export default function AdminLayout({ onLogout }: { onLogout: () => void }) {
  const location = useLocation();
  const pageName = pageNames[location.pathname] ?? "Admin";
  const [apiReady, setApiReady] = useState<boolean | null>(null);

  useEffect(() => {
    let active = true;
    api.health().then(() => {
      if (active) setApiReady(true);
    }).catch(() => {
      if (active) setApiReady(false);
    });
    return () => { active = false; };
  }, []);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><span>AI</span></div>
          <div className="brand-copy">
            <strong>AI Gateway</strong>
            <small>ADMIN CONSOLE</small>
          </div>
        </div>

        <div className="nav-label">MANAGEMENT</div>
        <nav className="side-nav" aria-label="Main navigation">
          {navigation.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
            >
              <Icon size={18} strokeWidth={1.8} />
              <span>{label}</span>
              {to === "/api-keys" ? <span className="nav-pill">KEYS</span> : null}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="nav-label">SUPPORT</div>
          <a className="nav-link help-link" href="/docs" target="_blank" rel="noreferrer">
            <CircleHelp size={18} strokeWidth={1.8} />
            <span>API Documentation</span>
          </a>
          <div className="sidebar-divider" />
          <button className="profile-button" onClick={onLogout}>
            <div className="profile-avatar">A</div>
            <div className="profile-copy">
              <strong>Admin</strong>
              <span>Sign out</span>
            </div>
            <LogOut size={16} />
          </button>
        </div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <div className="breadcrumbs">
            <span>Console</span>
            <span className="breadcrumb-separator">/</span>
            <strong>{pageName}</strong>
          </div>
          <div className="topbar-right">
            <span className={`environment-chip ${apiReady === false ? "environment-down" : ""}`}>
              <span /> {apiReady === null ? "กำลังตรวจสอบ API" : apiReady ? "เชื่อมต่อ API แล้ว" : "API ไม่พร้อม"}
            </span>
            <div className="topbar-avatar">A</div>
          </div>
        </header>
        <div className="page-content">
          <Outlet />
        </div>
      </main>
    </div>
  );
}

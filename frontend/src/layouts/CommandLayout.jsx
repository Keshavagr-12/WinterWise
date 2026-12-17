import React from "react";
import { NavLink } from "react-router-dom";
import {
  Activity,
  Bot,
  Box,
  CheckCircle2,
  ClipboardCheck,
  Flame,
  GitBranch,
  History,
  LayoutDashboard,
  LogOut,
  MapPin,
  Settings,
  ShieldCheck,
  Train,
  Truck,
  Users,
  Waves,
} from "lucide-react";
import { useWinterWiseStore } from "../stores/useWinterWiseStore.js";

const NAV_ITEMS = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/recovery-workspace", label: "Recovery Workspace", icon: Activity, highlight: true },
  { to: "/fog-mode", label: "FOG MODE (Rail)", icon: Train, highlight: true },
  { to: "/campaigns", label: "Campaigns", icon: MapPin },
  { to: "/shelters", label: "Shelters", icon: Box },
  { to: "/volunteers", label: "Volunteers", icon: Users },
  { to: "/inventory", label: "Inventory", icon: Truck },
  { to: "/planning", label: "Planning", icon: ClipboardCheck },
  { to: "/network", label: "Digital Twin", icon: GitBranch },
  { to: "/break-my-plan", label: "Break My Plan", icon: Flame },
  { to: "/ripple", label: "Ripple View", icon: Waves },
  { to: "/verification", label: "Verification", icon: ShieldCheck },
  { to: "/approvals", label: "Approvals", icon: CheckCircle2 },
  { to: "/assistant", label: "AI Assistant", icon: Bot },
  { to: "/replay", label: "Replay & Audit", icon: History },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function CommandLayout({ children }) {
  const { session, logoutSession, activeCampaignId, planData, systemHealth, notifications } = useWinterWiseStore();

  return (
    <div className="flex min-h-screen bg-navy-950 text-slate-100">
      <aside className="hidden w-60 flex-shrink-0 border-r border-slate-800 bg-navy-900 p-4 md:flex md:flex-col">
        <div className="mb-5">
          <div className="text-lg font-bold tracking-wider text-amber-400">WINTERWISE</div>
          <div className="text-[11px] text-slate-400">Self-Repairing Logistics</div>
        </div>
        <nav className="flex-1 space-y-1 overflow-y-auto">
          {NAV_ITEMS.map(({ to, label, icon: Icon, highlight }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                `flex items-center gap-2.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
                  isActive
                    ? "bg-amber-500/20 text-amber-300 border border-amber-500/30"
                    : highlight
                      ? "text-amber-200 hover:bg-navy-800"
                      : "text-slate-300 hover:bg-navy-800 hover:text-white"
                }`
              }
            >
              <Icon className="h-4 w-4" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="mt-4 border-t border-slate-800 pt-3 text-xs">
          <div className="font-medium text-slate-200">{session?.role}</div>
          <div className="truncate text-[11px] text-slate-400">{session?.sub}</div>
          <button
            onClick={logoutSession}
            className="mt-2 flex items-center gap-1.5 text-red-300 hover:text-red-200"
          >
            <LogOut className="h-3.5 w-3.5" /> Sign out
          </button>
        </div>
      </aside>

      <div className="flex flex-1 flex-col min-w-0">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-navy-900/80 px-5 py-3 text-xs">
          <div className="flex items-center gap-3">
            <span className="rounded bg-slate-800 px-2 py-1 font-mono text-slate-300">
              Campaign: {activeCampaignId}
            </span>
            {planData?.plan && (
              <span className="rounded bg-emerald-500/15 px-2 py-1 font-mono text-emerald-300">
                Plan {planData.plan.planId} · v{planData.plan.activeVersion} · {planData.plan.status}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-slate-400">
            {systemHealth?.components?.railwayLiveFeed && (
              <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-300">
                Rail Live: {systemHealth.components.railwayLiveFeed.status}
              </span>
            )}
            <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
              Alerts: {notifications?.length || 0}
            </span>
            <span>
              Tenant: <span className="font-mono text-slate-200">{session?.tenantId}</span>
            </span>
          </div>
        </header>
        <main className="flex-1 p-5 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}

import React from "react";
import { AlertTriangle, CheckCircle2, Loader2, ShieldAlert } from "lucide-react";

export function StateBanner({ loading, error, onDismiss, lastUpdatedAt }) {
  return (
    <div className="space-y-2">
      {loading && (
        <div className="flex items-center gap-2 rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">
          <Loader2 className="h-4 w-4 animate-spin" />
          <span>Synchronizing with WINTERWISE backend...</span>
        </div>
      )}
      {error && (
        <div className="flex items-center justify-between rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-200">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-red-400" />
            <span>{error}</span>
          </div>
          {onDismiss && (
            <button onClick={onDismiss} className="text-red-300 underline hover:text-white">
              Dismiss
            </button>
          )}
        </div>
      )}
      {lastUpdatedAt && (
        <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
          <span>Authoritative freshness: {new Date(lastUpdatedAt).toLocaleTimeString()}</span>
        </div>
      )}
    </div>
  );
}

export function SimulatedBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-300">
      <ShieldAlert className="h-3 w-3" />
      SIMULATED SIGNAL
    </span>
  );
}

export function EmptyState({ title, description, actionLabel, onAction }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-700 bg-navy-900/60 p-6 text-center">
      <h3 className="text-sm font-semibold text-slate-200">{title}</h3>
      <p className="mt-1 text-xs text-slate-400">{description}</p>
      {actionLabel && onAction && (
        <button
          onClick={onAction}
          className="mt-3 rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-amber-400"
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}

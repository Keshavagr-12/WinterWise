import React, { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { EmptyState, StateBanner } from "../../components/StateBanner.jsx";
import { useWinterWiseStore } from "../../stores/useWinterWiseStore.js";

export function OverviewPage() {
  const navigate = useNavigate();
  const {
    campaigns,
    campaignDetails,
    shelters,
    planData,
    loading,
    error,
    lastUpdatedAt,
    clearError,
    refreshCampaignWorkspace,
    seedAndLoadDemo,
    generateInitialPlan,
  } = useWinterWiseStore();

  useEffect(() => {
    refreshCampaignWorkspace();
  }, []);

  const stats = campaignDetails?.stats || {};
  const chartData = shelters.map((s) => ({
    name: s.shelterId,
    demand: s.requiredBlankets,
    stock: s.currentStock,
  }));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Operational Overview</h1>
          <p className="text-xs text-slate-400">
            Delhi Winter Relief 2026 — Synthetic Humanitarian Logistics Baseline
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={seedAndLoadDemo}
            className="rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-300 hover:bg-amber-500/25"
          >
            Seed Delhi Demo (600 / 500)
          </button>
          <button
            onClick={async () => {
              await generateInitialPlan();
              navigate("/recovery-workspace");
            }}
            disabled={!campaigns.length}
            className="rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
          >
            Generate Plan & Open Recovery Workspace
          </button>
        </div>
      </div>

      <StateBanner
        loading={loading}
        error={error}
        onDismiss={clearError}
        lastUpdatedAt={lastUpdatedAt}
      />

      {!campaigns.length && !loading ? (
        <EmptyState
          title="No active campaigns in this tenant"
          description="Seed the synthetic Delhi Winter Relief 2026 scenario (5 shelters, 3 centres, 8 volunteers, 600 blankets, 500 demand) or create a custom campaign."
          actionLabel="Seed Delhi Winter Relief 2026"
          onAction={seedAndLoadDemo}
        />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            {[
              ["Blankets Stock", stats.totalCentreStock ?? 0, "text-sky-300"],
              ["Shelter Demand", stats.totalDemand ?? 0, "text-amber-300"],
              ["Shelters", stats.shelterCount ?? 0, "text-emerald-300"],
              ["Centres", stats.centreCount ?? 0, "text-slate-100"],
              ["Volunteers", stats.volunteerCount ?? 0, "text-slate-100"],
            ].map(([label, val, color]) => (
              <div key={label} className="rounded-xl border border-slate-800 bg-navy-900 p-4">
                <div className="text-[11px] uppercase tracking-wide text-slate-400">{label}</div>
                <div className={`mt-1 text-2xl font-bold ${color}`}>{val}</div>
              </div>
            ))}
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-navy-900 p-4">
              <h2 className="mb-3 text-sm font-semibold text-slate-200">
                Shelter Blanket Demand vs. Stock
              </h2>
              <div className="h-56">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData}>
                    <XAxis dataKey="name" stroke="#94a3b8" fontSize={11} />
                    <YAxis stroke="#94a3b8" fontSize={11} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#0c1322",
                        border: "1px solid #334155",
                        fontSize: 12,
                      }}
                    />
                    <Bar dataKey="demand" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="stock" fill="#10b981" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-navy-900 p-4 space-y-3">
              <h2 className="text-sm font-semibold text-slate-200">Operational Status</h2>
              {planData?.plan ? (
                <div className="space-y-2 text-xs text-slate-300">
                  <div>
                    Active Plan: <span className="font-mono text-white">{planData.plan.planId}</span> (v
                    {planData.plan.activeVersion})
                  </div>
                  <div>
                    Verification:{" "}
                    <span className="font-semibold text-emerald-400">
                      {planData.plan.verificationStatus}
                    </span>
                  </div>
                  <div>
                    Delivered:{" "}
                    <span className="font-semibold text-white">
                      {planData.currentSnapshot?.metrics?.total_delivered ?? 0}
                    </span>{" "}
                    / {planData.currentSnapshot?.metrics?.total_demand ?? 500} blankets
                  </div>
                  <button
                    onClick={() => navigate("/recovery-workspace")}
                    className="mt-2 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-amber-400"
                  >
                    Launch Fog Mode & Recovery Workspace
                  </button>
                </div>
              ) : (
                <p className="text-xs text-slate-400">
                  Seeded and ready. Click &ldquo;Generate Plan &amp; Open Recovery Workspace&rdquo; to
                  compute the deterministic OR-Tools baseline distribution.
                </p>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

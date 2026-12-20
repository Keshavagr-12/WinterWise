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
    volunteers,
    routes,
    inventory,
    planData,
    loading,
    error,
    lastUpdatedAt,
    clearError,
    refreshCampaignWorkspace,
    generateInitialPlan,
  } = useWinterWiseStore();

  useEffect(() => {
    refreshCampaignWorkspace();
  }, []);

  const stats = campaignDetails?.stats || {};
  const readyForPlan = Boolean(
    campaigns.length &&
      inventory.centres?.length &&
      shelters.length &&
      volunteers.length &&
      routes.length
  );
  const chartData = shelters.map((s) => ({
    name: s.name || s.shelterId,
    demand: s.requiredBlankets,
    stock: s.currentStock,
  }));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Operational Overview</h1>
          <p className="text-xs text-slate-400">
            WINTERWISE Live Humanitarian Logistics &amp; Disruption Intelligence
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => navigate("/campaigns")}
            className="rounded-lg border border-slate-700 bg-navy-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-navy-700"
          >
            Manage Campaigns
          </button>
          {readyForPlan ? (
            <button
              onClick={async () => {
                try {
                  await generateInitialPlan();
                  navigate("/recovery-workspace");
                } catch {
                  // Error banner already updated in store
                }
              }}
              className="rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
            >
              Generate Plan &amp; Open Recovery Workspace
            </button>
          ) : (
            <button
              onClick={() => navigate("/planning")}
              disabled={!campaigns.length}
              className="rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-amber-400 disabled:opacity-40"
            >
              Setup Centres, Shelters &amp; Routes
            </button>
          )}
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
          title="No active campaigns in this organization"
          description="Create an operational campaign and onboard verified shelters, collection centres, inventory batches, and volunteers to begin planning."
          actionLabel="Create First Campaign"
          onAction={() => navigate("/campaigns")}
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
                    / {planData.currentSnapshot?.metrics?.total_demand ?? stats.totalDemand ?? 0} blankets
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
                  {readyForPlan
                    ? "Centres, shelters, volunteers, and routes are ready. Click \"Generate Plan\" to compute the OR-Tools baseline distribution."
                    : `Setup checklist: Centres (${inventory.centres?.length || 0}) · Shelters (${shelters.length}) · Volunteers (${volunteers.length}) · Routes (${routes.length}). Complete setup in Planning first.`}
                </p>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

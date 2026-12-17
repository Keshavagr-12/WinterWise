import React, { useState } from "react";
import { StateBanner } from "../../components/StateBanner.jsx";
import { api } from "../../services/apiClient.js";
import { useWinterWiseStore } from "../../stores/useWinterWiseStore.js";

export function CampaignsPage() {
  const { session, campaigns, loading, error, clearError, lastUpdatedAt, refreshCampaignWorkspace, seedAndLoadDemo } =
    useWinterWiseStore();
  const [name, setName] = useState("");
  const [region, setRegion] = useState("Delhi NCR");

  const handleCreate = async (e) => {
    e.preventDefault();
    await api.createCampaign(session, {
      name,
      region,
      startDate: "2026-12-17",
      endDate: "2026-12-24",
      targetBeneficiaries: 200,
    });
    setName("");
    await refreshCampaignWorkspace();
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-white">Campaigns</h1>
        <button
          onClick={seedAndLoadDemo}
          className="rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-slate-950"
        >
          Seed Delhi Winter Relief 2026
        </button>
      </div>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />

      {session?.role === "Coordinator" && (
        <form onSubmit={handleCreate} className="flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-navy-900 p-4">
          <input
            required
            placeholder="Campaign name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-white"
          />
          <input
            required
            placeholder="Region"
            value={region}
            onChange={(e) => setRegion(e.target.value)}
            className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-white"
          />
          <button className="rounded bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950">
            Create Campaign
          </button>
        </form>
      )}

      <div className="grid gap-3 md:grid-cols-2">
        {campaigns.map((c) => (
          <div key={c.campaignId} className="rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
            <div className="flex justify-between font-semibold text-white">
              <span>{c.name}</span>
              <span className="text-emerald-400">{c.status}</span>
            </div>
            <div className="mt-1 text-slate-400">
              {c.region} · Target: {c.targetBeneficiaries} beneficiaries
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function SheltersPage() {
  const { shelters, loading, error, clearError, lastUpdatedAt } = useWinterWiseStore();
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Shelters &amp; Priority Queue</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />
      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-navy-900">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 text-slate-400">
            <tr>
              <th className="p-3">Shelter</th>
              <th className="p-3">Location</th>
              <th className="p-3">Urgency</th>
              <th className="p-3">Required</th>
              <th className="p-3">Shortage</th>
              <th className="p-3">Deadline</th>
              <th className="p-3">Priority Score</th>
            </tr>
          </thead>
          <tbody>
            {shelters.map((s) => (
              <tr key={s.shelterId} className="border-b border-slate-800/60">
                <td className="p-3 font-medium text-white">{s.name}</td>
                <td className="p-3 text-slate-300">{s.location}</td>
                <td className="p-3 text-amber-300">{s.urgency}</td>
                <td className="p-3">{s.requiredBlankets}</td>
                <td className="p-3 text-red-300">{s.shortage}</td>
                <td className="p-3">{s.deadlineMinutes}m</td>
                <td className="p-3 font-mono">{s.priorityScore}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function VolunteersPage() {
  const { session, volunteers, planData, inventory, loading, error, clearError, lastUpdatedAt, refreshCampaignWorkspace } =
    useWinterWiseStore();
  const assignments = planData?.currentSnapshot?.assignments || [];

  const handleClaim = async (bundle, action) => {
    await api.claimBundle(session, {
      campaignId: bundle.campaignId,
      bundleId: bundle.bundleId,
      action,
      expectedVersion: bundle.version,
      volunteerId: session?.volunteerId || "vol-ravi",
    });
    await refreshCampaignWorkspace();
  };

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Volunteers &amp; Mobile Portal</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />

      <div className="grid gap-3 md:grid-cols-2">
        {volunteers.map((v) => {
          const myTasks = assignments.filter((a) => (a.volunteer_id || a.volunteerId) === v.volunteerId);
          return (
            <div key={v.volunteerId} className="rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
              <div className="flex justify-between font-semibold text-white">
                <span>{v.nameHandle}</span>
                <span className="text-sky-300">
                  {v.transportMode} · Cap {v.carryingCapacity}
                </span>
              </div>
              <div className="mt-1 text-slate-400">
                Start: {v.startLocation} · Assigned Trips: {myTasks.length}
              </div>
            </div>
          );
        })}
      </div>

      <div className="rounded-xl border border-slate-800 bg-navy-900 p-4">
        <h2 className="mb-2 text-sm font-semibold text-amber-300">
          Volunteer Bundle Actions ({session?.volunteerId || "Coordinator View"})
        </h2>
        <div className="grid gap-2 md:grid-cols-3">
          {(inventory.bundles || []).slice(0, 6).map((b) => (
            <div key={b.bundleId} className="rounded border border-slate-800 bg-navy-950 p-3 text-xs">
              <div className="flex justify-between">
                <span className="font-mono text-white">{b.bundleId}</span>
                <span className="text-emerald-300">{b.status}</span>
              </div>
              <div className="mt-1 text-slate-400">
                {b.centreId} · {b.quantity} blankets · v{b.version}
              </div>
              <div className="mt-2 flex gap-1.5">
                {b.status === "AVAILABLE" && (
                  <button
                    onClick={() => handleClaim(b, "CLAIM")}
                    className="rounded bg-amber-500 px-2 py-1 text-[11px] font-semibold text-slate-950"
                  >
                    Claim Bundle
                  </button>
                )}
                {b.status === "CLAIMED" && (
                  <button
                    onClick={() => handleClaim(b, "PICK_UP")}
                    className="rounded bg-sky-500 px-2 py-1 text-[11px] font-semibold text-slate-950"
                  >
                    Pick Up
                  </button>
                )}
                {b.status === "PICKED_UP" && (
                  <button
                    onClick={() => handleClaim(b, "DELIVER")}
                    className="rounded bg-emerald-500 px-2 py-1 text-[11px] font-semibold text-slate-950"
                  >
                    Mark Delivered
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function InventoryPage() {
  const { inventory, loading, error, clearError, lastUpdatedAt } = useWinterWiseStore();
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Donation Centres &amp; Bundle Inventory</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />
      <div className="grid gap-3 md:grid-cols-3">
        {(inventory.centres || []).map((c) => (
          <div key={c.centreId} className="rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
            <div className="font-semibold text-white">{c.name}</div>
            <div className="mt-1 text-slate-400">{c.location}</div>
            <div className="mt-2 text-sky-300">
              Available: {c.availableBlankets} · Reserved: {c.reservedBlankets} · Dispatched: {c.dispatchedBlankets}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function PlanningPage() {
  const { planData, generateInitialPlan, loading, error, clearError, lastUpdatedAt } = useWinterWiseStore();
  const assignments = planData?.currentSnapshot?.assignments || [];
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-white">Initial Distribution Planner (OR-Tools)</h1>
        <button
          onClick={generateInitialPlan}
          className="rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950"
        >
          Generate Initial Plan
        </button>
      </div>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />
      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-navy-900">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 text-slate-400">
            <tr>
              <th className="p-3">Route</th>
              <th className="p-3">Centre</th>
              <th className="p-3">Shelter</th>
              <th className="p-3">Volunteer</th>
              <th className="p-3">Qty</th>
              <th className="p-3">Slot / ETA</th>
            </tr>
          </thead>
          <tbody>
            {assignments.map((a) => (
              <tr key={a.assignment_id} className="border-b border-slate-800/60">
                <td className="p-3 font-mono">{a.route_id}</td>
                <td className="p-3">{a.centre_id}</td>
                <td className="p-3">{a.shelter_id}</td>
                <td className="p-3">{a.volunteer_id}</td>
                <td className="p-3 font-semibold text-emerald-300">{a.quantity}</td>
                <td className="p-3">
                  Slot {a.slot} ({a.arrival_min}m / {a.deadline_min}m)
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

import React, { useState } from "react";
import { EmptyState, StateBanner } from "../../components/StateBanner.jsx";
import { api } from "../../services/apiClient.js";
import { useWinterWiseStore } from "../../stores/useWinterWiseStore.js";

export function CampaignsPage() {
  const { session, campaigns, activeCampaignId, setActiveCampaignId, loading, error, clearError, lastUpdatedAt, refreshCampaignWorkspace } =
    useWinterWiseStore();
  const [name, setName] = useState("");
  const [region, setRegion] = useState("");
  const [target, setTarget] = useState(200);

  const handleCreate = async (e) => {
    e.preventDefault();
    const res = await api.createCampaign(session, {
      name,
      region,
      startDate: new Date().toISOString().slice(0, 10),
      endDate: new Date(Date.now() + 14 * 86400000).toISOString().slice(0, 10),
      targetBeneficiaries: Number(target) || 100,
    });
    if (res?.campaign?.campaignId) {
      setActiveCampaignId(res.campaign.campaignId);
    }
    setName("");
    setRegion("");
    await refreshCampaignWorkspace();
  };

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Campaigns</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />

      <form onSubmit={handleCreate} className="flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
        <input
          required
          placeholder="Campaign name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white"
        />
        <input
          required
          placeholder="Operational region"
          value={region}
          onChange={(e) => setRegion(e.target.value)}
          className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white"
        />
        <input
          type="number"
          min={1}
          required
          placeholder="Target beneficiaries"
          value={target}
          onChange={(e) => setTarget(e.target.value)}
          className="w-36 rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white"
        />
        <button className="rounded bg-emerald-500 px-3.5 py-1.5 font-semibold text-slate-950">
          Create Campaign
        </button>
      </form>

      {!campaigns.length ? (
        <EmptyState
          title="No campaigns registered"
          description="Create your first real humanitarian campaign above."
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {campaigns.map((c) => (
            <div
              key={c.campaignId}
              onClick={() => {
                setActiveCampaignId(c.campaignId);
                refreshCampaignWorkspace();
              }}
              className={`cursor-pointer rounded-xl border p-4 text-xs transition ${
                c.campaignId === activeCampaignId
                  ? "border-amber-500/60 bg-navy-800"
                  : "border-slate-800 bg-navy-900 hover:border-slate-700"
              }`}
            >
              <div className="flex justify-between font-semibold text-white">
                <span>{c.name}</span>
                <span className="text-emerald-400">{c.status}</span>
              </div>
              <div className="mt-1 text-slate-400">
                {c.region} · Target: {c.targetBeneficiaries} beneficiaries · ID: {c.campaignId}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function SheltersPage() {
  const { session, activeCampaignId, shelters, loading, error, clearError, lastUpdatedAt, refreshCampaignWorkspace } =
    useWinterWiseStore();
  const [name, setName] = useState("");
  const [location, setLocation] = useState("");
  const [required, setRequired] = useState(50);
  const [stock, setStock] = useState(0);
  const [urgency, setUrgency] = useState("HIGH");

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!activeCampaignId) return;
    await api.createShelter(session, {
      campaignId: activeCampaignId,
      name,
      location,
      beneficiaries: Number(required) || 10,
      requiredBlankets: Number(required) || 0,
      currentStock: Number(stock) || 0,
      urgency,
      dataSource: "MANUALLY_ENTERED",
    });
    setName("");
    setLocation("");
    await refreshCampaignWorkspace();
  };

  const incrementDemand = async (s, delta) => {
    await api.updateShelterDemand(session, s.shelterId, {
      campaignId: activeCampaignId,
      requiredBlankets: Math.max(0, Number(s.requiredBlankets) + delta),
      currentStock: Number(s.currentStock || 0),
      urgency: s.urgency || "HIGH",
      deadlineMinutes: s.deadlineMinutes || 180,
      expectedVersion: s.version || 1,
      dataSource: "VERIFIED_DATA",
    });
    await refreshCampaignWorkspace();
  };

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Shelters &amp; Priority Queue</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />

      {activeCampaignId && (
        <form onSubmit={handleCreate} className="flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
          <input required placeholder="Shelter name" value={name} onChange={(e) => setName(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white" />
          <input required placeholder="Location" value={location} onChange={(e) => setLocation(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white" />
          <input type="number" min={0} required placeholder="Required blankets" value={required} onChange={(e) => setRequired(e.target.value)} className="w-32 rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white" />
          <input type="number" min={0} required placeholder="Current stock" value={stock} onChange={(e) => setStock(e.target.value)} className="w-28 rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white" />
          <select value={urgency} onChange={(e) => setUrgency(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white">
            {["CRITICAL", "HIGH", "MEDIUM", "LOW"].map((u) => (
              <option key={u} value={u}>{u}</option>
            ))}
          </select>
          <button className="rounded bg-emerald-500 px-3.5 py-1.5 font-semibold text-slate-950">
            Register Shelter
          </button>
        </form>
      )}

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-navy-900">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 text-slate-400">
            <tr>
              <th className="p-3">Shelter</th>
              <th className="p-3">Location</th>
              <th className="p-3">Urgency</th>
              <th className="p-3">Required</th>
              <th className="p-3">Shortage</th>
              <th className="p-3">Source</th>
              <th className="p-3">Actions</th>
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
                <td className="p-3 text-[11px] text-slate-400">{s.dataSource || "MANUALLY_ENTERED"}</td>
                <td className="p-3 flex gap-1.5">
                  <button
                    onClick={() => incrementDemand(s, 20)}
                    className="rounded border border-slate-700 bg-navy-950 px-2 py-0.5 text-[11px] text-sky-300"
                  >
                    +20 Demand
                  </button>
                </td>
              </tr>
            ))}
            {!shelters.length && (
              <tr>
                <td colSpan={7} className="p-6 text-center text-slate-400">
                  No shelters registered yet for this campaign.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function VolunteersPage() {
  const { session, activeCampaignId, volunteers, planData, inventory, loading, error, clearError, lastUpdatedAt, refreshCampaignWorkspace } =
    useWinterWiseStore();
  const assignments = planData?.currentSnapshot?.assignments || [];

  const [nameHandle, setNameHandle] = useState("");
  const [startLocation, setStartLocation] = useState("");
  const [mode, setMode] = useState("TRAIN");
  const [capacity, setCapacity] = useState(100);
  const [trainNo, setTrainNo] = useState("");
  const [stationCode, setStationCode] = useState("");

  const handleRegister = async (e) => {
    e.preventDefault();
    await api.createVolunteer(session, {
      campaignId: activeCampaignId,
      nameHandle,
      startLocation,
      transportMode: mode,
      carryingCapacity: Number(capacity) || 80,
      assignedTrainNumber: trainNo.trim() || null,
      boardingStationCode: stationCode.trim() || null,
    });
    setNameHandle("");
    setStartLocation("");
    setTrainNo("");
    setStationCode("");
    await refreshCampaignWorkspace();
  };

  const handleClaim = async (bundle, action) => {
    const fallbackVolId = volunteers[0]?.volunteerId;
    await api.claimBundle(session, {
      campaignId: bundle.campaignId,
      bundleId: bundle.bundleId,
      action,
      expectedVersion: bundle.version,
      volunteerId: session?.volunteerId || fallbackVolId,
    });
    await refreshCampaignWorkspace();
  };

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Volunteers &amp; Mobile Portal</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />

      {activeCampaignId && (
        <form onSubmit={handleRegister} className="flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
          <input required placeholder="Volunteer name / handle" value={nameHandle} onChange={(e) => setNameHandle(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white" />
          <input required placeholder="Start location" value={startLocation} onChange={(e) => setStartLocation(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white" />
          <select value={mode} onChange={(e) => setMode(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white">
            {["TRAIN", "VAN", "BIKE", "FOOT"].map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>
          <input type="number" min={1} required value={capacity} onChange={(e) => setCapacity(e.target.value)} className="w-24 rounded border border-slate-700 bg-navy-950 px-2 py-1.5 text-white" placeholder="Cap" />
          <input placeholder="Train # (optional)" value={trainNo} onChange={(e) => setTrainNo(e.target.value)} className="w-32 rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white" />
          <input placeholder="Station (e.g. NDLS)" value={stationCode} onChange={(e) => setStationCode(e.target.value)} className="w-32 rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white" />
          <button className="rounded bg-emerald-500 px-3.5 py-1.5 font-semibold text-slate-950">
            Register Volunteer
          </button>
        </form>
      )}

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
                {v.assignedTrainNumber ? ` · Train ${v.assignedTrainNumber} (${v.boardingStationCode || "N/A"})` : ""}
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
          {(inventory.bundles || []).slice(0, 9).map((b) => (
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
                  <button onClick={() => handleClaim(b, "CLAIM")} className="rounded bg-amber-500 px-2 py-1 text-[11px] font-semibold text-slate-950">
                    Claim Bundle
                  </button>
                )}
                {b.status === "CLAIMED" && (
                  <button onClick={() => handleClaim(b, "PICK_UP")} className="rounded bg-sky-500 px-2 py-1 text-[11px] font-semibold text-slate-950">
                    Pick Up
                  </button>
                )}
                {b.status === "PICKED_UP" && (
                  <button onClick={() => handleClaim(b, "DELIVER")} className="rounded bg-emerald-500 px-2 py-1 text-[11px] font-semibold text-slate-950">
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
  const { session, activeCampaignId, inventory, loading, error, clearError, lastUpdatedAt, refreshCampaignWorkspace } =
    useWinterWiseStore();
  const [name, setName] = useState("");
  const [location, setLocation] = useState("");
  const [initialStock, setInitialStock] = useState(100);
  const [bundleCentre, setBundleCentre] = useState("");
  const [bundleQty, setBundleQty] = useState(2);

  const createCentre = async (e) => {
    e.preventDefault();
    await api.createCentre(session, {
      campaignId: activeCampaignId,
      name,
      location,
      initialBlankets: Number(initialStock) || 0,
    });
    setName("");
    setLocation("");
    await refreshCampaignWorkspace();
  };

  const addBundles = async (e) => {
    e.preventDefault();
    const cid = bundleCentre || inventory.centres?.[0]?.centreId;
    if (!cid) return;
    await api.createBundles(session, {
      campaignId: activeCampaignId,
      centreId: cid,
      bundleCount: Number(bundleQty) || 1,
      blanketsPerBundle: 25,
    });
    await refreshCampaignWorkspace();
  };

  const reconcileDamaged = async (c) => {
    await api.reconcileInventory(session, {
      campaignId: activeCampaignId,
      centreId: c.centreId,
      damagedDelta: 5,
      expectedVersion: c.version,
      notes: "Operational reconciliation: 5 blankets damaged",
    });
    await refreshCampaignWorkspace();
  };

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Collection Centres &amp; Bundle Inventory</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />

      {activeCampaignId && (
        <div className="grid gap-3 md:grid-cols-2">
          <form onSubmit={createCentre} className="flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
            <input required placeholder="Centre name" value={name} onChange={(e) => setName(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white" />
            <input required placeholder="Location" value={location} onChange={(e) => setLocation(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white" />
            <input type="number" min={0} value={initialStock} onChange={(e) => setInitialStock(e.target.value)} className="w-24 rounded border border-slate-700 bg-navy-950 px-2 py-1.5 text-white" />
            <button className="rounded bg-emerald-500 px-3 py-1.5 font-semibold text-slate-950">Add Centre</button>
          </form>

          <form onSubmit={addBundles} className="flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
            <select value={bundleCentre || inventory.centres?.[0]?.centreId || ""} onChange={(e) => setBundleCentre(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white">
              {(inventory.centres || []).map((c) => (
                <option key={c.centreId} value={c.centreId}>{c.name}</option>
              ))}
            </select>
            <input type="number" min={1} max={50} value={bundleQty} onChange={(e) => setBundleQty(e.target.value)} className="w-24 rounded border border-slate-700 bg-navy-950 px-2 py-1.5 text-white" />
            <button disabled={!inventory.centres?.length} className="rounded bg-sky-500 px-3 py-1.5 font-semibold text-slate-950 disabled:opacity-40">
              Add Bundle Batch (25 ea)
            </button>
          </form>
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-3">
        {(inventory.centres || []).map((c) => (
          <div key={c.centreId} className="rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs space-y-2">
            <div className="font-semibold text-white">{c.name}</div>
            <div className="text-slate-400">{c.location} · Status: {c.operationalStatus || "OPEN"}</div>
            <div className="text-sky-300">
              Available: {c.availableBlankets} · Reserved: {c.reservedBlankets} · Dispatched: {c.dispatchedBlankets} · Damaged: {c.damagedBlankets || 0}
            </div>
            <button
              onClick={() => reconcileDamaged(c)}
              className="rounded border border-slate-700 bg-navy-950 px-2 py-1 text-[11px] text-amber-300"
            >
              Reconcile (-5 Damaged)
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

export function PlanningPage() {
  const { session, activeCampaignId, inventory, shelters, routes, planData, generateInitialPlan, refreshCampaignWorkspace, loading, error, clearError, lastUpdatedAt } =
    useWinterWiseStore();
  const assignments = planData?.currentSnapshot?.assignments || [];

  const [centreId, setCentreId] = useState("");
  const [shelterId, setShelterId] = useState("");
  const [travelMin, setTravelMin] = useState(30);

  const createRoute = async (e) => {
    e.preventDefault();
    const c = centreId || inventory.centres?.[0]?.centreId;
    const s = shelterId || shelters[0]?.shelterId;
    if (!c || !s) return;
    await api.createRoute(session, {
      campaignId: activeCampaignId,
      centreId: c,
      shelterId: s,
      travelMinutes: Number(travelMin) || 30,
    });
    await refreshCampaignWorkspace();
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-white">Distribution Planner &amp; Routes (OR-Tools)</h1>
        <button
          onClick={generateInitialPlan}
          disabled={!routes.length}
          className="rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 disabled:opacity-40"
        >
          Generate Initial Plan
        </button>
      </div>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />

      {activeCampaignId && (
        <form onSubmit={createRoute} className="flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
          <select value={centreId || inventory.centres?.[0]?.centreId || ""} onChange={(e) => setCentreId(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white">
            {(inventory.centres || []).map((c) => (
              <option key={c.centreId} value={c.centreId}>{c.name}</option>
            ))}
          </select>
          <select value={shelterId || shelters[0]?.shelterId || ""} onChange={(e) => setShelterId(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white">
            {shelters.map((s) => (
              <option key={s.shelterId} value={s.shelterId}>{s.name}</option>
            ))}
          </select>
          <input type="number" min={5} value={travelMin} onChange={(e) => setTravelMin(e.target.value)} className="w-24 rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white" />
          <button disabled={!inventory.centres?.length || !shelters.length} className="rounded bg-sky-500 px-3 py-1.5 font-semibold text-slate-950 disabled:opacity-40">
            Register Delivery Route ({routes.length})
          </button>
        </form>
      )}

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

import React, { useEffect, useState } from "react";
import { CheckCircle2, Flame, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { DelhiMap } from "../../components/DelhiMap.jsx";
import { DigitalTwinGraph } from "../../components/DigitalTwinGraph.jsx";
import { EmptyState, SimulatedBadge, StateBanner } from "../../components/StateBanner.jsx";
import { api } from "../../services/apiClient.js";
import { useWinterWiseStore } from "../../stores/useWinterWiseStore.js";

export function RecoveryWorkspacePage() {
  const navigate = useNavigate();
  const {
    session,
    activeCampaignId,
    volunteers,
    shelters,
    routes,
    inventory,
    planData,
    rippleImpact,
    recoveryOptions,
    loading,
    error,
    lastUpdatedAt,
    clearError,
    generateInitialPlan,
    triggerFogDisruption,
    submitApprovalDecision,
  } = useWinterWiseStore();

  const [eventType, setEventType] = useState("TRAIN_DELAY");
  const [affectedEntityId, setAffectedEntityId] = useState("");
  const [delayMinutes, setDelayMinutes] = useState(45);
  const [disruptionSource, setDisruptionSource] = useState("OPERATOR_REPORTED");
  const [selectedCandId, setSelectedCandId] = useState("");
  const [comment, setComment] = useState("Approved after independent verification");
  const [localOptions, setLocalOptions] = useState([]);
  const [localErr, setLocalErr] = useState(null);

  const activeAssignments = planData?.currentSnapshot?.assignments || [];
  const pendingApproval = planData?.pendingApprovals?.[0] || null;
  const optionsList = recoveryOptions.length ? recoveryOptions : localOptions;

  useEffect(() => {
    if (
      session &&
      activeCampaignId &&
      planData?.plan?.planId &&
      pendingApproval?.recoveryRunId &&
      !recoveryOptions.length
    ) {
      api
        .getRecoveryOptions(
          session,
          pendingApproval.recoveryRunId,
          activeCampaignId,
          planData.plan.planId
        )
        .then((res) => setLocalOptions(res.options || []))
        .catch(() => {});
    }
  }, [session, activeCampaignId, planData?.plan?.planId, pendingApproval?.recoveryRunId, recoveryOptions.length]);

  const effectiveTarget =
    affectedEntityId || volunteers[0]?.volunteerId || routes[0]?.routeId || "";
  const effectiveSelected =
    selectedCandId || optionsList[0]?.candidate_id || pendingApproval?.allowedCandidateIds?.[0] || "";
  const selectedOption =
    optionsList.find((o) => o.candidate_id === effectiveSelected) || optionsList[0];

  const canReportDisruption =
    session?.permissions?.includes("DISRUPTION_REPORT") ||
    [
      "Coordinator",
      "OPERATIONS_ADMIN",
      "SUPER_ADMIN",
      "LOGISTICS_MANAGER",
      "SHELTER_MANAGER",
      "COLLECTION_CENTRE_MANAGER",
      "VOLUNTEER_COORDINATOR",
    ].includes(session?.role);

  const canApproveRecovery =
    session?.permissions?.includes("RECOVERY_APPROVE") ||
    ["Coordinator", "OPERATIONS_ADMIN", "SUPER_ADMIN"].includes(session?.role);

  if (!planData) {
    return (
      <div className="space-y-4">
        <StateBanner loading={loading} error={localErr || error} onDismiss={() => { setLocalErr(null); clearError(); }} lastUpdatedAt={lastUpdatedAt} />
        <EmptyState
          title="No active operational plan loaded"
          description="Create centres, shelters, volunteers, and routes in Planning, then generate an initial distribution plan to unlock Recovery Workspace."
          actionLabel={routes.length ? "Generate Initial Plan" : "Go to Planning Setup"}
          onAction={async () => {
            if (!routes.length) {
              navigate("/planning");
              return;
            }
            try {
              await generateInitialPlan();
            } catch (ex) {
              setLocalErr(ex.message);
            }
          }}
        />
      </div>
    );
  }

  const graphNodes = rippleImpact?.nodes || planData.digitalTwin?.nodes || [];
  const graphEdges = rippleImpact?.edges || planData.digitalTwin?.edges || [];
  const affectedShelterIds = (rippleImpact?.shelter_impacts || []).map((s) => s.shelter_id);

  const handleTrigger = async () => {
    setLocalErr(null);
    if (!effectiveTarget) {
      setLocalErr("Select an affected volunteer or logistics route first.");
      return;
    }
    try {
      await triggerFogDisruption({
        eventType,
        affectedEntityId: effectiveTarget,
        delayMinutes,
        source: disruptionSource,
      });
    } catch (ex) {
      setLocalErr(ex.message);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-white">Recovery Workspace</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-400">
            <span>Plan {planData.plan.planId}</span>
            <span>· Version v{planData.plan.activeVersion}</span>
            <span>· Status: {planData.plan.status}</span>
            {disruptionSource === "SIMULATED" && <SimulatedBadge />}
          </div>
        </div>
        <StateBanner loading={loading} error={localErr || error} onDismiss={() => { setLocalErr(null); clearError(); }} lastUpdatedAt={lastUpdatedAt} />
      </div>

      {/* 4-ZONE RECOVERY WORKSPACE: LEFT | CENTRE | RIGHT */}
      <div className="grid gap-4 lg:grid-cols-12">
        {/* LEFT PANEL: Disruption Injector & Affected Entities */}
        <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-4 lg:col-span-3">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-amber-300">
              <Flame className="h-4 w-4" /> Disruption Trigger
            </h2>
            {disruptionSource === "SIMULATED" && <SimulatedBadge />}
          </div>
          <div className="space-y-2 text-xs">
            <label className="block text-slate-400">Disruption Type</label>
            <select
              value={eventType}
              onChange={(e) => setEventType(e.target.value)}
              className="w-full rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-slate-100"
            >
              <option value="TRAIN_DELAY">TRAIN_DELAY (Fog / Rail)</option>
              <option value="VOLUNTEER_DELAY">VOLUNTEER_DELAY</option>
              <option value="ROAD_CLOSURE">ROAD_CLOSURE</option>
              <option value="VEHICLE_BREAKDOWN">VEHICLE_BREAKDOWN</option>
              <option value="INVENTORY_SHORTAGE">INVENTORY_SHORTAGE</option>
            </select>

            <label className="block text-slate-400">Affected Volunteer / Route</label>
            <select
              value={effectiveTarget}
              onChange={(e) => setAffectedEntityId(e.target.value)}
              className="w-full rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-slate-100"
            >
              {volunteers.map((v) => (
                <option key={v.volunteerId} value={v.volunteerId}>
                  Volunteer: {v.nameHandle} ({v.volunteerId})
                </option>
              ))}
              {routes.map((r) => (
                <option key={r.routeId} value={r.routeId}>
                  Route: {r.centreId} → {r.shelterId} ({r.routeId})
                </option>
              ))}
              {!volunteers.length && !routes.length && (
                <option value="">No volunteers or routes in campaign</option>
              )}
            </select>

            <label className="block text-slate-400">Delay (minutes)</label>
            <select
              value={delayMinutes}
              onChange={(e) => setDelayMinutes(Number(e.target.value))}
              className="w-full rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-slate-100"
            >
              {[15, 30, 45, 60, 90, 120].map((m) => (
                <option key={m} value={m}>
                  +{m} minutes
                </option>
              ))}
            </select>

            <label className="block text-slate-400">Event Classification</label>
            <select
              value={disruptionSource}
              onChange={(e) => setDisruptionSource(e.target.value)}
              className="w-full rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-slate-100"
            >
              <option value="OPERATOR_REPORTED">OPERATOR_REPORTED (Live Incident)</option>
              <option value="SIMULATED">SIMULATED (Drill / Exercise)</option>
            </select>

            <button
              onClick={handleTrigger}
              disabled={!canReportDisruption || !effectiveTarget || loading}
              className="w-full rounded-lg bg-red-600 py-2 text-xs font-semibold text-white hover:bg-red-500 disabled:opacity-40"
            >
              {loading
                ? "Running Ripple & Solver..."
                : disruptionSource === "SIMULATED"
                  ? "Trigger Simulated Disruption"
                  : "Report Disruption & Generate Recovery"}
            </button>
            {!canReportDisruption && (
              <p className="text-[11px] text-amber-300">
                Your role ({session?.role}) is read-only for reporting disruptions.
              </p>
            )}
          </div>

          {rippleImpact && (
            <div className="space-y-2 border-t border-slate-800 pt-3 text-xs">
              <div className="font-semibold text-red-300">
                Ripple Severity: {rippleImpact.impact_severity}
              </div>
              <div className="text-slate-300">
                Affected Blankets: <strong>{rippleImpact.affected_blankets}</strong>
              </div>
              <div className="text-slate-300">
                At-Risk Beneficiaries: <strong>{rippleImpact.at_risk_beneficiaries}</strong>
              </div>
              <div className="space-y-1">
                {(rippleImpact.causal_paths || []).map((cp, i) => (
                  <div key={i} className="rounded bg-red-500/10 p-2 text-[11px] text-red-200">
                    {cp.reason}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* CENTRE PANEL: Map & Digital Twin Graph */}
        <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-4 lg:col-span-5">
          <h2 className="text-sm font-semibold text-slate-200">
            Operational Map &amp; Digital Twin Dependency Graph
          </h2>
          <DelhiMap
            centres={inventory.centres}
            shelters={shelters}
            assignments={selectedOption?.assignments || activeAssignments}
            affectedShelterIds={affectedShelterIds}
          />
          <DigitalTwinGraph nodes={graphNodes} edges={graphEdges} height={290} />
        </div>

        {/* RIGHT PANEL: Ranked Recovery Alternatives */}
        <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-4 lg:col-span-4">
          <h2 className="text-sm font-semibold text-slate-200">
            Minimum-Change Recovery Options
          </h2>
          {!optionsList.length ? (
            <p className="text-xs text-slate-400">
              Select a volunteer or route on the left and click &ldquo;Report Disruption &amp; Generate Recovery&rdquo; to calculate OR-Tools alternatives.
            </p>
          ) : (
            <div className="space-y-2.5">
              {optionsList.map((opt) => {
                const isSelected = opt.candidate_id === effectiveSelected;
                const verStatus = opt.verification?.status || "UNKNOWN";
                return (
                  <div
                    key={opt.candidate_id}
                    onClick={() => setSelectedCandId(opt.candidate_id)}
                    className={`cursor-pointer rounded-lg border p-3 text-xs transition ${
                      isSelected
                        ? "border-amber-400 bg-amber-500/10"
                        : "border-slate-700 bg-navy-950 hover:border-slate-600"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-white">{opt.strategy}</span>
                      <span
                        className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                          verStatus === "INVALID"
                            ? "bg-red-500/20 text-red-300"
                            : "bg-emerald-500/20 text-emerald-300"
                        }`}
                      >
                        {verStatus} · RQS {opt.metrics.rqs}
                      </span>
                    </div>
                    <div className="mt-2 grid grid-cols-2 gap-1 text-[11px] text-slate-300">
                      <span>Covered: {opt.metrics.people_covered}</span>
                      <span>Unmet: {opt.metrics.unmet_demand}</span>
                      <span>Late: {opt.metrics.late_deliveries}</span>
                      <span>Changes: {opt.metrics.changed_assignments}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {pendingApproval && canApproveRecovery && (
            <div className="space-y-2 border-t border-slate-800 pt-3">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-300">
                <ShieldAlert className="h-4 w-4" /> Pending Human Approval ({pendingApproval.approvalId})
              </div>
              <input
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Approval/rejection rationale"
                className="w-full rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-xs text-white"
              />
              <div className="flex gap-2">
                <button
                  onClick={async () => {
                    setLocalErr(null);
                    try {
                      await submitApprovalDecision({
                        approvalId: pendingApproval.approvalId,
                        decision: "APPROVE",
                        selectedCandidateId: effectiveSelected,
                        comment,
                      });
                    } catch (ex) {
                      setLocalErr(ex.message);
                    }
                  }}
                  disabled={!effectiveSelected || loading}
                  className="flex-1 rounded-lg bg-emerald-500 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
                >
                  Approve &amp; Apply
                </button>
                <button
                  onClick={async () => {
                    setLocalErr(null);
                    try {
                      await submitApprovalDecision({
                        approvalId: pendingApproval.approvalId,
                        decision: "REJECT",
                        comment,
                      });
                    } catch (ex) {
                      setLocalErr(ex.message);
                    }
                  }}
                  disabled={loading}
                  className="rounded-lg border border-red-500/40 bg-red-500/15 px-3 py-2 text-xs font-semibold text-red-200 hover:bg-red-500/25"
                >
                  Reject
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* BOTTOM PANEL: Independent Verification & Change Explainability Matrix */}
      {selectedOption && (
        <div className="grid gap-4 rounded-xl border border-slate-800 bg-navy-900 p-4 md:grid-cols-2">
          <div>
            <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-slate-200">
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
              Independent 10-Rule Verification ({selectedOption.verification?.status})
            </h3>
            <div className="grid grid-cols-2 gap-1.5 text-[11px]">
              {(selectedOption.verification?.checks || []).map((chk) => (
                <div
                  key={chk.rule}
                  className="flex items-center gap-1.5 rounded border border-slate-800 bg-navy-950 px-2 py-1"
                >
                  {chk.passed ? (
                    <CheckCircle2 className="h-3.5 w-3.5 flex-shrink-0 text-emerald-400" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5 flex-shrink-0 text-red-400" />
                  )}
                  <span className="truncate text-slate-200">{chk.rule}</span>
                </div>
              ))}
            </div>
          </div>

          <div>
            <h3 className="mb-2 text-sm font-semibold text-slate-200">
              Explainability Diff Matrix ({selectedOption.changes?.length || 0} changes)
            </h3>
            <div className="max-h-40 space-y-1.5 overflow-y-auto text-[11px]">
              {(selectedOption.changes || []).map((d, i) => (
                <div key={i} className="rounded border border-slate-800 bg-navy-950 p-2">
                  <div className="font-semibold text-amber-300">
                    {d.entity_id}: {d.previous_value} → {d.proposed_value}
                  </div>
                  <div className="text-slate-400">
                    Reason: {d.reason} · Benefit: {d.benefit}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

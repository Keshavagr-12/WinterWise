import React, { useState } from "react";
import { Bot, History, ShieldCheck } from "lucide-react";
import { DelhiMap } from "../../components/DelhiMap.jsx";
import { DigitalTwinGraph } from "../../components/DigitalTwinGraph.jsx";
import { SimulatedBadge, StateBanner } from "../../components/StateBanner.jsx";
import { useWinterWiseStore } from "../../stores/useWinterWiseStore.js";

export function NetworkDigitalTwinPage() {
  const { planData, rippleImpact, inventory, shelters, loading, error, clearError, lastUpdatedAt } =
    useWinterWiseStore();
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Operational Digital Twin</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />
      <DelhiMap
        centres={inventory.centres}
        shelters={shelters}
        assignments={planData?.currentSnapshot?.assignments || []}
      />
      <DigitalTwinGraph
        nodes={rippleImpact?.nodes || planData?.digitalTwin?.nodes || []}
        edges={rippleImpact?.edges || planData?.digitalTwin?.edges || []}
        height={420}
      />
    </div>
  );
}

export function BreakMyPlanPage() {
  const { runIsolatedWhatIf, lastSimulation, loading, error, clearError, lastUpdatedAt } =
    useWinterWiseStore();
  const [delayMinutes, setDelayMinutes] = useState(60);
  const [affectedEntityId, setAffectedEntityId] = useState("vol-ravi");
  const [disabledRoute, setDisabledRoute] = useState("");

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-white">Break My Plan (Isolated What-If)</h1>
        <SimulatedBadge />
      </div>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />
      <div className="flex flex-wrap gap-3 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
        <select
          value={affectedEntityId}
          onChange={(e) => setAffectedEntityId(e.target.value)}
          className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5"
        >
          <option value="vol-ravi">Volunteer Ravi (Train Delay)</option>
          <option value="vol-ananya">Volunteer Ananya</option>
          <option value="vol-arjun">Volunteer Arjun</option>
        </select>
        <select
          value={delayMinutes}
          onChange={(e) => setDelayMinutes(Number(e.target.value))}
          className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5"
        >
          {[15, 30, 45, 60].map((m) => (
            <option key={m} value={m}>
              Delay +{m}m
            </option>
          ))}
        </select>
        <input
          placeholder="Optional disabled route (e.g. rte-01)"
          value={disabledRoute}
          onChange={(e) => setDisabledRoute(e.target.value)}
          className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5"
        />
        <button
          onClick={() =>
            runIsolatedWhatIf({
              name: `What-If +${delayMinutes}m`,
              eventType: "TRAIN_DELAY",
              affectedEntityId,
              delayMinutes,
              disabledRouteIds: disabledRoute ? [disabledRoute] : [],
            })
          }
          className="rounded bg-amber-500 px-3.5 py-1.5 font-semibold text-slate-950"
        >
          Run Isolated Simulation
        </button>
      </div>

      {lastSimulation && (
        <div className="rounded-xl border border-emerald-500/30 bg-navy-900 p-4 text-xs space-y-2">
          <div className="font-semibold text-emerald-300">
            Isolated Scenario Complete (Live Campaign Unmodified · Source v{lastSimulation.sourceVersion})
          </div>
          <div>
            Affected Blankets: {lastSimulation.ripple?.affected_blankets} · Recovery Options:{" "}
            {lastSimulation.recovery?.candidates?.length || 0}
          </div>
        </div>
      )}
    </div>
  );
}

export function RippleViewPage() {
  const { rippleImpact, loading, error, clearError, lastUpdatedAt } = useWinterWiseStore();
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Ripple Impact Engine</h1>
      <StateBanner loading={loading} error={error} onDismiss={clearError} lastUpdatedAt={lastUpdatedAt} />
      {rippleImpact ? (
        <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
          <div className="text-amber-300 font-semibold">
            Severity: {rippleImpact.impact_severity} · {rippleImpact.affected_blankets} Blankets Affected
          </div>
          {(rippleImpact.shelter_impacts || []).map((sh) => (
            <div key={sh.shelter_id} className="rounded border border-slate-800 bg-navy-950 p-3">
              <strong>{sh.shelter_name}</strong> — {sh.affected_blankets} blankets, {sh.at_risk_beneficiaries} at risk (+
              {sh.projected_delay_minutes}m)
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-slate-400">Trigger a disruption in Recovery Workspace to view causal ripple paths.</p>
      )}
    </div>
  );
}

export function VerificationPage() {
  const { recoveryOptions, planData } = useWinterWiseStore();
  const ver = recoveryOptions[0]?.verification || planData?.currentSnapshot?.verification;
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Independent 10-Rule Verification</h1>
      {ver ? (
        <div className="rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs space-y-2">
          <div className="flex items-center gap-2 font-semibold text-emerald-300">
            <ShieldCheck className="h-4 w-4" /> Verdict: {ver.status} (v{ver.verifier_version})
          </div>
          {(ver.checks || []).map((c) => (
            <div key={c.rule} className="flex justify-between rounded border border-slate-800 bg-navy-950 p-2">
              <span className="font-mono">{c.rule}</span>
              <span className={c.passed ? "text-emerald-400" : "text-red-400"}>
                {c.passed ? "PASS" : "FAIL"} — {c.explanation}
              </span>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-slate-400">No verification report available yet.</p>
      )}
    </div>
  );
}

export function ApprovalsPage() {
  const { planData, recoveryOptions, submitApprovalDecision, session } = useWinterWiseStore();
  const pending = planData?.pendingApprovals || [];
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-white">Coordinator Human Approval Queue</h1>
      {!pending.length ? (
        <p className="text-xs text-slate-400">No pending Step Functions human approval tasks.</p>
      ) : (
        pending.map((a) => (
          <div key={a.approvalId} className="rounded-xl border border-amber-500/40 bg-navy-900 p-4 text-xs space-y-2">
            <div className="font-semibold text-amber-300">
              {a.approvalId} · Status: {a.status} · Source v{a.sourceVersion}
            </div>
            <div>Expires: {a.expiresAt}</div>
            {session?.role === "Coordinator" && (
              <button
                onClick={() =>
                  submitApprovalDecision({
                    approvalId: a.approvalId,
                    decision: "APPROVE",
                    selectedCandidateId: recoveryOptions[0]?.candidate_id || a.allowedCandidateIds[0],
                    comment: "Approved from Approvals Queue",
                  })
                }
                className="rounded bg-emerald-500 px-3 py-1.5 font-semibold text-slate-950"
              >
                Approve Top Verified Plan
              </button>
            )}
          </div>
        ))
      )}
    </div>
  );
}

export function AssistantPage() {
  const { chatMessages, sendChat, loading, error, clearError } = useWinterWiseStore();
  const [input, setInput] = useState("");
  const [language, setLanguage] = useState("en");

  const submit = async (e) => {
    e.preventDefault();
    if (!input.trim()) return;
    const txt = input;
    setInput("");
    await sendChat(txt, language);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="flex items-center gap-2 text-xl font-bold text-white">
          <Bot className="h-5 w-5 text-amber-400" /> Bilingual Operations Assistant (EN / हिंदी)
        </h1>
        <select
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
          className="rounded border border-slate-700 bg-navy-900 px-2.5 py-1 text-xs"
        >
          <option value="en">English</option>
          <option value="hi">Hindi (हिंदी)</option>
        </select>
      </div>
      <StateBanner loading={loading} error={error} onDismiss={clearError} />
      <div className="h-80 space-y-2 overflow-y-auto rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
        {chatMessages.map((m, i) => (
          <div
            key={i}
            className={`rounded-lg p-3 ${
              m.role === "user" ? "ml-12 bg-slate-800 text-white" : "mr-12 bg-navy-950 border border-slate-800 text-slate-200"
            }`}
          >
            <div className="whitespace-pre-wrap">{m.text}</div>
            {m.toolCalls?.length > 0 && (
              <div className="mt-1.5 text-[10px] text-amber-300">
                Authorized Tools Used: {m.toolCalls.map((t) => t.tool).join(", ")}
              </div>
            )}
          </div>
        ))}
      </div>
      <form onSubmit={submit} className="flex gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask: What if Ravi cannot come? / Ravi nahi aaya toh kaunse shelters affect honge?"
          className="flex-1 rounded-lg border border-slate-700 bg-navy-900 px-3 py-2 text-xs text-white"
        />
        <button className="rounded-lg bg-amber-500 px-4 py-2 text-xs font-semibold text-slate-950">
          Ask Assistant
        </button>
      </form>
    </div>
  );
}

export function ReplayPage() {
  const { auditEvents, replayVersions } = useWinterWiseStore();
  return (
    <div className="space-y-4">
      <h1 className="flex items-center gap-2 text-xl font-bold text-white">
        <History className="h-5 w-5 text-emerald-400" /> Append-Only Audit &amp; Operational Replay
      </h1>
      {replayVersions.length > 0 && (
        <div className="grid gap-3 md:grid-cols-2">
          {replayVersions.map((v) => (
            <div key={v.SK} className="rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
              <div className="font-semibold text-emerald-300">
                Plan Version v{v.version} ({v.solverStatus})
              </div>
              <div className="mt-1 text-slate-300">
                Delivered: {v.metrics?.total_delivered} · Unmet: {v.metrics?.unmet_demand} · RQS: {v.metrics?.rqs}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="space-y-2 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
        {auditEvents.map((e) => (
          <div key={e.eventId} className="flex flex-wrap justify-between border-b border-slate-800 pb-2">
            <div>
              <span className="font-semibold text-amber-300">{e.eventType}</span>{" "}
              <span className="text-slate-400">({e.stage})</span> · Actor: {e.actor}
            </div>
            <div className="font-mono text-[11px] text-slate-400">{e.timestamp}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function SettingsPage() {
  const { session } = useWinterWiseStore();
  return (
    <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-5 text-xs">
      <h1 className="text-lg font-bold text-white">Settings &amp; Security Context</h1>
      <div>Caller Identity: {session?.sub}</div>
      <div>Role: {session?.role}</div>
      <div>Tenant: {session?.tenantId}</div>
      <div>Auth Mode: {session?.mode}</div>
    </div>
  );
}

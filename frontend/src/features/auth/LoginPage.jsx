import React, { useState } from "react";
import { ShieldCheck } from "lucide-react";
import { AUTH_MODE, signInCognito } from "../../services/authConfig.js";
import { useWinterWiseStore } from "../../stores/useWinterWiseStore.js";

export function LoginPage() {
  const { setSession } = useWinterWiseStore();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [tenantId, setTenantId] = useState("tenant-delhi");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);

  const handleCognito = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const sess = await signInCognito(username, password);
      setSession(sess);
    } catch (ex) {
      setErr(ex.message || "Cognito authentication failed");
    } finally {
      setBusy(false);
    }
  };

  const loginLocal = (role, volunteerId = null) => {
    setSession({
      sub: volunteerId ? `sub-${volunteerId}` : `coord-${role.toLowerCase()}`,
      email: `${role.toLowerCase()}@winterwise.local`,
      tenantId,
      role,
      volunteerId,
      mode: "local",
    });
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-navy-950 p-6">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-navy-900 p-7 shadow-2xl">
        <div className="flex items-center gap-2 text-amber-400">
          <ShieldCheck className="h-6 w-6" />
          <span className="text-lg font-bold tracking-wider">WINTERWISE</span>
        </div>
        <h1 className="mt-2 text-xl font-semibold text-white">
          Humanitarian Logistics Command
        </h1>
        <p className="mt-1 text-xs text-slate-400">
          Blanket Run · Fog Mode · Self-Repairing Operational Intelligence
        </p>

        {err && (
          <div className="mt-4 rounded-lg border border-red-500/40 bg-red-500/10 p-2.5 text-xs text-red-200">
            {err}
          </div>
        )}

        {AUTH_MODE === "cognito" ? (
          <form onSubmit={handleCognito} className="mt-5 space-y-3">
            <input
              type="email"
              required
              placeholder="Coordinator / Volunteer Email"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-white"
            />
            <input
              type="password"
              required
              placeholder="Password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-white"
            />
            <button
              disabled={busy}
              className="w-full rounded-lg bg-amber-500 py-2 text-sm font-semibold text-slate-950 hover:bg-amber-400"
            >
              {busy ? "Signing in..." : "Sign in with Amazon Cognito"}
            </button>
          </form>
        ) : (
          <div className="mt-5 space-y-3">
            <div>
              <label className="block text-[11px] text-slate-400">Tenant Scope (LOCAL_DEV_ONLY)</label>
              <input
                value={tenantId}
                onChange={(e) => setTenantId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-slate-200"
              />
            </div>
            <button
              onClick={() => loginLocal("Coordinator")}
              className="w-full rounded-lg bg-amber-500 py-2.5 text-xs font-semibold text-slate-950 hover:bg-amber-400"
            >
              Enter as Coordinator (Full Command & Approvals)
            </button>
            <button
              onClick={() => loginLocal("Volunteer", "vol-ravi")}
              className="w-full rounded-lg border border-slate-700 bg-navy-800 py-2.5 text-xs font-semibold text-slate-100 hover:bg-navy-700"
            >
              Enter as Volunteer (Ravi Kumar — Mobile Portal)
            </button>
            <button
              onClick={() => loginLocal("Auditor")}
              className="w-full rounded-lg border border-slate-700 bg-navy-950 py-2.5 text-xs font-semibold text-slate-300 hover:bg-navy-800"
            >
              Enter as Auditor (Read-Only Replay & Verification)
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

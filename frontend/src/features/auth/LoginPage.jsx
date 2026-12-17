import React, { useState } from "react";
import { ShieldCheck } from "lucide-react";
import {
  AUTH_MODE,
  completeCognitoPasswordReset,
  confirmCognitoSignUp,
  registerCognito,
  requestCognitoPasswordReset,
  signInCognito,
} from "../../services/authConfig.js";
import { api } from "../../services/apiClient.js";
import { useWinterWiseStore } from "../../stores/useWinterWiseStore.js";

const ROLES = [
  "OPERATIONS_ADMIN",
  "LOGISTICS_MANAGER",
  "SHELTER_MANAGER",
  "COLLECTION_CENTRE_MANAGER",
  "VOLUNTEER_COORDINATOR",
  "VOLUNTEER",
  "AUDITOR",
  "READ_ONLY_VIEWER",
  "SUPER_ADMIN",
];

export function LoginPage() {
  const { setSession } = useWinterWiseStore();
  const [tab, setTab] = useState("login"); // login | register | verify | forgot
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [tenantId, setTenantId] = useState("");
  const [volunteerId, setVolunteerId] = useState("");
  const [code, setCode] = useState("");

  // Local test harness inputs (only rendered when VITE_AUTH_MODE=local)
  const [localSub, setLocalSub] = useState("");
  const [localTenant, setLocalTenant] = useState("");
  const [localRole, setLocalRole] = useState("OPERATIONS_ADMIN");
  const [localVolId, setLocalVolId] = useState("");

  const [err, setErr] = useState(null);
  const [info, setInfo] = useState(null);
  const [busy, setBusy] = useState(false);

  const handleCognitoLogin = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const sess = await signInCognito(email, password);
      const profile = await api.authMe(sess).catch(() => null);
      setSession({
        ...sess,
        permissions: profile?.permissions || [],
        role: profile?.roles?.[0] || sess.role,
      });
    } catch (ex) {
      setErr(ex.message || "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  const handleRegister = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await registerCognito(email, password, tenantId, volunteerId);
      setInfo("Account created. Enter the email verification code below.");
      setTab("verify");
    } catch (ex) {
      setErr(ex.message || "Registration failed");
    } finally {
      setBusy(false);
    }
  };

  const handleVerify = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await confirmCognitoSignUp(email, code);
      setInfo("Email verified. You may now sign in.");
      setTab("login");
    } catch (ex) {
      setErr(ex.message || "Verification failed");
    } finally {
      setBusy(false);
    }
  };

  const handleForgot = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      if (!code) {
        await requestCognitoPasswordReset(email);
        setInfo("Reset code sent to email if account exists. Enter code & new password.");
      } else {
        await completeCognitoPasswordReset(email, code, password);
        setInfo("Password updated. Sign in with your new password.");
        setTab("login");
      }
    } catch (ex) {
      setErr(ex.message || "Password reset failed");
    } finally {
      setBusy(false);
    }
  };

  const handleLocalDevLogin = async (e) => {
    e.preventDefault();
    setErr(null);
    if (!localSub.trim() || !localTenant.trim()) {
      setErr("Both Operator Sub/ID and Organization Tenant ID are required.");
      return;
    }
    const candidateSession = {
      sub: localSub.trim(),
      email: email.trim() || `${localSub.trim()}@local.winterwise`,
      tenantId: localTenant.trim(),
      role: localRole,
      volunteerId: localVolId.trim() || null,
      mode: "local",
    };
    setBusy(true);
    try {
      const profile = await api.authMe(candidateSession);
      setSession({
        ...candidateSession,
        roles: profile.roles,
        permissions: profile.permissions,
      });
    } catch (ex) {
      setErr(ex.message || "Backend rejected session context");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-navy-950 p-6">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-navy-900 p-7 shadow-2xl">
        <div className="flex items-center gap-2 text-amber-400">
          <ShieldCheck className="h-6 w-6" />
          <span className="text-lg font-bold tracking-wider">WINTERWISE</span>
        </div>
        <h1 className="mt-2 text-xl font-semibold text-white">
          Operational Authentication
        </h1>
        <p className="mt-1 text-xs text-slate-400">
          Blanket Run · Fog Mode (Indian Railways) · Self-Repairing Intelligence
        </p>

        {err && (
          <div className="mt-4 rounded-lg border border-red-500/40 bg-red-500/10 p-2.5 text-xs text-red-200">
            {err}
          </div>
        )}
        {info && (
          <div className="mt-4 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-2.5 text-xs text-emerald-200">
            {info}
          </div>
        )}

        {AUTH_MODE === "cognito" ? (
          <div className="mt-4 space-y-4">
            <div className="flex gap-1.5 text-[11px]">
              {[
                ["login", "Sign In"],
                ["register", "Register"],
                ["verify", "Verify Email"],
                ["forgot", "Reset Password"],
              ].map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setTab(k)}
                  className={`rounded px-2.5 py-1 ${
                    tab === k ? "bg-amber-500 text-slate-950 font-semibold" : "bg-navy-950 text-slate-300"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {tab === "login" && (
              <form onSubmit={handleCognitoLogin} className="space-y-3">
                <input
                  type="email"
                  required
                  placeholder="Work Email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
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
            )}

            {tab === "register" && (
              <form onSubmit={handleRegister} className="space-y-3">
                <input
                  type="email"
                  required
                  placeholder="Work Email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                />
                <input
                  type="password"
                  required
                  minLength={10}
                  placeholder="Password (min 10 chars, upper+lower+digit)"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                />
                <input
                  required
                  placeholder="Organization Tenant ID"
                  value={tenantId}
                  onChange={(e) => setTenantId(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                />
                <input
                  placeholder="Optional Linked Volunteer ID"
                  value={volunteerId}
                  onChange={(e) => setVolunteerId(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                />
                <button
                  disabled={busy}
                  className="w-full rounded-lg bg-emerald-500 py-2 text-xs font-semibold text-slate-950"
                >
                  Register Account
                </button>
              </form>
            )}

            {tab === "verify" && (
              <form onSubmit={handleVerify} className="space-y-3">
                <input
                  type="email"
                  required
                  placeholder="Email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                />
                <input
                  required
                  placeholder="Verification Code"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                />
                <button className="w-full rounded-lg bg-amber-500 py-2 text-xs font-semibold text-slate-950">
                  Confirm Email
                </button>
              </form>
            )}

            {tab === "forgot" && (
              <form onSubmit={handleForgot} className="space-y-3">
                <input
                  type="email"
                  required
                  placeholder="Registered Email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                />
                <input
                  placeholder="OTP Code (leave blank first to request code)"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                />
                {code && (
                  <input
                    type="password"
                    required
                    minLength={10}
                    placeholder="New Password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
                  />
                )}
                <button className="w-full rounded-lg bg-amber-500 py-2 text-xs font-semibold text-slate-950">
                  {code ? "Confirm Password Reset" : "Send Reset Code"}
                </button>
              </form>
            )}
          </div>
        ) : (
          <form onSubmit={handleLocalDevLogin} className="mt-5 space-y-3">
            <div className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-[11px] text-amber-200">
              LOCAL DEV MODE ONLY: Configure Cognito (`VITE_AUTH_MODE=cognito`) before production deployment.
            </div>
            <input
              required
              placeholder="Operator ID / Sub (e.g. ops-user-1)"
              value={localSub}
              onChange={(e) => setLocalSub(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
            />
            <input
              required
              placeholder="Organization Tenant ID (e.g. org-relief-01)"
              value={localTenant}
              onChange={(e) => setLocalTenant(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
            />
            <select
              value={localRole}
              onChange={(e) => setLocalRole(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
            >
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
            {localRole === "VOLUNTEER" && (
              <input
                required
                placeholder="Linked Volunteer ID (e.g. vol-abc123)"
                value={localVolId}
                onChange={(e) => setLocalVolId(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-white"
              />
            )}
            <button
              disabled={busy}
              className="w-full rounded-lg bg-amber-500 py-2 text-xs font-semibold text-slate-950 hover:bg-amber-400"
            >
              {busy ? "Verifying..." : "Authenticate Local Session"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

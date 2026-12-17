/**
 * Real backend API client for WINTERWISE (FastAPI / API Gateway HTTP API).
 * Zero mock fallbacks: every call hits live backend endpoints.
 */

const BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

function makeIdempotencyKey(prefix = "web") {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export function buildAuthHeaders(session) {
  if (!session) return {};
  if (session.jwtToken) {
    return { Authorization: `Bearer ${session.jwtToken}` };
  }
  // LOCAL_DEV_ONLY auth headers for local Vite + FastAPI dev server
  const headers = {
    "X-Local-User-Sub": session.sub || "coord-demo",
    "X-Local-Tenant-Id": session.tenantId || "tenant-delhi",
    "X-Local-Roles": session.role || "Coordinator",
  };
  if (session.volunteerId) {
    headers["X-Local-Volunteer-Id"] = session.volunteerId;
  }
  return headers;
}

export async function apiRequest(path, { method = "GET", body = null, session = null, idempotent = false } = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...buildAuthHeaders(session),
  };
  if (idempotent) {
    headers["Idempotency-Key"] = makeIdempotencyKey(method.toLowerCase());
  }

  const resp = await fetch(`${BASE_URL}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });

  const payload = await resp.json().catch(() => ({
    success: false,
    error: { code: "INVALID_JSON", message: `HTTP ${resp.status}`, requestId: "unknown" },
  }));

  if (!resp.ok || payload.success === false) {
    const err = payload.error || {};
    const error = new Error(err.message || `Request failed (${resp.status})`);
    error.code = err.code || `HTTP_${resp.status}`;
    error.status = resp.status;
    error.requestId = err.requestId;
    throw error;
  }

  return payload.data;
}

export const api = {
  health: () => apiRequest("/health"),
  listCampaigns: (session) => apiRequest("/campaigns", { session }),
  createCampaign: (session, payload) =>
    apiRequest("/campaigns", { method: "POST", body: payload, session }),
  getCampaign: (session, id) => apiRequest(`/campaigns/${id}`, { session }),
  listShelters: (session, campaignId) =>
    apiRequest(`/shelters?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  createShelter: (session, payload) =>
    apiRequest("/shelters", { method: "POST", body: payload, session }),
  listVolunteers: (session, campaignId) =>
    apiRequest(`/volunteers?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  createVolunteer: (session, payload) =>
    apiRequest("/volunteers", { method: "POST", body: payload, session }),
  getInventory: (session, campaignId) =>
    apiRequest(`/inventory?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  createBundles: (session, payload) =>
    apiRequest("/inventory/bundles", { method: "POST", body: payload, session }),
  claimBundle: (session, payload) =>
    apiRequest("/claims", { method: "POST", body: payload, session, idempotent: true }),
  generatePlan: (session, payload) =>
    apiRequest("/plans/generate", { method: "POST", body: payload, session }),
  getPlan: (session, planId, campaignId) =>
    apiRequest(`/plans/${planId}?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  createScenario: (session, payload) =>
    apiRequest("/scenarios", { method: "POST", body: payload, session }),
  addDisruption: (session, scenarioOrPlanId, payload) =>
    apiRequest(`/scenarios/${scenarioOrPlanId}/disruptions`, {
      method: "POST",
      body: payload,
      session,
      idempotent: true,
    }),
  simulateScenario: (session, scenarioId, payload) =>
    apiRequest(`/scenarios/${scenarioId}/simulate`, { method: "POST", body: payload, session }),
  getImpact: (session, scenarioOrPlanId, campaignId) =>
    apiRequest(`/scenarios/${scenarioOrPlanId}/impact?campaignId=${encodeURIComponent(campaignId)}`, {
      session,
    }),
  generateRecovery: (session, payload) =>
    apiRequest("/recovery/generate", { method: "POST", body: payload, session }),
  getRecoveryOptions: (session, runId, campaignId, planId) =>
    apiRequest(
      `/recovery/${runId}/options?campaignId=${encodeURIComponent(campaignId)}&planId=${encodeURIComponent(planId)}`,
      { session }
    ),
  verifyRecovery: (session, runId, payload) =>
    apiRequest(`/recovery/${runId}/verify`, { method: "POST", body: payload, session }),
  approveRecovery: (session, approvalId, payload) =>
    apiRequest(`/approvals/${approvalId}/approve`, { method: "POST", body: payload, session }),
  rejectRecovery: (session, approvalId, payload) =>
    apiRequest(`/approvals/${approvalId}/reject`, { method: "POST", body: payload, session }),
  getAudit: (session, campaignId, planId = "", mode = "audit") => {
    const qs = new URLSearchParams({ campaignId, mode });
    if (planId) qs.set("planId", planId);
    return apiRequest(`/audit?${qs.toString()}`, { session });
  },
  sendAssistantMessage: (session, payload) =>
    apiRequest("/assistant/message", { method: "POST", body: payload, session }),
};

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
  if (!session.sub || !session.tenantId) {
    return {};
  }
  // LOCAL_DEV_ONLY auth headers for explicit local dev/test mode
  const headers = {
    "X-Local-User-Sub": session.sub,
    "X-Local-Tenant-Id": session.tenantId,
    "X-Local-Roles": session.role || "READ_ONLY_VIEWER",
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
  authMe: (session) => apiRequest("/auth/me", { session }),
  logout: (session) => apiRequest("/auth/logout", { method: "POST", session }),

  listCampaigns: (session) => apiRequest("/campaigns", { session }),
  createCampaign: (session, payload) =>
    apiRequest("/campaigns", { method: "POST", body: payload, session }),
  getCampaign: (session, id) => apiRequest(`/campaigns/${id}`, { session }),

  listShelters: (session, campaignId) =>
    apiRequest(`/shelters?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  createShelter: (session, payload) =>
    apiRequest("/shelters", { method: "POST", body: payload, session }),
  updateShelterDemand: (session, shelterId, payload) =>
    apiRequest(`/shelters/${shelterId}/demand`, { method: "POST", body: payload, session }),

  listVolunteers: (session, campaignId) =>
    apiRequest(`/volunteers?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  createVolunteer: (session, payload) =>
    apiRequest("/volunteers", { method: "POST", body: payload, session }),

  getInventory: (session, campaignId) =>
    apiRequest(`/inventory?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  createCentre: (session, payload) =>
    apiRequest("/inventory/centres", { method: "POST", body: payload, session }),
  reconcileInventory: (session, payload) =>
    apiRequest("/inventory/reconcile", { method: "POST", body: payload, session }),
  createBundles: (session, payload) =>
    apiRequest("/inventory/bundles", { method: "POST", body: payload, session }),
  claimBundle: (session, payload) =>
    apiRequest("/claims", { method: "POST", body: payload, session, idempotent: true }),

  listRoutes: (session, campaignId) =>
    apiRequest(`/routes?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  createRoute: (session, payload) =>
    apiRequest("/routes", { method: "POST", body: payload, session }),

  listPlans: (session, campaignId) =>
    apiRequest(`/plans?campaignId=${encodeURIComponent(campaignId)}`, { session }),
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
  listNotifications: (session, campaignId) =>
    apiRequest(`/notifications?campaignId=${encodeURIComponent(campaignId)}`, { session }),
  sendAssistantMessage: (session, payload) =>
    apiRequest("/assistant/message", { method: "POST", body: payload, session }),

  // Indian Railways FOG MODE APIs
  railwayProvidersHealth: (session) => apiRequest("/railway/providers/health", { session }),
  railwaySearchTrains: (session, q) =>
    apiRequest(`/railway/trains/search?q=${encodeURIComponent(q)}`, { session }),
  railwaySearchStations: (session, q) =>
    apiRequest(`/railway/stations/search?q=${encodeURIComponent(q)}`, { session }),
  railwayTrainSchedule: (session, trainNo) =>
    apiRequest(`/railway/trains/${encodeURIComponent(trainNo)}/schedule`, { session }),
  railwayTrainLive: (session, trainNo, journeyDate, campaignId = "") => {
    const qs = new URLSearchParams({ journeyDate });
    if (campaignId) qs.set("campaignId", campaignId);
    return apiRequest(`/railway/trains/${encodeURIComponent(trainNo)}/live?${qs.toString()}`, { session });
  },
  railwayStationBoard: (session, stationCode, windowHours = 8) =>
    apiRequest(`/railway/stations/${encodeURIComponent(stationCode)}/board?windowHours=${windowHours}`, { session }),
  railwaySearchRoutes: (session, payload) =>
    apiRequest("/railway/routes/search", { method: "POST", body: payload, session }),
  railwayEvaluateConnection: (session, payload, campaignId = "") => {
    const q = campaignId ? `?campaignId=${encodeURIComponent(campaignId)}` : "";
    return apiRequest(`/railway/connections/evaluate${q}`, { method: "POST", body: payload, session });
  },
  railwayImportTimetable: (session, payload) =>
    apiRequest("/railway/reference/timetables/import", { method: "POST", body: payload, session }),
  railwayListTimetables: (session) => apiRequest("/railway/reference/timetables", { session }),
  railwayRollbackTimetable: (session, versionId) =>
    apiRequest(`/railway/reference/timetables/${encodeURIComponent(versionId)}/rollback`, {
      method: "POST",
      session,
    }),
  railwayListDisruptions: (session, campaignId = "") => {
    const q = campaignId ? `?campaignId=${encodeURIComponent(campaignId)}` : "";
    return apiRequest(`/railway/disruptions${q}`, { session });
  },
  railwayApplyDisruptionToCampaign: (session, payload) =>
    apiRequest("/railway/disruptions/apply-to-campaign", { method: "POST", body: payload, session }),
};

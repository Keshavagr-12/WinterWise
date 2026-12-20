import { create } from "zustand";
import { api } from "../services/apiClient.js";
import { signOutCognito } from "../services/authConfig.js";

export const useWinterWiseStore = create((set, get) => ({
  session: null,
  systemHealth: null,
  campaigns: [],
  activeCampaignId: null,
  campaignDetails: null,
  shelters: [],
  volunteers: [],
  inventory: { centres: [], bundles: [], summary: {} },
  routes: [],
  notifications: [],
  railwayProviders: [],
  activePlanId: null,
  planData: null,
  rippleImpact: null,
  recoveryRunId: null,
  recoveryOptions: [],
  scenarios: [],
  lastSimulation: null,
  auditEvents: [],
  replayVersions: [],
  chatMessages: [],
  loading: false,
  error: null,
  lastUpdatedAt: null,

  setSession: (session) => set({ session }),
  logoutSession: async () => {
    const { session } = get();
    try {
      if (session) await api.logout(session).catch(() => {});
      await signOutCognito().catch(() => {});
    } finally {
      set({
        session: null,
        campaigns: [],
        activeCampaignId: null,
        campaignDetails: null,
        shelters: [],
        volunteers: [],
        inventory: { centres: [], bundles: [], summary: {} },
        routes: [],
        notifications: [],
        planData: null,
      });
    }
  },
  clearError: () => set({ error: null }),
  setActiveCampaignId: (id) =>
    set({
      activeCampaignId: id,
      activePlanId: null,
      planData: null,
      rippleImpact: null,
      recoveryOptions: [],
      recoveryRunId: null,
    }),

  refreshCampaignWorkspace: async () => {
    const { session, activeCampaignId, activePlanId } = get();
    if (!session) return;
    set({ loading: true, error: null });
    try {
      const [health, camps, railHealth] = await Promise.all([
        api.health().catch(() => null),
        api.listCampaigns(session),
        api.railwayProvidersHealth(session).catch(() => ({ providers: [] })),
      ]);
      const list = camps.items || [];
      const cid =
        list.find((c) => c.campaignId === activeCampaignId)?.campaignId ||
        list[0]?.campaignId ||
        null;

      if (!list.length || !cid) {
        set({
          systemHealth: health,
          railwayProviders: railHealth?.providers || [],
          campaigns: [],
          activeCampaignId: null,
          campaignDetails: null,
          shelters: [],
          volunteers: [],
          inventory: { centres: [], bundles: [], summary: {} },
          routes: [],
          notifications: [],
          loading: false,
          lastUpdatedAt: new Date().toISOString(),
        });
        return;
      }

      const [details, sh, vol, inv, rtes, aud, notifs] = await Promise.all([
        api.getCampaign(session, cid),
        api.listShelters(session, cid),
        api.listVolunteers(session, cid),
        api.getInventory(session, cid),
        api.listRoutes(session, cid).catch(() => ({ items: [] })),
        api.getAudit(session, cid, activePlanId || "", "replay"),
        api.listNotifications(session, cid).catch(() => ({ items: [] })),
      ]);

      const resolvedPlanId = activePlanId || details?.stats?.latestPlanId || null;
      let planData = null;
      if (resolvedPlanId) {
        planData = await api.getPlan(session, resolvedPlanId, cid).catch(() => null);
      }

      set({
        systemHealth: health,
        railwayProviders: railHealth?.providers || [],
        campaigns: list,
        activeCampaignId: cid,
        activePlanId: planData?.plan?.planId || resolvedPlanId,
        campaignDetails: details,
        shelters: sh.items || [],
        volunteers: vol.items || [],
        inventory: inv,
        routes: rtes.items || [],
        auditEvents: aud.events || [],
        replayVersions: aud.planVersions || [],
        notifications: notifs.items || [],
        planData,
        loading: false,
        lastUpdatedAt: new Date().toISOString(),
      });
    } catch (err) {
      set({ error: err.message, loading: false });
    }
  },

  generateInitialPlan: async ({ strictDemand = false } = {}) => {
    const { session, activeCampaignId } = get();
    set({ loading: true, error: null });
    try {
      const data = await api.generatePlan(session, {
        campaignId: activeCampaignId,
        horizonMinutes: 240,
        strictDemand,
      });
      const pid = data.plan.planId;
      const fullPlan = await api.getPlan(session, pid, activeCampaignId);
      set({
        activePlanId: pid,
        planData: fullPlan,
        rippleImpact: null,
        recoveryOptions: [],
        recoveryRunId: null,
        loading: false,
        lastUpdatedAt: new Date().toISOString(),
      });
      await get().refreshCampaignWorkspace();
      return data;
    } catch (err) {
      set({ error: err.message, loading: false });
      throw err;
    }
  },

  triggerFogDisruption: async ({ eventType, affectedEntityId, delayMinutes, source = "OPERATOR_REPORTED" }) => {
    const { session, activeCampaignId, activePlanId } = get();
    if (!activePlanId) throw new Error("Generate an initial plan first");
    set({ loading: true, error: null });
    try {
      const res = await api.addDisruption(session, activePlanId, {
        campaignId: activeCampaignId,
        eventType,
        affectedEntityId,
        severity: "CRITICAL",
        delayMinutes: Number(delayMinutes),
        source,
        triggerLiveRecovery: true,
      });
      const [fullPlan, impact] = await Promise.all([
        api.getPlan(session, activePlanId, activeCampaignId),
        api.getImpact(session, activePlanId, activeCampaignId),
      ]);
      const runId = res.workflow?.recoveryRunId;
      let options = [];
      if (runId) {
        const optRes = await api.getRecoveryOptions(session, runId, activeCampaignId, activePlanId);
        options = optRes.options || [];
      }
      set({
        planData: fullPlan,
        rippleImpact: impact,
        recoveryRunId: runId || null,
        recoveryOptions: options,
        loading: false,
        lastUpdatedAt: new Date().toISOString(),
      });
      await get().refreshCampaignWorkspace();
      return res;
    } catch (err) {
      set({ error: err.message, loading: false });
      throw err;
    }
  },

  submitApprovalDecision: async ({ approvalId, decision, selectedCandidateId, comment }) => {
    const { session, activeCampaignId, activePlanId } = get();
    set({ loading: true, error: null });
    try {
      const res =
        decision === "APPROVE"
          ? await api.approveRecovery(session, approvalId, {
              campaignId: activeCampaignId,
              planId: activePlanId,
              selectedCandidateId,
              comment: comment || "Approved by Coordinator",
            })
          : await api.rejectRecovery(session, approvalId, {
              campaignId: activeCampaignId,
              planId: activePlanId,
              comment: comment || "Rejected by Coordinator",
            });
      await get().refreshCampaignWorkspace();
      return res;
    } catch (err) {
      set({ error: err.message, loading: false });
      throw err;
    }
  },

  runIsolatedWhatIf: async ({ name, eventType, affectedEntityId, delayMinutes, disabledRouteIds }) => {
    const { session, activeCampaignId, activePlanId } = get();
    if (!activePlanId) throw new Error("Generate an initial plan first");
    set({ loading: true, error: null });
    try {
      const sc = await api.createScenario(session, {
        campaignId: activeCampaignId,
        basePlanId: activePlanId,
        name,
        description: "Isolated Break My Plan simulation",
      });
      const sid = sc.scenario.scenarioId;
      await api.addDisruption(session, sid, {
        campaignId: activeCampaignId,
        eventType,
        affectedEntityId,
        delayMinutes: Number(delayMinutes),
        source: "SIMULATED",
        triggerLiveRecovery: false,
      });
      const sim = await api.simulateScenario(session, sid, {
        campaignId: activeCampaignId,
        delayMinutes: Number(delayMinutes),
        disabledRouteIds: disabledRouteIds || [],
      });
      set((state) => ({
        scenarios: [sc.scenario, ...state.scenarios],
        lastSimulation: sim,
        loading: false,
        lastUpdatedAt: new Date().toISOString(),
      }));
      return sim;
    } catch (err) {
      set({ error: err.message, loading: false });
      throw err;
    }
  },

  sendChat: async (message, language = "en") => {
    const { session, activeCampaignId } = get();
    set((s) => ({
      loading: true,
      error: null,
      chatMessages: [...s.chatMessages, { role: "user", text: message, language }],
    }));
    try {
      const res = await api.sendAssistantMessage(session, {
        campaignId: activeCampaignId,
        message,
        language,
      });
      set((s) => ({
        loading: false,
        chatMessages: [
          ...s.chatMessages,
          {
            role: "assistant",
            text: res.reply,
            language: res.language,
            toolCalls: res.toolCalls || [],
            degradedMode: res.degradedMode,
          },
        ],
      }));
      return res;
    } catch (err) {
      set({ error: err.message, loading: false });
      throw err;
    }
  },
}));

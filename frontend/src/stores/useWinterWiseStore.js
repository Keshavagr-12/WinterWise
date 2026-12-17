import { create } from "zustand";
import { api } from "../services/apiClient.js";

export const useWinterWiseStore = create((set, get) => ({
  session: null,
  campaigns: [],
  activeCampaignId: "camp-delhi-2026",
  campaignDetails: null,
  shelters: [],
  volunteers: [],
  inventory: { centres: [], bundles: [], summary: {} },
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
  clearError: () => set({ error: null }),
  setActiveCampaignId: (id) => set({ activeCampaignId: id }),

  seedAndLoadDemo: async () => {
    const { session } = get();
    set({ loading: true, error: null });
    try {
      await api.createCampaign(session, {
        name: "Delhi Winter Relief 2026",
        region: "Delhi NCR",
        startDate: "2026-12-17",
        endDate: "2026-12-24",
        targetBeneficiaries: 500,
        seedDemo: true,
      });
      set({ activeCampaignId: "camp-delhi-2026" });
      await get().refreshCampaignWorkspace();
    } catch (err) {
      set({ error: err.message, loading: false });
    }
  },

  refreshCampaignWorkspace: async () => {
    const { session, activeCampaignId, activePlanId } = get();
    if (!session) return;
    set({ loading: true, error: null });
    try {
      const camps = await api.listCampaigns(session);
      const list = camps.items || [];
      const cid =
        list.find((c) => c.campaignId === activeCampaignId)?.campaignId ||
        list[0]?.campaignId ||
        activeCampaignId;

      if (!list.length) {
        set({ campaigns: [], loading: false, lastUpdatedAt: new Date().toISOString() });
        return;
      }

      const [details, sh, vol, inv, aud] = await Promise.all([
        api.getCampaign(session, cid),
        api.listShelters(session, cid),
        api.listVolunteers(session, cid),
        api.getInventory(session, cid),
        api.getAudit(session, cid, activePlanId || "", "replay"),
      ]);

      let planData = get().planData;
      if (activePlanId) {
        planData = await api.getPlan(session, activePlanId, cid);
      }

      set({
        campaigns: list,
        activeCampaignId: cid,
        campaignDetails: details,
        shelters: sh.items || [],
        volunteers: vol.items || [],
        inventory: inv,
        auditEvents: aud.events || [],
        replayVersions: aud.planVersions || [],
        planData,
        loading: false,
        lastUpdatedAt: new Date().toISOString(),
      });
    } catch (err) {
      set({ error: err.message, loading: false });
    }
  },

  generateInitialPlan: async () => {
    const { session, activeCampaignId } = get();
    set({ loading: true, error: null });
    try {
      const data = await api.generatePlan(session, {
        campaignId: activeCampaignId,
        horizonMinutes: 240,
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

  triggerFogDisruption: async ({ eventType, affectedEntityId, delayMinutes }) => {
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
        source: "SIMULATED",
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

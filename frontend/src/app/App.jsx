import React, { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { LoginPage } from "../features/auth/LoginPage.jsx";
import {
  ApprovalsPage,
  AssistantPage,
  BreakMyPlanPage,
  NetworkDigitalTwinPage,
  ReplayPage,
  RippleViewPage,
  SettingsPage,
  VerificationPage,
} from "../features/intelligence/IntelligencePages.jsx";
import {
  CampaignsPage,
  InventoryPage,
  PlanningPage,
  SheltersPage,
  VolunteersPage,
} from "../features/operations/DomainPages.jsx";
import { OverviewPage } from "../features/overview/OverviewPage.jsx";
import { FogModeRailwayPage } from "../features/railway/FogModeRailwayPage.jsx";
import { RecoveryWorkspacePage } from "../features/recovery/RecoveryWorkspacePage.jsx";
import { CommandLayout } from "../layouts/CommandLayout.jsx";
import { configureAmplifyAuth } from "../services/authConfig.js";
import { useWinterWiseStore } from "../stores/useWinterWiseStore.js";

export default function App() {
  const { session } = useWinterWiseStore();

  useEffect(() => {
    configureAmplifyAuth();
  }, []);

  if (!session) {
    return <LoginPage />;
  }

  return (
    <BrowserRouter>
      <CommandLayout>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/recovery-workspace" element={<RecoveryWorkspacePage />} />
          <Route path="/fog-mode" element={<FogModeRailwayPage />} />
          <Route path="/campaigns" element={<CampaignsPage />} />
          <Route path="/shelters" element={<SheltersPage />} />
          <Route path="/volunteers" element={<VolunteersPage />} />
          <Route path="/inventory" element={<InventoryPage />} />
          <Route path="/planning" element={<PlanningPage />} />
          <Route path="/network" element={<NetworkDigitalTwinPage />} />
          <Route path="/break-my-plan" element={<BreakMyPlanPage />} />
          <Route path="/ripple" element={<RippleViewPage />} />
          <Route path="/verification" element={<VerificationPage />} />
          <Route path="/approvals" element={<ApprovalsPage />} />
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="/replay" element={<ReplayPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </CommandLayout>
    </BrowserRouter>
  );
}

import { Suspense, lazy, useState } from "react";
import { useTranslation } from "react-i18next";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthModal } from "./components/AuthModal";
import { SidebarLayout } from "./components/SidebarLayout";
import { LoadingState } from "./components/StatePanel";
import { AuthProvider, useAuth } from "./contexts/AuthContext";
import { useHealth } from "./hooks/useHealth";

const AskAgentGuardPage = lazy(() =>
  import("./pages/AskAgentGuardPage").then((m) => ({ default: m.AskAgentGuardPage })),
);
const AuditLogsPage = lazy(() =>
  import("./pages/AuditLogsPage").then((m) => ({ default: m.AuditLogsPage })),
);
const CustomerRunDetailPage = lazy(() =>
  import("./pages/CustomerRunDetailPage").then((m) => ({ default: m.CustomerRunDetailPage })),
);
const IncidentReportsPage = lazy(() =>
  import("./pages/IncidentReportsPage").then((m) => ({ default: m.IncidentReportsPage })),
);
const LabRunsPage = lazy(() =>
  import("./pages/LabRunsPage").then((m) => ({ default: m.LabRunsPage })),
);
const MyRunsPage = lazy(() =>
  import("./pages/MyRunsPage").then((m) => ({ default: m.MyRunsPage })),
);
const MyWorkspacePage = lazy(() =>
  import("./pages/MyWorkspacePage").then((m) => ({ default: m.MyWorkspacePage })),
);
const OverviewPage = lazy(() =>
  import("./pages/OverviewPage").then((m) => ({ default: m.OverviewPage })),
);
const ProvenanceDagPage = lazy(() =>
  import("./pages/ProvenanceDagPage").then((m) => ({ default: m.ProvenanceDagPage })),
);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);
const ProfilePage = lazy(() =>
  import("./pages/ProfilePage").then((m) => ({ default: m.ProfilePage })),
);

function AppShell() {
  const { t } = useTranslation();
  const health = useHealth();
  const auth = useAuth();
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const role = auth.selectedOrg?.role ?? null;
  const canAccessLab = role === "admin" || role === "analyst" || role === "viewer";
  const canManageAuditLogs = role === "admin" || role === "analyst";
  const isViewer = role === "viewer";
  const orgReady = !auth.loading;
  const blockLabView = !auth.accessToken || !canAccessLab;
  const blockCustomerView = isViewer;
  const openAuth = () => setAuthModalOpen(true);

  if (!orgReady) {
    return (
      <>
        <SidebarLayout health={health} onOpenAuth={openAuth}>
          <LoadingState label={t("app.restoringSession")} />
        </SidebarLayout>
        <AuthModal open={authModalOpen} onClose={() => setAuthModalOpen(false)} />
      </>
    );
  }

  return (
    <>
      <SidebarLayout health={health} onOpenAuth={openAuth}>
        <Suspense fallback={<LoadingState label={t("app.loadingPage")} />}>
          <Routes key={auth.selectedOrg?.org_id ?? "signed-out"}>
            <Route
              path="/workspace"
              element={
                blockCustomerView ? (
                  <Navigate to="/" replace />
                ) : (
                  <MyWorkspacePage
                    onOpenAuth={openAuth}
                    defaultMode={health.data?.mode ?? null}
                    localOnlyMode={Boolean(health.data?.local_only_mode)}
                  />
                )
              }
            />
            <Route
              path="/my-runs"
              element={blockCustomerView ? <Navigate to="/" replace /> : <MyRunsPage />}
            />
            <Route
              path="/my-runs/:executionId"
              element={blockCustomerView ? <Navigate to="/" replace /> : <CustomerRunDetailPage />}
            />
            <Route
              path="/incidents"
              element={blockCustomerView ? <Navigate to="/" replace /> : <IncidentReportsPage />}
            />
            <Route
              path="/ask"
              element={blockCustomerView ? <Navigate to="/" replace /> : <AskAgentGuardPage />}
            />
            <Route
              path="/profile"
              element={blockCustomerView ? <Navigate to="/" replace /> : <ProfilePage />}
            />
            <Route path="/usage" element={<Navigate to="/profile" replace />} />

            <Route
              path="/"
              element={
                blockLabView ? <Navigate to="/workspace" replace /> : <OverviewPage health={health} />
              }
            />
            <Route
              path="/lab-runs"
              element={blockLabView ? <Navigate to="/workspace" replace /> : <LabRunsPage />}
            />
            <Route
              path="/lab-runs/:executionId"
              element={<Navigate to={blockLabView ? "/workspace" : "/lab-runs"} replace />}
            />
            <Route
              path="/provenance-dag"
              element={
                blockLabView ? (
                  <Navigate to="/workspace" replace />
                ) : (
                  <ProvenanceDagPage onOpenAuth={openAuth} />
                )
              }
            />
            <Route
              path="/audit-logs"
              element={
                !auth.accessToken || !canManageAuditLogs ? (
                  <Navigate to={canAccessLab ? "/" : "/workspace"} replace />
                ) : (
                  <AuditLogsPage onOpenAuth={openAuth} />
                )
              }
            />
            <Route
              path="/settings"
              element={
                blockLabView ? <Navigate to="/workspace" replace /> : <SettingsPage health={health} />
              }
            />
            <Route path="*" element={<Navigate to={blockLabView ? "/workspace" : "/"} replace />} />
          </Routes>
        </Suspense>
      </SidebarLayout>
      <AuthModal open={authModalOpen} onClose={() => setAuthModalOpen(false)} />
    </>
  );
}

export function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppShell />
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;

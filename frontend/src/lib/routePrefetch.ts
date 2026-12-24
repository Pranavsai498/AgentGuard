const prefetched = new Set<string>();

const ROUTE_LOADERS: Record<string, () => Promise<unknown>> = {
  "/": () => import("../pages/OverviewPage"),
  "/workspace": () => import("../pages/MyWorkspacePage"),
  "/my-runs": () => import("../pages/MyRunsPage"),
  "/lab-runs": () => import("../pages/LabRunsPage"),
  "/incidents": () => import("../pages/IncidentReportsPage"),
  "/ask": () => import("../pages/AskAgentGuardPage"),
  "/profile": () => import("../pages/ProfilePage"),
  "/provenance-dag": () => import("../pages/ProvenanceDagPage"),
  "/audit-logs": () => import("../pages/AuditLogsPage"),
  "/settings": () => import("../pages/SettingsPage"),
};

export function prefetchRoute(path: string): void {
  if (prefetched.has(path)) return;
  const loader = ROUTE_LOADERS[path];
  if (!loader) return;
  prefetched.add(path);
  loader().catch(() => {
    prefetched.delete(path);
  });
}

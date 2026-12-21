import { useCallback, useEffect, useState } from "react";
import { listCustomerRuns } from "../api/client";
import { RunChatPanel } from "../components/RunChatPanel";
import { EmptyState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type { CustomerRunListItem } from "../types/api";

export function AskAgentGuardPage() {
  const auth = useAuth();
  const [runs, setRuns] = useState<CustomerRunListItem[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>("");

  const loadRuns = useCallback(async () => {
    if (!auth.accessToken || !auth.selectedOrg) return;
    try {
      const items = await listCustomerRuns(auth.accessToken, auth.selectedOrg.org_id, false);
      setRuns(items);
    } catch {
      // Keep global chat usable even if history is empty.
    }
  }, [auth.accessToken, auth.selectedOrg]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  if (!auth.accessToken || !auth.selectedOrg) {
    return (
      <EmptyState
        title="Sign in to use Ask AI"
        description="Ask AI retrieves strictly from your own organization's stored runs, claims, and evidence."
        phaseNote="Tenant-Isolated Chat"
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border-subtle bg-navy-900 px-4 py-3 text-xs">
        <span className="text-slate-300">Scope chat to a run (or leave global for any question):</span>
        <select
          value={selectedRunId}
          onChange={(e) => setSelectedRunId(e.target.value)}
          className="max-w-sm rounded-lg border border-border-subtle bg-navy-950 px-3 py-1.5 text-xs text-white focus:border-teal-accent focus:outline-none"
        >
          <option value="">Global Workspace (Metrics &amp; General Q&amp;A)</option>
          {runs.map((r) => (
            <option key={r.execution_id} value={r.execution_id}>
              {r.execution_id.slice(0, 8)} — {r.task_preview.slice(0, 56)}
            </option>
          ))}
        </select>
      </div>
      <RunChatPanel
        executionId={selectedRunId || null}
        title={
          selectedRunId
            ? `Ask AI · Run ${selectedRunId.slice(0, 8)}`
            : "Ask AI · Workspace Chat"
        }
      />
    </div>
  );
}

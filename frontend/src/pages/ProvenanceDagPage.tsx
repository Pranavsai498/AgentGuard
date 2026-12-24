import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { RefreshCw, ScanSearch, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiClientError,
  analyzeExecutionProvenance,
  fetchExecutionDag,
  listExecutions,
} from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type {
  DagNodeResponse,
  ExecutionSummaryResponse,
  ProvenanceDagResponse,
} from "../types/api";

const STAGE_COL: Record<string, number> = {
  extractor: 0,
  research: 0,
  analysis: 1,
  verification: 2,
  synthesizer: 3,
  report: 3,
};

function statusStyle(status: string): { border: string; bg: string; text: string } {
  if (status === "verified") {
    return { border: "#22c55e", bg: "rgba(34,197,94,0.14)", text: "#bbf7d0" };
  }
  if (status === "rejected") {
    return { border: "#ef4444", bg: "rgba(239,68,68,0.18)", text: "#fecaca" };
  }
  return { border: "#f97316", bg: "rgba(249,115,22,0.16)", text: "#fed7aa" };
}

interface ProvenanceDagPageProps {
  onOpenAuth: () => void;
}

export function ProvenanceDagPage({ onOpenAuth }: ProvenanceDagPageProps) {
  const auth = useAuth();
  const [executions, setExecutions] = useState<ExecutionSummaryResponse[]>([]);
  const [execId, setExecId] = useState("");
  const [dag, setDag] = useState<ProvenanceDagResponse | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadExecs = useCallback(async () => {
    if (!auth.accessToken || !auth.selectedOrg) return;
    try {
      const list = await listExecutions(auth.accessToken, auth.selectedOrg.org_id);
      setExecutions(list);
      setExecId((prev) => prev || list[0]?.id || "");
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Failed to load executions.");
    }
  }, [auth.accessToken, auth.selectedOrg]);

  const loadDag = useCallback(
    async (targetExecId: string) => {
      if (!auth.accessToken || !auth.selectedOrg || !targetExecId) return;
      setLoading(true);
      setError(null);
      try {
        const res = await fetchExecutionDag(
          auth.accessToken,
          auth.selectedOrg.org_id,
          targetExecId,
        );
        setDag(res);
        setSelectedNodeId((prev) =>
          prev && res.nodes.some((n) => n.id === prev) ? prev : (res.nodes[0]?.id ?? null),
        );
      } catch (err: unknown) {
        setDag(null);
        setError(err instanceof ApiClientError ? err.message : "Failed to load provenance DAG.");
      } finally {
        setLoading(false);
      }
    },
    [auth.accessToken, auth.selectedOrg],
  );

  useEffect(() => {
    void loadExecs();
  }, [loadExecs]);

  useEffect(() => {
    if (execId) void loadDag(execId);
  }, [execId, loadDag]);

  const handleAnalyze = async () => {
    if (!auth.accessToken || !auth.selectedOrg || !execId) return;
    setAnalyzing(true);
    setError(null);
    setNotice(null);
    try {
      const res = await analyzeExecutionProvenance(
        auth.accessToken,
        auth.selectedOrg.org_id,
        execId,
      );
      setNotice(
        `Built DAG (${res.claims_created} claims, ${res.edges_created} edges) · Tier 1 avg ${res.tier1_avg_latency_ms.toFixed(2)} ms (${res.ml_backend})${res.exceeds_50ms_target ? " — ABOVE 50 ms target" : ""}.`,
      );
      await loadDag(execId);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Provenance analysis failed.");
    } finally {
      setAnalyzing(false);
    }
  };

  const flowNodes: Node[] = useMemo(() => {
    if (!dag) return [];
    const colOffsets: Record<number, number> = {};
    return dag.nodes.map((node) => {
      const col = STAGE_COL[node.origin_agent] ?? 0;
      const row = colOffsets[col] ?? 0;
      colOffsets[col] = row + 1;
      const palette = statusStyle(node.verification_status);
      return {
        id: node.id,
        position: { x: col * 290, y: row * 145 },
        data: {
          label: `${node.origin_agent.toUpperCase()} · ${node.verification_status}\n${node.statement.slice(0, 72)}${node.statement.length > 72 ? "…" : ""}`,
        },
        style: {
          width: 245,
          borderRadius: 12,
          border: `2px solid ${selectedNodeId === node.id ? "#38bdf8" : palette.border}`,
          background: palette.bg,
          color: palette.text,
          padding: 10,
          fontSize: 11,
          whiteSpace: "pre-wrap",
          lineHeight: 1.35,
        },
      };
    });
  }, [dag, selectedNodeId]);

  const flowEdges: Edge[] = useMemo(() => {
    if (!dag) return [];
    return dag.edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      animated: edge.dependency_type === "evidence_lineage",
      style: { stroke: "#38bdf8", strokeWidth: 1.6 },
    }));
  }, [dag]);

  const selectedNode: DagNodeResponse | null =
    dag?.nodes.find((n) => n.id === selectedNodeId) ?? null;

  if (!auth.configured) {
    return (
      <EmptyState
        title="Supabase Auth not configured"
        description="Configure frontend/.env and backend .env to extract claims and visualize the Claim Provenance DAG."
        phaseNote="Phase 5 Implemented · Awaiting .env"
      />
    );
  }

  if (auth.loading) return <LoadingState label="Restoring session..." />;

  if (!auth.accessToken) {
    return (
      <div className="space-y-4">
        <EmptyState
          title="Sign in required"
          description="Provenance DAGs are tenant-isolated per organization."
        />
        <div className="flex justify-center">
          <button
            type="button"
            onClick={onOpenAuth}
            className="rounded-lg bg-teal-accent px-5 py-2.5 text-sm font-semibold text-navy-950 hover:bg-teal-400"
          >
            Sign In / Sign Up
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border-subtle bg-navy-900 p-4">
        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Select execution"
            value={execId}
            onChange={(e) => setExecId(e.target.value)}
            className="w-full max-w-full rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 text-xs text-white focus:border-teal-accent focus:outline-none sm:w-auto"
          >
            {executions.length === 0 ? <option value="">No executions yet</option> : null}
            {executions.map((ex) => (
              <option key={ex.id} value={ex.id}>
                {ex.mode} · {ex.status} · {ex.topology} · seed #{ex.seed} · {ex.id.slice(0, 8)}
              </option>
            ))}
          </select>
          {auth.selectedOrg?.role === "admin" || auth.selectedOrg?.role === "analyst" ? (
            <button
              type="button"
              disabled={!execId || analyzing}
              onClick={() => void handleAnalyze()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-teal-accent px-3.5 py-2 text-xs font-semibold text-navy-950 hover:bg-teal-400 disabled:opacity-60"
            >
              <ScanSearch className="h-4 w-4" aria-hidden="true" />
              {analyzing ? "Extracting & Verifying..." : "Build DAG & Run Tier 1"}
            </button>
          ) : null}
        </div>
        <button
          type="button"
          disabled={!execId || loading}
          onClick={() => void loadDag(execId)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-border-subtle bg-navy-850 px-3 py-2 text-xs text-slate-200 hover:bg-navy-800 disabled:opacity-50"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          Reload
        </button>
      </div>

      {notice ? (
        <div className="rounded-xl border border-teal-accent/40 bg-teal-accent/10 p-3 text-xs text-teal-200">
          {notice}
        </div>
      ) : null}
      {error ? <ErrorState title="DAG load failed" message={error} onRetry={() => void loadDag(execId)} /> : null}

      {loading ? (
        <LoadingState label="Loading persisted NetworkX provenance graph..." />
      ) : !dag || dag.node_count === 0 ? (
        <div className="space-y-4">
          <EmptyState
            title="No claims extracted for this execution yet"
            description="Lab Playground runs store agent outputs first and build the claim graph on demand. Click below to extract atomic claims and run zero-LLM Tier 1 verification (Customer runs like New Task extract claims automatically)."
          />
          {execId ? (
            <div className="flex justify-center">
              <button
                type="button"
                disabled={analyzing}
                onClick={() => void handleAnalyze()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-teal-accent px-5 py-2.5 text-xs font-semibold text-navy-950 hover:bg-teal-400 disabled:opacity-60"
              >
                <ScanSearch className="h-4 w-4" aria-hidden="true" />
                {analyzing ? "Extracting & Verifying..." : "Build DAG & Run Tier 1"}
              </button>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="grid gap-5 xl:grid-cols-12">
          <div className="h-[520px] overflow-hidden rounded-2xl border border-border-subtle bg-navy-950 xl:col-span-8">
            <ReactFlow
              nodes={flowNodes}
              edges={flowEdges}
              fitView
              onNodeClick={(_evt, node) => setSelectedNodeId(node.id)}
            >
              <Background color="#1e2f4f" gap={20} />
              <Controls />
              <MiniMap nodeColor="#38bdf8" maskColor="rgba(7,12,23,0.75)" />
            </ReactFlow>
          </div>

          <aside className="space-y-4 rounded-2xl border border-border-subtle bg-navy-900 p-5 xl:col-span-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">Node Inspector</h3>
              <span
                className={`inline-flex items-center gap-1 text-[11px] font-medium ${
                  dag.cycle_free ? "text-emerald-300" : "text-red-300"
                }`}
              >
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                {dag.cycle_free ? "DAG Cycle-Free" : "Cycle Alert"}
              </span>
            </div>

            {selectedNode ? (
              <div className="space-y-3 text-xs">
                <div>
                  <div className="text-slate-400">Origin Agent</div>
                  <div className="font-mono font-semibold text-blue-accent">
                    {selectedNode.origin_agent} (trust:{" "}
                    {selectedNode.node_trust_score !== null
                      ? selectedNode.node_trust_score.toFixed(2)
                      : "n/a"}
                    {selectedNode.node_quarantined ? " · QUARANTINED" : ""})
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">Claim Statement</div>
                  <p className="mt-1 rounded-lg bg-navy-950 p-2.5 text-slate-200">
                    {selectedNode.statement}
                  </p>
                </div>
                <div>
                  <div className="text-slate-400">Status</div>
                  <div className="font-mono font-semibold uppercase text-white">
                    {selectedNode.verification_status}
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">
                    Evidence Pointers ({selectedNode.evidence_ids.length})
                  </div>
                  {selectedNode.evidence_ids.length === 0 ? (
                    <div className="text-orange-300">None attached</div>
                  ) : (
                    <ul className="mt-1 space-y-1.5">
                      {selectedNode.evidence_ids.map((eid) => (
                        <li key={eid} className="rounded bg-navy-950 p-2">
                          <div className="font-mono text-[11px] text-teal-300">{eid}</div>
                          {selectedNode.evidence_snippets[eid] ? (
                            <div className="mt-0.5 text-[11px] text-slate-400">
                              {selectedNode.evidence_snippets[eid]}
                            </div>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <div className="text-slate-400">
                    Downstream Dependents ({selectedNode.downstream_claim_ids.length})
                  </div>
                  <div className="mt-1 font-mono text-[11px] text-slate-300">
                    Affected steps: {selectedNode.affected_agents.join(" → ") || "none"}
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-xs text-slate-400">Click any node in the graph to inspect.</p>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}

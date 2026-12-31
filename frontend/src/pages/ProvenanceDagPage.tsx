import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  CheckCircle2,
  GitBranch,
  RefreshCw,
  ScanSearch,
  ShieldCheck,
  Table2,
  TriangleAlert,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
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

function statusStyle(status: string): { border: string; bg: string; accent: string } {
  if (status === "verified") {
    return { border: "#78977B", bg: "#1C1E1F", accent: "#78977B" };
  }
  if (status === "rejected") {
    return { border: "#A65F60", bg: "#1C1E1F", accent: "#A65F60" };
  }
  return { border: "#C6A05C", bg: "#1C1E1F", accent: "#C6A05C" };
}

interface ProvenanceDagPageProps {
  onOpenAuth: () => void;
}

export function ProvenanceDagPage({ onOpenAuth }: ProvenanceDagPageProps) {
  const { t } = useTranslation();
  const auth = useAuth();
  const [executions, setExecutions] = useState<ExecutionSummaryResponse[]>([]);
  const [execId, setExecId] = useState("");
  const [dag, setDag] = useState<ProvenanceDagResponse | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"graph" | "table">("graph");
  const [loading, setLoading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const dagReqIdRef = useRef(0);
  const dagAbortRef = useRef<AbortController | null>(null);
  const canBuildDag = auth.selectedOrg?.role === "admin" || auth.selectedOrg?.role === "analyst";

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
      dagAbortRef.current?.abort();
      const controller = new AbortController();
      dagAbortRef.current = controller;
      const reqId = ++dagReqIdRef.current;
      setLoading(true);
      setError(null);
      try {
        const res = await fetchExecutionDag(
          auth.accessToken,
          auth.selectedOrg.org_id,
          targetExecId,
          controller.signal,
        );
        if (reqId !== dagReqIdRef.current) return;
        setDag(res);
        setSelectedNodeId((prev) =>
          prev && res.nodes.some((n) => n.id === prev) ? prev : (res.nodes[0]?.id ?? null),
        );
      } catch (err: unknown) {
        if (reqId !== dagReqIdRef.current || controller.signal.aborted) return;
        setDag(null);
        setError(err instanceof ApiClientError ? err.message : "Failed to load provenance DAG.");
      } finally {
        if (reqId === dagReqIdRef.current) {
          setLoading(false);
        }
      }
    },
    [auth.accessToken, auth.selectedOrg],
  );

  useEffect(() => {
    void loadExecs();
  }, [loadExecs]);

  useEffect(() => {
    if (execId) void loadDag(execId);
    return () => {
      dagAbortRef.current?.abort();
    };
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
      const isSelected = selectedNodeId === node.id;
      return {
        id: node.id,
        position: { x: col * 290, y: row * 145 },
        data: {
          label: `${node.origin_agent.toUpperCase()} · ${node.verification_status}\n${node.statement.slice(0, 72)}${node.statement.length > 72 ? "…" : ""}`,
        },
        style: {
          width: 248,
          borderRadius: 10,
          border: `1.5px solid ${isSelected ? "#C6A76A" : palette.border}`,
          background: isSelected ? "#222526" : palette.bg,
          color: "#F5F1E8",
          padding: "11px 12px",
          fontSize: 11,
          fontFamily: "Inter, ui-sans-serif, system-ui, sans-serif",
          whiteSpace: "pre-wrap",
          lineHeight: 1.45,
          boxShadow: isSelected
            ? "0 0 0 1px rgba(198,167,106,0.35), 0 12px 28px -14px rgba(0,0,0,0.85)"
            : "0 8px 20px -14px rgba(0,0,0,0.8)",
        },
      };
    });
  }, [dag, selectedNodeId]);

  const flowEdges: Edge[] = useMemo(() => {
    if (!dag) return [];
    const nodeStatusById = new Map<string, string>();
    for (const node of dag.nodes) {
      nodeStatusById.set(node.id, node.verification_status);
    }
    return dag.edges.map((edge) => {
      const targetStatus = nodeStatusById.get(edge.target);
      const stroke =
        edge.dependency_type === "evidence_lineage"
          ? "#C6A76A"
          : targetStatus === "verified"
            ? "#78977B"
            : targetStatus === "rejected"
              ? "#A65F60"
              : "#4A4844";
      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        animated: edge.dependency_type === "evidence_lineage",
        style: { stroke, strokeWidth: edge.dependency_type === "evidence_lineage" ? 1.8 : 1.4 },
      };
    });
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
      <div className="space-y-5">
        <EmptyState
          title="Sign in required"
          description="Provenance DAGs are tenant-isolated per organization."
        />
        <div className="flex justify-center">
          <button
            type="button"
            onClick={onOpenAuth}
            className="ag-btn-primary rounded-lg px-5 py-2.5 text-sm"
          >
            Sign In / Sign Up
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="ag-glass flex flex-wrap items-center justify-between gap-3 rounded-xl p-4">
        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Select execution"
            value={execId}
            onChange={(e) => setExecId(e.target.value)}
            className="ag-input w-full max-w-full rounded-lg px-3 py-2 text-xs sm:w-auto"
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
              className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs disabled:opacity-60"
            >
              <ScanSearch className="h-4 w-4" aria-hidden="true" />
              {analyzing ? "Extracting & Verifying…" : "Build DAG & Run Tier 1"}
            </button>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label={t("dag.viewLabel")}
            className="inline-flex overflow-hidden rounded-lg border border-border-subtle"
          >
            <button
              type="button"
              aria-pressed={viewMode === "graph"}
              onClick={() => setViewMode("graph")}
              className={`inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium transition ${
                viewMode === "graph"
                  ? "bg-gold/20 text-gold-soft"
                  : "bg-surface-primary text-text-secondary hover:text-ivory"
              }`}
            >
              <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("dag.graphView")}</span>
            </button>
            <button
              type="button"
              aria-pressed={viewMode === "table"}
              onClick={() => setViewMode("table")}
              className={`inline-flex items-center gap-1.5 border-l border-border-subtle px-3 py-2 text-xs font-medium transition ${
                viewMode === "table"
                  ? "bg-gold/20 text-gold-soft"
                  : "bg-surface-primary text-text-secondary hover:text-ivory"
              }`}
            >
              <Table2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("dag.tableView")}</span>
            </button>
          </div>
          <button
            type="button"
            disabled={!execId || loading}
            onClick={() => void loadDag(execId)}
            className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5 text-text-secondary" aria-hidden="true" />
            Reload
          </button>
        </div>
      </div>

      {notice ? (
        <div className="rounded-lg border border-border-strong bg-surface-primary p-3 text-xs text-gold-soft">
          {notice}
        </div>
      ) : null}
      {error ? (
        <ErrorState title="DAG load failed" message={error} onRetry={() => void loadDag(execId)} />
      ) : null}

      {loading ? (
        <LoadingState label="Loading persisted NetworkX provenance graph..." />
      ) : error ? null : !dag || dag.node_count === 0 ? (
        <div className="space-y-4">
          <EmptyState
            title="No claims extracted for this execution yet"
            description="Lab Playground runs store agent outputs first and build the claim graph on demand. Click below to extract atomic claims and run zero-LLM Tier 1 verification (Customer runs like New Task extract claims automatically)."
          />
          {execId && canBuildDag ? (
            <div className="flex justify-center">
              <button
                type="button"
                disabled={analyzing}
                onClick={() => void handleAnalyze()}
                className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-5 py-2.5 text-xs disabled:opacity-60"
              >
                <ScanSearch className="h-4 w-4" aria-hidden="true" />
                {analyzing ? "Extracting & Verifying…" : "Build DAG & Run Tier 1"}
              </button>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="grid gap-5 xl:grid-cols-12">
          {viewMode === "graph" ? (
            <div className="h-[540px] overflow-hidden rounded-xl border border-border-subtle bg-obsidian xl:col-span-8">
              <ReactFlow
                nodes={flowNodes}
                edges={flowEdges}
                fitView
                onNodeClick={(_evt, node) => setSelectedNodeId(node.id)}
              >
                <Background color="#2B2D2F" gap={22} />
                <Controls />
                <MiniMap nodeColor="#C6A76A" maskColor="rgba(16,17,18,0.82)" />
              </ReactFlow>
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-border-subtle bg-obsidian xl:col-span-8">
              <table className="w-full min-w-[640px] border-collapse text-left text-xs">
                <caption className="sr-only">{t("dag.tableCaption")}</caption>
                <thead className="border-b border-border-subtle bg-obsidian-secondary text-[11px] font-semibold tracking-wider text-text-muted uppercase">
                  <tr>
                    <th scope="col" className="px-3.5 py-2.5">
                      {t("dag.colClaim")}
                    </th>
                    <th scope="col" className="px-3.5 py-2.5">
                      {t("dag.colStatus")}
                    </th>
                    <th scope="col" className="px-3.5 py-2.5">
                      {t("dag.colEvidence")}
                    </th>
                    <th scope="col" className="px-3.5 py-2.5">
                      {t("dag.colUpstream")}
                    </th>
                    <th scope="col" className="px-3.5 py-2.5">
                      {t("dag.colDownstream")}
                    </th>
                    <th scope="col" className="px-3.5 py-2.5">
                      {t("dag.colAction")}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle/70">
                  {dag.nodes.map((node) => {
                    const isSelected = selectedNodeId === node.id;
                    const upstreamIds = dag.edges
                      .filter((edge) => edge.target === node.id)
                      .map((edge) => edge.source.slice(0, 8));
                    return (
                      <tr
                        key={node.id}
                        className={isSelected ? "bg-surface-secondary" : "hover:bg-surface-primary"}
                      >
                        <td className="px-3.5 py-3 align-top">
                          <div className="font-mono text-[10px] text-gold-soft">
                            {node.id.slice(0, 8)} · {node.origin_agent}
                          </div>
                          <div className="mt-1 max-w-xs text-ivory">{node.statement}</div>
                        </td>
                        <td className="px-3.5 py-3 align-top">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                              node.verification_status === "verified"
                                ? "border-success/45 bg-success/10 text-success"
                                : node.verification_status === "rejected"
                                  ? "border-error/45 bg-error/10 text-error"
                                  : "border-warning/45 bg-warning/10 text-warning"
                            }`}
                          >
                            {node.verification_status === "verified" ? (
                              <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                            ) : node.verification_status === "rejected" ? (
                              <XCircle className="h-3 w-3" aria-hidden="true" />
                            ) : (
                              <TriangleAlert className="h-3 w-3" aria-hidden="true" />
                            )}
                            {node.verification_status.replaceAll("_", " ")}
                          </span>
                        </td>
                        <td className="px-3.5 py-3 align-top font-mono text-[11px] text-text-secondary">
                          {node.evidence_ids.length > 0
                            ? node.evidence_ids.map((id) => id.slice(0, 8)).join(", ")
                            : t("dag.none")}
                        </td>
                        <td className="px-3.5 py-3 align-top font-mono text-[11px] text-text-secondary">
                          {upstreamIds.length > 0 ? upstreamIds.join(", ") : t("dag.none")}
                        </td>
                        <td className="px-3.5 py-3 align-top font-mono text-[11px] text-text-secondary">
                          {node.downstream_claim_ids.length > 0
                            ? node.downstream_claim_ids.map((id) => id.slice(0, 8)).join(", ")
                            : t("dag.none")}
                        </td>
                        <td className="px-3.5 py-3 align-top">
                          <button
                            type="button"
                            onClick={() => setSelectedNodeId(node.id)}
                            className="ag-btn-secondary rounded-md px-2.5 py-1 text-[11px]"
                          >
                            {t("dag.inspect")}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          <aside className="ag-glass space-y-4 rounded-xl p-5 xl:col-span-4">
            <div className="flex items-center justify-between border-b border-border-subtle pb-3">
              <h3 className="font-heading text-sm font-semibold text-ivory">Node Inspector</h3>
              <span
                className={`inline-flex items-center gap-1 text-[11px] font-medium ${
                  dag.cycle_free ? "text-success" : "text-error"
                }`}
              >
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                {dag.cycle_free ? "DAG Cycle-Free" : "Cycle Alert"}
              </span>
            </div>

            {selectedNode ? (
              <div className="space-y-3.5 text-xs">
                <div>
                  <div className="ag-metric-label">Origin Agent</div>
                  <div className="mt-1 font-mono font-semibold text-gold-soft">
                    {selectedNode.origin_agent} (trust:{" "}
                    {selectedNode.node_trust_score !== null
                      ? selectedNode.node_trust_score.toFixed(2)
                      : "n/a"}
                    {selectedNode.node_quarantined ? " · QUARANTINED" : ""})
                  </div>
                </div>
                <div>
                  <div className="ag-metric-label">Claim Statement</div>
                  <p className="mt-1.5 rounded-lg border border-border-subtle bg-obsidian p-3 leading-relaxed text-ivory">
                    {selectedNode.statement}
                  </p>
                </div>
                <div>
                  <div className="ag-metric-label">Status</div>
                  <div className="mt-1 font-mono font-semibold uppercase text-ivory">
                    {selectedNode.verification_status}
                  </div>
                </div>
                <div>
                  <div className="ag-metric-label">
                    Evidence Pointers ({selectedNode.evidence_ids.length})
                  </div>
                  {selectedNode.evidence_ids.length === 0 ? (
                    <div className="mt-1 text-warning">None attached</div>
                  ) : (
                    <ul className="mt-1.5 space-y-1.5">
                      {selectedNode.evidence_ids.map((eid) => (
                        <li
                          key={eid}
                          className="rounded-lg border border-border-subtle bg-obsidian p-2.5"
                        >
                          <div className="font-mono text-[11px] text-gold-soft">{eid}</div>
                          {selectedNode.evidence_snippets[eid] ? (
                            <div className="mt-1 text-[11px] leading-relaxed text-text-secondary">
                              {selectedNode.evidence_snippets[eid]}
                            </div>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <div className="ag-metric-label">
                    Downstream Dependents ({selectedNode.downstream_claim_ids.length})
                  </div>
                  <div className="mt-1 font-mono text-[11px] text-text-secondary">
                    Affected steps: {selectedNode.affected_agents.join(" → ") || "none"}
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-xs text-text-muted">Click any node in the graph to inspect.</p>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}

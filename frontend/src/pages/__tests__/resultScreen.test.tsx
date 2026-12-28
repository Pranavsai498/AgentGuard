import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CustomerRunDetailPage } from "../CustomerRunDetailPage";

const mockReview = vi.fn().mockResolvedValue({
  verification_id: "v-rev",
  claim_id: "c-1",
  decision: "rejected",
  reviewed_by: "owner-u",
  claims_total: 1,
  claims_verified: 0,
  claims_flagged: 1,
  protection_status: "needs_attention",
  calm_message: null,
  restored_original: true,
  restored_statement: "Quarterly revenue reached $99.9 million in Q3.",
});

const mockRunDetail = {
  execution_id: "exec-1234",
  customer_input_id: "ci-1",
  task_text: "Report quarterly revenue.",
  run_kind: "customer",
  status: "completed",
  protection_status: "provisional",
  protection_level: "strict",
  mode: "MOCK",
  complexity: "standard",
  topology: "linear",
  calm_message: null,
  answer_text: "Quarterly revenue reached $12.4 million in Q3.",
  claims_total: 1,
  claims_verified: 0,
  claims_flagged: 1,
  tokens_used: 0,
  latency_ms: 42,
  injection_findings: [],
  plan: null,
  steps: [
    {
      id: "st-1",
      agent_role: "analysis",
      hop_index: 1,
      attempt_number: 1,
      status: "completed",
      preview: "Quarterly revenue reached $99.9 million in Q3.",
      text: "Quarterly revenue reached $99.9 million in Q3.",
      tokens_used: 0,
      latency_ms: 10,
      is_cached: false,
    },
  ],
  sources: [
    {
      id: "ev-1",
      source_id: "s1",
      source_type: "user_input",
      label: "Earnings",
      uri: null,
      snippet: "Quarterly revenue reached $12.4 million in Q3.",
      raw_payload_sha256: "abcdef0123456789",
    },
  ],
  claims: [
    {
      id: "c-1",
      origin_agent: "analysis",
      statement: "Quarterly revenue reached $12.4 million in Q3.",
      original_statement: "Quarterly revenue reached $99.9 million in Q3.",
      matched_source_sentence: "Quarterly revenue reached $12.4 million in Q3.",
      numeric_values: [12.4],
      evidence_ids: ["ev-1"],
      verification_status: "rejected",
    },
  ],
  verifications: [
    {
      id: "v-1",
      claim_id: "c-1",
      tier: "tier_1",
      status: "rejected",
      verifier_model: null,
      numeric_check_passed: false,
      evidence_anchored: true,
      latency_ms: 0.4,
      reason_codes: ["numeric_mismatch"],
      rationale: "This number does not match your report.",
    },
  ],
  incident: {
    id: "inc-1",
    execution_id: "exec-1234",
    root_cause_claim_id: "c-1",
    root_cause_agent: "analysis",
    root_cause_kind: "wrong_number",
    final_status: "provisional",
    detection_evidence: "This number does not match your report.",
    blast_radius_ratio: 0.75,
    preserved_steps: ["research"],
    rerun_steps: ["analysis", "verification", "report"],
    before_text: "Quarterly revenue reached $99.9 million in Q3.",
    after_text: "Quarterly revenue reached $12.4 million in Q3.",
    plain_summary: "Caught wrong number in analysis.",
    conflicts_note: null,
    ladder_timeline: [],
    attempts_count: 3,
    fix_tokens_used: 0,
    fix_latency_ms: 12,
    run_kind: "customer",
    created_at: "2026-12-28T00:00:00Z",
  },
  created_at: "2026-12-28T00:00:00Z",
};

vi.mock("../../api/client", () => ({
  ApiClientError: class ApiClientError extends Error {},
  getCustomerRunDetail: vi.fn().mockImplementation(async () => mockRunDetail),
  reviewCustomerClaim: (...args: unknown[]) => mockReview(...args),
}));

vi.mock("../../contexts/AuthContext", () => ({
  useAuth: () => ({
    accessToken: "tok",
    selectedOrg: { org_id: "org-1", org_name: "Org 1", org_slug: "org-1", role: "admin" },
  }),
}));

vi.mock("../../components/RunChatPanel", () => ({
  RunChatPanel: () => null,
}));

vi.mock("../../components/agentRing/AgentRingLiveView", () => ({
  AgentRingLiveView: () => <div data-testid="ring-view" />,
}));

describe("CustomerRunDetailPage (Result Screen for People)", () => {
  beforeEach(() => {
    mockReview.mockClear();
  });

  it("shows plain verdict, matched source sentence side-by-side, before/after repair, and invokes Reject rollback", async () => {
    render(
      <MemoryRouter initialEntries={["/my-runs/exec-1234"]}>
        <Routes>
          <Route path="/my-runs/:executionId" element={<CustomerRunDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("This number does not match your report.")).toBeTruthy();
    });
    expect(screen.getByText("Matched Source Sentence")).toBeTruthy();
    expect(screen.getByText(/Mistake found in Analysis/i)).toBeTruthy();
    expect(screen.getByText("Before (Original Draft)")).toBeTruthy();
    expect(screen.getByText("After (AgentGuard Result)")).toBeTruthy();

    // Non-verified section header must NOT use text-success styling.
    const heading = screen.getByText(/Fact-by-Fact Verification/i).parentElement;
    expect(heading?.querySelector(".text-success")).toBeNull();

    // Clicking Reject & Restore Original triggers reject API on root claim.
    fireEvent.click(screen.getByRole("button", { name: /Reject & Restore Original/i }));
    await waitFor(() => {
      expect(mockReview).toHaveBeenCalledWith("tok", "org-1", "exec-1234", "c-1", "rejected");
    });
  });
});

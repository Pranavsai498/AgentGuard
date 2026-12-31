import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { setAppLanguage } from "../../i18n";
import { sanitizeTextForSpeech } from "../../lib/speech";
import { ProvenanceDagPage } from "../../pages/ProvenanceDagPage";
import { AuthModal } from "../AuthModal";
import { ClaimExplanationPanel } from "../ClaimExplanationPanel";
import { SidebarLayout } from "../SidebarLayout";
import { SpeakButton } from "../SpeakButton";
import { VoiceErrorReportPanel } from "../VoiceErrorReportPanel";

const mockExplainClaim = vi.fn();
const mockAccessibleReport = vi.fn();
const mockSubmitVoice = vi.fn();
const mockListVoice = vi.fn();
const mockListExecutions = vi.fn();
const mockFetchDag = vi.fn();

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    explainClaimMultilingual: (...args: unknown[]) => mockExplainClaim(...args),
    fetchAccessibleClaimReport: (...args: unknown[]) => mockAccessibleReport(...args),
    submitVoiceErrorReport: (...args: unknown[]) => mockSubmitVoice(...args),
    listVoiceErrorReports: (...args: unknown[]) => mockListVoice(...args),
    listExecutions: (...args: unknown[]) => mockListExecutions(...args),
    fetchExecutionDag: (...args: unknown[]) => mockFetchDag(...args),
  };
});

const mockAuthState: {
  configured: boolean;
  loading: boolean;
  accessToken: string | null;
  selectedOrg: { org_id: string; org_name: string; org_slug: string; role: string } | null;
} = {
  configured: true,
  loading: false,
  accessToken: "test-token",
  selectedOrg: {
    org_id: "org-1",
    org_name: "Test Org",
    org_slug: "test-org",
    role: "admin",
  },
};

vi.mock("../../contexts/AuthContext", () => ({
  useAuth: () => mockAuthState,
}));

vi.mock("@xyflow/react", () => ({
  ReactFlow: () => <div data-testid="mock-react-flow">Graph Canvas</div>,
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
}));

describe("Multilingual, TTS, voice, and accessible DAG components", () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    mockAuthState.accessToken = "test-token";
    mockAuthState.selectedOrg = {
      org_id: "org-1",
      org_name: "Test Org",
      org_slug: "test-org",
      role: "admin",
    };
    await setAppLanguage("en");
    mockListVoice.mockResolvedValue([]);
    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      writable: true,
      value: undefined,
    });
    Object.defineProperty(window, "SpeechRecognition", {
      configurable: true,
      writable: true,
      value: undefined,
    });
    Object.defineProperty(window, "webkitSpeechRecognition", {
      configurable: true,
      writable: true,
      value: undefined,
    });
  });

  it("strips UUIDs and hashes before reading text aloud", () => {
    const cleaned = sanitizeTextForSpeech(
      "[claim_id=12345678] Claim 12345678-1234-1234-1234-1234567890ab sha256:abcdef12 revenue is $4.2M.",
    );
    expect(cleaned).toBe("Claim revenue is $4.2M.");
  });

  it("handles missing speechSynthesis gracefully and supports Play/Pause/Resume/Stop", () => {
    const { rerender } = render(<SpeakButton text="Revenue is $4.2M." language="en" />);
    expect(screen.getByText("Audio playback is not supported in this browser.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Listen to this text/i })).toBeDisabled();

    const speak = vi.fn();
    const pause = vi.fn();
    const resume = vi.fn();
    const cancel = vi.fn();
    class FakeUtterance {
      text: string;
      lang = "";
      voice: SpeechSynthesisVoice | null = null;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(t: string) {
        this.text = t;
      }
    }
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      writable: true,
      value: {
        speak,
        pause,
        resume,
        cancel,
        getVoices: () => [{ lang: "te-IN", name: "Telugu" }],
      },
    });

    rerender(<SpeakButton text="ఆదాయం $4.2M." language="te" />);
    fireEvent.click(screen.getByRole("button", { name: /Listen to this text/i }));
    expect(speak).toHaveBeenCalledTimes(1);
    const spoken = speak.mock.calls[0][0] as FakeUtterance;
    expect(spoken.lang).toBe("te-IN");

    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(pause).toHaveBeenCalledTimes(1);
    expect(cancel).toHaveBeenCalledTimes(1); // Only the initial pre-speak cancel, NOT on Pause!
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(resume).toHaveBeenCalledTimes(1);
    expect(cancel).toHaveBeenCalledTimes(1); // Still NOT canceled on Resume!
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(cancel).toHaveBeenCalledTimes(2);
  });

  it("switches claim explanation languages/modes without changing claim ID and renders accessible report", async () => {
    const fullClaimId = "abcd1234-claim-id-kept-unchanged";
    mockExplainClaim.mockImplementation(
      async (_token: string, _org: string, _cid: string, body: { language: string; mode: string }) => ({
        claim_id: fullClaimId,
        original_claim: "Revenue was $4.2M.",
        original_language: "en",
        target_language: body.language,
        explanation_mode: body.mode,
        explanation_text: `${body.language}-${body.mode} explanation for abcd1234`,
        explanation_version: "v1",
        ai_translated: false,
        translation_uncertain: body.language !== "en",
        model_used: null,
      }),
    );
    mockAccessibleReport.mockResolvedValue({
      claim_id: fullClaimId,
      claim_short_id: "abcd1234",
      origin_agent: "extractor",
      original_claim: "Revenue was $4.2M.",
      original_language: "en",
      verification_status: "needs_review",
      risk_level: "medium",
      explanation: {
        language: "hi",
        mode: "technical",
        text: "Hindi technical explanation",
        ai_translated: false,
        translation_uncertain: true,
        model_used: null,
        version: "v1",
      },
      evidence_references: [
        {
          evidence_id: "ev-11112222",
          source_id: "src-1",
          source_type: "uploaded_file",
          uri: null,
          original_snippet: "Q3 revenue reached $4.2M.",
          sha256: "abc",
        },
      ],
      flagged_reasons: ["period_mismatch"],
      human_review_status: "awaiting_human_review",
      recovery_status: "none",
      upstream_dependencies: [
        {
          claim_id: "up-99990000",
          origin_agent: "extractor",
          statement: "Upstream fact",
          dependency_type: "evidence_lineage",
          verification_status: "verified",
        },
      ],
      downstream_dependencies: [],
    });

    render(<ClaimExplanationPanel accessToken="test-token" orgId="org-1" claimId={fullClaimId} />);
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));

    await waitFor(() =>
      expect(screen.getByText("en-simple explanation for abcd1234")).toBeInTheDocument(),
    );

    fireEvent.change(screen.getByLabelText("Explanation language"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Technical" }));

    await waitFor(() =>
      expect(screen.getByText("hi-technical explanation for abcd1234")).toBeInTheDocument(),
    );
    expect(screen.getByText("Rule-based fallback")).toBeInTheDocument();
    expect(
      screen.getByText("Uncertain translation — verify original claim & numbers"),
    ).toBeInTheDocument();
    expect(screen.getByText(/ID \(abcd1234\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Accessible report" }));
    await waitFor(() => expect(screen.getByText("period_mismatch")).toBeInTheDocument());
    expect(screen.getByText(fullClaimId)).toBeInTheDocument();
    expect(screen.getByText(/up-99990/i)).toBeInTheDocument();
    expect(screen.getByText("awaiting human review")).toBeInTheDocument();
  });

  it("handles unsupported mic fallback, permission denied, edit-before-submit, and never auto-submits", async () => {
    mockSubmitVoice.mockResolvedValue({
      id: "vr-1",
      org_id: "org-1",
      workflow_execution_id: null,
      claim_id: null,
      original_transcript: "Wrong revenue figure corrected by user",
      detected_language: "en",
      translated_summary: null,
      input_method: "voice",
      edited_before_submit: true,
      status: "rerun_completed",
      rerun_execution_id: "rerun-exec-99",
      rerun_status: "completed",
      rerun_error: null,
      created_at: "2026-12-31T00:00:00Z",
    });

    const onRerunComplete = vi.fn();
    const { rerender } = render(
      <MemoryRouter>
        <VoiceErrorReportPanel
          accessToken="test-token"
          orgId="org-1"
          showHistory={true}
          onRerunComplete={onRerunComplete}
        />
      </MemoryRouter>,
    );
    expect(
      screen.getByText("Voice input is unavailable in this browser. Use the text box below instead."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit & Re-run Model" })).toBeDisabled();

    // Mock SpeechRecognition with permission denied first, then transcript capture.
    let denyOnce = true;
    class FakeRecognition {
      lang = "";
      continuous = false;
      interimResults = false;
      onresult: ((e: { results: ArrayLike<{ 0?: { transcript: string } }> }) => void) | null = null;
      onerror: ((e: { error: string }) => void) | null = null;
      onend: (() => void) | null = null;
      start() {
        if (denyOnce) {
          denyOnce = false;
          this.onerror?.({ error: "not-allowed" });
          this.onend?.();
        } else {
          this.onresult?.({
            results: [{ 0: { transcript: "Wrong revenue figure" } }],
          });
          this.onend?.();
        }
      }
      stop() {
        this.onend?.();
      }
    }
    Object.defineProperty(window, "SpeechRecognition", {
      configurable: true,
      writable: true,
      value: FakeRecognition,
    });

    rerender(
      <MemoryRouter>
        <VoiceErrorReportPanel
          accessToken="test-token"
          orgId="org-1"
          showHistory={true}
          onRerunComplete={onRerunComplete}
        />
      </MemoryRouter>,
    );
    // Force a fresh component mount check by clicking Start Voice Recording.
    fireEvent.click(screen.getByRole("button", { name: "Start Voice Recording" }));
    await waitFor(() =>
      expect(
        screen.getByText(
          "Microphone permission was denied. Allow microphone access or type your report below.",
        ),
      ).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Start Voice Recording" }));
    const textarea = screen.getByLabelText(/Error report transcript/i) as HTMLTextAreaElement;
    await waitFor(() => expect(textarea.value).toBe("Wrong revenue figure"));
    // NEVER auto-submit!
    expect(mockSubmitVoice).not.toHaveBeenCalled();

    fireEvent.change(textarea, { target: { value: "Wrong revenue figure corrected by user" } });
    expect(screen.getByText("Edited before submit")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit & Re-run Model" })).toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox", { name: /I reviewed this report/i }));
    fireEvent.click(screen.getByRole("button", { name: "Submit & Re-run Model" }));

    await waitFor(() =>
      expect(mockSubmitVoice).toHaveBeenCalledWith("test-token", "org-1", {
        transcript: "Wrong revenue figure corrected by user",
        language_hint: "en",
        workflow_execution_id: null,
        claim_id: null,
        input_method: "voice",
        edited_before_submit: true,
        confirmed_by_user: true,
        rerun_model: true,
      }),
    );
    expect(onRerunComplete).toHaveBeenCalledWith("rerun-exec-99");
    const rerunLinks = screen.getAllByRole("link", { name: /Open New Re-Run/i });
    expect(rerunLinks.length).toBeGreaterThanOrEqual(1);
    expect(rerunLinks[0]).toHaveAttribute("href", "/my-runs/rerun-exec-99");
  });

  it("allows disabling automatic re-run and surfaces re-run failure warnings safely", async () => {
    mockSubmitVoice.mockResolvedValueOnce({
      id: "vr-skip",
      org_id: "org-1",
      workflow_execution_id: null,
      claim_id: null,
      original_transcript: "Save without rerun",
      detected_language: "en",
      translated_summary: null,
      input_method: "text",
      edited_before_submit: false,
      status: "submitted",
      rerun_execution_id: null,
      rerun_status: "skipped",
      rerun_error: null,
      created_at: "2026-12-31T00:00:00Z",
    });

    render(
      <MemoryRouter>
        <VoiceErrorReportPanel accessToken="test-token" orgId="org-1" showHistory={false} />
      </MemoryRouter>,
    );

    const textarea = screen.getByLabelText(/Error report transcript/i);
    fireEvent.change(textarea, { target: { value: "Save without rerun" } });
    fireEvent.click(screen.getByRole("checkbox", { name: /Re-run the AI model immediately/i }));
    fireEvent.click(screen.getByRole("checkbox", { name: /I reviewed this report/i }));
    fireEvent.click(screen.getByRole("button", { name: "Submit Report" }));

    await waitFor(() =>
      expect(mockSubmitVoice).toHaveBeenCalledWith("test-token", "org-1", {
        transcript: "Save without rerun",
        language_hint: "en",
        workflow_execution_id: null,
        claim_id: null,
        input_method: "text",
        edited_before_submit: false,
        confirmed_by_user: true,
        rerun_model: false,
      }),
    );

    mockSubmitVoice.mockResolvedValueOnce({
      id: "vr-fail",
      org_id: "org-1",
      workflow_execution_id: null,
      claim_id: null,
      original_transcript: "Trigger failed rerun",
      detected_language: "en",
      translated_summary: null,
      input_method: "text",
      edited_before_submit: false,
      status: "rerun_failed",
      rerun_execution_id: null,
      rerun_status: "failed",
      rerun_error: "Daily limit reached",
      created_at: "2026-12-31T00:00:00Z",
    });

    fireEvent.change(textarea, { target: { value: "Trigger failed rerun" } });
    fireEvent.click(screen.getByRole("checkbox", { name: /Re-run the AI model immediately/i }));
    fireEvent.click(screen.getByRole("checkbox", { name: /I reviewed this report/i }));
    fireEvent.click(screen.getByRole("button", { name: "Submit & Re-run Model" }));

    await waitFor(() =>
      expect(
        screen.getByText(/Report saved, but the model re-run failed: Daily limit reached/i),
      ).toBeInTheDocument(),
    );
  });

  it("switches Provenance DAG to an accessible structured table view", async () => {
    mockListExecutions.mockResolvedValue([
      {
        id: "exec-12345678",
        org_id: "org-1",
        workflow_id: "wf-1",
        status: "completed",
        mode: "MOCK",
        defense_mode: "protected",
        topology: "linear",
        seed: 42,
        tokens_used: 100,
        token_budget: 2000,
        time_limit_seconds: 60,
        started_at: null,
        completed_at: null,
        error_message: null,
        created_at: "2026-12-31T00:00:00Z",
      },
    ]);
    mockFetchDag.mockResolvedValue({
      execution_id: "exec-12345678",
      cycle_free: true,
      node_count: 2,
      edge_count: 1,
      nodes: [
        {
          id: "claim-parent-1",
          origin_agent: "extractor",
          statement: "Q3 revenue was $4.2M.",
          claim_type: "numeric",
          verification_status: "verified",
          numeric_values: [4.2],
          entities: [],
          evidence_ids: ["ev-0001"],
          evidence_snippets: { "ev-0001": "Source says $4.2M." },
          downstream_claim_ids: ["claim-child-2"],
          affected_agents: ["report"],
          rerun_order: ["report"],
          node_trust_score: 0.98,
          node_quarantined: false,
          extracted_at: "2026-12-31T00:00:00Z",
        },
        {
          id: "claim-child-2",
          origin_agent: "report",
          statement: "Revenue jumped to $12M.",
          claim_type: "numeric",
          verification_status: "rejected",
          numeric_values: [12],
          entities: [],
          evidence_ids: ["ev-0001"],
          evidence_snippets: { "ev-0001": "Source says $4.2M." },
          downstream_claim_ids: [],
          affected_agents: [],
          rerun_order: [],
          node_trust_score: 0.4,
          node_quarantined: true,
          extracted_at: "2026-12-31T00:00:00Z",
        },
      ],
      edges: [
        {
          id: "edge-1",
          source: "claim-parent-1",
          target: "claim-child-2",
          dependency_type: "evidence_lineage",
        },
      ],
      avg_tier1_latency_ms: 12,
      exceeds_50ms_target: false,
    });

    render(<ProvenanceDagPage onOpenAuth={vi.fn()} />);
    await waitFor(() => expect(screen.getByTestId("mock-react-flow")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Table View (Accessible)" }));
    const table = await screen.findByRole("table");
    const tableQueries = within(table);
    expect(tableQueries.getByText("Q3 revenue was $4.2M.")).toBeInTheDocument();
    expect(tableQueries.getByText("Revenue jumped to $12M.")).toBeInTheDocument();
    expect(tableQueries.getAllByText("verified").length).toBeGreaterThanOrEqual(1);
    expect(tableQueries.getAllByText("rejected").length).toBeGreaterThanOrEqual(1);
    expect(tableQueries.getAllByText(/claim-ch/i).length).toBeGreaterThanOrEqual(1);
    expect(tableQueries.getAllByText(/claim-pa/i).length).toBeGreaterThanOrEqual(1);
  });

  it("shows honest visible fallback notice when requested TTS voice is missing", () => {
    const speak = vi.fn();
    class FakeUtterance {
      text: string;
      lang = "";
      voice: SpeechSynthesisVoice | null = null;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(t: string) {
        this.text = t;
      }
    }
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      writable: true,
      value: { speak, pause: vi.fn(), resume: vi.fn(), cancel: vi.fn(), getVoices: () => [] },
    });

    render(<SpeakButton text="ఆదాయం $4.2M." language="te" />);
    fireEvent.click(screen.getByRole("button", { name: /Listen to this text/i }));
    expect(
      screen.getAllByText(/No తెలుగు voice is installed on this device/i).length,
    ).toBeGreaterThanOrEqual(1);
  });

  it("manages modal focus, Escape close, and skip-to-main-content landmark", () => {
    const onClose = vi.fn();
    render(
      <MemoryRouter>
        <SidebarLayout
          health={{ status: "ok", data: null, error: null, requestId: null, refresh: vi.fn() }}
          onOpenAuth={vi.fn()}
        >
          <div>Main body</div>
        </SidebarLayout>
        <AuthModal open={true} onClose={onClose} />
      </MemoryRouter>,
    );

    const skipLink = screen.getByRole("link", { name: "Skip to main content" });
    expect(skipLink).toHaveAttribute("href", "#main-content");
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toHaveAttribute("aria-labelledby", "auth-modal-title");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("hides the Lab toggle for signed-out guest users and shows it for admins", () => {
    mockAuthState.accessToken = null;
    mockAuthState.selectedOrg = null;
    const { rerender } = render(
      <MemoryRouter initialEntries={["/profile"]}>
        <SidebarLayout
          health={{ status: "ok", data: null, error: null, requestId: null, refresh: vi.fn() }}
          onOpenAuth={vi.fn()}
        >
          <div>Guest view</div>
        </SidebarLayout>
      </MemoryRouter>,
    );
    expect(screen.queryByRole("button", { name: "Lab" })).not.toBeInTheDocument();

    mockAuthState.accessToken = "admin-token";
    mockAuthState.selectedOrg = {
      org_id: "org-1",
      org_name: "Test Org",
      org_slug: "test-org",
      role: "admin",
    };
    rerender(
      <MemoryRouter initialEntries={["/profile"]}>
        <SidebarLayout
          health={{ status: "ok", data: null, error: null, requestId: null, refresh: vi.fn() }}
          onOpenAuth={vi.fn()}
        >
          <div>Admin view</div>
        </SidebarLayout>
      </MemoryRouter>,
    );
    expect(screen.getByRole("button", { name: "Lab" })).toBeInTheDocument();
  });
});

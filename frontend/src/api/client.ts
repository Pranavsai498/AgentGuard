import type {
  AccessibleClaimReportResponse,
  AnalyzeProvenanceResponse,
  ApiErrorResponse,
  AuditIntegrityResponse,
  AuditLogResponse,
  ChatMessageResponse,
  ChatSessionResponse,
  CustomerClaimReviewResponse,
  CustomerQuotaResponse,
  CustomerRunDetailResponse,
  CustomerRunListItem,
  CustomerTelemetryResponse,
  ExecutionSummaryResponse,
  ExplanationMode,
  HealthResponse,
  IncidentReportResponse,
  LabExecutionDetailResponse,
  LanguageDetectResponse,
  LocalizedExplanationResponse,
  MeResponse,
  OrgOverviewResponse,
  OrganizationResponse,
  ProvenanceDagResponse,
  RuntimeMode,
  SafeSettingsResponse,
  ShowcaseReplayItem,
  SplitScreenDemoResponse,
  SupportedLanguageCode,
  SupportedLanguageItem,
  UploadedFileResponse,
  UrlFetchResponse,
  VoiceReportResponse,
} from "../types/api";

const DEFAULT_API_BASE_URL = "http://localhost:8000";
const REQUEST_TIMEOUT_MS = 30_000;
const LONG_REQUEST_TIMEOUT_MS = 300_000;

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured === "string" && configured.trim().length > 0) {
    try {
      const parsed = new URL(configured.trim());
      if (parsed.protocol === "http:" || parsed.protocol === "https:") {
        return parsed.origin;
      }
    } catch {
      // Fall through to environment-aware default.
    }
  }

  // Standalone Vite dev/preview (port 5173) talks to local uvicorn on port 8000.
  // In Vercel Services production, previews, and `vercel dev`, use same-origin relative URLs
  // so top-level vercel.json rewrites route backend paths directly with zero CORS.
  if (typeof window !== "undefined") {
    const isLocalHost =
      window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
    if (!isLocalHost || window.location.port !== "5173") {
      return "";
    }
  }

  return DEFAULT_API_BASE_URL;
}

export class ApiClientError extends Error {
  public readonly status: number | null;
  public readonly code: string;
  public readonly requestId: string | null;

  constructor(message: string, status: number | null, code: string, requestId: string | null) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  accessToken?: string | null,
  timeoutMs: number = REQUEST_TIMEOUT_MS,
): Promise<T> {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
  const callerSignal = init?.signal;
  const onCallerAbort = () => controller.abort();
  if (callerSignal) {
    if (callerSignal.aborted) {
      controller.abort();
    } else {
      callerSignal.addEventListener("abort", onCallerAbort, { once: true });
    }
  }

  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (init?.body && !(init.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  try {
    const response = await fetch(`${getApiBaseUrl()}${path}`, {
      ...init,
      headers: {
        ...headers,
        ...(init?.headers as Record<string, string> | undefined),
      },
      signal: controller.signal,
    });

    if (!response.ok) {
      let message = `Request failed with HTTP ${response.status}.`;
      let code = `http_${response.status}`;
      let requestId: string | null = response.headers.get("X-Request-ID");

      try {
        const errorPayload = (await response.json()) as Partial<ApiErrorResponse>;
        if (errorPayload.error?.message) {
          message = errorPayload.error.message;
        }
        if (errorPayload.error?.code) {
          code = errorPayload.error.code;
        }
        if (errorPayload.error?.request_id) {
          requestId = errorPayload.error.request_id;
        }
      } catch {
        // Keep generic message when body is non-JSON.
      }

      throw new ApiClientError(message, response.status, code, requestId);
    }

    if (response.status === 204) {
      return undefined as T;
    }
    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ApiClientError) {
      throw error;
    }
    if (error instanceof DOMException && error.name === "AbortError") {
      const waitLabel =
        timeoutMs >= 60_000
          ? `${Math.round(timeoutMs / 60_000)} minute(s)`
          : `${Math.round(timeoutMs / 1000)} seconds`;
      throw new ApiClientError(
        `Request timed out after ${waitLabel} while waiting for the backend. Please retry or check Past Runs.`,
        null,
        "timeout",
        null,
      );
    }
    throw new ApiClientError(
      "Unable to reach the AgentGuard backend API. Confirm it is running and CORS allows this origin.",
      null,
      "network_error",
      null,
    );
  } finally {
    window.clearTimeout(timeoutId);
    callerSignal?.removeEventListener("abort", onCallerAbort);
  }
}

export async function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", { method: "GET" });
}

export async function fetchSupportedLanguages(): Promise<SupportedLanguageItem[]> {
  return requestJson<SupportedLanguageItem[]>("/languages", { method: "GET" });
}

export async function updateUserLanguage(
  accessToken: string,
  language: SupportedLanguageCode,
): Promise<{ user_id: string; preferred_language: SupportedLanguageCode }> {
  return requestJson<{ user_id: string; preferred_language: SupportedLanguageCode }>(
    "/auth/language",
    {
      method: "PUT",
      body: JSON.stringify({ language }),
    },
    accessToken,
  );
}

export async function fetchMe(accessToken: string): Promise<MeResponse> {
  return requestJson<MeResponse>("/auth/me", { method: "GET" }, accessToken);
}

export async function recordLoginEvent(accessToken: string): Promise<void> {
  await requestJson<{ recorded_for_orgs: string[] }>(
    "/auth/login-event",
    { method: "POST" },
    accessToken,
  );
}

export async function createOrganization(
  accessToken: string,
  name: string,
  slug: string,
): Promise<OrganizationResponse> {
  return requestJson<OrganizationResponse>(
    "/orgs",
    {
      method: "POST",
      body: JSON.stringify({ name, slug }),
    },
    accessToken,
  );
}

export async function fetchAuditLogs(
  accessToken: string,
  orgId: string,
): Promise<AuditLogResponse[]> {
  return requestJson<AuditLogResponse[]>(
    `/orgs/${encodeURIComponent(orgId)}/audit-logs?limit=100`,
    { method: "GET" },
    accessToken,
  );
}

export async function verifyAuditLogs(
  accessToken: string,
  orgId: string,
): Promise<AuditIntegrityResponse> {
  return requestJson<AuditIntegrityResponse>(
    `/orgs/${encodeURIComponent(orgId)}/audit-logs/verify`,
    { method: "POST" },
    accessToken,
  );
}

export async function listExecutions(
  accessToken: string,
  orgId: string,
  labOnly = false,
): Promise<ExecutionSummaryResponse[]> {
  const qs = labOnly ? "limit=50&lab_only=true" : "limit=50";
  return requestJson<ExecutionSummaryResponse[]>(
    `/orgs/${encodeURIComponent(orgId)}/executions?${qs}`,
    { method: "GET" },
    accessToken,
  );
}

export async function getLabExecutionDetail(
  accessToken: string,
  orgId: string,
  executionId: string,
): Promise<LabExecutionDetailResponse> {
  return requestJson<LabExecutionDetailResponse>(
    `/orgs/${encodeURIComponent(orgId)}/executions/${encodeURIComponent(executionId)}`,
    { method: "GET" },
    accessToken,
  );
}

export async function deleteLabExecution(
  accessToken: string,
  orgId: string,
  executionId: string,
): Promise<void> {
  return requestJson<void>(
    `/orgs/${encodeURIComponent(orgId)}/executions/${encodeURIComponent(executionId)}`,
    { method: "DELETE" },
    accessToken,
  );
}

export async function analyzeExecutionProvenance(
  accessToken: string,
  orgId: string,
  executionId: string,
): Promise<AnalyzeProvenanceResponse> {
  return requestJson<AnalyzeProvenanceResponse>(
    `/orgs/${encodeURIComponent(orgId)}/executions/${encodeURIComponent(executionId)}/analyze-provenance`,
    { method: "POST" },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function fetchExecutionDag(
  accessToken: string,
  orgId: string,
  executionId: string,
  signal?: AbortSignal,
): Promise<ProvenanceDagResponse> {
  return requestJson<ProvenanceDagResponse>(
    `/orgs/${encodeURIComponent(orgId)}/executions/${encodeURIComponent(executionId)}/dag`,
    { method: "GET", signal },
    accessToken,
  );
}

export async function fetchRecordedDemoRun(): Promise<SplitScreenDemoResponse> {
  return requestJson<SplitScreenDemoResponse>("/demo/recorded-run", { method: "GET" }, null);
}

export async function resumeCustomerRun(
  accessToken: string,
  orgId: string,
  executionId: string,
): Promise<CustomerRunDetailResponse> {
  return requestJson<CustomerRunDetailResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/runs/${encodeURIComponent(executionId)}/resume`,
    { method: "POST" },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function runSplitScreenDemo(
  payload: {
    topology: "linear" | "star" | "mesh";
    source_text: string;
    agent_draft: string;
    fault_kind?:
      | "none"
      | "wrong_number"
      | "wrong_date"
      | "unsupported_claim"
      | "contradiction"
      | "hidden_instruction";
    target_agent?: "research" | "analysis" | "verification" | "report";
    seed: number;
    mode: RuntimeMode;
  },
  accessToken?: string | null,
  orgId?: string | null,
): Promise<SplitScreenDemoResponse> {
  if (accessToken && orgId) {
    return requestJson<SplitScreenDemoResponse>(
      `/orgs/${encodeURIComponent(orgId)}/demo/split-screen`,
      { method: "POST", body: JSON.stringify(payload) },
      accessToken,
      LONG_REQUEST_TIMEOUT_MS,
    );
  }
  return requestJson<SplitScreenDemoResponse>(
    "/demo/split-screen-preview",
    {
      method: "POST",
      body: JSON.stringify({ ...payload, mode: "MOCK" }),
    },
    null,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function fetchOrgOverview(
  accessToken: string,
  orgId: string,
): Promise<OrgOverviewResponse> {
  return requestJson<OrgOverviewResponse>(
    `/orgs/${encodeURIComponent(orgId)}/overview`,
    { method: "GET" },
    accessToken,
  );
}

export async function recalculateAgentHealth(
  accessToken: string,
  orgId: string,
): Promise<OrgOverviewResponse["agents"]> {
  return requestJson<OrgOverviewResponse["agents"]>(
    `/orgs/${encodeURIComponent(orgId)}/agents/recalculate-health`,
    { method: "POST" },
    accessToken,
  );
}

export async function fetchSafeSettings(
  accessToken: string,
  orgId: string,
): Promise<SafeSettingsResponse> {
  return requestJson<SafeSettingsResponse>(
    `/orgs/${encodeURIComponent(orgId)}/settings`,
    { method: "GET" },
    accessToken,
  );
}

export async function bootstrapCustomerWorkspace(accessToken: string): Promise<MeResponse> {
  return requestJson<MeResponse>(
    "/auth/customer-signup-bootstrap",
    { method: "POST" },
    accessToken,
  );
}

export async function fetchCustomerUsage(
  accessToken: string,
  orgId: string,
): Promise<CustomerQuotaResponse> {
  return requestJson<CustomerQuotaResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/usage`,
    { method: "GET" },
    accessToken,
  );
}

export async function uploadCustomerFile(
  accessToken: string,
  orgId: string,
  file: File,
): Promise<UploadedFileResponse> {
  const formData = new FormData();
  formData.append("file", file);
  return requestJson<UploadedFileResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/sources/upload`,
    { method: "POST", body: formData },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function fetchCustomerUrl(
  accessToken: string,
  orgId: string,
  url: string,
): Promise<UrlFetchResponse> {
  return requestJson<UrlFetchResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/sources/fetch-url`,
    { method: "POST", body: JSON.stringify({ url }) },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function createCustomerRun(
  accessToken: string,
  orgId: string,
  payload: {
    task_text: string;
    protection_level: "standard" | "strict";
    sources: Array<{ label: string; text: string }>;
    fetched_source_ids: string[];
    uploaded_file_ids: string[];
    seed?: number;
  },
): Promise<CustomerRunDetailResponse> {
  return requestJson<CustomerRunDetailResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/runs`,
    { method: "POST", body: JSON.stringify(payload) },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function listCustomerRuns(
  accessToken: string,
  orgId: string,
  includeTestRuns = false,
): Promise<CustomerRunListItem[]> {
  return requestJson<CustomerRunListItem[]>(
    `/orgs/${encodeURIComponent(orgId)}/customer/runs?include_test_runs=${String(includeTestRuns)}`,
    { method: "GET" },
    accessToken,
  );
}

export async function getCustomerRunDetail(
  accessToken: string,
  orgId: string,
  executionId: string,
  signal?: AbortSignal,
): Promise<CustomerRunDetailResponse> {
  return requestJson<CustomerRunDetailResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/runs/${encodeURIComponent(executionId)}`,
    { method: "GET", signal },
    accessToken,
  );
}

export async function reviewCustomerClaim(
  accessToken: string,
  orgId: string,
  executionId: string,
  claimId: string,
  decision: "verified" | "rejected",
  rationale?: string,
): Promise<CustomerClaimReviewResponse> {
  return requestJson<CustomerClaimReviewResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/runs/${encodeURIComponent(executionId)}/claims/${encodeURIComponent(claimId)}/review`,
    {
      method: "POST",
      body: JSON.stringify({ decision, ...(rationale ? { rationale } : {}) }),
    },
    accessToken,
  );
}

export async function deleteCustomerRun(
  accessToken: string,
  orgId: string,
  executionId: string,
): Promise<void> {
  await requestJson<void>(
    `/orgs/${encodeURIComponent(orgId)}/customer/runs/${encodeURIComponent(executionId)}`,
    { method: "DELETE" },
    accessToken,
  );
}

export async function listCustomerIncidents(
  accessToken: string,
  orgId: string,
  includeTestRuns = false,
): Promise<IncidentReportResponse[]> {
  return requestJson<IncidentReportResponse[]>(
    `/orgs/${encodeURIComponent(orgId)}/customer/incidents?include_test_runs=${String(includeTestRuns)}`,
    { method: "GET" },
    accessToken,
  );
}

export async function fetchCustomerTelemetry(
  accessToken: string,
  orgId: string,
): Promise<CustomerTelemetryResponse> {
  return requestJson<CustomerTelemetryResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/telemetry`,
    { method: "GET" },
    accessToken,
  );
}

export async function createChatSession(
  accessToken: string,
  orgId: string,
  payload: { workflow_execution_id?: string | null; title?: string },
): Promise<ChatSessionResponse> {
  return requestJson<ChatSessionResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/chat/sessions`,
    { method: "POST", body: JSON.stringify(payload) },
    accessToken,
  );
}

export async function listChatSessions(
  accessToken: string,
  orgId: string,
): Promise<ChatSessionResponse[]> {
  return requestJson<ChatSessionResponse[]>(
    `/orgs/${encodeURIComponent(orgId)}/customer/chat/sessions`,
    { method: "GET" },
    accessToken,
  );
}

export async function listChatMessages(
  accessToken: string,
  orgId: string,
  sessionId: string,
): Promise<ChatMessageResponse[]> {
  return requestJson<ChatMessageResponse[]>(
    `/orgs/${encodeURIComponent(orgId)}/customer/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
    { method: "GET" },
    accessToken,
  );
}

export async function sendChatMessage(
  accessToken: string,
  orgId: string,
  sessionId: string,
  content: string,
): Promise<ChatMessageResponse[]> {
  return requestJson<ChatMessageResponse[]>(
    `/orgs/${encodeURIComponent(orgId)}/customer/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
    { method: "POST", body: JSON.stringify({ content }) },
    accessToken,
    30_000,
  );
}

export async function confirmChatAction(
  accessToken: string,
  orgId: string,
  sessionId: string,
  payload: { message_id: string; action_id: string; confirmation_token: string },
): Promise<ChatMessageResponse> {
  return requestJson<ChatMessageResponse>(
    `/orgs/${encodeURIComponent(orgId)}/customer/chat/sessions/${encodeURIComponent(sessionId)}/confirm-action`,
    { method: "POST", body: JSON.stringify(payload) },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function fetchAdminShowcase(
  accessToken: string,
  orgId: string,
): Promise<ShowcaseReplayItem[]> {
  return requestJson<ShowcaseReplayItem[]>(
    `/orgs/${encodeURIComponent(orgId)}/admin/showcase`,
    { method: "GET" },
    accessToken,
  );
}

export async function detectTextLanguage(
  accessToken: string,
  text: string,
): Promise<LanguageDetectResponse> {
  return requestJson<LanguageDetectResponse>(
    "/multilingual/detect",
    { method: "POST", body: JSON.stringify({ text }) },
    accessToken,
  );
}

export async function explainClaimMultilingual(
  accessToken: string,
  orgId: string,
  claimId: string,
  payload: { language: SupportedLanguageCode; mode: ExplanationMode; force_refresh?: boolean },
  signal?: AbortSignal,
): Promise<LocalizedExplanationResponse> {
  return requestJson<LocalizedExplanationResponse>(
    `/orgs/${encodeURIComponent(orgId)}/claims/${encodeURIComponent(claimId)}/explain`,
    { method: "POST", body: JSON.stringify(payload), signal },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function fetchAccessibleClaimReport(
  accessToken: string,
  orgId: string,
  claimId: string,
  language: SupportedLanguageCode,
  mode: ExplanationMode,
  signal?: AbortSignal,
): Promise<AccessibleClaimReportResponse> {
  const qs = `language=${encodeURIComponent(language)}&mode=${encodeURIComponent(mode)}`;
  return requestJson<AccessibleClaimReportResponse>(
    `/orgs/${encodeURIComponent(orgId)}/claims/${encodeURIComponent(claimId)}/accessible-report?${qs}`,
    { method: "GET", signal },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function submitVoiceErrorReport(
  accessToken: string,
  orgId: string,
  payload: {
    transcript: string;
    language_hint?: SupportedLanguageCode;
    workflow_execution_id?: string | null;
    claim_id?: string | null;
    input_method: "voice" | "text";
    edited_before_submit: boolean;
    confirmed_by_user: boolean;
    rerun_model?: boolean;
  },
): Promise<VoiceReportResponse> {
  return requestJson<VoiceReportResponse>(
    `/orgs/${encodeURIComponent(orgId)}/incidents/voice-report`,
    { method: "POST", body: JSON.stringify(payload) },
    accessToken,
    LONG_REQUEST_TIMEOUT_MS,
  );
}

export async function listVoiceErrorReports(
  accessToken: string,
  orgId: string,
): Promise<VoiceReportResponse[]> {
  return requestJson<VoiceReportResponse[]>(
    `/orgs/${encodeURIComponent(orgId)}/incidents/voice-reports?limit=50`,
    { method: "GET" },
    accessToken,
  );
}

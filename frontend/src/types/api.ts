export type RuntimeMode = "MOCK" | "LIVE";

export type SupportedLanguageCode = "en" | "te" | "hi" | "ta";

export interface SupportedLanguageItem {
  code: SupportedLanguageCode;
  name: string;
  native_name: string;
  speech_locale: string;
  font_family: string;
}

export interface HealthResponse {
  status: "ok";
  service: string;
  version: string;
  environment: string;
  mode: RuntimeMode;
  local_only_mode: boolean;
  kill_switch_active: boolean;
  llm_key_configured: boolean;
  database_configured: boolean;
  auth_configured: boolean;
  ml_enabled?: boolean;
  ml_loaded?: boolean;
  ml_load_error?: string | null;
  llm_model?: string;
  llm_verifier_model?: string;
  llm_fallback_configured?: boolean;
  timestamp: string;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  request_id: string | null;
  details: Array<{
    loc: string[];
    msg: string;
    type: string;
  }>;
}

export interface ApiErrorResponse {
  error: ApiErrorBody;
}

export interface MembershipSummary {
  org_id: string;
  org_name: string;
  org_slug: string;
  role: "admin" | "analyst" | "viewer" | string;
}

export interface MeResponse {
  user_id: string;
  email: string;
  display_name: string | null;
  preferred_language?: SupportedLanguageCode;
  memberships: MembershipSummary[];
}

export interface OrganizationResponse {
  id: string;
  name: string;
  slug: string;
  plan: string;
  role: string;
  created_at: string;
}

export interface AuditLogResponse {
  id: string;
  org_id: string;
  sequence_number: number;
  actor_id: string;
  actor_role: string;
  event_type: string;
  resource_type: string;
  resource_id: string;
  payload: Record<string, unknown>;
  prev_hash: string;
  record_hash: string;
  created_at: string;
}

export interface AuditIntegrityResponse {
  org_id: string;
  valid: boolean;
  records_checked: number;
  broken_sequence_number: number | null;
  reason: string | null;
}

export interface ExecutionSummaryResponse {
  id: string;
  org_id: string;
  workflow_id: string;
  status: string;
  mode: RuntimeMode | string;
  defense_mode: string;
  topology: string;
  seed: number;
  tokens_used: number;
  token_budget: number;
  time_limit_seconds: number;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
  task_preview?: string | null;
  created_at: string;
}

export interface LabExecutionDetailResponse extends ExecutionSummaryResponse {
  task_prompt: string;
  steps: Array<{
    id: string;
    agent_role: string;
    hop_index: number;
    attempt_number: number;
    status: string;
    input_summary: Record<string, unknown>;
    output_summary: Record<string, unknown>;
    tokens_used: number;
    latency_ms: number;
    is_cached: boolean;
    created_at: string;
    updated_at: string;
  }>;
  evidence: Array<{
    id: string;
    source_type: string;
    source_id: string;
    uri: string | null;
    snippet: string;
    raw_payload_sha256: string;
    captured_at: string;
  }>;
}

export interface DagNodeResponse {
  id: string;
  origin_agent: string;
  statement: string;
  claim_type: string;
  verification_status: string;
  numeric_values: unknown[];
  entities: unknown[];
  evidence_ids: string[];
  evidence_snippets: Record<string, string>;
  downstream_claim_ids: string[];
  affected_agents: string[];
  rerun_order: string[];
  node_trust_score: number | null;
  node_quarantined: boolean;
  extracted_at: string;
}

export interface DagEdgeResponse {
  id: string;
  source: string;
  target: string;
  dependency_type: string;
}

export interface ProvenanceDagResponse {
  execution_id: string;
  cycle_free: boolean;
  node_count: number;
  edge_count: number;
  nodes: DagNodeResponse[];
  edges: DagEdgeResponse[];
  avg_tier1_latency_ms: number;
  exceeds_50ms_target: boolean;
}

export interface AnalyzeProvenanceResponse {
  execution_id: string;
  claims_created: number;
  edges_created: number;
  cycle_detected: boolean;
  tier1_avg_latency_ms: number;
  exceeds_50ms_target: boolean;
  ml_backend: string;
  counts_by_status: Record<string, number>;
  agent_trust_scores: Record<string, Record<string, unknown>>;
}

export interface SplitScreenFrame {
  step_index: number;
  title: string;
  description: string;
  left_nodes: Record<string, string>;
  right_nodes: Record<string, string>;
}

export type LabFaultKind =
  | "none"
  | "wrong_number"
  | "wrong_date"
  | "unsupported_claim"
  | "contradiction"
  | "hidden_instruction";

export interface SplitScreenDemoResponse {
  mode: string;
  topology: string;
  source_text: string;
  agent_draft: string;
  healed_output: string;
  left_output?: string;
  left_tokens_used?: number;
  right_tokens_used?: number;
  left_broke: boolean;
  left_affected_agents: string[];
  left_latency_ms: number;
  right_detected: boolean;
  right_healed: boolean;
  right_status?: string;
  right_preserved_agents: string[];
  right_rerun_agents: string[];
  right_latency_ms: number;
  fault_kind?: LabFaultKind;
  target_agent?: string;
  simulated_fault_label?: string | null;
  recorded_run?: boolean;
  label?: string;
  recorded_at_utc?: string;
  frames: SplitScreenFrame[];
}

export interface OrgOverviewResponse {
  totals: {
    workflows: number;
    executions: number;
    claims: number;
    recoveries: number;
    flagged_verifications: number;
  };
  agents: Array<{
    name: string;
    trust_score: number;
    quarantined: boolean;
    quarantine_reason: string | null;
    verified_count?: number;
    needs_review_count?: number;
    rejected_count?: number;
    total_claims?: number;
    verification_rate?: number | null;
  }>;
  recent_events: Array<{
    sequence_number: number;
    event_type: string;
    actor_role: string;
    resource_type: string;
    created_at: string;
  }>;
}

export interface SafeSettingsResponse {
  app_name: string;
  app_version: string;
  environment: string;
  mode: string;
  local_only_mode: boolean;
  kill_switch_active: boolean;
  llm_default_provider: string;
  llm_default_model: string;
  llm_verifier_provider: string;
  llm_verifier_model: string;
  allow_same_provider_verifier?: boolean;
  enable_tier1_ml?: boolean;
  tier1_ml_loaded?: boolean;
  llm_key_configured: boolean;
  database_configured: boolean;
  auth_configured: boolean;
  default_max_hops: number;
  default_max_retries: number;
  default_max_token_budget: number;
  default_max_time_seconds: number;
  rate_limit_default: string;
  secrets_exposed: boolean;
}

export interface CustomerQuotaResponse {
  runs_per_day: number;
  runs_unlimited?: boolean;
  runs_used_today: number;
  runs_remaining_today: number;
  tokens_per_run: number;
  max_file_bytes: number;
  max_url_fetches_per_day: number;
  url_fetches_used_today: number;
  rate_limit_per_minute: number;
  tokens_used_total: number;
  usage_date: string;
}

export interface UploadedFileResponse {
  source_id: string;
  file_id: string;
  safe_filename: string;
  detected_type: string;
  byte_length: number;
  page_count: number | null;
  raw_sha256: string;
  extracted_text: string;
  injection_flagged: boolean;
  injection_styles: string[];
  injection_reasons: string[];
  detected_language?: SupportedLanguageCode;
  detected_languages?: SupportedLanguageCode[];
  is_mixed_language?: boolean;
  storage_backend: string;
  storage_path: string | null;
}

export interface UrlFetchResponse {
  source_id: string;
  final_url: string;
  content_type: string;
  byte_length: number;
  raw_sha256: string;
  extracted_text: string;
  injection_flagged: boolean;
  injection_styles: string[];
  injection_reasons: string[];
  detected_language?: SupportedLanguageCode;
  detected_languages?: SupportedLanguageCode[];
  is_mixed_language?: boolean;
}

export interface CustomerRunListItem {
  execution_id: string;
  customer_input_id: string;
  task_preview: string;
  run_kind: string;
  status: string;
  protection_status: string;
  protection_level: string;
  complexity: string;
  topology: string;
  mode: string;
  claims_total: number;
  claims_verified: number;
  claims_flagged: number;
  calm_message: string | null;
  tokens_used: number;
  created_at: string;
}

export interface CustomerRunDetailResponse {
  execution_id: string;
  customer_input_id: string;
  task_text: string;
  run_kind: string;
  status: string;
  protection_status: string;
  protection_level: string;
  mode: string;
  complexity: string;
  topology: string;
  calm_message: string | null;
  answer_text: string;
  claims_total: number;
  claims_verified: number;
  claims_flagged: number;
  tokens_used: number;
  latency_ms: number;
  injection_findings: Array<Record<string, unknown>>;
  plan: Record<string, unknown> | null;
  steps: Array<{
    id: string;
    agent_role: string;
    hop_index: number;
    attempt_number: number;
    status: string;
    preview: string;
    text: string;
    tokens_used: number;
    latency_ms: number;
    is_cached: boolean;
  }>;
  sources: Array<{
    id: string;
    source_id: string;
    source_type: string;
    label: string;
    uri: string | null;
    snippet: string;
    raw_payload_sha256: string;
  }>;
  claims: Array<{
    id: string;
    origin_agent: string;
    statement: string;
    detected_language?: SupportedLanguageCode;
    original_statement?: string | null;
    matched_source_sentence?: string | null;
    numeric_values: number[];
    evidence_ids: string[];
    verification_status: string;
  }>;
  verifications: Array<{
    id: string;
    claim_id: string;
    tier: string;
    status: string;
    verifier_model: string | null;
    numeric_check_passed: boolean | null;
    evidence_anchored: boolean;
    latency_ms: number;
    reason_codes: string[];
    rationale: string;
    reviewed_by?: string | null;
    checked_at?: string;
  }>;
  incident?: IncidentReportResponse | null;
  models_used?: string[];
  fallback_used?: boolean;
  stage_timings_ms?: Record<string, number>;
  failed_at_step_order?: number | null;
  error_message?: string | null;
  created_at: string;
}

export interface CustomerClaimReviewResponse {
  verification_id: string;
  claim_id: string;
  decision: "verified" | "rejected";
  reviewed_by: string;
  claims_total: number;
  claims_verified: number;
  claims_flagged: number;
  protection_status: string;
  calm_message: string | null;
  restored_original?: boolean;
  restored_statement?: string | null;
}

export interface IncidentReportResponse {
  id: string;
  execution_id: string;
  root_cause_claim_id: string | null;
  root_cause_agent: string;
  root_cause_kind: string;
  final_status: string;
  detection_evidence: string;
  blast_radius_ratio: number;
  preserved_steps: string[];
  rerun_steps: string[];
  before_text: string;
  after_text: string;
  plain_summary: string;
  conflicts_note: string | null;
  ladder_timeline: Array<{
    step: number;
    action_type: string;
    status: string;
    note: string;
    latency_ms: number;
    tokens_used: number;
  }>;
  attempts_count: number;
  fix_tokens_used: number;
  fix_latency_ms: number;
  run_kind: string;
  created_at: string;
}

export interface CustomerTelemetryBucket {
  run_kind: string;
  total_runs: number;
  incidents: number;
  fixed_and_verified: number;
  provisional_runs: number;
  fix_success_rate: number | null;
  avg_fix_attempts: number;
  avg_time_to_fix_ms: number;
  fix_cost_tokens: number;
  provisional_rate: number;
  false_positive_rate: number;
  defense_overhead_ratio: number;
}

export interface CustomerTelemetryResponse {
  customer: CustomerTelemetryBucket;
  test: CustomerTelemetryBucket;
}

export interface ChatSessionResponse {
  id: string;
  org_id: string;
  workflow_execution_id: string | null;
  title: string;
  created_at: string;
}

export interface ChatCitation {
  kind: string;
  id: string;
  label: string;
}

export interface ChatPendingAction {
  action_id: string;
  action_type: string;
  label: string;
  execution_id: string;
  params: Record<string, unknown>;
  confirmation_token?: string;
  status: string;
  result?: string;
}

export interface ChatMessageResponse {
  id: string;
  session_id: string;
  role: string;
  content: string;
  citations: ChatCitation[];
  pending_action: ChatPendingAction | null;
  injection_flagged: boolean;
  created_at: string;
}

export interface ShowcaseReplayItem {
  execution_id: string;
  replay: boolean;
  run_kind: string;
  label: string;
  mode: string;
  topology: string;
  protection_status: string;
  has_incident: boolean;
  incident_summary: string | null;
  tokens_used: number;
  created_at: string;
}

export type ExplanationMode = "simple" | "technical";

export interface LanguageDetectResponse {
  primary_language: SupportedLanguageCode;
  detected_languages: SupportedLanguageCode[];
  is_mixed: boolean;
  script_ratios: Record<string, number>;
  confidence: number;
  injection_flagged: boolean;
  injection_codes: string[];
}

export interface LocalizedExplanationResponse {
  claim_id: string;
  original_claim: string;
  original_language: string;
  target_language: SupportedLanguageCode;
  explanation_mode: ExplanationMode;
  explanation_text: string;
  explanation_version: string;
  ai_translated: boolean;
  translation_uncertain: boolean;
  model_used: string | null;
}

export interface AccessibleEvidenceRef {
  evidence_id: string;
  source_id: string;
  source_type: string;
  uri: string | null;
  original_snippet: string;
  sha256: string;
  source_location?: {
    paragraph_number: number;
    char_start: number;
    char_end: number;
  } | null;
}

export interface AccessibleDependencyItem {
  claim_id: string;
  origin_agent: string;
  statement: string;
  dependency_type: string;
  verification_status: string;
}

export interface AccessibleClaimReportResponse {
  claim_id: string;
  claim_short_id: string;
  origin_agent: string;
  original_claim: string;
  original_language: string;
  verification_status: string;
  risk_level: "low" | "medium" | "high" | "critical" | string;
  explanation: {
    language: SupportedLanguageCode;
    mode: ExplanationMode;
    text: string;
    ai_translated: boolean;
    translation_uncertain: boolean;
    model_used: string | null;
    version: string;
  };
  evidence_references: AccessibleEvidenceRef[];
  flagged_reasons: string[];
  human_review_status: string;
  recovery_status: string;
  upstream_dependencies: AccessibleDependencyItem[];
  downstream_dependencies: AccessibleDependencyItem[];
}

export interface VoiceReportResponse {
  id: string;
  org_id: string;
  workflow_execution_id: string | null;
  claim_id: string | null;
  original_transcript: string;
  detected_language: SupportedLanguageCode | string;
  translated_summary: string | null;
  input_method: "voice" | "text" | string;
  edited_before_submit: boolean;
  status: string;
  rerun_execution_id?: string | null;
  rerun_status?: "completed" | "failed" | "skipped" | string;
  rerun_error?: string | null;
  created_at: string;
}

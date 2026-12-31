import {
  AlertTriangle,
  BookOpen,
  FileCheck2,
  Globe,
  Loader2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  ApiClientError,
  explainClaimMultilingual,
  fetchAccessibleClaimReport,
} from "../api/client";
import { SUPPORTED_LANGUAGES, normalizeLanguageCode, type SupportedLanguageCode } from "../i18n";
import type {
  AccessibleClaimReportResponse,
  ExplanationMode,
  LocalizedExplanationResponse,
} from "../types/api";
import { SpeakButton } from "./SpeakButton";

interface ClaimExplanationPanelProps {
  accessToken: string;
  orgId: string;
  claimId: string;
}

export function ClaimExplanationPanel({
  accessToken,
  orgId,
  claimId,
}: ClaimExplanationPanelProps) {
  const { t, i18n } = useTranslation();
  const uiLang = normalizeLanguageCode(i18n.resolvedLanguage ?? i18n.language);
  const [openExplain, setOpenExplain] = useState(false);
  const [openReport, setOpenReport] = useState(false);
  const [language, setLanguage] = useState<SupportedLanguageCode>(uiLang);
  const [manualLangOverride, setManualLangOverride] = useState(false);
  const [mode, setMode] = useState<ExplanationMode>("simple");

  const [explanation, setExplanation] = useState<LocalizedExplanationResponse | null>(null);
  const [report, setReport] = useState<AccessibleClaimReportResponse | null>(null);
  const [loadingExplain, setLoadingExplain] = useState(false);
  const [loadingReport, setLoadingReport] = useState(false);
  const [errorExplain, setErrorExplain] = useState<string | null>(null);
  const [errorReport, setErrorReport] = useState<string | null>(null);

  const explainReqIdRef = useRef(0);
  const reportReqIdRef = useRef(0);
  const explainAbortRef = useRef<AbortController | null>(null);
  const reportAbortRef = useRef<AbortController | null>(null);
  const tRef = useRef(t);
  tRef.current = t;

  // Sync local language with global UI language unless user explicitly chose an override.
  useEffect(() => {
    if (!manualLangOverride) {
      setLanguage(uiLang);
    }
  }, [uiLang, manualLangOverride]);

  // Reset cached state if claim or org changes.
  useEffect(() => {
    setExplanation(null);
    setReport(null);
    setErrorExplain(null);
    setErrorReport(null);
  }, [claimId, orgId]);

  const loadExplanation = useCallback(
    async (lang: SupportedLanguageCode, detailMode: ExplanationMode, force = false) => {
      explainAbortRef.current?.abort();
      const controller = new AbortController();
      explainAbortRef.current = controller;
      const reqId = ++explainReqIdRef.current;

      setLoadingExplain(true);
      setErrorExplain(null);
      try {
        const res = await explainClaimMultilingual(
          accessToken,
          orgId,
          claimId,
          { language: lang, mode: detailMode, force_refresh: force },
          controller.signal,
        );
        if (reqId !== explainReqIdRef.current) return;
        setExplanation(res);
      } catch (err: unknown) {
        if (reqId !== explainReqIdRef.current || controller.signal.aborted) return;
        setErrorExplain(
          err instanceof ApiClientError ? err.message : tRef.current("explanations.error"),
        );
      } finally {
        if (reqId === explainReqIdRef.current) {
          setLoadingExplain(false);
        }
      }
    },
    [accessToken, orgId, claimId],
  );

  const loadReport = useCallback(
    async (lang: SupportedLanguageCode, detailMode: ExplanationMode) => {
      reportAbortRef.current?.abort();
      const controller = new AbortController();
      reportAbortRef.current = controller;
      const reqId = ++reportReqIdRef.current;

      setLoadingReport(true);
      setErrorReport(null);
      try {
        const res = await fetchAccessibleClaimReport(
          accessToken,
          orgId,
          claimId,
          lang,
          detailMode,
          controller.signal,
        );
        if (reqId !== reportReqIdRef.current) return;
        setReport(res);
      } catch (err: unknown) {
        if (reqId !== reportReqIdRef.current || controller.signal.aborted) return;
        setErrorReport(
          err instanceof ApiClientError ? err.message : tRef.current("accessible.error"),
        );
      } finally {
        if (reqId === reportReqIdRef.current) {
          setLoadingReport(false);
        }
      }
    },
    [accessToken, orgId, claimId],
  );

  useEffect(() => {
    if (openExplain) {
      void loadExplanation(language, mode, false);
    }
    return () => {
      explainAbortRef.current?.abort();
    };
  }, [openExplain, language, mode, loadExplanation]);

  useEffect(() => {
    if (openReport) {
      void loadReport(language, mode);
    }
    return () => {
      reportAbortRef.current?.abort();
    };
  }, [openReport, language, mode, loadReport]);

  return (
    <div className="mt-2.5 space-y-2 border-t border-border-subtle/70 pt-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          aria-expanded={openExplain}
          onClick={() => setOpenExplain((prev) => !prev)}
          className="ag-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px]"
        >
          <Globe className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
          <span>{openExplain ? t("explanations.hide") : t("explanations.show")}</span>
        </button>
        <button
          type="button"
          aria-expanded={openReport}
          onClick={() => setOpenReport((prev) => !prev)}
          className="ag-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px]"
        >
          <FileCheck2 className="h-3.5 w-3.5 text-info" aria-hidden="true" />
          <span>{openReport ? t("accessible.hide") : t("accessible.show")}</span>
        </button>
      </div>

      {openExplain || openReport ? (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border-subtle bg-obsidian-secondary px-3 py-2 text-[11px]">
          <label className="sr-only" htmlFor={`expl-lang-${claimId}`}>
            {t("explanations.languageLabel")}
          </label>
          <select
            id={`expl-lang-${claimId}`}
            aria-label={t("explanations.languageLabel")}
            value={language}
            onChange={(e) => {
              setManualLangOverride(true);
              setLanguage(normalizeLanguageCode(e.target.value));
            }}
            className="ag-input rounded-md px-2 py-1 text-[11px]"
          >
            {SUPPORTED_LANGUAGES.map((l) => (
              <option key={l.code} value={l.code} lang={l.code}>
                {l.nativeName}
              </option>
            ))}
          </select>

          <div
            role="group"
            aria-label={t("explanations.modeLabel")}
            className="inline-flex overflow-hidden rounded-md border border-border-subtle"
          >
            <button
              type="button"
              aria-pressed={mode === "simple"}
              onClick={() => setMode("simple")}
              className={`px-2.5 py-1 text-[11px] font-medium transition ${
                mode === "simple"
                  ? "bg-gold/20 text-gold-soft"
                  : "bg-surface-primary text-text-secondary hover:text-ivory"
              }`}
            >
              {t("explanations.modeSimple")}
            </button>
            <button
              type="button"
              aria-pressed={mode === "technical"}
              onClick={() => setMode("technical")}
              className={`border-l border-border-subtle px-2.5 py-1 text-[11px] font-medium transition ${
                mode === "technical"
                  ? "bg-gold/20 text-gold-soft"
                  : "bg-surface-primary text-text-secondary hover:text-ivory"
              }`}
            >
              {t("explanations.modeTechnical")}
            </button>
          </div>

          {openExplain ? (
            <button
              type="button"
              disabled={loadingExplain}
              onClick={() => void loadExplanation(language, mode, true)}
              className="ag-btn-tertiary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] disabled:opacity-50"
            >
              <RefreshCw className="h-3 w-3" aria-hidden="true" />
              <span>{t("explanations.refresh")}</span>
            </button>
          ) : null}
        </div>
      ) : null}

      {openExplain ? (
        <section
          aria-label={t("explanations.heading")}
          className="rounded-lg border border-border-strong bg-obsidian-secondary p-3.5 text-xs"
        >
          {loadingExplain ? (
            <div className="flex items-center gap-2 text-text-secondary" role="status">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-gold" aria-hidden="true" />
              <span>{t("explanations.loading")}</span>
            </div>
          ) : errorExplain ? (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p role="alert" className="text-error">
                {errorExplain}
              </p>
              <button
                type="button"
                onClick={() => void loadExplanation(language, mode, false)}
                className="ag-btn-secondary rounded-md px-2.5 py-1 text-[11px]"
              >
                {t("state.retry")}
              </button>
            </div>
          ) : explanation ? (
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-surface-primary px-2 py-0.5 text-[10px] font-semibold text-ivory">
                    <BookOpen className="h-3 w-3 text-gold" aria-hidden="true" />
                    {explanation.ai_translated
                      ? t("explanations.aiTranslated")
                      : t("explanations.ruleFallback")}
                  </span>
                  {explanation.translation_uncertain ? (
                    <span className="inline-flex items-center gap-1 rounded-full border border-warning/45 bg-warning/10 px-2 py-0.5 text-[10px] font-semibold text-warning">
                      <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                      {t("explanations.uncertain")}
                    </span>
                  ) : null}
                </div>
                <SpeakButton
                  text={explanation.explanation_text}
                  language={explanation.target_language}
                />
              </div>

              <p
                lang={explanation.target_language}
                className="whitespace-pre-wrap text-xs leading-relaxed text-ivory"
              >
                {explanation.explanation_text}
              </p>
              <p className="flex items-center gap-1.5 text-[10px] text-text-muted">
                <ShieldCheck className="h-3 w-3 shrink-0 text-success" aria-hidden="true" />
                <span>
                  {t("explanations.sourcePreserved", { id: explanation.claim_id.slice(0, 8) })}
                </span>
              </p>
            </div>
          ) : null}
        </section>
      ) : null}

      {openReport ? (
        <section
          aria-label={t("accessible.heading")}
          className="rounded-lg border border-info/35 bg-obsidian-secondary p-3.5 text-xs"
        >
          <h4 className="font-heading text-xs font-semibold text-ivory">
            {t("accessible.heading")}
          </h4>
          {loadingReport ? (
            <div className="mt-2 flex items-center gap-2 text-text-secondary" role="status">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-info" aria-hidden="true" />
              <span>{t("accessible.loading")}</span>
            </div>
          ) : errorReport ? (
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <p role="alert" className="text-error">
                {errorReport}
              </p>
              <button
                type="button"
                onClick={() => void loadReport(language, mode)}
                className="ag-btn-secondary rounded-md px-2.5 py-1 text-[11px]"
              >
                {t("state.retry")}
              </button>
            </div>
          ) : report ? (
            <dl className="mt-2.5 grid gap-2 sm:grid-cols-2">
              <div className="rounded border border-border-subtle bg-obsidian p-2">
                <dt className="ag-metric-label">{t("accessible.claimId")}</dt>
                <dd className="mt-0.5 font-mono text-[11px] text-gold-soft">{report.claim_id}</dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2">
                <dt className="ag-metric-label">{t("accessible.originalLanguage")}</dt>
                <dd className="mt-0.5 text-ivory uppercase">{report.original_language}</dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2">
                <dt className="ag-metric-label">{t("accessible.verificationStatus")}</dt>
                <dd className="mt-0.5 font-semibold text-ivory uppercase">
                  {report.verification_status.replaceAll("_", " ")}
                </dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2">
                <dt className="ag-metric-label">{t("accessible.riskLevel")}</dt>
                <dd className="mt-0.5 font-semibold text-ivory uppercase">{report.risk_level}</dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2 sm:col-span-2">
                <dt className="ag-metric-label">{t("accessible.originalClaim")}</dt>
                <dd
                  className="mt-0.5 whitespace-pre-wrap text-ivory"
                  lang={report.original_language || undefined}
                >
                  {report.original_claim}
                </dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2 sm:col-span-2">
                <dt className="ag-metric-label">{t("accessible.explanation")}</dt>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-surface-primary px-2 py-0.5 text-[10px] font-semibold text-ivory">
                    <BookOpen className="h-3 w-3 text-gold" aria-hidden="true" />
                    {report.explanation.ai_translated
                      ? t("explanations.aiTranslated")
                      : t("explanations.ruleFallback")}
                  </span>
                  {report.explanation.translation_uncertain ? (
                    <span className="inline-flex items-center gap-1 rounded-full border border-warning/45 bg-warning/10 px-2 py-0.5 text-[10px] font-semibold text-warning">
                      <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                      {t("explanations.uncertain")}
                    </span>
                  ) : null}
                </div>
                <dd
                  className="mt-1 whitespace-pre-wrap text-ivory"
                  lang={report.explanation.language}
                >
                  {report.explanation.text}
                </dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2">
                <dt className="ag-metric-label">{t("accessible.humanReviewStatus")}</dt>
                <dd className="mt-0.5 text-text-secondary">
                  {report.human_review_status.replaceAll("_", " ")}
                </dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2">
                <dt className="ag-metric-label">{t("accessible.recoveryStatus")}</dt>
                <dd className="mt-0.5 text-text-secondary">
                  {report.recovery_status.replaceAll("_", " ")}
                </dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2 sm:col-span-2">
                <dt className="ag-metric-label">{t("accessible.flaggedReasons")}</dt>
                <dd className="mt-0.5 text-text-secondary">
                  {report.flagged_reasons.length > 0
                    ? report.flagged_reasons.join(", ")
                    : t("accessible.none")}
                </dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2 sm:col-span-2">
                <dt className="ag-metric-label">{t("accessible.evidenceReferences")}</dt>
                <dd className="mt-0.5 text-text-secondary">
                  {report.evidence_references.length === 0 ? (
                    t("accessible.none")
                  ) : (
                    <ul className="space-y-1">
                      {report.evidence_references.map((ev) => (
                        <li key={ev.evidence_id} className="font-mono text-[10px]">
                          {ev.evidence_id.slice(0, 8)} · {ev.source_type}
                          {ev.source_location ? (
                            <span className="text-gold-soft">
                              {" "}
                              (p.{ev.source_location.paragraph_number}, chars{" "}
                              {ev.source_location.char_start}-{ev.source_location.char_end})
                            </span>
                          ) : null}
                          :{" "}
                          <span className="font-sans text-ivory">
                            {ev.original_snippet.slice(0, 140)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2">
                <dt className="ag-metric-label">{t("accessible.upstreamDependencies")}</dt>
                <dd className="mt-0.5 text-text-secondary">
                  {report.upstream_dependencies.length === 0 ? (
                    t("accessible.none")
                  ) : (
                    <ul className="space-y-1">
                      {report.upstream_dependencies.map((d) => (
                        <li key={`up-${d.claim_id}`}>
                          <span className="font-mono text-gold-soft">{d.claim_id.slice(0, 8)}</span>{" "}
                          ({d.origin_agent}): {d.statement.slice(0, 80)}
                        </li>
                      ))}
                    </ul>
                  )}
                </dd>
              </div>
              <div className="rounded border border-border-subtle bg-obsidian p-2">
                <dt className="ag-metric-label">{t("accessible.downstreamDependencies")}</dt>
                <dd className="mt-0.5 text-text-secondary">
                  {report.downstream_dependencies.length === 0 ? (
                    t("accessible.none")
                  ) : (
                    <ul className="space-y-1">
                      {report.downstream_dependencies.map((d) => (
                        <li key={`down-${d.claim_id}`}>
                          <span className="font-mono text-gold-soft">{d.claim_id.slice(0, 8)}</span>{" "}
                          ({d.origin_agent}): {d.statement.slice(0, 80)}
                        </li>
                      ))}
                    </ul>
                  )}
                </dd>
              </div>
            </dl>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

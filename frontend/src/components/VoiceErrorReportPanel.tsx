import { CheckCircle2, ExternalLink, Mic, MicOff, RotateCw, Send, Type } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import {
  ApiClientError,
  listVoiceErrorReports,
  submitVoiceErrorReport,
} from "../api/client";
import { SUPPORTED_LANGUAGES, normalizeLanguageCode, type SupportedLanguageCode } from "../i18n";
import {
  getSpeechRecognitionCtor,
  isSttSupported,
  nativeLanguageLabel,
  speechLocaleFor,
  type BrowserSpeechRecognition,
} from "../lib/speech";
import type { VoiceReportResponse } from "../types/api";
import { SpeakButton } from "./SpeakButton";

interface VoiceErrorReportPanelProps {
  accessToken: string;
  orgId: string;
  executionId?: string | null;
  claimId?: string | null;
  showHistory?: boolean;
  onRerunComplete?: (executionId: string) => void;
}

export function VoiceErrorReportPanel({
  accessToken,
  orgId,
  executionId = null,
  claimId = null,
  showHistory = true,
  onRerunComplete,
}: VoiceErrorReportPanelProps) {
  const { t, i18n } = useTranslation();
  const uiLang = normalizeLanguageCode(i18n.resolvedLanguage ?? i18n.language);
  const [speechLang, setSpeechLang] = useState<SupportedLanguageCode>(uiLang);
  const [manualLangOverride, setManualLangOverride] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [interimText, setInterimText] = useState("");
  const [inputMethod, setInputMethod] = useState<"voice" | "text">("text");
  const [capturedByVoice, setCapturedByVoice] = useState(false);
  const [editedAfterVoice, setEditedAfterVoice] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [rerunModel, setRerunModel] = useState(true);
  const [recording, setRecording] = useState(false);
  const [micError, setMicError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [lastRerunId, setLastRerunId] = useState<string | null>(null);
  const [rerunWarning, setRerunWarning] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [reports, setReports] = useState<VoiceReportResponse[]>([]);

  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null);
  const baseTranscriptRef = useRef("");
  const voiceBaselineRef = useRef("");
  const historyReqIdRef = useRef(0);
  const sttSupported = isSttSupported();

  // Keep speech recognition language aligned with global UI language unless overridden.
  useEffect(() => {
    if (!manualLangOverride) {
      setSpeechLang(uiLang);
    }
  }, [uiLang, manualLangOverride]);

  const stopActiveRecognition = useCallback((abort = false) => {
    const active = recognitionRef.current;
    if (!active) return;
    recognitionRef.current = null;
    active.onresult = null;
    active.onerror = null;
    active.onend = null;
    try {
      if (abort && typeof active.abort === "function") {
        active.abort();
      } else {
        active.stop();
      }
    } catch {
      // Ignore already-stopped recognition errors.
    }
  }, []);

  const loadReports = useCallback(async () => {
    if (!showHistory) return;
    const reqId = ++historyReqIdRef.current;
    setHistoryError(null);
    try {
      const items = await listVoiceErrorReports(accessToken, orgId);
      if (reqId !== historyReqIdRef.current) return;
      setReports(items);
    } catch (err: unknown) {
      if (reqId !== historyReqIdRef.current) return;
      setHistoryError(err instanceof ApiClientError ? err.message : t("voice.submitError"));
    }
  }, [accessToken, orgId, showHistory, t]);

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  useEffect(() => {
    return () => {
      stopActiveRecognition(true);
    };
  }, [stopActiveRecognition]);

  const handleToggleMic = () => {
    setMicError(null);
    setSuccessMsg(null);
    if (recording) {
      stopActiveRecognition(false);
      setRecording(false);
      setInterimText("");
      return;
    }
    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) {
      setMicError(t("voice.micUnavailable"));
      return;
    }
    stopActiveRecognition(true);
    baseTranscriptRef.current = transcript.trim();
    try {
      const recognition = new Ctor();
      recognition.lang = speechLocaleFor(speechLang);
      recognition.continuous = false;
      recognition.interimResults = true;
      const finalChunks: string[] = [];

      recognition.onresult = (event) => {
        if (recognitionRef.current !== recognition) return;
        const startIdx = typeof event.resultIndex === "number" ? event.resultIndex : 0;
        let interim = "";
        for (let i = startIdx; i < event.results.length; i += 1) {
          const entry = event.results[i];
          const text = entry?.[0]?.transcript?.trim();
          if (!text) continue;
          if (entry.isFinal === false) {
            interim = interim ? `${interim} ${text}` : text;
          } else {
            finalChunks[i] = text;
          }
        }
        setInterimText(interim);
        const finalsJoined = finalChunks.filter(Boolean).join(" ").trim();
        if (finalsJoined) {
          const merged = [baseTranscriptRef.current, finalsJoined].filter(Boolean).join(" ");
          setTranscript(merged);
          voiceBaselineRef.current = merged;
          setInputMethod("voice");
          setCapturedByVoice(true);
          setEditedAfterVoice(false);
          setConfirmed(false);
        }
      };

      recognition.onerror = (event) => {
        if (recognitionRef.current !== recognition) return;
        recognitionRef.current = null;
        setRecording(false);
        setInterimText("");
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          setMicError(t("voice.micDenied"));
        } else {
          setMicError(t("voice.micError", { reason: event.error }));
        }
      };

      recognition.onend = () => {
        if (recognitionRef.current !== recognition) return;
        recognitionRef.current = null;
        setRecording(false);
        setInterimText("");
      };

      recognitionRef.current = recognition;
      setRecording(true);
      recognition.start();
    } catch {
      recognitionRef.current = null;
      setRecording(false);
      setInterimText("");
      setMicError(t("voice.micUnavailable"));
    }
  };

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    stopActiveRecognition(true);
    setRecording(false);
    setInterimText("");
    setSubmitError(null);
    setSuccessMsg(null);
    setLastRerunId(null);
    setRerunWarning(null);
    if (transcript.trim().length < 3) {
      setSubmitError(t("voice.tooShort"));
      return;
    }
    if (!confirmed) {
      setSubmitError(t("voice.confirmRequired"));
      return;
    }
    setSubmitting(true);
    try {
      const created = await submitVoiceErrorReport(accessToken, orgId, {
        transcript: transcript.trim(),
        language_hint: speechLang,
        workflow_execution_id: executionId,
        claim_id: claimId,
        input_method: inputMethod,
        edited_before_submit: editedAfterVoice,
        confirmed_by_user: true,
        rerun_model: rerunModel,
      });
      setReports((prev) => [created, ...prev]);
      setTranscript("");
      voiceBaselineRef.current = "";
      baseTranscriptRef.current = "";
      setConfirmed(false);
      setCapturedByVoice(false);
      setEditedAfterVoice(false);
      setInputMethod("text");
      if (created.rerun_execution_id) {
        setLastRerunId(created.rerun_execution_id);
        setSuccessMsg(t("voice.rerunCompleted"));
        onRerunComplete?.(created.rerun_execution_id);
      } else if (created.rerun_status === "failed") {
        setRerunWarning(
          t("voice.rerunFailed", { reason: created.rerun_error ?? "Unknown error" }),
        );
      } else {
        setSuccessMsg(t("voice.submitted"));
      }
    } catch (err: unknown) {
      setSubmitError(err instanceof ApiClientError ? err.message : t("voice.submitError"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="ag-glass space-y-4 rounded-xl p-5" aria-label={t("voice.title")}>
      <div>
        <h2 className="font-heading text-sm font-semibold text-ivory">{t("voice.title")}</h2>
        <p className="mt-1 text-xs text-text-secondary">{t("voice.subtitle")}</p>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <label className="sr-only" htmlFor="voice-report-lang">
            {t("voice.langHintLabel")}
          </label>
          <select
            id="voice-report-lang"
            aria-label={t("voice.langHintLabel")}
            value={speechLang}
            onChange={(e) => {
              setManualLangOverride(true);
              setSpeechLang(normalizeLanguageCode(e.target.value));
            }}
            className="ag-input rounded-lg px-2.5 py-1.5 text-xs"
          >
            {SUPPORTED_LANGUAGES.map((l) => (
              <option key={l.code} value={l.code} lang={l.code}>
                {l.nativeName}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={!sttSupported && !recording}
            onClick={handleToggleMic}
            aria-pressed={recording}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
              recording
                ? "border-error/60 bg-error/20 text-ivory"
                : "border-gold/50 bg-gold/10 text-gold-soft hover:bg-gold/20"
            }`}
          >
            {recording ? (
              <>
                <MicOff className="h-3.5 w-3.5 text-error" aria-hidden="true" />
                <span>{t("voice.stopMic")}</span>
              </>
            ) : (
              <>
                <Mic className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
                <span>{t("voice.startMic")}</span>
              </>
            )}
          </button>

          {recording ? (
            <span className="text-xs text-gold-soft" role="status" aria-live="polite">
              {t("voice.recording")}
            </span>
          ) : null}
        </div>
        <p className="text-[11px] text-text-muted">{t("voice.browserSupportNote")}</p>

        {interimText ? (
          <p
            role="status"
            aria-live="polite"
            lang={speechLang}
            className="rounded-md border border-border-subtle bg-obsidian-secondary px-3 py-1.5 text-xs italic text-text-secondary"
          >
            {interimText}
          </p>
        ) : null}

        {!sttSupported ? (
          <p className="rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-ivory">
            {t("voice.micUnavailable")}
          </p>
        ) : null}

        {micError ? (
          <p
            role="alert"
            className="rounded-lg border border-error/45 bg-error/10 px-3 py-2 text-xs text-ivory"
          >
            {micError}
          </p>
        ) : null}

        <div>
          <label
            htmlFor="voice-report-transcript"
            className="mb-1 block text-xs font-medium text-text-secondary"
          >
            {t("voice.transcriptLabel")}
          </label>
          <textarea
            id="voice-report-transcript"
            lang={speechLang}
            rows={3}
            maxLength={4000}
            value={transcript}
            onChange={(e) => {
              const nextVal = e.target.value;
              setTranscript(nextVal);
              setSuccessMsg(null);
              if (!nextVal.trim()) {
                setInputMethod("text");
                setCapturedByVoice(false);
                setEditedAfterVoice(false);
                voiceBaselineRef.current = "";
              } else if (capturedByVoice) {
                setEditedAfterVoice(nextVal.trim() !== voiceBaselineRef.current.trim());
              }
            }}
            placeholder={t("voice.transcriptPlaceholder")}
            className="ag-input w-full rounded-lg p-3 text-xs leading-relaxed text-ivory"
          />
          {editedAfterVoice ? (
            <p className="mt-1 text-[11px] text-gold-soft">{t("voice.editedNotice")}</p>
          ) : null}
        </div>

        <label className="flex items-start gap-2 text-xs text-text-secondary">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
            className="mt-0.5 accent-gold"
          />
          <span>{t("voice.confirmCheckbox")}</span>
        </label>

        <label className="flex items-start gap-2 text-xs text-ivory">
          <input
            type="checkbox"
            checked={rerunModel}
            onChange={(e) => setRerunModel(e.target.checked)}
            className="mt-0.5 accent-gold"
          />
          <span className="inline-flex items-center gap-1.5">
            <RotateCw className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
            {t("voice.rerunCheckbox")}
          </span>
        </label>

        {submitError ? (
          <p role="alert" className="text-xs text-error">
            {submitError}
          </p>
        ) : null}
        {rerunWarning ? (
          <p
            role="alert"
            className="rounded-lg border border-warning/45 bg-warning/10 px-3 py-2 text-xs text-ivory"
          >
            {rerunWarning}
          </p>
        ) : null}
        {successMsg ? (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-success/40 bg-success/10 px-3 py-2 text-xs text-ivory"
          >
            <span className="flex items-center gap-1.5 text-success">
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{successMsg}</span>
            </span>
            {lastRerunId ? (
              <Link
                to={`/my-runs/${lastRerunId}`}
                className="inline-flex items-center gap-1 font-semibold text-gold-soft hover:underline"
              >
                {t("voice.openRerun")}
                <ExternalLink className="h-3 w-3" aria-hidden="true" />
              </Link>
            ) : null}
          </div>
        ) : null}

        <button
          type="submit"
          disabled={submitting || !confirmed || transcript.trim().length < 3}
          className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs disabled:opacity-50"
        >
          {rerunModel ? (
            <RotateCw
              className={`h-3.5 w-3.5 ${submitting ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
          ) : (
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          <span>
            {submitting
              ? rerunModel
                ? t("voice.rerunning")
                : t("voice.submitting")
              : rerunModel
                ? t("voice.submitAndRerun")
                : t("voice.submit")}
          </span>
        </button>
      </form>

      {showHistory ? (
        <div className="space-y-2 border-t border-border-subtle pt-4">
          <h3 className="ag-metric-label">{t("voice.recentHeading")}</h3>
          {historyError ? (
            <p role="alert" className="text-xs text-error">
              {historyError}
            </p>
          ) : reports.length === 0 ? (
            <p className="text-xs text-text-muted">{t("voice.emptyReports")}</p>
          ) : (
            <ul className="space-y-2.5">
              {reports.map((r) => (
                <li
                  key={r.id}
                  className="space-y-2 rounded-lg border border-border-subtle bg-obsidian p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                      <span className="inline-flex items-center gap-1 rounded border border-border-strong bg-surface-primary px-1.5 py-0.5 font-medium text-gold-soft">
                        {r.input_method === "voice" ? (
                          <Mic className="h-3 w-3" aria-hidden="true" />
                        ) : (
                          <Type className="h-3 w-3" aria-hidden="true" />
                        )}
                        {r.input_method === "voice" ? t("voice.methodVoice") : t("voice.methodText")}
                      </span>
                      <span className="rounded border border-border-subtle bg-surface-primary px-1.5 py-0.5 text-ivory">
                        {nativeLanguageLabel(r.detected_language)}
                      </span>
                      {r.edited_before_submit ? (
                        <span className="text-[10px] text-text-muted">
                          {t("voice.editedNotice")}
                        </span>
                      ) : null}
                    </div>
                    <div className="flex items-center gap-2">
                      {r.rerun_execution_id ? (
                        <Link
                          to={`/my-runs/${r.rerun_execution_id}`}
                          className="inline-flex items-center gap-1 rounded border border-gold/40 bg-gold/10 px-2 py-0.5 text-[11px] font-medium text-gold-soft hover:bg-gold/20"
                        >
                          {t("voice.openRerun")}
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </Link>
                      ) : null}
                      <SpeakButton text={r.original_transcript} language={r.detected_language} />
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] font-semibold tracking-wider text-text-muted uppercase">
                      {t("voice.originalTranscript")}
                    </div>
                    <p
                      lang={r.detected_language || undefined}
                      className="mt-0.5 whitespace-pre-wrap text-ivory"
                    >
                      {r.original_transcript}
                    </p>
                  </div>
                  {r.translated_summary ? (
                    <div className="rounded border border-border-subtle/70 bg-obsidian-secondary p-2">
                      <div className="text-[10px] font-semibold tracking-wider text-text-muted uppercase">
                        {t("voice.englishSummary")}
                      </div>
                      <p lang="en" className="mt-0.5 text-text-secondary">
                        {r.translated_summary}
                      </p>
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </section>
  );
}

import { CheckCircle2, Mic, MicOff, Send, Type } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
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
}

export function VoiceErrorReportPanel({
  accessToken,
  orgId,
  executionId = null,
  claimId = null,
  showHistory = true,
}: VoiceErrorReportPanelProps) {
  const { t, i18n } = useTranslation();
  const [speechLang, setSpeechLang] = useState<SupportedLanguageCode>(() =>
    normalizeLanguageCode(i18n.resolvedLanguage ?? i18n.language),
  );
  const [transcript, setTranscript] = useState("");
  const [inputMethod, setInputMethod] = useState<"voice" | "text">("text");
  const [capturedByVoice, setCapturedByVoice] = useState(false);
  const [editedAfterVoice, setEditedAfterVoice] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [recording, setRecording] = useState(false);
  const [micError, setMicError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [reports, setReports] = useState<VoiceReportResponse[]>([]);
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null);
  const sttSupported = isSttSupported();

  const loadReports = useCallback(async () => {
    if (!showHistory) return;
    try {
      setReports(await listVoiceErrorReports(accessToken, orgId));
    } catch {
      // History list is supplementary; keep reporting form usable.
    }
  }, [accessToken, orgId, showHistory]);

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
    };
  }, []);

  const handleToggleMic = () => {
    setMicError(null);
    setSuccessMsg(null);
    if (recording) {
      recognitionRef.current?.stop();
      setRecording(false);
      return;
    }
    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) {
      setMicError(t("voice.micUnavailable"));
      return;
    }
    try {
      const recognition = new Ctor();
      recognition.lang = speechLocaleFor(speechLang);
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.onresult = (event) => {
        const parts: string[] = [];
        for (let i = 0; i < event.results.length; i += 1) {
          const item = event.results[i]?.[0]?.transcript;
          if (item) parts.push(item);
        }
        const combined = parts.join(" ").trim();
        if (combined) {
          setTranscript(combined);
          setInputMethod("voice");
          setCapturedByVoice(true);
          setConfirmed(false);
        }
      };
      recognition.onerror = (event) => {
        setRecording(false);
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          setMicError(t("voice.micDenied"));
        } else {
          setMicError(t("voice.micError", { reason: event.error }));
        }
      };
      recognition.onend = () => {
        setRecording(false);
      };
      recognitionRef.current = recognition;
      setRecording(true);
      recognition.start();
    } catch {
      setRecording(false);
      setMicError(t("voice.micUnavailable"));
    }
  };

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setSubmitError(null);
    setSuccessMsg(null);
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
      });
      setReports((prev) => [created, ...prev]);
      setTranscript("");
      setConfirmed(false);
      setCapturedByVoice(false);
      setEditedAfterVoice(false);
      setInputMethod("text");
      setSuccessMsg(t("voice.submitted"));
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
            onChange={(e) => setSpeechLang(normalizeLanguageCode(e.target.value))}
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
            rows={3}
            maxLength={4000}
            value={transcript}
            onChange={(e) => {
              setTranscript(e.target.value);
              if (capturedByVoice) {
                setEditedAfterVoice(true);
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

        {submitError ? (
          <p role="alert" className="text-xs text-error">
            {submitError}
          </p>
        ) : null}
        {successMsg ? (
          <p role="status" className="flex items-center gap-1.5 text-xs text-success">
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{successMsg}</span>
          </p>
        ) : null}

        <button
          type="submit"
          disabled={submitting || !confirmed || transcript.trim().length < 3}
          className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs disabled:opacity-50"
        >
          <Send className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{submitting ? t("voice.submitting") : t("voice.submit")}</span>
        </button>
      </form>

      {showHistory ? (
        <div className="space-y-2 border-t border-border-subtle pt-4">
          <h3 className="ag-metric-label">{t("voice.recentHeading")}</h3>
          {reports.length === 0 ? (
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
                    <SpeakButton text={r.original_transcript} language={r.detected_language} />
                  </div>
                  <div>
                    <div className="text-[10px] font-semibold tracking-wider text-text-muted uppercase">
                      {t("voice.originalTranscript")}
                    </div>
                    <p
                      lang={r.detected_language}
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
                      <p className="mt-0.5 text-text-secondary">{r.translated_summary}</p>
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

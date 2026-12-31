import { Pause, Play, Square, Volume2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { normalizeLanguageCode, type SupportedLanguageCode } from "../i18n";
import {
  findVoiceForLocale,
  isTtsSupported,
  nativeLanguageLabel,
  sanitizeTextForSpeech,
  speechLocaleFor,
} from "../lib/speech";

interface SpeakButtonProps {
  text: string;
  language?: SupportedLanguageCode | string;
  className?: string;
}

export function SpeakButton({ text, language, className = "" }: SpeakButtonProps) {
  const { t, i18n } = useTranslation();
  const langCode = normalizeLanguageCode(language ?? i18n.resolvedLanguage ?? i18n.language);
  const locale = speechLocaleFor(langCode);
  const langLabel = nativeLanguageLabel(langCode);
  const supported = isTtsSupported();

  const [state, setState] = useState<"idle" | "speaking" | "paused">("idle");
  const [notice, setNotice] = useState<string | null>(null);
  const [voiceFallbackNote, setVoiceFallbackNote] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      if (isTtsSupported() && state !== "idle") {
        window.speechSynthesis.cancel();
      }
    };
  }, [state]);

  const handlePlay = () => {
    if (!supported) {
      setNotice(t("tts.unsupported"));
      return;
    }
    const clean = sanitizeTextForSpeech(text);
    if (!clean) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(clean);
    utterance.lang = locale;
    const matchedVoice = findVoiceForLocale(locale);
    if (matchedVoice) {
      utterance.voice = matchedVoice;
      setVoiceFallbackNote(null);
      setNotice(t("tts.speaking", { lang: langLabel }));
    } else {
      const msg = t("tts.voiceUnavailable", { lang: langLabel });
      setVoiceFallbackNote(msg);
      setNotice(msg);
    }
    utterance.onend = () => {
      setState("idle");
      setNotice(null);
    };
    utterance.onerror = () => {
      setState("idle");
      setNotice(t("tts.stopped"));
    };
    setState("speaking");
    window.speechSynthesis.speak(utterance);
  };

  const handlePause = () => {
    if (!supported) return;
    window.speechSynthesis.pause();
    setState("paused");
    setNotice(t("tts.paused"));
  };

  const handleResume = () => {
    if (!supported) return;
    window.speechSynthesis.resume();
    setState("speaking");
    setNotice(t("tts.speaking", { lang: langLabel }));
  };

  const handleStop = () => {
    if (!supported) return;
    window.speechSynthesis.cancel();
    setState("idle");
    setNotice(t("tts.stopped"));
  };

  return (
    <div className={`inline-flex flex-wrap items-center gap-1.5 ${className}`}>
      {state === "idle" ? (
        <button
          type="button"
          disabled={!supported}
          onClick={handlePlay}
          aria-label={t("tts.listenAria", { lang: langLabel })}
          className="ag-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] disabled:opacity-50"
        >
          <Volume2 className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
          <span>{t("tts.listen")}</span>
        </button>
      ) : (
        <>
          {state === "speaking" ? (
            <button
              type="button"
              onClick={handlePause}
              className="ag-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px]"
            >
              <Pause className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
              <span>{t("tts.pause")}</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={handleResume}
              className="ag-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px]"
            >
              <Play className="h-3.5 w-3.5 text-success" aria-hidden="true" />
              <span>{t("tts.resume")}</span>
            </button>
          )}
          <button
            type="button"
            onClick={handleStop}
            className="ag-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px]"
          >
            <Square className="h-3 w-3 text-error" aria-hidden="true" />
            <span>{t("tts.stop")}</span>
          </button>
        </>
      )}
      {!supported ? (
        <span className="text-[11px] text-warning">{t("tts.unsupported")}</span>
      ) : voiceFallbackNote ? (
        <span className="text-[11px] text-text-muted" role="status" aria-live="polite">
          {voiceFallbackNote}
        </span>
      ) : null}
      {!voiceFallbackNote ? (
        <span className="sr-only" role="status" aria-live="polite">
          {notice ?? ""}
        </span>
      ) : null}
    </div>
  );
}

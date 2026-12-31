import { Pause, Play, Square, Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { normalizeLanguageCode, type SupportedLanguageCode } from "../i18n";
import {
  claimTtsOwnership,
  findVoiceForLocale,
  isTtsOwner,
  isTtsSupported,
  nativeLanguageLabel,
  releaseTtsOwnership,
  sanitizeTextForSpeech,
  speechLocaleFor,
  subscribeVoicesChanged,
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
  const [, setVoicesTick] = useState(0);

  const ownerIdRef = useRef<symbol>(Symbol("speak-btn"));
  const activeUtteranceRef = useRef<SpeechSynthesisUtterance | null>(null);

  // Listen for asynchronous voice list loading in Chromium/Edge.
  useEffect(() => {
    return subscribeVoicesChanged(() => {
      setVoicesTick((n) => n + 1);
      if (findVoiceForLocale(locale)) {
        setVoiceFallbackNote(null);
      }
    });
  }, [locale]);

  // Stop only this instance's utterance on unmount (NEVER on state transitions!).
  useEffect(() => {
    const ownerId = ownerIdRef.current;
    return () => {
      activeUtteranceRef.current = null;
      if (isTtsOwner(ownerId)) {
        releaseTtsOwnership(ownerId);
        if (isTtsSupported()) {
          window.speechSynthesis.cancel();
        }
      }
    };
  }, []);

  // Reset playback and stale fallback notes whenever text or language changes.
  useEffect(() => {
    const ownerId = ownerIdRef.current;
    activeUtteranceRef.current = null;
    if (isTtsOwner(ownerId)) {
      releaseTtsOwnership(ownerId);
      if (isTtsSupported()) {
        window.speechSynthesis.cancel();
      }
    }
    setState("idle");
    setVoiceFallbackNote(null);
    setNotice(null);
  }, [text, langCode]);

  const handlePlay = () => {
    if (!supported) {
      setNotice(t("tts.unsupported"));
      return;
    }
    const clean = sanitizeTextForSpeech(text);
    if (!clean) return;

    const ownerId = ownerIdRef.current;
    claimTtsOwnership(ownerId, () => {
      activeUtteranceRef.current = null;
      setState("idle");
      setNotice(null);
    });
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
      if (activeUtteranceRef.current !== utterance) return;
      activeUtteranceRef.current = null;
      releaseTtsOwnership(ownerId);
      setState("idle");
      setNotice(null);
    };
    utterance.onerror = (event: SpeechSynthesisErrorEvent | Event) => {
      if (activeUtteranceRef.current !== utterance) return;
      activeUtteranceRef.current = null;
      releaseTtsOwnership(ownerId);
      setState("idle");
      const errCode = "error" in event ? String(event.error ?? "") : "";
      if (errCode && errCode !== "canceled" && errCode !== "interrupted") {
        setNotice(`${t("tts.stopped")} (${errCode})`);
      } else {
        setNotice(t("tts.stopped"));
      }
    };

    activeUtteranceRef.current = utterance;
    setState("speaking");
    try {
      window.speechSynthesis.speak(utterance);
    } catch {
      activeUtteranceRef.current = null;
      releaseTtsOwnership(ownerId);
      setState("idle");
      setNotice(t("tts.unsupported"));
    }
  };

  const handlePause = () => {
    if (!supported || !isTtsOwner(ownerIdRef.current)) return;
    window.speechSynthesis.pause();
    setState("paused");
    setNotice(t("tts.paused"));
  };

  const handleResume = () => {
    if (!supported || !isTtsOwner(ownerIdRef.current)) return;
    window.speechSynthesis.resume();
    setState("speaking");
    setNotice(t("tts.speaking", { lang: langLabel }));
  };

  const handleStop = () => {
    if (!supported) return;
    const ownerId = ownerIdRef.current;
    activeUtteranceRef.current = null;
    if (isTtsOwner(ownerId)) {
      releaseTtsOwnership(ownerId);
      window.speechSynthesis.cancel();
    }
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
        <span className="text-[11px] text-text-muted">{voiceFallbackNote}</span>
      ) : null}
      <span className="sr-only" role="status" aria-live="polite">
        {notice ?? ""}
      </span>
    </div>
  );
}

import { SUPPORTED_LANGUAGES, type SupportedLanguageCode } from "../i18n";

export function speechLocaleFor(code: SupportedLanguageCode | string): string {
  const found = SUPPORTED_LANGUAGES.find((l) => l.code === code);
  return found?.speechLocale ?? "en-IN";
}

export function nativeLanguageLabel(code: SupportedLanguageCode | string): string {
  const found = SUPPORTED_LANGUAGES.find((l) => l.code === code);
  return found?.nativeName ?? code.toUpperCase();
}

export function sanitizeTextForSpeech(text: string): string {
  return text
    .replace(/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi, "")
    .replace(/\bsha256:[0-9a-f]{6,}\b/gi, "")
    .replace(/\[claim_id=[^\]]*\]/gi, "")
    .replace(/<<<[^>]+>>>/g, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}

export function isTtsSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.speechSynthesis !== "undefined" &&
    window.speechSynthesis !== null
  );
}

export function findVoiceForLocale(locale: string): SpeechSynthesisVoice | null {
  if (!isTtsSupported()) return null;
  const voices = window.speechSynthesis.getVoices();
  if (!voices.length) return null;
  const norm = locale.toLowerCase();
  const base = norm.split("-", 1)[0];
  return (
    voices.find((v) => v.lang.toLowerCase() === norm) ??
    voices.find((v) => v.lang.toLowerCase().startsWith(`${base}-`)) ??
    voices.find((v) => v.lang.toLowerCase() === base) ??
    null
  );
}

export interface BrowserSpeechRecognitionResultItem {
  transcript: string;
}

export interface BrowserSpeechRecognitionEvent {
  results: ArrayLike<{
    isFinal?: boolean;
    0?: BrowserSpeechRecognitionResultItem;
  }>;
}

export interface BrowserSpeechRecognitionErrorEvent {
  error: string;
}

export interface BrowserSpeechRecognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: BrowserSpeechRecognitionEvent) => void) | null;
  onerror: ((event: BrowserSpeechRecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

type SpeechRecognitionCtor = new () => BrowserSpeechRecognition;

export function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const win = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

export function isSttSupported(): boolean {
  return getSpeechRecognitionCtor() !== null;
}

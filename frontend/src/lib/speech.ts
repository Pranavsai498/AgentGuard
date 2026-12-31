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
    window.speechSynthesis !== null &&
    typeof window.speechSynthesis.speak === "function" &&
    typeof SpeechSynthesisUtterance !== "undefined"
  );
}

export function findVoiceForLocale(locale: string): SpeechSynthesisVoice | null {
  if (!isTtsSupported()) return null;
  const voices =
    typeof window.speechSynthesis.getVoices === "function"
      ? window.speechSynthesis.getVoices()
      : [];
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

export function subscribeVoicesChanged(listener: () => void): () => void {
  if (!isTtsSupported() || typeof window.speechSynthesis.addEventListener !== "function") {
    return () => undefined;
  }
  window.speechSynthesis.addEventListener("voiceschanged", listener);
  return () => {
    window.speechSynthesis.removeEventListener("voiceschanged", listener);
  };
}

// Shared owner coordination across multiple SpeakButton instances using the global TTS queue.
let activeOwnerId: symbol | null = null;
let activeOwnerReset: (() => void) | null = null;

export function claimTtsOwnership(ownerId: symbol, resetFn: () => void): void {
  if (activeOwnerId !== null && activeOwnerId !== ownerId) {
    activeOwnerReset?.();
  }
  activeOwnerId = ownerId;
  activeOwnerReset = resetFn;
}

export function releaseTtsOwnership(ownerId: symbol): void {
  if (activeOwnerId === ownerId) {
    activeOwnerId = null;
    activeOwnerReset = null;
  }
}

export function isTtsOwner(ownerId: symbol): boolean {
  return activeOwnerId === ownerId;
}

export interface BrowserSpeechRecognitionResultItem {
  transcript: string;
}

export interface BrowserSpeechRecognitionEvent {
  resultIndex?: number;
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
  abort?: () => void;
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

import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "./locales/en.json";
import hi from "./locales/hi.json";
import ta from "./locales/ta.json";
import te from "./locales/te.json";

export type SupportedLanguageCode = "en" | "te" | "hi" | "ta";

export interface SupportedLanguageMeta {
  code: SupportedLanguageCode;
  name: string;
  nativeName: string;
  speechLocale: string;
}

export const SUPPORTED_LANGUAGES: readonly SupportedLanguageMeta[] = [
  { code: "en", name: "English", nativeName: "English", speechLocale: "en-IN" },
  { code: "te", name: "Telugu", nativeName: "తెలుగు", speechLocale: "te-IN" },
  { code: "hi", name: "Hindi", nativeName: "हिन्दी", speechLocale: "hi-IN" },
  { code: "ta", name: "Tamil", nativeName: "தமிழ்", speechLocale: "ta-IN" },
] as const;

export const LANGUAGE_STORAGE_KEY = "agentguard.ui_language";

const SUPPORTED_SET = new Set<string>(SUPPORTED_LANGUAGES.map((l) => l.code));

export function normalizeLanguageCode(raw: string | null | undefined): SupportedLanguageCode {
  if (!raw) return "en";
  const cleaned = raw.trim().toLowerCase().split(/[-_]/, 1)[0];
  return SUPPORTED_SET.has(cleaned) ? (cleaned as SupportedLanguageCode) : "en";
}

export function readStoredLanguage(): SupportedLanguageCode {
  try {
    return normalizeLanguageCode(window.localStorage.getItem(LANGUAGE_STORAGE_KEY));
  } catch {
    return "en";
  }
}

export function writeStoredLanguage(code: SupportedLanguageCode): void {
  try {
    window.localStorage.setItem(LANGUAGE_STORAGE_KEY, code);
  } catch {
    // Ignore storage failures in restricted browsing modes.
  }
}

export function applyDocumentLanguage(code: SupportedLanguageCode): void {
  if (typeof document !== "undefined") {
    document.documentElement.lang = code;
  }
}

export const LOCALE_RESOURCES = {
  en: { translation: en },
  te: { translation: te },
  hi: { translation: hi },
  ta: { translation: ta },
} as const;

const initialLang = typeof window !== "undefined" ? readStoredLanguage() : "en";

void i18n.use(initReactI18next).init({
  resources: LOCALE_RESOURCES,
  lng: initialLang,
  fallbackLng: "en",
  supportedLngs: ["en", "te", "hi", "ta"],
  interpolation: {
    escapeValue: false,
  },
  returnNull: false,
  returnEmptyString: false,
});

applyDocumentLanguage(initialLang);

i18n.on("languageChanged", (next) => {
  const code = normalizeLanguageCode(next);
  applyDocumentLanguage(code);
  writeStoredLanguage(code);
});

export async function setAppLanguage(code: SupportedLanguageCode): Promise<void> {
  const normalized = normalizeLanguageCode(code);
  writeStoredLanguage(normalized);
  applyDocumentLanguage(normalized);
  await i18n.changeLanguage(normalized);
}

export default i18n;

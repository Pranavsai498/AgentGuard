import { Globe } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "../contexts/AuthContext";
import {
  SUPPORTED_LANGUAGES,
  normalizeLanguageCode,
  setAppLanguage,
  type SupportedLanguageCode,
} from "../i18n";

interface LanguageSelectorProps {
  compact?: boolean;
  className?: string;
}

export function LanguageSelector({ compact = false, className = "" }: LanguageSelectorProps) {
  const { t, i18n } = useTranslation();
  const auth = useAuth();
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const current = normalizeLanguageCode(i18n.resolvedLanguage ?? i18n.language);

  const handleChange = async (nextRaw: string) => {
    const nextCode: SupportedLanguageCode = normalizeLanguageCode(nextRaw);
    await setAppLanguage(nextCode);
    const meta = SUPPORTED_LANGUAGES.find((l) => l.code === nextCode);
    const label = meta?.nativeName ?? nextCode;
    if (auth.accessToken) {
      try {
        await auth.updateLanguage(nextCode);
        setStatusMessage(t("header.languageChanged", { language: label }));
      } catch {
        setStatusMessage(t("header.languageSaveError"));
      }
    } else {
      setStatusMessage(t("header.languageChanged", { language: label }));
    }
  };

  return (
    <div className={`inline-flex items-center gap-1.5 ${className}`}>
      <Globe className="h-3.5 w-3.5 shrink-0 text-gold" aria-hidden="true" />
      <label className={compact ? "sr-only" : "text-xs text-text-secondary"}>
        {t("header.language")}
      </label>
      <select
        aria-label={t("header.languageAria")}
        value={current}
        onChange={(e) => void handleChange(e.target.value)}
        className="ag-input min-w-0 rounded-lg px-2.5 py-1.5 text-xs font-medium text-ivory"
      >
        {SUPPORTED_LANGUAGES.map((lang) => (
          <option key={lang.code} value={lang.code} lang={lang.code}>
            {lang.nativeName}
          </option>
        ))}
      </select>
      <span className="sr-only" role="status" aria-live="polite">
        {statusMessage ?? ""}
      </span>
    </div>
  );
}

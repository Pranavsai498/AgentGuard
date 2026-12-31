import { Globe } from "lucide-react";
import { useId, useRef, useState } from "react";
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
  onSyncStateChange?: (state: "idle" | "saving" | "synced" | "error") => void;
}

export function LanguageSelector({
  compact = false,
  className = "",
  onSyncStateChange,
}: LanguageSelectorProps) {
  const { t, i18n } = useTranslation();
  const auth = useAuth();
  const selectId = useId();
  const reqIdRef = useRef(0);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [syncError, setSyncError] = useState(false);
  const current = normalizeLanguageCode(i18n.resolvedLanguage ?? i18n.language);

  const handleChange = async (nextRaw: string) => {
    const reqId = ++reqIdRef.current;
    const nextCode: SupportedLanguageCode = normalizeLanguageCode(nextRaw);
    await setAppLanguage(nextCode);
    const meta = SUPPORTED_LANGUAGES.find((l) => l.code === nextCode);
    const label = meta?.nativeName ?? nextCode;
    if (auth.accessToken) {
      onSyncStateChange?.("saving");
      try {
        await auth.updateLanguage(nextCode);
        if (reqId !== reqIdRef.current) return;
        setSyncError(false);
        setStatusMessage(t("header.languageChanged", { language: label }));
        onSyncStateChange?.("synced");
      } catch {
        if (reqId !== reqIdRef.current) return;
        setSyncError(true);
        setStatusMessage(t("header.languageSaveError"));
        onSyncStateChange?.("error");
      }
    } else {
      if (reqId !== reqIdRef.current) return;
      setSyncError(false);
      setStatusMessage(t("header.languageChanged", { language: label }));
      onSyncStateChange?.("idle");
    }
  };

  return (
    <div className={`inline-flex flex-wrap items-center gap-1.5 ${className}`}>
      <Globe className="h-3.5 w-3.5 shrink-0 text-gold" aria-hidden="true" />
      <label htmlFor={selectId} className={compact ? "sr-only" : "text-xs text-text-secondary"}>
        {t("header.language")}
      </label>
      <select
        id={selectId}
        aria-label={compact ? t("header.languageAria") : undefined}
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
      {syncError ? (
        <span role="alert" className="text-[11px] text-warning">
          {statusMessage}
        </span>
      ) : (
        <span className="sr-only" role="status" aria-live="polite">
          {statusMessage ?? ""}
        </span>
      )}
    </div>
  );
}

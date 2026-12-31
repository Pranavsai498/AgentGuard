import { useTranslation } from "react-i18next";
import type { RuntimeMode } from "../types/api";

interface ModeBadgeProps {
  mode: RuntimeMode | null;
  offline?: boolean;
}

export function ModeBadge({ mode, offline = false }: ModeBadgeProps) {
  const { t } = useTranslation();

  if (offline || mode === null) {
    return (
      <span
        className="inline-flex items-center gap-2 rounded-full border border-border-subtle bg-surface-primary px-3 py-1 font-heading text-[10px] font-semibold tracking-[0.1em] text-text-muted uppercase"
        title={t("mode.offlineTitle")}
      >
        <span className="h-1.5 w-1.5 rounded-full bg-text-muted" aria-hidden="true" />
        {t("mode.offline")}
      </span>
    );
  }

  if (mode === "LIVE") {
    return (
      <span
        className="inline-flex items-center gap-2 rounded-full border border-success/45 bg-success/10 px-3 py-1 font-heading text-[10px] font-semibold tracking-[0.1em] text-success uppercase"
        title={t("mode.liveTitle")}
      >
        <span
          className="h-1.5 w-1.5 rounded-full bg-success animate-subtle-pulse"
          aria-hidden="true"
        />
        {t("mode.live")}
      </span>
    );
  }

  return (
    <span
      className="inline-flex items-center gap-2 rounded-full border border-info/45 bg-info/10 px-3 py-1 font-heading text-[10px] font-semibold tracking-[0.1em] text-info uppercase"
      title={t("mode.mockTitle")}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-info" aria-hidden="true" />
      {t("mode.mock")}
    </span>
  );
}

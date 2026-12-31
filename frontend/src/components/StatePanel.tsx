import { AlertTriangle, Inbox, Loader2, RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";

interface LoadingStateProps {
  label?: string;
}

export function LoadingState({ label }: LoadingStateProps) {
  const { t } = useTranslation();
  return (
    <div
      className="flex min-h-[220px] flex-col items-center justify-center gap-3 rounded-xl border border-border-subtle bg-obsidian-secondary p-8 text-center"
      role="status"
      aria-live="polite"
    >
      <Loader2 className="h-6 w-6 animate-spin text-gold" aria-hidden="true" />
      <p className="text-sm font-medium text-text-secondary">{label ?? t("state.loading")}</p>
    </div>
  );
}

interface EmptyStateProps {
  title: string;
  description: string;
  phaseNote?: string;
}

export function EmptyState({ title, description, phaseNote }: EmptyStateProps) {
  return (
    <div className="flex min-h-[220px] flex-col items-center justify-center gap-3.5 rounded-xl border border-dashed border-border-subtle bg-obsidian-secondary p-8 text-center">
      <div className="flex h-11 w-11 items-center justify-center rounded-lg border border-border-strong bg-surface-primary text-gold">
        <Inbox className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
      </div>
      <div className="max-w-lg space-y-1.5">
        <h3 className="font-heading text-base font-semibold text-ivory">{title}</h3>
        <p className="text-sm leading-relaxed text-text-secondary">{description}</p>
      </div>
      {phaseNote ? (
        <span className="mt-1 rounded-full border border-border-strong bg-surface-primary px-3 py-1 font-heading text-[10px] font-semibold tracking-[0.1em] text-gold-soft uppercase">
          {phaseNote}
        </span>
      ) : null}
    </div>
  );
}

interface ErrorStateProps {
  title?: string;
  message: string;
  onRetry?: () => void;
}

export function ErrorState({ title, message, onRetry }: ErrorStateProps) {
  const { t } = useTranslation();
  return (
    <div
      className="flex min-h-[220px] flex-col items-center justify-center gap-4 rounded-xl border border-error/45 bg-error/[0.07] p-8 text-center"
      role="alert"
    >
      <div className="flex h-11 w-11 items-center justify-center rounded-lg border border-error/45 bg-surface-primary text-error">
        <AlertTriangle className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
      </div>
      <div className="max-w-lg space-y-1.5">
        <h3 className="font-heading text-base font-semibold text-ivory">
          {title ?? t("state.errorTitle")}
        </h3>
        <p className="text-sm leading-relaxed text-text-secondary">{message}</p>
      </div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="ag-btn-secondary inline-flex items-center gap-2 rounded-lg border-error/45 px-4 py-2 text-xs text-ivory"
        >
          <RefreshCw className="h-3.5 w-3.5 text-error" aria-hidden="true" />
          {t("state.retry")}
        </button>
      ) : null}
    </div>
  );
}

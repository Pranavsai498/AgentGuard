import { AlertTriangle, Inbox, Loader2, RefreshCw } from "lucide-react";

interface LoadingStateProps {
  label?: string;
}

export function LoadingState({ label = "Loading module state..." }: LoadingStateProps) {
  return (
    <div
      className="flex min-h-[220px] flex-col items-center justify-center gap-3 rounded-xl border border-border-subtle bg-navy-900/70 p-8 text-center"
      role="status"
      aria-live="polite"
    >
      <Loader2 className="h-7 w-7 animate-spin text-teal-accent" aria-hidden="true" />
      <p className="text-sm font-medium text-slate-300">{label}</p>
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
    <div className="flex min-h-[220px] flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-border-subtle bg-navy-900/50 p-8 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-xl border border-teal-accent/30 bg-teal-accent/10 text-teal-accent">
        <Inbox className="h-6 w-6" aria-hidden="true" />
      </div>
      <div className="max-w-lg space-y-1.5">
        <h3 className="text-base font-semibold text-slate-100">{title}</h3>
        <p className="text-sm leading-relaxed text-slate-400">{description}</p>
      </div>
      {phaseNote ? (
        <span className="mt-1 rounded-full border border-purple-accent/40 bg-purple-accent/10 px-3 py-1 text-xs font-medium text-purple-300">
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

export function ErrorState({
  title = "Unable to load data",
  message,
  onRetry,
}: ErrorStateProps) {
  return (
    <div
      className="flex min-h-[220px] flex-col items-center justify-center gap-4 rounded-xl border border-status-tainted/40 bg-status-tainted/10 p-8 text-center"
      role="alert"
    >
      <div className="flex h-12 w-12 items-center justify-center rounded-xl border border-status-tainted/40 bg-status-tainted/15 text-red-400">
        <AlertTriangle className="h-6 w-6" aria-hidden="true" />
      </div>
      <div className="max-w-lg space-y-1.5">
        <h3 className="text-base font-semibold text-red-200">{title}</h3>
        <p className="text-sm leading-relaxed text-red-100/80">{message}</p>
      </div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-2 rounded-lg border border-red-400/50 bg-navy-900 px-4 py-2 text-sm font-medium text-red-200 transition hover:bg-red-500/20 focus:outline-none focus:ring-2 focus:ring-red-400"
        >
          <RefreshCw className="h-4 w-4" aria-hidden="true" />
          Retry
        </button>
      ) : null}
    </div>
  );
}

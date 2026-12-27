import type { RuntimeMode } from "../types/api";

interface ModeBadgeProps {
  mode: RuntimeMode | null;
  offline?: boolean;
}

export function ModeBadge({ mode, offline = false }: ModeBadgeProps) {
  if (offline || mode === null) {
    return (
      <span
        className="inline-flex items-center gap-2 rounded-full border border-border-subtle bg-surface-primary px-3 py-1 font-heading text-[10px] font-semibold tracking-[0.1em] text-text-muted uppercase"
        title="Backend mode unknown because /health is unreachable"
      >
        <span className="h-1.5 w-1.5 rounded-full bg-text-muted" aria-hidden="true" />
        Offline
      </span>
    );
  }

  if (mode === "LIVE") {
    return (
      <span
        className="inline-flex items-center gap-2 rounded-full border border-success/45 bg-success/10 px-3 py-1 font-heading text-[10px] font-semibold tracking-[0.1em] text-success uppercase"
        title="Connected to live LLM execution mode"
      >
        <span
          className="h-1.5 w-1.5 rounded-full bg-success animate-subtle-pulse"
          aria-hidden="true"
        />
        LIVE · Real LLM
      </span>
    );
  }

  return (
    <span
      className="inline-flex items-center gap-2 rounded-full border border-info/45 bg-info/10 px-3 py-1 font-heading text-[10px] font-semibold tracking-[0.1em] text-info uppercase"
      title="Deterministic mock agents — NOT real LLM outputs"
    >
      <span className="h-1.5 w-1.5 rounded-full bg-info" aria-hidden="true" />
      MOCK · Deterministic
    </span>
  );
}

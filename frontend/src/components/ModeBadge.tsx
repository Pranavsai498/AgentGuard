import type { RuntimeMode } from "../types/api";

interface ModeBadgeProps {
  mode: RuntimeMode | null;
  offline?: boolean;
}

export function ModeBadge({ mode, offline = false }: ModeBadgeProps) {
  if (offline || mode === null) {
    return (
      <span
        className="inline-flex items-center gap-2 rounded-full border border-slate-600/80 bg-slate-800/80 px-3 py-1 text-xs font-semibold tracking-wider text-slate-300 uppercase"
        title="Backend mode unknown because /health is unreachable"
      >
        <span className="h-2 w-2 rounded-full bg-slate-400" aria-hidden="true" />
        Offline
      </span>
    );
  }

  if (mode === "LIVE") {
    return (
      <span
        className="inline-flex items-center gap-2 rounded-full border border-status-healed/50 bg-status-healed/15 px-3 py-1 text-xs font-semibold tracking-wider text-emerald-300 uppercase"
        title="Connected to live LLM execution mode"
      >
        <span
          className="h-2 w-2 rounded-full bg-status-healed animate-subtle-pulse"
          aria-hidden="true"
        />
        LIVE · Real LLM
      </span>
    );
  }

  return (
    <span
      className="inline-flex items-center gap-2 rounded-full border border-dashed border-blue-accent/60 bg-blue-accent/10 px-3 py-1 text-xs font-semibold tracking-wider text-sky-300 uppercase"
      title="Deterministic mock agents — NOT real LLM outputs"
    >
      <span className="h-2 w-2 rounded-full bg-blue-accent" aria-hidden="true" />
      MOCK · Deterministic
    </span>
  );
}

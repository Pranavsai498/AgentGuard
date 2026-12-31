import { AlertCircle, CheckCircle2, Lock, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useAuth } from "../contexts/AuthContext";

interface AuthModalProps {
  open: boolean;
  onClose: () => void;
}

export function AuthModal({ open, onClose }: AuthModalProps) {
  const auth = useAuth();
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const emailInputRef = useRef<HTMLInputElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  const openRef = useRef(open);
  onCloseRef.current = onClose;
  openRef.current = open;

  useEffect(() => {
    if (!open) {
      setError(null);
      setNotice(null);
      setPassword("");
      setMode("signin");
      previousFocusRef.current?.focus();
      previousFocusRef.current = null;
      return;
    }
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const focusTarget = emailInputRef.current ?? closeBtnRef.current;
    focusTarget?.focus();

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (event.key !== "Tab" || !dialogRef.current) return;
      const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
      );
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (!dialogRef.current.contains(document.activeElement)) {
        event.preventDefault();
        first.focus();
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  if (!open) return null;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    setError(null);
    setNotice(null);
    setSubmitting(true);
    try {
      if (mode === "signin") {
        await auth.signIn(email.trim(), password);
        if (openRef.current) onCloseRef.current();
      } else {
        const res = await auth.signUp(email.trim(), password);
        if (!openRef.current) return;
        if (res.needsEmailConfirm) {
          setNotice("Account created. Check your email to confirm before signing in.");
        } else {
          onCloseRef.current();
        }
      }
    } catch (err: unknown) {
      if (openRef.current) {
        setError(err instanceof Error ? err.message : "Authentication failed.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className="animate-page-enter w-full max-w-md rounded-xl border border-border-strong bg-obsidian-secondary p-6 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-border-strong bg-surface-primary text-gold">
              <Lock className="h-4.5 w-4.5" strokeWidth={1.75} aria-hidden="true" />
            </div>
            <div>
              <h2 id="auth-modal-title" className="font-heading text-lg font-semibold text-ivory">
                {mode === "signin" ? "Sign in to AgentGuard" : "Create Account"}
              </h2>
              <p className="text-xs text-text-muted">Powered by Supabase Auth (JWT + RBAC)</p>
            </div>
          </div>
          <button
            ref={closeBtnRef}
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-text-muted transition hover:bg-surface-primary hover:text-ivory"
            aria-label="Close authentication dialog"
          >
            <X className="h-4.5 w-4.5" aria-hidden="true" />
          </button>
        </div>

        {!auth.configured ? (
          <div className="mt-5 space-y-2 rounded-lg border border-warning/40 bg-warning/10 p-4 text-sm text-ivory">
            <div className="flex items-center gap-2 font-semibold text-warning">
              <AlertCircle className="h-4 w-4" aria-hidden="true" />
              Supabase Auth Not Configured
            </div>
            <p className="text-xs leading-relaxed text-text-secondary">
              Copy <span className="font-mono text-ivory">frontend/.env.example</span> to{" "}
              <span className="font-mono text-ivory">frontend/.env</span> and set{" "}
              <span className="font-mono text-ivory">VITE_SUPABASE_URL</span> and{" "}
              <span className="font-mono text-ivory">VITE_SUPABASE_ANON_KEY</span> (see{" "}
              <span className="font-mono text-ivory">docs/supabase-setup.md</span>), then restart
              Vite.
            </p>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <div className="grid grid-cols-2 gap-1 rounded-lg border border-border-subtle bg-obsidian p-1">
              <button
                type="button"
                aria-pressed={mode === "signin"}
                onClick={() => {
                  setMode("signin");
                  setError(null);
                  setNotice(null);
                }}
                className={`rounded-md py-1.5 text-xs font-semibold transition-colors ${
                  mode === "signin"
                    ? "border border-border-strong bg-surface-primary text-gold-soft"
                    : "border border-transparent text-text-muted hover:text-ivory"
                }`}
              >
                Sign In
              </button>
              <button
                type="button"
                aria-pressed={mode === "signup"}
                onClick={() => {
                  setMode("signup");
                  setError(null);
                  setNotice(null);
                }}
                className={`rounded-md py-1.5 text-xs font-semibold transition-colors ${
                  mode === "signup"
                    ? "border border-border-strong bg-surface-primary text-gold-soft"
                    : "border border-transparent text-text-muted hover:text-ivory"
                }`}
              >
                Sign Up
              </button>
            </div>

            <div>
              <label htmlFor="auth-email" className="block text-xs font-medium text-text-secondary">
                Email
              </label>
              <input
                ref={emailInputRef}
                id="auth-email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="ag-input mt-1.5 w-full rounded-lg px-3 py-2 text-sm"
                placeholder="you@example.com"
              />
            </div>

            <div>
              <label
                htmlFor="auth-password"
                className="block text-xs font-medium text-text-secondary"
              >
                Password
              </label>
              <input
                id="auth-password"
                type="password"
                required
                minLength={mode === "signup" ? 8 : undefined}
                autoComplete={mode === "signin" ? "current-password" : "new-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="ag-input mt-1.5 w-full rounded-lg px-3 py-2 text-sm"
                placeholder={mode === "signup" ? "Minimum 8 characters" : "Your password"}
              />
            </div>

            {error ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-error/45 bg-error/10 p-3 text-xs text-ivory"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-error" aria-hidden="true" />
                <span>{error}</span>
              </div>
            ) : null}

            {notice ? (
              <div
                role="status"
                aria-live="polite"
                className="flex items-start gap-2 rounded-lg border border-success/45 bg-success/10 p-3 text-xs text-ivory"
              >
                <CheckCircle2
                  className="mt-0.5 h-4 w-4 shrink-0 text-success"
                  aria-hidden="true"
                />
                <span>{notice}</span>
              </div>
            ) : null}

            <button
              type="submit"
              disabled={submitting}
              className="ag-btn-primary w-full rounded-lg px-4 py-2.5 text-sm disabled:opacity-60"
            >
              {submitting
                ? "Submitting…"
                : mode === "signin"
                  ? "Sign In"
                  : "Create Account"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

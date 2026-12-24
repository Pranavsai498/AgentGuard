import { AlertCircle, CheckCircle2, Lock, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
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

  useEffect(() => {
    if (!open) {
      setError(null);
      setNotice(null);
      setPassword("");
      setMode("signin");
    }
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
        onClose();
      } else {
        const res = await auth.signUp(email.trim(), password);
        if (res.needsEmailConfirm) {
          setNotice("Account created. Check your email to confirm before signing in.");
        } else {
          onClose();
        }
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
    >
      <div className="w-full max-w-md rounded-2xl border border-border-subtle bg-navy-900 p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-teal-accent/40 bg-teal-accent/15 text-teal-accent">
              <Lock className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h2 id="auth-modal-title" className="text-lg font-bold text-white">
                {mode === "signin" ? "Sign in to AgentGuard" : "Create Account"}
              </h2>
              <p className="text-xs text-slate-400">Powered by Supabase Auth (JWT + RBAC)</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-navy-800 hover:text-white"
            aria-label="Close authentication dialog"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        {!auth.configured ? (
          <div className="mt-5 space-y-2 rounded-xl border border-status-quarantined/40 bg-status-quarantined/10 p-4 text-sm text-orange-100">
            <div className="flex items-center gap-2 font-semibold text-orange-300">
              <AlertCircle className="h-4 w-4" aria-hidden="true" />
              Supabase Auth Not Configured
            </div>
            <p className="text-xs leading-relaxed text-orange-100/85">
              Copy <span className="font-mono">frontend/.env.example</span> to{" "}
              <span className="font-mono">frontend/.env</span> and set{" "}
              <span className="font-mono">VITE_SUPABASE_URL</span> and{" "}
              <span className="font-mono">VITE_SUPABASE_ANON_KEY</span> (see{" "}
              <span className="font-mono">docs/supabase-setup.md</span>), then restart Vite.
            </p>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="mt-5 space-y-4">
            <div className="grid grid-cols-2 gap-1 rounded-lg border border-border-subtle bg-navy-950 p-1">
              <button
                type="button"
                onClick={() => {
                  setMode("signin");
                  setError(null);
                  setNotice(null);
                }}
                className={`rounded-md py-1.5 text-xs font-semibold transition ${
                  mode === "signin"
                    ? "bg-navy-800 text-white"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("signup");
                  setError(null);
                  setNotice(null);
                }}
                className={`rounded-md py-1.5 text-xs font-semibold transition ${
                  mode === "signup"
                    ? "bg-navy-800 text-white"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                Sign Up
              </button>
            </div>

            <div>
              <label htmlFor="auth-email" className="block text-xs font-medium text-slate-300">
                Email
              </label>
              <input
                id="auth-email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-teal-accent focus:outline-none"
                placeholder="you@example.com"
              />
            </div>

            <div>
              <label htmlFor="auth-password" className="block text-xs font-medium text-slate-300">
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
                className="mt-1.5 w-full rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-teal-accent focus:outline-none"
                placeholder={mode === "signup" ? "Minimum 8 characters" : "Your password"}
              />
            </div>

            {error ? (
              <div className="flex items-start gap-2 rounded-lg border border-status-tainted/40 bg-status-tainted/10 p-3 text-xs text-red-200">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
                <span>{error}</span>
              </div>
            ) : null}

            {notice ? (
              <div className="flex items-start gap-2 rounded-lg border border-status-healed/40 bg-status-healed/10 p-3 text-xs text-emerald-200">
                <CheckCircle2
                  className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400"
                  aria-hidden="true"
                />
                <span>{notice}</span>
              </div>
            ) : null}

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-teal-accent px-4 py-2.5 text-sm font-semibold text-navy-950 transition hover:bg-teal-400 disabled:opacity-60"
            >
              {submitting
                ? "Submitting..."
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

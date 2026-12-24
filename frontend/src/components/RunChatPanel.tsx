import { MessageSquareText, Send, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  ApiClientError,
  confirmChatAction,
  createChatSession,
  listChatMessages,
  sendChatMessage,
} from "../api/client";
import { useAuth } from "../contexts/AuthContext";
import type { ChatMessageResponse } from "../types/api";

interface RunChatPanelProps {
  executionId: string | null;
  title?: string;
}

const RUN_SUGGESTIONS = [
  "Summarize this run",
  "Why was a claim flagged?",
  "Show evidence sources",
  "What depends on this claim?",
  "Show my metrics",
];

const GLOBAL_SUGGESTIONS = [
  "What is AgentGuard?",
  "What pages are available?",
  "How does Tier 1 & Tier 2 work?",
  "Explain the 7-step Fix Ladder",
  "How is AgentGuard secured?",
  "Show my metrics",
];

export function RunChatPanel({ executionId, title = "Ask AI" }: RunChatPanelProps) {
  const auth = useAuth();
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageResponse[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const orgId = auth.selectedOrg?.org_id ?? null;
  const ctxKeyRef = useRef(`${orgId ?? ""}:${executionId ?? ""}`);
  ctxKeyRef.current = `${orgId ?? ""}:${executionId ?? ""}`;

  const ensureSession = useCallback(async () => {
    if (!auth.accessToken || !orgId) return null;
    if (sessionId) return sessionId;
    const expectedKey = ctxKeyRef.current;
    const sess = await createChatSession(auth.accessToken, orgId, {
      workflow_execution_id: executionId,
      title: executionId ? `Run ${executionId.slice(0, 8)}` : "Global Workspace Chat",
    });
    if (ctxKeyRef.current !== expectedKey) return null;
    setSessionId(sess.id);
    const existing = await listChatMessages(auth.accessToken, orgId, sess.id);
    if (ctxKeyRef.current !== expectedKey) return null;
    setMessages(existing);
    return sess.id;
  }, [auth.accessToken, executionId, orgId, sessionId]);

  useEffect(() => {
    setSessionId(null);
    setMessages([]);
    setDraft("");
    setError(null);
    setSending(false);
  }, [executionId, orgId]);

  const handleSend = async (content: string) => {
    if (sending || !auth.accessToken || !orgId || !content.trim()) return;
    const expectedKey = ctxKeyRef.current;
    setSending(true);
    setError(null);
    try {
      const sid = await ensureSession();
      if (!sid || ctxKeyRef.current !== expectedKey) return;
      const pair = await sendChatMessage(auth.accessToken, orgId, sid, content);
      if (ctxKeyRef.current !== expectedKey) return;
      setMessages((prev) => [...prev, ...pair]);
      setDraft("");
    } catch (err: unknown) {
      if (ctxKeyRef.current !== expectedKey) return;
      setError(err instanceof ApiClientError ? err.message : "Could not send message.");
    } finally {
      if (ctxKeyRef.current === expectedKey) setSending(false);
    }
  };

  const handleSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void handleSend(draft);
  };

  const handleConfirm = async (msg: ChatMessageResponse) => {
    if (
      !auth.accessToken ||
      !auth.selectedOrg ||
      !sessionId ||
      !msg.pending_action?.confirmation_token
    ) {
      return;
    }
    setSending(true);
    setError(null);
    try {
      const resultMsg = await confirmChatAction(
        auth.accessToken,
        auth.selectedOrg.org_id,
        sessionId,
        {
          message_id: msg.id,
          action_id: msg.pending_action.action_id,
          confirmation_token: msg.pending_action.confirmation_token,
        },
      );
      const nextStatus = resultMsg.pending_action?.status ?? "executed";
      setMessages((prev) => [
        ...prev.map((m) =>
          m.id === msg.id && m.pending_action
            ? { ...m, pending_action: { ...m.pending_action, status: nextStatus } }
            : m,
        ),
        resultMsg,
      ]);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Confirmation failed.");
    } finally {
      setSending(false);
    }
  };

  if (!auth.accessToken || !auth.selectedOrg) {
    return null;
  }

  return (
    <div className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-white">
          <MessageSquareText className="h-4.5 w-4.5 text-teal-accent" aria-hidden="true" />
          <span>{title}</span>
        </div>
        <span className="inline-flex items-center gap-1 rounded-full border border-teal-accent/30 bg-teal-accent/10 px-2 py-0.5 text-[10px] font-medium text-teal-200">
          <ShieldCheck className="h-3 w-3" aria-hidden="true" />
          Direct AI · Read-Only Tools
        </span>
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {(executionId ? RUN_SUGGESTIONS : GLOBAL_SUGGESTIONS).map((s) => (
          <button
            key={s}
            type="button"
            disabled={sending}
            onClick={() => void handleSend(s)}
            className="rounded-full border border-border-subtle bg-navy-950 px-2.5 py-1 text-[11px] text-slate-300 transition hover:border-teal-accent/50 hover:text-white"
          >
            {s}
          </button>
        ))}
      </div>

      <div className="mt-4 max-h-80 space-y-2.5 overflow-y-auto rounded-xl border border-border-subtle bg-navy-950 p-3">
        {messages.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-400">
            Ask me anything about AgentGuard,{" "}
            {executionId ? `run ${executionId.slice(0, 8)}` : "your workspace & recent runs"}, or
            any general topic — run answers cite stored IDs; general answers in LIVE mode are
            labeled clearly.
          </p>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-xl border p-3 text-xs ${
                msg.role === "user"
                  ? "ml-8 border-teal-accent/30 bg-teal-accent/10 text-teal-50"
                  : "mr-8 border-border-subtle bg-navy-900 text-slate-100"
              }`}
            >
              <div className="whitespace-pre-wrap">{msg.content}</div>
              {msg.citations.length > 0 ? (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {msg.citations.map((c, idx) => (
                    <span
                      key={`${msg.id}-c-${idx}`}
                      className="rounded bg-navy-950 px-1.5 py-0.5 font-mono text-[10px] text-teal-300"
                    >
                      {c.kind}:{c.label}
                    </span>
                  ))}
                </div>
              ) : null}
              {msg.pending_action && msg.pending_action.status === "pending_confirmation" ? (
                <div className="mt-2.5 flex items-center gap-2">
                  <button
                    type="button"
                    disabled={sending}
                    onClick={() => void handleConfirm(msg)}
                    className="rounded-lg bg-teal-accent px-3 py-1 text-[11px] font-semibold text-navy-950 hover:bg-teal-300"
                  >
                    Confirm Action: {msg.pending_action.label}
                  </button>
                </div>
              ) : null}
            </div>
          ))
        )}
      </div>

      {error ? <p className="mt-2 text-xs text-red-300">{error}</p> : null}

      <form onSubmit={handleSubmit} className="mt-3 flex gap-2">
        <input
          type="text"
          maxLength={1500}
          disabled={sending}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask about AgentGuard, your runs, claims, fixes, or anything else..."
          className="min-w-0 flex-1 rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 text-xs text-white placeholder-slate-500 focus:border-teal-accent focus:outline-none disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={sending || !draft.trim()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-teal-accent px-4 py-2 text-xs font-semibold text-navy-950 hover:bg-teal-300 disabled:opacity-50"
        >
          <Send className="h-3.5 w-3.5" aria-hidden="true" />
          Send
        </button>
      </form>
    </div>
  );
}

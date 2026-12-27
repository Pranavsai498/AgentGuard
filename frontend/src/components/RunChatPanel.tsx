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
    <div className="ag-glass rounded-xl p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-heading text-sm font-semibold text-ivory">
          <MessageSquareText className="h-4 w-4 text-gold" strokeWidth={1.75} aria-hidden="true" />
          <span>{title}</span>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-border-strong bg-surface-primary px-2.5 py-0.5 font-heading text-[10px] font-semibold tracking-[0.08em] text-gold-soft uppercase">
          <ShieldCheck className="h-3 w-3 text-gold" aria-hidden="true" />
          Direct AI · Read-Only Tools
        </span>
      </div>

      <div className="mt-3.5 flex flex-wrap gap-1.5">
        {(executionId ? RUN_SUGGESTIONS : GLOBAL_SUGGESTIONS).map((s) => (
          <button
            key={s}
            type="button"
            disabled={sending}
            onClick={() => void handleSend(s)}
            className="ag-btn-secondary rounded-full px-3 py-1 text-[11px] text-text-secondary disabled:opacity-50"
          >
            {s}
          </button>
        ))}
      </div>

      <div className="mt-4 max-h-80 space-y-2.5 overflow-y-auto rounded-lg border border-border-subtle bg-obsidian p-3.5">
        {messages.length === 0 ? (
          <p className="py-8 text-center text-xs leading-relaxed text-text-muted">
            Ask me anything about AgentGuard,{" "}
            {executionId ? `run ${executionId.slice(0, 8)}` : "your workspace & recent runs"}, or
            any general topic — run answers cite stored IDs; general answers in LIVE mode are
            labeled clearly.
          </p>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-lg border p-3 text-xs leading-relaxed ${
                msg.role === "user"
                  ? "ml-8 border-border-strong bg-gold/[0.08] text-ivory"
                  : "mr-8 border-border-subtle bg-surface-primary text-ivory"
              }`}
            >
              <div className="whitespace-pre-wrap">{msg.content}</div>
              {msg.citations.length > 0 ? (
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {msg.citations.map((c, idx) => (
                    <span
                      key={`${msg.id}-c-${idx}`}
                      className="rounded border border-border-subtle bg-obsidian px-1.5 py-0.5 font-mono text-[10px] text-gold-soft"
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
                    className="ag-btn-primary rounded-lg px-3 py-1.5 text-[11px]"
                  >
                    Confirm Action: {msg.pending_action.label}
                  </button>
                </div>
              ) : null}
            </div>
          ))
        )}
      </div>

      {error ? <p className="mt-2 text-xs text-error">{error}</p> : null}

      <form onSubmit={handleSubmit} className="mt-3.5 flex gap-2">
        <input
          type="text"
          maxLength={1500}
          disabled={sending}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask about AgentGuard, your runs, claims, fixes, or anything else…"
          className="ag-input min-w-0 flex-1 rounded-lg px-3 py-2 text-xs disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={sending || !draft.trim()}
          className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs disabled:opacity-50"
        >
          <Send className="h-3.5 w-3.5" aria-hidden="true" />
          Send
        </button>
      </form>
    </div>
  );
}

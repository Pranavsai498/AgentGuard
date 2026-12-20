import { useCallback, useEffect, useState } from "react";
import { ApiClientError, fetchHealth } from "../api/client";
import type { HealthResponse } from "../types/api";

export interface HealthState {
  status: "loading" | "ok" | "error";
  data: HealthResponse | null;
  error: string | null;
  requestId: string | null;
  refresh: () => void;
}

export function useHealth(): HealthState {
  const [status, setStatus] = useState<"loading" | "ok" | "error">("loading");
  const [data, setData] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const refresh = useCallback(() => {
    setStatus("loading");
    setError(null);
    setRequestId(null);
    setAttempt((n) => n + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;

    fetchHealth()
      .then((response) => {
        if (cancelled) return;
        setData(response);
        setStatus("ok");
        setError(null);
        setRequestId(null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setData(null);
        setStatus("error");
        if (err instanceof ApiClientError) {
          setError(err.message);
          setRequestId(err.requestId);
        } else {
          setError("Unexpected error contacting the backend health endpoint.");
          setRequestId(null);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [attempt]);

  return { status, data, error, requestId, refresh };
}

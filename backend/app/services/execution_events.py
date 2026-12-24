"""In-memory per-execution event log and cooperative cancellation registry."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class ExecutionEvent:
    """Real backend lifecycle event streamed via SSE."""

    seq: int
    event_type: str
    execution_id: str
    org_id: str
    timestamp: str
    data: dict[str, Any] = field(default_factory=dict)


_MAX_TRACKED_RUNS = 200


class ExecutionBroker:
    """Thread-safe broker storing genuine backend run events and stop signals."""

    def __init__(self, max_runs: int = _MAX_TRACKED_RUNS) -> None:
        self._lock = threading.Lock()
        self._max_runs = max_runs
        self._events: dict[str, list[ExecutionEvent]] = {}
        self._done: set[str] = set()
        self._done_order: list[str] = []
        self._stop_signals: dict[str, threading.Event] = {}

    def _evict_finished_locked(self) -> None:
        while len(self._events) > self._max_runs and self._done_order:
            oldest = self._done_order.pop(0)
            if oldest in self._done:
                self._events.pop(oldest, None)
                self._done.discard(oldest)
                self._stop_signals.pop(oldest, None)

    def register_run(self, execution_id: str) -> threading.Event:
        """Create an event buffer and cancellation Event for a run."""
        with self._lock:
            self._evict_finished_locked()
            self._events[execution_id] = []
            self._done.discard(execution_id)
            ev = threading.Event()
            self._stop_signals[execution_id] = ev
            return ev

    def request_stop(self, execution_id: str) -> bool:
        """Signal cooperative cancellation for a running execution."""
        with self._lock:
            ev = self._stop_signals.get(execution_id)
            if ev is None:
                return False
            ev.set()
            return True

    def publish(
        self,
        *,
        execution_id: str,
        org_id: str,
        event_type: str,
        data: dict[str, Any] | None = None,
    ) -> ExecutionEvent:
        """Append a real lifecycle event to the execution's ordered log."""
        with self._lock:
            bucket = self._events.setdefault(execution_id, [])
            event = ExecutionEvent(
                seq=len(bucket),
                event_type=event_type,
                execution_id=execution_id,
                org_id=org_id,
                timestamp=datetime.now(UTC).isoformat(),
                data=dict(data or {}),
            )
            bucket.append(event)
            return event

    def mark_done(self, execution_id: str) -> None:
        """Mark an execution stream as finished so SSE clients close cleanly."""
        with self._lock:
            if execution_id not in self._done:
                self._done.add(execution_id)
                self._done_order.append(execution_id)
            self._evict_finished_locked()

    def evict(self, execution_id: str) -> None:
        """Remove a deleted or finished run from in-memory broker buffers."""
        with self._lock:
            self._events.pop(execution_id, None)
            self._done.discard(execution_id)
            self._stop_signals.pop(execution_id, None)

    def read_since(self, execution_id: str, cursor: int) -> tuple[list[ExecutionEvent], bool]:
        """Return events at index >= cursor and whether the run has terminated."""
        with self._lock:
            bucket = self._events.get(execution_id, [])
            return bucket[cursor:], (execution_id in self._done)

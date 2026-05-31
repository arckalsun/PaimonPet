"""Thread-safe rate limiter and message buffer for high-volume Douyin streams.

Heavy live streams can exceed **300 messages per minute**. This module:

1. Buffers incoming events (thread-safe, lock-free append for callers).
2. On each ``flush()`` call, applies a minimum-interval gate (default **3 s**)
   so LLM-triggered responses cannot be flooded.
3. Prioritises gift > comment > like > share > follow events so the most
   meaningful content gets through first.
4. Limits output to **max 2 events** per flush, preferring distinct senders.
"""

import time
import threading

# Lower number = higher priority (gift goes first).
_PRIORITY_MAP: dict[str, int] = {
    "gift": 0,
    "comment": 1,
    "like": 2,
    "share": 3,
    "follow": 4,
    "": 5,
}


class DouyinMessageBuffer:
    """Buffers Douyin events and rate-limits their dispatch.

    Thread-safe for the producer side (HTTP handler thread calls ``add()``).
    The consumer side (Qt main thread calls ``flush()``) is not thread-safe by
    design — it should only be called from **one** thread (the QTimer slot).
    """

    def __init__(self, min_interval: float = 3.0, max_batch: int = 2):
        self._buffer: list[dict] = []
        self._lock = threading.Lock()
        self._last_send_time: float = 0.0
        self._min_interval = float(min_interval)
        self._max_batch = max(1, int(max_batch))

    # ── Producer ──────────────────────────────────────────────────────────

    def add(self, event: dict) -> None:
        """Append a normalized event to the buffer (thread-safe)."""
        if not isinstance(event, dict):
            return
        with self._lock:
            self._buffer.append(event)

    def add_batch(self, events: list[dict]) -> None:
        """Append multiple events atomically (thread-safe)."""
        with self._lock:
            self._buffer.extend(e for e in events if isinstance(e, dict))

    # ── Consumer ──────────────────────────────────────────────────────────

    def flush(self) -> list[dict]:
        """Drain the buffer, apply rate-limit, return 0–*max_batch* events.

        Returns an empty list when:
        * The buffer is empty, or
        * Less than *min_interval* seconds have elapsed since the last send.
        """
        now = time.time()
        elapsed = now - self._last_send_time
        # print(f"[DouyinRateLimiter] flush called, elapsed since last={elapsed:.2f}s, min_interval={self._min_interval}")
        if now - self._last_send_time < self._min_interval:
            # print(f"[DouyinRateLimiter] Rate limited (elapsed {elapsed:.2f}s < {self._min_interval}s), returning empty")
            return []

        with self._lock:
            batch = self._drain()

        if not batch:
            return []

        selected = _select_best(batch, self._max_batch)
        print(f"[DouyinRateLimiter] Selected {len(selected)} events from {len(batch)} buffered")
        if selected:
            self._last_send_time = now
        return selected

    def pending_count(self) -> int:
        """Return how many events are buffered (thread-safe)."""
        with self._lock:
            return len(self._buffer)

    def reset_timer(self) -> None:
        """Reset the send timer so the next flush is not blocked."""
        self._last_send_time = 0.0

    # ── Internal ──────────────────────────────────────────────────────────

    def _drain(self) -> list[dict]:
        batch = list(self._buffer)
        self._buffer.clear()
        return batch


# ── Selection helpers ────────────────────────────────────────────────────


def _event_priority(event: dict) -> int:
    """Extract numeric priority from a normalized event's raw_event.type."""
    raw = event.get("raw_event") if isinstance(event, dict) else {}
    if isinstance(raw, dict):
        event_type = str(raw.get("type") or "").lower()
    else:
        event_type = ""
    return _PRIORITY_MAP.get(event_type, 99)


def _select_best(events: list[dict], max_count: int) -> list[dict]:
    """Pick the highest-priority events, preferring distinct senders."""
    if not events:
        return []

    events.sort(key=_event_priority)

    result: list[dict] = []
    seen_senders: set[str] = set()

    for ev in events:
        if len(result) >= max_count:
            break
        sender = ev.get("sender_name") or ev.get("sender_id") or ""
        if sender not in seen_senders or len(result) == 0:
            result.append(ev)
            seen_senders.add(sender)

    return result

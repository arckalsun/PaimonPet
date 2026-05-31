"""QObject adapter that bridges high-volume Douyin stream events into the
BandoriPet chat pipeline.

Flow::

    External Douyin fetcher
          │  POST /douyin
          ▼
    ChatIntegrationHttpServer   (daemon thread)
          │  adapter.on_event()
          ▼
    DouyinAdapter._buffer       (thread-safe deque)
          │  QTimer (500 ms tick)
          ▼
    DouyinAdapter._flush_now()  (Qt main thread)
          │  buffer.flush()  → rate-limit gate
          ▼
    handle_chat_integration_message
          │
          ▼
    DB write + overlay broadcast
"""

from PySide6.QtCore import QObject, QTimer

from douyin_rate_limiter import DouyinMessageBuffer


class DouyinAdapter(QObject):
    """Bridge between the HTTP webhook and the chat pipeline.

    Accepts normalized events from any thread, buffers them, and periodically
    flushes through the rate limiter on the Qt main thread.

    Parameters
    ----------
    on_message_callback:
        Called on the Qt main thread for each flushed event.  Signature::

            callback(event: dict) -> dict | None

    min_interval:
        Minimum seconds between flushed events (default 3.0).
    parent:
        Qt parent object.
    """

    def __init__(
        self,
        on_message_callback,
        min_interval: float = 3.0,
        parent=None,
    ):
        super().__init__(parent)
        self._callback = on_message_callback
        self._buffer = DouyinMessageBuffer(min_interval=min_interval)
        self._timer = QTimer(self)
        self._timer.setInterval(500)  # flush every 500 ms
        self._timer.timeout.connect(self._on_timer)

    # ── Lifecycle ─────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the flush timer."""
        print(" DouyinAdapter: Starting flush timer...")
        self._timer.start()

    def stop(self) -> None:
        """Stop the timer and flush any remaining events immediately."""
        print(" DouyinAdapter: Stopping flush timer...")
        self._timer.stop()
        self._flush_now()

    # ── Producer (thread-safe, called from HTTP handler) ──────────────────

    def on_event(self, event: dict) -> None:
        """Push a normalized Douyin event into the buffer (any thread)."""
        print(f"[DouyinAdapter] on_event called: {event}")
        self._buffer.add(event)
        print(f"[DouyinAdapter] Buffer size after add: {self._buffer.pending_count()}")

    # ── Consumer (Qt main thread via QTimer) ──────────────────────────────

    def _on_timer(self) -> None:
        self._flush_now()

    def _flush_now(self) -> None:
        batch = self._buffer.flush()
        for event in batch:
            try:
                if self._callback is not None:
                    print(f"[DouyinAdapter] Dispatching event to callback: {event}")
                    self._callback(event)
            except Exception as exc:
                print(f"DouyinAdapter dispatch error: {exc}")

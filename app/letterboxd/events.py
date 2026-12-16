import asyncio
import json
from datetime import datetime, timezone
from typing import Any


class RealtimeEventBus:
    def __init__(self) -> None:
        self._queues: set[asyncio.Queue[str]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def register_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._queues.discard(q)

    def publish(self, event: str, data: Any) -> None:
        payload = {
            "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        frame = f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"
        for q in list(self._queues):
            try:
                if self._loop and self._loop.is_running():
                    self._loop.call_soon_threadsafe(self._safe_put, q, frame)
                else:
                    self._safe_put(q, frame)
            except Exception:
                self._queues.discard(q)

    @staticmethod
    def _safe_put(q: asyncio.Queue[str], frame: str) -> None:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(frame)
        except asyncio.QueueFull:
            pass


event_bus = RealtimeEventBus()

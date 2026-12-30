"""In-process pub/sub behind the Server-Sent Event streams (live run logs, explorer progress, page refresh hints)."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from typing import Any

# Events that should make open dashboard pages refresh their data. Log lines and progress ticks are excluded.
REFRESH_EVENTS = frozenset({"queued", "finished", "done", "status", "finding", "defect", "manual-result"})
ACTIVITY = "activity"

Subscriber = Callable[[str, Any], None]


class Hub:
    def __init__(self) -> None:
        self._subscribers: defaultdict[str, set[Subscriber]] = defaultdict(set)
        self._lock = threading.Lock()

    def subscribe(self, channel: str, subscriber: Subscriber) -> Callable[[], None]:
        """Registers ``subscriber(event, data)`` and returns a function that removes it."""
        with self._lock:
            self._subscribers[channel].add(subscriber)

        def unsubscribe() -> None:
            with self._lock:
                self._subscribers[channel].discard(subscriber)
                if not self._subscribers[channel]:
                    del self._subscribers[channel]

        return unsubscribe

    def publish(self, channel: str, event: str, data: Any = None) -> None:
        """Delivers to the channel's subscribers; refresh-worthy events are mirrored to ``activity``."""
        self._send(channel, event, data)
        if channel != ACTIVITY and event in REFRESH_EVENTS:
            self._send(ACTIVITY, f"{channel}:{event}", None)

    def _send(self, channel: str, event: str, data: Any) -> None:
        with self._lock:
            subscribers = list(self._subscribers.get(channel, ()))
        for subscriber in subscribers:
            subscriber(event, data)

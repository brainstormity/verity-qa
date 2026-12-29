"""Server-Sent Events on top of the in-process hub."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

from fastapi.responses import StreamingResponse

from ..events import Subscriber

PING_EVERY_S = 15.0
Subscribe = Callable[[Subscriber], Callable[[], None]]


def event_stream(subscribe: Subscribe, *, named: bool = True) -> StreamingResponse:
    """Streams hub events until the client disconnects.

    ``named`` streams use one SSE event type per hub event; otherwise everything is sent as
    unnamed messages so that a single ``onmessage`` handler receives it.
    """

    async def stream() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        messages: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        def push(event: str, data: Any) -> None:
            loop.call_soon_threadsafe(messages.put_nowait, (event, data))

        unsubscribe = await asyncio.to_thread(subscribe, push)
        try:
            yield ": connected\n\n"
            while True:
                try:
                    event, data = await asyncio.wait_for(messages.get(), PING_EVERY_S)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if named:
                    yield f"event: {event}\ndata: {json.dumps(data)}\n\n"
                else:
                    yield f"data: {json.dumps({'event': event})}\n\n"
        finally:
            unsubscribe()

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )

"""Send a finished chat reply word by word, as server-sent events.

The reply is written, checked for numbers no tool returned, and stored before its first word is
sent. The model's own output is never streamed: a wrong price would be on the customer's screen
before the check could stop it. Showing the words one by one makes no extra model call.

Events: ``writing`` once at the start, ``word`` for each piece, then ``done`` with the whole
``ChatReply``, or ``error`` with a message that is safe to show.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable

from fastapi import Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from backend.app.widget import ChatReply, WidgetUnavailable

EVENT_STREAM = "text/event-stream"
WORD_SECONDS = 0.05
LONGEST_SECONDS = 2.5  # a long reply speeds up instead of keeping the customer waiting


def wants_stream(request: Request) -> bool:
    return EVENT_STREAM in request.headers.get("accept", "").casefold()


def pieces(reply: str) -> list[str]:
    """The reply cut before each space, so joining the pieces gives it back exactly."""
    return re.findall(r"\s*\S+|\s+$", reply)


def _event(name: str, data: dict) -> str:
    # json.dumps escapes line breaks, so the text cannot end an event early or start another.
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _events(work: Callable[[], ChatReply]) -> AsyncIterator[str]:
    yield _event("writing", {})
    try:
        reply = await run_in_threadpool(work)
    except WidgetUnavailable:
        yield _event("error", {"detail": "The chat is unavailable."})
        return
    if reply.status == "answered":
        words = pieces(reply.reply)
        pause = min(WORD_SECONDS, LONGEST_SECONDS / max(len(words), 1))
        for word in words:
            yield _event("word", {"text": word})
            await asyncio.sleep(pause)
    yield _event("done", reply.model_dump())


def stream_reply(work: Callable[[], ChatReply]) -> StreamingResponse:
    # no-transform and X-Accel-Buffering ask proxies on the way not to hold the words back.
    return StreamingResponse(_events(work), media_type=EVENT_STREAM,
                             headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})

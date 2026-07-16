"""Per-session UI event queues. Tool handlers push structured events; the
/chat SSE generator drains them into the stream."""
from __future__ import annotations

import asyncio
from collections import defaultdict

_queues: dict[str, asyncio.Queue] = defaultdict(asyncio.Queue)


def queue_for(session_id: str) -> asyncio.Queue:
    return _queues[session_id]


def push(session_id: str, event: dict) -> None:
    _queues[session_id].put_nowait(event)

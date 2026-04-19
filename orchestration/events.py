"""In-process pub/sub bus that powers live progress updates in the web UI.

Publishers: the worker (step start/end, log lines, run complete).
Subscribers: the /runs/{id}/stream SSE endpoint.

Deliberately in-process so a single-node deployment doesn't need Redis. For multi-node, swap
the implementation for a Redis pub/sub - the interface is narrow enough that nothing else
changes. This keeps the "minutes to deploy" promise intact.
"""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any


class EventBroker:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def publish(self, channel: str, event: dict[str, Any]) -> None:
        payload = json.dumps(event, default=str)
        async with self._lock:
            targets = list(self._subs.get(channel, ()))
        for q in targets:
            # Non-blocking: drop if the consumer has fallen behind.
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    def publish_nowait(self, channel: str, event: dict[str, Any]) -> None:
        """Synchronous publish for use from the worker thread."""
        payload = json.dumps(event, default=str)
        targets = list(self._subs.get(channel, ()))
        for q in targets:
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    async def subscribe(self, channel: str) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=256)
        async with self._lock:
            self._subs[channel].add(q)
        return q

    async def unsubscribe(self, channel: str, q: asyncio.Queue[str]) -> None:
        async with self._lock:
            self._subs.get(channel, set()).discard(q)


event_broker = EventBroker()

"""Tests for the orchestration primitives."""
from __future__ import annotations

import asyncio
import json


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if asyncio.get_event_loop().is_running() is False else asyncio.run(coro)


def test_event_broker_pub_sub():
    from orchestration.events import EventBroker

    async def scenario():
        broker = EventBroker()
        q = await broker.subscribe("run:abc")
        broker.publish_nowait("run:abc", {"event": "step.start", "step": "s1"})
        payload = await asyncio.wait_for(q.get(), timeout=1.0)
        await broker.unsubscribe("run:abc", q)
        return payload

    payload = asyncio.run(scenario())
    data = json.loads(payload)
    assert data["event"] == "step.start"
    assert data["step"] == "s1"


def test_event_broker_multiple_subscribers():
    from orchestration.events import EventBroker

    async def scenario():
        broker = EventBroker()
        q1 = await broker.subscribe("run:xyz")
        q2 = await broker.subscribe("run:xyz")
        broker.publish_nowait("run:xyz", {"event": "run.end", "status": "success"})
        p1 = await asyncio.wait_for(q1.get(), timeout=1.0)
        p2 = await asyncio.wait_for(q2.get(), timeout=1.0)
        return p1, p2

    p1, p2 = asyncio.run(scenario())
    assert p1 == p2


def test_event_broker_unknown_channel_is_safe():
    from orchestration.events import EventBroker
    broker = EventBroker()
    # Publishing to a channel with no subscribers must never raise.
    broker.publish_nowait("run:nobody-listening", {"event": "noop"})

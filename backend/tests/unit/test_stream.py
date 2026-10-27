"""即時安全事件 SSE 測試。"""

from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.admin.stream import _event_stream, _is_visible_event, stream_events


def test_stream_response_disables_proxy_buffering() -> None:
    tenant_id = uuid4()
    response = stream_events(SimpleNamespace(tenant_id=tenant_id))  # type: ignore[arg-type]

    assert response.media_type == "text/event-stream"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["cache-control"] == "no-cache"


def test_event_visibility_is_tenant_scoped() -> None:
    payload = json.dumps({"tenant_id": "tenant-a", "request_id": "req-1"})

    assert _is_visible_event(payload, "tenant-a")
    assert not _is_visible_event(payload, "tenant-b")
    assert not _is_visible_event("not-json", "tenant-a")


@pytest.mark.asyncio
async def test_event_stream_formats_visible_security_event() -> None:
    class FakePubSub:
        async def subscribe(self, _channel: str) -> None:
            return None

        async def get_message(self, **_kwargs: object) -> dict[str, object]:
            return {
                "type": "message",
                "data": json.dumps({"tenant_id": "tenant-a", "request_id": "req-1"}),
            }

        async def aclose(self) -> None:
            return None

    class FakeRedis:
        def pubsub(self) -> FakePubSub:
            return FakePubSub()

        async def aclose(self) -> None:
            return None

    stream = _event_stream("tenant-a", redis=FakeRedis())  # type: ignore[arg-type]
    item = await anext(stream)
    await stream.aclose()  # type: ignore[attr-defined]

    assert item.startswith("event: security_event\n")
    assert '"request_id": "req-1"' in item

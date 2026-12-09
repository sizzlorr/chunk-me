"""Unit tests for the multiplexed asyncio.TaskGroup SSE demo endpoint."""

import json

from httpx import AsyncClient

from chunk_me.core.config import Settings
from chunk_me.core.security import create_access_token


def _parse_sse_frames(raw_body: str) -> list[tuple[str, dict[str, object]]]:
    frames: list[tuple[str, dict[str, object]]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line.removeprefix("event: ").strip()
            elif line.startswith("data: "):
                data_line = line.removeprefix("data: ").strip()
        if event_name and data_line:
            frames.append((event_name, json.loads(data_line)))
    return frames


async def test_sse_demo_requires_auth(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/sse/demo")
    assert response.status_code == 401


async def test_sse_demo_streams_interleaved_chunks_and_done(
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    token, claims = create_access_token(test_settings, role="demo")
    response = await async_client.get(
        "/api/v1/sse/demo?chunks=3&delay_ms=0",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    frames = _parse_sse_frames(response.text)
    side_a = [payload for event, payload in frames if event == "stream_a_chunk"]
    side_b = [payload for event, payload in frames if event == "stream_b_chunk"]
    done_events = [payload for event, payload in frames if event == "done"]

    assert len(side_a) == 3
    assert len(side_b) == 3
    assert len(done_events) == 1
    assert done_events[0]["session_id"] == claims.session_id
    assert frames[-1][0] == "done"


async def test_sse_demo_isolates_error_to_failing_side(
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    token, _ = create_access_token(test_settings, role="demo")
    response = await async_client.get(
        "/api/v1/sse/demo?chunks=4&delay_ms=0&fail_side=a",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    frames = _parse_sse_frames(response.text)

    errors = [payload for event, payload in frames if event == "error"]
    side_b = [payload for event, payload in frames if event == "stream_b_chunk"]
    done_events = [payload for event, payload in frames if event == "done"]

    assert len(errors) == 1
    assert errors[0]["side"] == "a"
    assert len(side_b) == 4
    assert len(done_events) == 1

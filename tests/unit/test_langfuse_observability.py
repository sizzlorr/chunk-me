"""Unit tests for Langfuse observability client degradation, URLs, and span attributes."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

import chunk_me.observability.langfuse_client as langfuse_client_mod
from chunk_me.core.config import Settings
from chunk_me.observability import (
    ObservabilityClient,
    SpanHandle,
    TraceHandle,
    build_langfuse_trace_url,
)


def test_observability_client_degrades_safely_without_langfuse_keys() -> None:
    """ObservabilityClient returns no-op handles when Langfuse keys are unset."""
    settings = Settings(
        app_env="test",
        langfuse_public_key=None,
        langfuse_secret_key=None,
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    client = ObservabilityClient.from_settings(settings)
    assert client.enabled is False

    trace = client.start_trace(name="arena_run", session_id="s1", tags=["test"])
    assert isinstance(trace, TraceHandle)
    assert trace.trace_id is None

    span = trace.start_span("retrieval", metadata={"top_k": 5})
    assert isinstance(span, SpanHandle)
    assert span.observation_id is None
    span.update(output={"ok": True})
    span.end()

    gen = trace.start_generation("generation_a", model="gemini-3.5-flash-lite")
    gen.update(output="ok", usage_details={"input": 10, "output": 5}, cost_details={"total": 0.0})
    gen.end()

    trace.score(name="faithfulness_a", value=0.9)
    trace.update(output={"winner": "a"})
    trace.end()
    client.flush()
    client.shutdown()
    assert client.get_trace_url("trace-123") is None


async def test_build_langfuse_trace_url_and_active_client_url() -> None:
    """build_langfuse_trace_url requires project_id and resolve_trace_url caches SDK lookup."""
    assert (
        build_langfuse_trace_url(
            "abc-123",
            host="https://cloud.langfuse.com/",
            project_id="proj-9",
        )
        == "https://cloud.langfuse.com/project/proj-9/traces/abc-123"
    )
    assert build_langfuse_trace_url("abc-123", host="https://langfuse.internal") is None
    assert (
        build_langfuse_trace_url("abc-123", host="https://cloud.langfuse.com", project_id="  ")
        is None
    )
    assert (
        build_langfuse_trace_url(None, host="https://cloud.langfuse.com", project_id="p1") is None
    )
    assert (
        build_langfuse_trace_url("   ", host="https://cloud.langfuse.com", project_id="p1") is None
    )

    active = ObservabilityClient(
        client=SimpleNamespace(),  # type: ignore[arg-type]
        host="https://cloud.langfuse.com/",
        project_id="proj-42",
    )
    assert (
        active.get_trace_url("tr-77") == "https://cloud.langfuse.com/project/proj-42/traces/tr-77"
    )
    assert active.get_trace_url(None) is None

    calls = 0

    class _SdkStub:
        def get_trace_url(self, *, trace_id: str | None = None) -> str:
            nonlocal calls
            calls += 1
            return f"https://cloud.langfuse.com/project/proj-auto/traces/{trace_id}"

    auto_client = ObservabilityClient(
        client=_SdkStub(),  # type: ignore[arg-type]
        host="https://cloud.langfuse.com/",
        project_id=None,
    )
    assert auto_client.get_trace_url("tr-1") is None
    assert (
        await auto_client.resolve_trace_url("tr-1")
        == "https://cloud.langfuse.com/project/proj-auto/traces/tr-1"
    )
    assert (
        await auto_client.resolve_trace_url("tr-2")
        == "https://cloud.langfuse.com/project/proj-auto/traces/tr-2"
    )
    assert calls == 1


def test_span_handle_forwards_completion_start_time_and_otel_service_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SpanHandle forwards completion_start_time/model and from_settings sets service.name."""
    update_calls: list[dict[str, Any]] = []

    class _FakeObservation:
        id = "obs-1"

        def update(self, **kwargs: Any) -> None:
            update_calls.append(kwargs)

        def end(self) -> None:
            return None

    handle = SpanHandle(_FakeObservation())  # type: ignore[arg-type]
    ts = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)
    handle.update(
        output="hi",
        model="gemini-3.5-flash-lite",
        completion_start_time=ts,
        usage_details={"input": 10, "output": 2, "total": 12},
        cost_details={"total": 0.0001},
    )
    assert len(update_calls) == 1
    assert update_calls[0]["completion_start_time"] == ts
    assert update_calls[0]["model"] == "gemini-3.5-flash-lite"

    captured_langfuse_kwargs: list[dict[str, Any]] = []

    class _FakeLangfuse:
        def __init__(self, **kwargs: Any) -> None:
            captured_langfuse_kwargs.append(kwargs)

    monkeypatch.setattr(langfuse_client_mod, "Langfuse", _FakeLangfuse)

    monkeypatch.delenv("OTEL_SERVICE_NAME", raising=False)
    default_settings = Settings(
        app_env="test",
        app_version="0.1.0",
        langfuse_public_key="pk-test",
        langfuse_secret_key=SecretStr("sk-test"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    client = ObservabilityClient.from_settings(default_settings)
    assert client.enabled is True
    assert len(captured_langfuse_kwargs) == 1
    tp = captured_langfuse_kwargs[0]["tracer_provider"]
    assert tp.resource.attributes["service.name"] == "chunk-me-api"
    assert tp.resource.attributes["langfuse.environment"] == "test"
    assert tp.resource.attributes["langfuse.release"] == "0.1.0"

    custom_settings = Settings(
        app_env="production",
        debug=False,
        app_version="0.2.0",
        database_url=SecretStr(
            "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
        ),
        redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
        langfuse_public_key="pk-test",
        langfuse_secret_key=SecretStr("sk-test"),
        otel_service_name="custom-chunkme-svc",
        gemini_api_key=SecretStr("gem-key"),
        demo_passcode=SecretStr("demo-passcode-long"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    ObservabilityClient.from_settings(custom_settings)
    assert (
        captured_langfuse_kwargs[1]["tracer_provider"].resource.attributes["service.name"]
        == "custom-chunkme-svc"
    )

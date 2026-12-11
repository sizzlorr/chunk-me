"""Typed Langfuse v5 OpenTelemetry adapter with graceful no-op fallback."""

from contextlib import nullcontext
from typing import Any, Literal

from langfuse import Langfuse, propagate_attributes
from langfuse._client.span import LangfuseObservationWrapper

from chunk_me.core.config import Settings
from chunk_me.core.logging import get_logger

_logger = get_logger(__name__)


def _stringify_metadata(metadata: dict[str, Any] | None) -> dict[str, str] | None:
    """Convert arbitrary metadata dicts to bounded string values for OTel attributes."""
    if not metadata:
        return None
    return {str(key): str(val)[:200] for key, val in metadata.items() if val is not None}


class SpanHandle:
    """Wrapper around a Langfuse span/generation that degrades safely in no-op mode."""

    def __init__(self, observation: LangfuseObservationWrapper | None = None) -> None:
        self._observation = observation

    @property
    def observation_id(self) -> str | None:
        """Return the underlying Langfuse observation ID, or ``None`` when disabled."""
        return self._observation.id if self._observation is not None else None

    def update(
        self,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        usage_details: dict[str, int] | None = None,
        cost_details: dict[str, float] | None = None,
        level: Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"] | None = None,
        status_message: str | None = None,
    ) -> None:
        """Update span attributes defensively without raising on exporter errors."""
        if self._observation is None:
            return
        try:
            self._observation.update(
                output=output,
                metadata=metadata,
                usage_details=usage_details,
                cost_details=cost_details,
                level=level,
                status_message=status_message,
            )
        except Exception as exc:
            _logger.debug("langfuse_span_update_failed", error=str(exc))

    def end(self) -> None:
        """Close the observation defensively."""
        if self._observation is None:
            return
        try:
            self._observation.end()
        except Exception as exc:
            _logger.debug("langfuse_span_end_failed", error=str(exc))


class TraceHandle:
    """Wrapper around a root trace observation supporting concurrent child spans and scores."""

    def __init__(
        self,
        client: Langfuse | None = None,
        root_span: LangfuseObservationWrapper | None = None,
        *,
        trace_id: str | None = None,
    ) -> None:
        self._client = client
        self._root_span = root_span
        self._trace_id = trace_id or (root_span.trace_id if root_span is not None else None)

    @property
    def trace_id(self) -> str | None:
        """Return the Langfuse trace ID associated with this handle, if active."""
        return self._trace_id

    def start_span(
        self,
        name: str,
        *,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanHandle:
        """Start a child ``span`` attached to this trace."""
        if self._root_span is None:
            return SpanHandle(None)
        try:
            child = self._root_span.start_observation(
                name=name,
                as_type="span",
                input=input_data,
                metadata=metadata,
            )
            return SpanHandle(child)
        except Exception as exc:
            _logger.debug("langfuse_start_span_failed", name=name, error=str(exc))
            return SpanHandle(None)

    def start_generation(
        self,
        name: str,
        *,
        model: str,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanHandle:
        """Start a child ``generation`` observation attached to this trace."""
        if self._root_span is None:
            return SpanHandle(None)
        try:
            child = self._root_span.start_observation(
                name=name,
                as_type="generation",
                model=model,
                input=input_data,
                metadata=metadata,
            )
            return SpanHandle(child)
        except Exception as exc:
            _logger.debug("langfuse_start_generation_failed", name=name, error=str(exc))
            return SpanHandle(None)

    def score(
        self,
        *,
        name: str,
        value: float | str,
        data_type: Literal["NUMERIC", "CATEGORICAL"] = "NUMERIC",
        comment: str | None = None,
    ) -> None:
        """Attach a numeric or categorical evaluation score to this trace."""
        if self._client is None or not self._trace_id:
            return
        try:
            if isinstance(value, str):
                self._client.create_score(
                    name=name,
                    value=value,
                    trace_id=self._trace_id,
                    data_type="CATEGORICAL" if data_type == "CATEGORICAL" else "TEXT",
                    comment=comment,
                )
            else:
                self._client.create_score(
                    name=name,
                    value=float(value),
                    trace_id=self._trace_id,
                    data_type="NUMERIC",
                    comment=comment,
                )
        except Exception as exc:
            _logger.debug("langfuse_score_failed", name=name, error=str(exc))

    def update(
        self,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        level: Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"] | None = None,
        status_message: str | None = None,
    ) -> None:
        """Update the root trace observation defensively."""
        if self._root_span is None:
            return
        try:
            self._root_span.update(
                output=output,
                metadata=metadata,
                level=level,
                status_message=status_message,
            )
        except Exception as exc:
            _logger.debug("langfuse_trace_update_failed", error=str(exc))

    def end(self) -> None:
        """Close the root trace observation defensively."""
        if self._root_span is None:
            return
        try:
            self._root_span.end()
        except Exception as exc:
            _logger.debug("langfuse_trace_end_failed", error=str(exc))


class ObservabilityClient:
    """Langfuse client facade providing graceful no-op tracing when keys are unset."""

    def __init__(self, client: Langfuse | None = None) -> None:
        self._client = client

    @classmethod
    def noop(cls) -> "ObservabilityClient":
        """Create an inactive no-op client for tests and offline runs."""
        return cls(client=None)

    @classmethod
    def from_settings(cls, settings: Settings) -> "ObservabilityClient":
        """Initialize Langfuse when both keys are configured, else return a no-op facade."""
        public_key = (settings.langfuse_public_key or "").strip()
        secret_key = (
            settings.langfuse_secret_key.get_secret_value().strip()
            if settings.langfuse_secret_key is not None
            else ""
        )
        if not public_key or not secret_key:
            _logger.info("langfuse_disabled", reason="keys_not_configured")
            return cls.noop()

        try:
            client = Langfuse(
                public_key=public_key,
                secret_key=secret_key,
                host=settings.langfuse_host,
                environment=settings.app_env,
                release=settings.app_version,
            )
            _logger.info("langfuse_enabled", host=settings.langfuse_host)
            return cls(client=client)
        except Exception as exc:
            _logger.warning("langfuse_init_failed_falling_back_to_noop", error=str(exc))
            return cls.noop()

    @property
    def enabled(self) -> bool:
        """Return whether an active Langfuse client is configured."""
        return self._client is not None

    def start_trace(
        self,
        *,
        name: str,
        session_id: str | None = None,
        user_id: str | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        input_data: Any = None,
    ) -> TraceHandle:
        """Open a root trace observation with propagated session and tag attributes."""
        if self._client is None:
            return TraceHandle(None, None)

        str_meta = _stringify_metadata(metadata)
        attr_ctx = (
            propagate_attributes(
                session_id=session_id,
                user_id=user_id,
                tags=tags,
                trace_name=name,
                metadata=str_meta,
            )
            if any(v is not None for v in (session_id, user_id, tags, str_meta))
            else nullcontext()
        )
        try:
            with attr_ctx:
                root_span = self._client.start_observation(
                    name=name,
                    as_type="span",
                    input=input_data,
                    metadata=metadata,
                )
            return TraceHandle(self._client, root_span)
        except Exception as exc:
            _logger.warning("langfuse_start_trace_failed", name=name, error=str(exc))
            return TraceHandle(None, None)

    def flush(self) -> None:
        """Flush buffered Langfuse spans and scores synchronously."""
        if self._client is None:
            return
        try:
            self._client.flush()
        except Exception as exc:
            _logger.debug("langfuse_flush_failed", error=str(exc))

    def shutdown(self) -> None:
        """Flush and cleanly shut down the Langfuse background exporter."""
        if self._client is None:
            return
        try:
            self._client.flush()
            self._client.shutdown()
        except Exception as exc:
            _logger.debug("langfuse_shutdown_failed", error=str(exc))

"""OpenRouter streaming LLM provider backed by ``openai.AsyncOpenAI``."""

import asyncio
import json
import re
from collections.abc import AsyncIterator

import openai
from pydantic import BaseModel
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from chunk_me.core.config import Settings
from chunk_me.services.llm.base import (
    LLMProviderError,
    LLMResult,
    LLMStreamEvent,
    MissingLLMApiKeyError,
)
from chunk_me.services.llm.catalog import get_model_spec

_TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})
_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _strip_json_fences(raw: str) -> str:
    return _JSON_FENCE_RE.sub("", raw.strip()).strip()


def _resolve_temperature(model_id: str, temperature: float) -> float | openai.Omit:
    spec = get_model_spec(model_id)
    if spec is not None and not spec.supports_temperature:
        return openai.omit
    return temperature


def _is_retryable_error(exc: BaseException) -> bool:
    if isinstance(
        exc,
        (
            TimeoutError,
            ConnectionError,
            OSError,
            openai.APIConnectionError,
            openai.APITimeoutError,
            openai.RateLimitError,
            openai.InternalServerError,
        ),
    ):
        return True
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code in _TRANSIENT_HTTP_CODES
    return False


class OpenRouterProvider:
    """Async OpenRouter chat-completions streaming provider with usage reporting."""

    def __init__(
        self,
        settings: Settings,
        *,
        openai_client: openai.AsyncOpenAI | None = None,
        max_retries: int = 3,
    ) -> None:
        self._api_key = (
            settings.openrouter_api_key.get_secret_value()
            if settings.openrouter_api_key is not None
            else None
        )
        self._base_url = settings.openrouter_base_url
        self._site_url = settings.openrouter_site_url
        self._app_name = settings.openrouter_app_name
        self._timeout_seconds = settings.llm_timeout_seconds
        self._stream_timeout_seconds = settings.arena_stream_timeout_seconds
        self._client = openai_client
        self._owns_client = openai_client is None
        self._max_retries = max_retries

    def _get_client(self) -> openai.AsyncOpenAI:
        if self._client is not None:
            return self._client
        if not self._api_key or not self._api_key.strip():
            raise MissingLLMApiKeyError(
                "OPENROUTER_API_KEY is required for OpenRouter model requests."
            )
        self._client = openai.AsyncOpenAI(
            api_key=self._api_key,
            base_url=self._base_url,
            default_headers={
                "HTTP-Referer": self._site_url,
                "X-Title": self._app_name,
            },
        )
        return self._client

    async def aclose(self) -> None:
        """Close the underlying AsyncOpenAI HTTP client if owned by this provider."""
        if self._owns_client and self._client is not None:
            await self._client.close()
            self._client = None

    async def generate_structured[T: BaseModel](
        self,
        *,
        prompt: str,
        system_prompt: str,
        response_model: type[T],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        """Generate structured JSON validated into ``response_model`` via OpenRouter."""
        target_model = model or "openai/gpt-4o-mini"
        client = self._get_client()
        schema_json = json.dumps(response_model.model_json_schema())
        augmented_system = (
            f"{system_prompt}\n\n"
            f"Respond ONLY with valid JSON conforming to this JSON Schema:\n{schema_json}"
        )

        try:
            async with asyncio.timeout(self._timeout_seconds):
                completion = None
                async for attempt in AsyncRetrying(
                    retry=retry_if_exception(_is_retryable_error),
                    stop=stop_after_attempt(self._max_retries),
                    wait=wait_exponential_jitter(initial=0.5, max=4.0),
                    reraise=True,
                ):
                    with attempt:
                        completion = await client.chat.completions.create(
                            model=target_model,
                            messages=[
                                {"role": "system", "content": augmented_system},
                                {"role": "user", "content": prompt},
                            ],
                            temperature=_resolve_temperature(target_model, temperature),
                            response_format={"type": "json_object"},
                        )
        except MissingLLMApiKeyError:
            raise
        except Exception as exc:
            raise LLMProviderError(f"OpenRouter structured generation failed: {exc}") from exc

        assert completion is not None
        raw_content = (completion.choices[0].message.content or "") if completion.choices else ""
        if not raw_content.strip():
            raise LLMProviderError("OpenRouter returned empty structured output.")

        try:
            parsed = response_model.model_validate_json(_strip_json_fences(raw_content))
        except Exception as exc:
            raise LLMProviderError(f"OpenRouter structured JSON validation failed: {exc}") from exc

        usage = completion.usage
        input_tokens = int(usage.prompt_tokens or 0) if usage is not None else 0
        output_tokens = int(usage.completion_tokens or 0) if usage is not None else 0
        return LLMResult(
            parsed=parsed,
            raw_text=raw_content,
            model=target_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def stream(
        self,
        *,
        prompt: str,
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> AsyncIterator[LLMStreamEvent]:
        """Stream text deltas and token usage from OpenRouter chat completions."""
        client = self._get_client()
        input_tokens = 0
        output_tokens = 0
        finish_reason: str | None = None

        try:
            async with asyncio.timeout(self._stream_timeout_seconds):
                completion_stream: openai.AsyncStream[openai.types.chat.ChatCompletionChunk] | None
                completion_stream = None
                async for attempt in AsyncRetrying(
                    retry=retry_if_exception(_is_retryable_error),
                    stop=stop_after_attempt(self._max_retries),
                    wait=wait_exponential_jitter(initial=0.5, max=4.0),
                    reraise=True,
                ):
                    with attempt:
                        completion_stream = await client.chat.completions.create(
                            model=model,
                            messages=[
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": prompt},
                            ],
                            temperature=_resolve_temperature(model, temperature),
                            max_tokens=max_tokens,
                            stream=True,
                            stream_options={"include_usage": True},
                        )

                assert completion_stream is not None
                async for chunk in completion_stream:
                    if chunk.usage is not None:
                        input_tokens = int(chunk.usage.prompt_tokens or 0)
                        output_tokens = int(chunk.usage.completion_tokens or 0)
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    if choice.finish_reason is not None:
                        finish_reason = str(choice.finish_reason)
                    delta = choice.delta.content or ""
                    if delta:
                        yield LLMStreamEvent(delta=delta)
        except MissingLLMApiKeyError:
            raise
        except Exception as exc:
            raise LLMProviderError(f"OpenRouter streaming failed: {exc}") from exc

        yield LLMStreamEvent(
            is_final=True,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            finish_reason=finish_reason,
        )

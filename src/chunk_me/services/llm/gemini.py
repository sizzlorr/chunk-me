"""Google Gemini LLM provider supporting Pydantic structured outputs and streaming."""

import asyncio
from collections.abc import AsyncIterator

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, ValidationError
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from chunk_me.core.config import Settings
from chunk_me.services.llm.base import (
    LLMProviderError,
    LLMResult,
    LLMStreamEvent,
    MissingLLMApiKeyError,
    VisionResult,
)

_TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})


def _is_retryable_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError, OSError, genai_errors.ServerError)):
        return True
    if isinstance(exc, genai_errors.APIError):
        return exc.code in _TRANSIENT_HTTP_CODES
    return False


def _extract_chunk_text(chunk: genai_types.GenerateContentResponse) -> str:
    if not chunk.candidates:
        return ""
    content = chunk.candidates[0].content
    if content is None or not content.parts:
        return ""
    return "".join(
        part.text for part in content.parts if part.text and not getattr(part, "thought", False)
    )


class GeminiProvider:
    """Async Gemini client using ``google-genai`` with structured output and streaming."""

    def __init__(
        self,
        settings: Settings,
        *,
        genai_client: genai.Client | None = None,
        default_model: str | None = None,
        max_retries: int = 3,
    ) -> None:
        self._api_key = (
            settings.gemini_api_key.get_secret_value()
            if settings.gemini_api_key is not None
            else None
        )
        self._genai_client = genai_client
        self._default_model = default_model or settings.profiler_model
        self._timeout_seconds = settings.llm_timeout_seconds
        self._stream_timeout_seconds = settings.arena_stream_timeout_seconds
        self._max_retries = max_retries

    def _get_client(self) -> genai.Client:
        if self._genai_client is not None:
            return self._genai_client
        if not self._api_key:
            raise MissingLLMApiKeyError("GEMINI_API_KEY is required for Gemini LLM requests.")
        self._genai_client = genai.Client(api_key=self._api_key)
        return self._genai_client

    async def generate_structured[T: BaseModel](
        self,
        *,
        prompt: str,
        system_prompt: str,
        response_model: type[T],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        """Generate structured JSON validated into ``response_model`` via Gemini."""
        target_model = model or self._default_model
        client = self._get_client()
        config = genai_types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            response_mime_type="application/json",
            response_schema=response_model,
        )

        try:
            async for attempt in AsyncRetrying(
                retry=retry_if_exception(_is_retryable_error),
                stop=stop_after_attempt(self._max_retries),
                wait=wait_exponential_jitter(initial=0.5, max=6.0),
                reraise=True,
            ):
                with attempt:
                    async with asyncio.timeout(self._timeout_seconds):
                        response = await client.aio.models.generate_content(
                            model=target_model,
                            contents=prompt,
                            config=config,
                        )
        except MissingLLMApiKeyError:
            raise
        except Exception as exc:
            raise LLMProviderError(f"Gemini structured generation failed: {exc}") from exc

        raw_text = response.text or ""
        parsed = response.parsed
        if isinstance(parsed, response_model):
            validated = parsed
        elif raw_text:
            try:
                validated = response_model.model_validate_json(raw_text)
            except ValidationError as exc:
                raise LLMProviderError(
                    f"Gemini structured output failed schema validation: {exc}"
                ) from exc
        else:
            raise LLMProviderError("Gemini returned an empty structured response.")

        usage = response.usage_metadata
        input_tokens = int(usage.prompt_token_count or 0) if usage is not None else 0
        output_tokens = int(usage.candidates_token_count or 0) if usage is not None else 0

        return LLMResult(
            parsed=validated,
            raw_text=raw_text,
            model=target_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def generate_from_image(
        self,
        *,
        image_bytes: bytes,
        media_type: str,
        prompt: str,
        system_prompt: str,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        timeout_seconds: float | None = None,
    ) -> VisionResult:
        """Describe an image via Gemini multimodal ``Part.from_bytes``."""
        target_model = model or self._default_model
        attempt_timeout = timeout_seconds if timeout_seconds is not None else self._timeout_seconds
        client = self._get_client()
        config = genai_types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            max_output_tokens=max_tokens,
        )
        image_part = genai_types.Part.from_bytes(data=image_bytes, mime_type=media_type)
        try:
            async for attempt in AsyncRetrying(
                retry=retry_if_exception(_is_retryable_error),
                stop=stop_after_attempt(self._max_retries),
                wait=wait_exponential_jitter(initial=0.5, max=6.0),
                reraise=True,
            ):
                with attempt:
                    async with asyncio.timeout(attempt_timeout):
                        response = await client.aio.models.generate_content(
                            model=target_model,
                            contents=[image_part, prompt],
                            config=config,
                        )
        except MissingLLMApiKeyError:
            raise
        except Exception as exc:
            raise LLMProviderError(f"Gemini vision generation failed: {exc}") from exc

        text = (response.text or "").strip()
        if not text:
            raise LLMProviderError("Gemini returned an empty vision description.")
        usage = response.usage_metadata
        input_tokens = int(usage.prompt_token_count or 0) if usage is not None else 0
        output_tokens = int(usage.candidates_token_count or 0) if usage is not None else 0
        return VisionResult(
            text=text,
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
        """Stream text deltas and token usage from Gemini ``generate_content_stream``."""
        client = self._get_client()
        config = genai_types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            max_output_tokens=max_tokens,
        )

        input_tokens = 0
        output_tokens = 0
        finish_reason: str | None = None

        try:
            async with asyncio.timeout(self._stream_timeout_seconds):
                response_stream: AsyncIterator[genai_types.GenerateContentResponse] | None = None
                async for attempt in AsyncRetrying(
                    retry=retry_if_exception(_is_retryable_error),
                    stop=stop_after_attempt(self._max_retries),
                    wait=wait_exponential_jitter(initial=0.5, max=4.0),
                    reraise=True,
                ):
                    with attempt:
                        response_stream = await client.aio.models.generate_content_stream(
                            model=model,
                            contents=prompt,
                            config=config,
                        )

                assert response_stream is not None
                async for chunk in response_stream:
                    usage = chunk.usage_metadata
                    if usage is not None:
                        if usage.prompt_token_count is not None:
                            input_tokens = int(usage.prompt_token_count)
                        if usage.candidates_token_count is not None:
                            output_tokens = int(usage.candidates_token_count)
                    if chunk.candidates and chunk.candidates[0].finish_reason is not None:
                        finish_reason = str(chunk.candidates[0].finish_reason)

                    delta = _extract_chunk_text(chunk)
                    if delta:
                        yield LLMStreamEvent(delta=delta)
        except MissingLLMApiKeyError:
            raise
        except Exception as exc:
            raise LLMProviderError(f"Gemini streaming failed: {exc}") from exc

        yield LLMStreamEvent(
            is_final=True,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            finish_reason=finish_reason,
        )

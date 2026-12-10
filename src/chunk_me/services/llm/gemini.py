"""Google Gemini LLM provider supporting Pydantic structured outputs."""

import asyncio

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, ValidationError
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from chunk_me.core.config import Settings
from chunk_me.services.llm.base import LLMProviderError, LLMResult, MissingLLMApiKeyError

_TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})


def _is_retryable_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError, OSError, genai_errors.ServerError)):
        return True
    if isinstance(exc, genai_errors.APIError):
        return exc.code in _TRANSIENT_HTTP_CODES
    return False


class GeminiProvider:
    """Async Gemini client using ``google-genai`` with structured output and retries."""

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

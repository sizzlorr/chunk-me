"""OpenRouter streaming LLM provider backed by ``openai.AsyncOpenAI``."""

import asyncio
import base64
import json
import re
from collections.abc import AsyncIterator
from typing import Any

import openai
from openai.types.chat import ChatCompletionMessageParam
from openai.types.shared_params import ResponseFormatJSONSchema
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
from chunk_me.services.llm.catalog import get_model_spec

_TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})
_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _strip_json_fences(raw: str) -> str:
    return _JSON_FENCE_RE.sub("", raw.strip()).strip()


def _extract_json_payload(raw: str) -> str:
    stripped = _strip_json_fences(raw)
    if stripped.startswith("{") or stripped.startswith("["):
        return stripped
    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1]
    return stripped


def _normalize_strict_schema(node: Any) -> Any:
    """Recursively normalize a JSON Schema for OpenAI/OpenRouter strict ``json_schema`` mode."""
    if isinstance(node, list):
        return [_normalize_strict_schema(item) for item in node]
    if not isinstance(node, dict):
        return node

    result: dict[str, Any] = dict(node)
    if "$ref" in result:
        result.pop("default", None)

    props = result.get("properties")
    if isinstance(props, dict):
        result["properties"] = {key: _normalize_strict_schema(val) for key, val in props.items()}
        result["additionalProperties"] = False
        result["required"] = list(result["properties"].keys())
    elif result.get("type") == "object":
        result["additionalProperties"] = False

    for dict_key in ("$defs", "definitions"):
        sub_defs = result.get(dict_key)
        if isinstance(sub_defs, dict):
            result[dict_key] = {key: _normalize_strict_schema(val) for key, val in sub_defs.items()}

    if isinstance(result.get("additionalProperties"), dict):
        result["additionalProperties"] = _normalize_strict_schema(result["additionalProperties"])
    if "items" in result:
        result["items"] = _normalize_strict_schema(result["items"])
    for list_key in ("prefixItems", "anyOf", "oneOf", "allOf"):
        seq = result.get(list_key)
        if isinstance(seq, list):
            result[list_key] = [_normalize_strict_schema(item) for item in seq]

    return result


def _build_json_schema_response_format(response_model: type[BaseModel]) -> ResponseFormatJSONSchema:
    name = re.sub(r"[^a-zA-Z0-9_-]", "_", response_model.__name__)[:64] or "Response"
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name,
            "strict": True,
            "schema": _normalize_strict_schema(response_model.model_json_schema()),
        },
    }


def _resolve_temperature(model_id: str, temperature: float) -> float | openai.Omit:
    spec = get_model_spec(model_id)
    if spec is not None and not spec.supports_temperature:
        return openai.omit
    return temperature


def _build_extra_body(
    model_id: str,
    *,
    ignore_providers: list[str] | None = None,
) -> dict[str, Any] | None:
    body: dict[str, Any] = {}
    spec = get_model_spec(model_id)
    if spec is not None and spec.openrouter_reasoning:
        body["reasoning"] = dict(spec.openrouter_reasoning)
    if ignore_providers:
        body["provider"] = {"ignore": ignore_providers}
    return body or None


def _extract_openrouter_error_parts(
    exc: openai.APIStatusError,
) -> tuple[str | None, str | None, str | None]:
    body = exc.body
    if not isinstance(body, dict):
        return None, None, None
    nested_err = body.get("error")
    err = nested_err if isinstance(nested_err, dict) else body
    message = str(err["message"]).strip() if err.get("message") else None
    meta = err.get("metadata")
    if not isinstance(meta, dict):
        return message, None, None
    provider_name = str(meta["provider_name"]).strip() if meta.get("provider_name") else None
    raw = str(meta["raw"]).strip() if meta.get("raw") else None
    return message, provider_name, raw


def _format_openrouter_error(exc: Exception) -> str:
    """Include upstream OpenRouter provider metadata when available on APIStatusError."""
    if isinstance(exc, openai.APIStatusError):
        message, provider_name, raw = _extract_openrouter_error_parts(exc)
        if message or provider_name or raw:
            prefix = f"HTTP {exc.status_code}"
            if provider_name:
                prefix = f"{prefix} ({provider_name})"
            detail = message or str(exc)
            if raw and raw not in detail:
                return f"{prefix}: {detail} — {raw}"
            return f"{prefix}: {detail}"
    return str(exc)


def _is_response_format_unsupported_error(exc: BaseException) -> bool:
    """Detect HTTP 400/404 or upstream provider 403 errors from ``response_format`` routing."""
    if not isinstance(exc, openai.APIStatusError):
        return False
    if exc.status_code in (400, 404):
        return True
    if exc.status_code == 403:
        _message, provider_name, _raw = _extract_openrouter_error_parts(exc)
        if provider_name or "provider returned error" in str(exc).lower():
            return True
    return False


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

    async def _request_structured_completion(
        self,
        client: openai.AsyncOpenAI,
        *,
        model: str,
        messages: list[ChatCompletionMessageParam],
        temperature: float,
        response_format: ResponseFormatJSONSchema | openai.Omit,
        ignore_providers: list[str] | None = None,
    ) -> openai.types.chat.ChatCompletion:
        completion: openai.types.chat.ChatCompletion | None = None
        async for attempt in AsyncRetrying(
            retry=retry_if_exception(_is_retryable_error),
            stop=stop_after_attempt(self._max_retries),
            wait=wait_exponential_jitter(initial=0.5, max=4.0),
            reraise=True,
        ):
            with attempt:
                completion = await client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=_resolve_temperature(model, temperature),
                    response_format=response_format,
                    extra_body=_build_extra_body(model, ignore_providers=ignore_providers),
                )
        assert completion is not None
        return completion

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
        target_model = model or "openai/gpt-4.1-mini"
        client = self._get_client()
        schema_json = json.dumps(response_model.model_json_schema())
        augmented_system = (
            f"{system_prompt}\n\n"
            f"Respond ONLY with valid JSON conforming to this JSON Schema:\n{schema_json}"
        )
        messages: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": augmented_system},
            {"role": "user", "content": prompt},
        ]
        active_response_format: ResponseFormatJSONSchema | openai.Omit = (
            _build_json_schema_response_format(response_model)
        )
        ignored_providers: list[str] = []
        total_input_tokens = 0
        total_output_tokens = 0
        max_validation_attempts = 2

        try:
            async with asyncio.timeout(self._timeout_seconds):
                for attempt_idx in range(max_validation_attempts):
                    try:
                        completion = await self._request_structured_completion(
                            client,
                            model=target_model,
                            messages=messages,
                            temperature=temperature,
                            response_format=active_response_format,
                            ignore_providers=ignored_providers or None,
                        )
                    except openai.APIStatusError as exc:
                        if (
                            active_response_format is openai.omit
                            or not _is_response_format_unsupported_error(exc)
                        ):
                            raise
                        _message, failed_provider, _raw = _extract_openrouter_error_parts(exc)
                        if failed_provider and failed_provider not in ignored_providers:
                            ignored_providers.append(failed_provider)
                        active_response_format = openai.omit
                        completion = await self._request_structured_completion(
                            client,
                            model=target_model,
                            messages=messages,
                            temperature=temperature,
                            response_format=openai.omit,
                            ignore_providers=ignored_providers or None,
                        )

                    usage = completion.usage
                    total_input_tokens += int(usage.prompt_tokens or 0) if usage is not None else 0
                    total_output_tokens += (
                        int(usage.completion_tokens or 0) if usage is not None else 0
                    )

                    raw_content = (
                        (completion.choices[0].message.content or "") if completion.choices else ""
                    )
                    if not raw_content.strip():
                        if attempt_idx == max_validation_attempts - 1:
                            raise LLMProviderError("OpenRouter returned empty structured output.")
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "Your previous response was empty. Return ONLY a single valid "
                                    "JSON object matching the exact JSON Schema."
                                ),
                            }
                        )
                        continue

                    try:
                        parsed = response_model.model_validate_json(
                            _extract_json_payload(raw_content)
                        )
                    except (ValidationError, ValueError) as exc:
                        if attempt_idx == max_validation_attempts - 1:
                            raise LLMProviderError(
                                f"OpenRouter structured JSON validation failed: {exc}"
                            ) from exc
                        messages.append({"role": "assistant", "content": raw_content})
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "Your previous JSON output failed schema validation:\n"
                                    f"{exc}\n\n"
                                    "Return ONLY a single valid JSON object matching the exact "
                                    "schema with all required top-level fields."
                                ),
                            }
                        )
                        continue

                    return LLMResult(
                        parsed=parsed,
                        raw_text=raw_content,
                        model=target_model,
                        input_tokens=total_input_tokens,
                        output_tokens=total_output_tokens,
                    )
        except (MissingLLMApiKeyError, LLMProviderError):
            raise
        except Exception as exc:
            raise LLMProviderError(
                f"OpenRouter structured generation failed: {_format_openrouter_error(exc)}"
            ) from exc

        raise LLMProviderError("OpenRouter structured generation failed without a result.")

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
        """Describe an image via OpenRouter base64 ``image_url`` data URI."""
        target_model = model or "openai/gpt-4.1-mini"
        attempt_timeout = timeout_seconds if timeout_seconds is not None else self._timeout_seconds
        client = self._get_client()
        encoded = base64.b64encode(image_bytes).decode("ascii")
        data_uri = f"data:{media_type};base64,{encoded}"
        messages: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            },
        ]
        try:
            completion: openai.types.chat.ChatCompletion | None = None
            async for attempt in AsyncRetrying(
                retry=retry_if_exception(_is_retryable_error),
                stop=stop_after_attempt(self._max_retries),
                wait=wait_exponential_jitter(initial=0.5, max=4.0),
                reraise=True,
            ):
                with attempt:
                    async with asyncio.timeout(attempt_timeout):
                        completion = await client.chat.completions.create(
                            model=target_model,
                            messages=messages,
                            temperature=_resolve_temperature(target_model, temperature),
                            max_tokens=max_tokens,
                            extra_body=_build_extra_body(target_model),
                        )
        except MissingLLMApiKeyError:
            raise
        except Exception as exc:
            raise LLMProviderError(
                f"OpenRouter vision generation failed: {_format_openrouter_error(exc)}"
            ) from exc

        assert completion is not None
        text = ((completion.choices[0].message.content or "") if completion.choices else "").strip()
        if not text:
            raise LLMProviderError("OpenRouter returned an empty vision description.")
        usage = completion.usage
        input_tokens = int(usage.prompt_tokens or 0) if usage is not None else 0
        output_tokens = int(usage.completion_tokens or 0) if usage is not None else 0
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
                            extra_body=_build_extra_body(model),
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
            raise LLMProviderError(
                f"OpenRouter streaming failed: {_format_openrouter_error(exc)}"
            ) from exc

        yield LLMStreamEvent(
            is_final=True,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            finish_reason=finish_reason,
        )

"""Unit tests for OpenRouterProvider streaming, structured JSON, fallbacks, and reasoning."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any, cast

import httpx
import openai
import pytest
from pydantic import BaseModel, SecretStr

from chunk_me.core.config import Settings
from chunk_me.services.evaluator import _SingleSideJudgeOutput
from chunk_me.services.llm.base import LLMProviderError, MissingLLMApiKeyError
from chunk_me.services.llm.openrouter import OpenRouterProvider


def _settings() -> Settings:
    return Settings(
        app_env="test",
        openrouter_api_key=SecretStr("or-test-key"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )


async def test_openrouter_provider_streams_deltas_and_final_usage_chunk() -> None:
    """OpenRouterProvider yields text deltas and extracts final usage when choices=[]."""
    no_key = OpenRouterProvider(Settings(app_env="test", openrouter_api_key=None))
    with pytest.raises(MissingLLMApiKeyError):
        async for _ in no_key.stream(
            prompt="hi",
            system_prompt="sys",
            model="openai/gpt-4.1-mini",
        ):
            pass

    async def _fake_stream() -> AsyncIterator[Any]:
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello "), finish_reason=None)],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="[1]."), finish_reason="stop")],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(prompt_tokens=42, completion_tokens=11),
        )

    class _FakeCompletions:
        async def create(self, **_kwargs: Any) -> AsyncIterator[Any]:
            return _fake_stream()

    fake_openai = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    provider = OpenRouterProvider(
        Settings(app_env="test", openrouter_api_key=SecretStr("sk-or-test")),
        openai_client=fake_openai,  # type: ignore[arg-type]
    )

    events = [
        ev
        async for ev in provider.stream(
            prompt="Explain",
            system_prompt="Cite",
            model="openai/gpt-4.1-mini",
        )
    ]
    assert [e.delta for e in events if e.delta] == ["Hello ", "[1]."]
    final = events[-1]
    assert final.is_final is True
    assert final.input_tokens == 42
    assert final.output_tokens == 11
    assert final.finish_reason == "stop"


async def test_openrouter_provider_generate_structured_parses_fenced_json() -> None:
    """OpenRouterProvider.generate_structured strips code fences and extracts usage."""

    class _SampleSchema(BaseModel):
        score: float
        notes: str

    class _FakeCompletions:
        async def create(self, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='```json\n{"score": 0.92, "notes": "Grounded"}\n```'
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=120, completion_tokens=18),
            )

    fake_openai = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    provider = OpenRouterProvider(_settings(), openai_client=fake_openai)  # type: ignore[arg-type]

    res = await provider.generate_structured(
        prompt="Grade response",
        system_prompt="Return JSON",
        response_model=_SampleSchema,
        model="openai/gpt-4.1-mini",
    )
    assert res.parsed.score == 0.92
    assert res.parsed.notes == "Grounded"
    assert res.input_tokens == 120
    assert res.output_tokens == 18


async def test_openrouter_omits_temperature_when_model_does_not_support_it() -> None:
    """OpenRouterProvider passes ``openai.omit`` for models with ``supports_temperature=False``."""

    class _SampleSchema(BaseModel):
        score: float

    captured_kwargs: list[dict[str, Any]] = []

    async def _empty_stream() -> Any:
        yield SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
            choices=[SimpleNamespace(finish_reason="stop", delta=SimpleNamespace(content="ok"))],
        )

    class _FakeCompletions:
        async def create(self, **kwargs: Any) -> Any:
            captured_kwargs.append(kwargs)
            if kwargs.get("stream"):
                return _empty_stream()
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"score": 0.9}'))],
                usage=SimpleNamespace(prompt_tokens=15, completion_tokens=4),
            )

    fake_openai = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    provider = OpenRouterProvider(_settings(), openai_client=fake_openai)  # type: ignore[arg-type]

    await provider.generate_structured(
        prompt="Grade",
        system_prompt="Return JSON",
        response_model=_SampleSchema,
        model="anthropic/claude-haiku-5.5",
        temperature=0.0,
    )
    events = [
        ev
        async for ev in provider.stream(
            prompt="Hi",
            system_prompt="Sys",
            model="anthropic/claude-haiku-5.5",
            temperature=0.2,
        )
    ]
    await provider.generate_structured(
        prompt="Grade",
        system_prompt="Return JSON",
        response_model=_SampleSchema,
        model="openai/gpt-4.1-mini",
        temperature=0.0,
    )

    assert len(captured_kwargs) == 3
    assert captured_kwargs[0]["temperature"] is openai.omit
    assert captured_kwargs[1]["temperature"] is openai.omit
    assert captured_kwargs[2]["temperature"] == 0.0
    assert events[-1].is_final is True


async def test_openrouter_generate_structured_retries_without_response_format_on_404_400() -> None:
    """OpenRouterProvider falls back to prompt-only JSON when response_format fails with 404/400."""

    class _JudgeSchema(BaseModel):
        score: float

    seen_calls: list[dict[str, Any]] = []

    class _Completions404ThenOk:
        async def create(self, **kwargs: Any) -> Any:
            seen_calls.append(kwargs)
            response_format = kwargs.get("response_format")
            if isinstance(response_format, dict) and response_format.get("type") == "json_schema":
                req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
                resp = httpx.Response(404, request=req)
                raise openai.APIStatusError(
                    "No endpoints found that can handle the requested parameters.",
                    response=cast(Any, resp),
                    body={"error": {"message": "No endpoints found"}},
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content='```json\n{"score": 0.88}\n```')
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=90, completion_tokens=12),
            )

    settings = _settings()
    provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_Completions404ThenOk())),
        ),
        max_retries=1,
    )
    res = await provider.generate_structured(
        prompt="Grade",
        system_prompt="Return JSON",
        response_model=_JudgeSchema,
        model="deepseek/deepseek-v4.1-flash",
    )
    assert res.parsed.score == 0.88
    assert len(seen_calls) == 2
    assert seen_calls[0]["response_format"]["type"] == "json_schema"
    assert seen_calls[0]["response_format"]["json_schema"]["strict"] is True
    assert (
        seen_calls[0]["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
    )
    assert seen_calls[1]["response_format"] is openai.omit

    # Auth / billing errors (401 / 402) must NOT trigger a parameterless retry.
    auth_calls = 0

    class _Completions401:
        async def create(self, **_kwargs: Any) -> Any:
            nonlocal auth_calls
            auth_calls += 1
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(401, request=req)
            raise openai.AuthenticationError("Invalid API key", response=cast(Any, resp), body=None)

    auth_provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_Completions401())),
        ),
        max_retries=1,
    )
    with pytest.raises(LLMProviderError, match=r"401|Invalid API key"):
        await auth_provider.generate_structured(
            prompt="Grade",
            system_prompt="Return JSON",
            response_model=_JudgeSchema,
            model="deepseek/deepseek-v4.1-flash",
        )
    assert auth_calls == 1

    # Upstream provider 403 ("Provider returned error") retries without response_format
    # and excludes the failing upstream provider.
    seen_403_calls: list[dict[str, Any]] = []

    class _CompletionsProvider403ThenOk:
        async def create(self, **kwargs: Any) -> Any:
            seen_403_calls.append(kwargs)
            response_format = kwargs.get("response_format")
            if isinstance(response_format, dict) and response_format.get("type") == "json_schema":
                req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
                resp = httpx.Response(403, request=req)
                raise openai.PermissionDeniedError(
                    "Error code: 403 - Provider returned error",
                    response=cast(Any, resp),
                    body={
                        "message": "Provider returned error",
                        "metadata": {"provider_name": "SiliconFlow", "raw": "Forbidden"},
                    },
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"score": 0.91}'))],
                usage=SimpleNamespace(prompt_tokens=80, completion_tokens=10),
            )

    provider_403 = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsProvider403ThenOk())),
        ),
        max_retries=1,
    )
    res_403 = await provider_403.generate_structured(
        prompt="Grade",
        system_prompt="Return JSON",
        response_model=_JudgeSchema,
        model="deepseek/deepseek-v4.1-flash",
    )
    assert res_403.parsed.score == 0.91
    assert len(seen_403_calls) == 2
    assert seen_403_calls[0]["extra_body"] == {"reasoning": {"effort": "none"}}
    assert seen_403_calls[1]["response_format"] is openai.omit
    assert seen_403_calls[1]["extra_body"] == {
        "reasoning": {"effort": "none"},
        "provider": {"ignore": ["SiliconFlow"]},
    }

    # Account-level 403 (no upstream provider metadata) must NOT retry, and surfaces detail
    acct_403_calls = 0

    class _CompletionsAccount403:
        async def create(self, **_kwargs: Any) -> Any:
            nonlocal acct_403_calls
            acct_403_calls += 1
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(403, request=req)
            raise openai.PermissionDeniedError(
                "Key limit exceeded",
                response=cast(Any, resp),
                body={
                    "message": "Key limit exceeded",
                    "metadata": {"provider_name": "", "raw": "Monthly spend cap hit"},
                },
            )

    acct_provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsAccount403())),
        ),
        max_retries=1,
    )
    with pytest.raises(LLMProviderError, match=r"HTTP 403: Key limit exceeded — Monthly spend cap"):
        await acct_provider.generate_structured(
            prompt="Grade",
            system_prompt="Return JSON",
            response_model=_JudgeSchema,
            model="deepseek/deepseek-v4.1-flash",
        )
    assert acct_403_calls == 1

    # Upstream provider metadata (provider_name + raw) is unpacked for both unwrapped and nested
    # OpenAI SDK error bodies when both attempts fail.
    class _CompletionsAlwaysProvider403:
        def __init__(self, *, nested: bool = False) -> None:
            self._nested = nested

        async def create(self, **_kwargs: Any) -> Any:
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(403, request=req)
            err_payload: dict[str, Any] = {
                "message": "Provider returned error",
                "metadata": {
                    "provider_name": "SiliconFlow",
                    "raw": "Account suspended on upstream",
                },
            }
            body: dict[str, Any] = {"error": err_payload} if self._nested else err_payload
            raise openai.PermissionDeniedError(
                "Provider returned error",
                response=cast(Any, resp),
                body=body,
            )

    for nested in (False, True):
        always_403 = OpenRouterProvider(
            settings,
            openai_client=cast(
                openai.AsyncOpenAI,
                SimpleNamespace(
                    chat=SimpleNamespace(completions=_CompletionsAlwaysProvider403(nested=nested))
                ),
            ),
            max_retries=1,
        )
        with pytest.raises(
            LLMProviderError,
            match=(
                r"HTTP 403 \(SiliconFlow\): Provider returned error — Account suspended on upstream"
            ),
        ):
            await always_403.generate_structured(
                prompt="Grade",
                system_prompt="Return JSON",
                response_model=_JudgeSchema,
                model="deepseek/deepseek-v4.1-flash",
            )


async def test_openrouter_generate_structured_repairs_validation_failure_and_sums_tokens() -> None:
    """OpenRouterProvider performs one validation-repair retry and aggregates token usage."""
    seen_calls: list[dict[str, Any]] = []

    class _CompletionsPartialThenComplete:
        async def create(self, **kwargs: Any) -> Any:
            seen_calls.append(kwargs)
            if len(seen_calls) == 1:
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content=(
                                    '{"abstention": "none", "unsupported_claims": [], '
                                    '"missing_details": [], '
                                    '"notes": "Complete answer, citation was not requested."}'
                                )
                            )
                        )
                    ],
                    usage=SimpleNamespace(prompt_tokens=110, completion_tokens=24),
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                '{"abstention": "none", "unsupported_claims": [], '
                                '"missing_details": [], '
                                '"notes": "Complete answer, citation was not requested.", '
                                '"faithfulness": 0.96, "answer_relevancy": 0.94, '
                                '"citation_accuracy": 1.0}'
                            )
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=145, completion_tokens=32),
            )

    settings = _settings()
    provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsPartialThenComplete())),
        ),
        max_retries=1,
    )
    res = await provider.generate_structured(
        prompt="Grade Side A",
        system_prompt="Return JSON",
        response_model=_SingleSideJudgeOutput,
        model="anthropic/claude-haiku-5.5",
    )

    assert len(seen_calls) == 2
    assert res.parsed.faithfulness == 0.96
    assert res.parsed.answer_relevancy == 0.94
    assert res.parsed.citation_accuracy == 1.0
    assert res.input_tokens == 255
    assert res.output_tokens == 56

    repair_messages = seen_calls[1]["messages"]
    assert len(repair_messages) == 4
    assert repair_messages[2]["role"] == "assistant"
    assert repair_messages[3]["role"] == "user"
    assert "faithfulness" in repair_messages[3]["content"]

    always_invalid_calls = 0

    class _CompletionsAlwaysInvalid:
        async def create(self, **_kwargs: Any) -> Any:
            nonlocal always_invalid_calls
            always_invalid_calls += 1
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='{"abstention": "none", "notes": "Still missing scores"}'
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=60, completion_tokens=12),
            )

    failing_provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsAlwaysInvalid())),
        ),
        max_retries=1,
    )
    with pytest.raises(LLMProviderError, match=r"^OpenRouter structured JSON validation failed:"):
        await failing_provider.generate_structured(
            prompt="Grade Side A",
            system_prompt="Return JSON",
            response_model=_SingleSideJudgeOutput,
            model="anthropic/claude-haiku-5.5",
        )
    assert always_invalid_calls == 2


async def test_openrouter_sends_per_model_reasoning_defaults() -> None:
    """OpenRouterProvider sends catalog reasoning controls in both structured and stream calls."""
    structured_extra_bodies: dict[str, Any] = {}
    stream_extra_bodies: dict[str, Any] = {}

    class _CompletionsCapture:
        async def create(self, **kwargs: Any) -> Any:
            model_id = kwargs["model"]
            if kwargs.get("stream"):
                stream_extra_bodies[model_id] = kwargs.get("extra_body")

                async def _empty_ok_stream() -> Any:
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content="OK"),
                                finish_reason="stop",
                            )
                        ],
                        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=2),
                    )

                return _empty_ok_stream()

            structured_extra_bodies[model_id] = kwargs.get("extra_body")
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                '{"abstention": "none", "unsupported_claims": [], '
                                '"missing_details": [], "notes": "OK", '
                                '"faithfulness": 1.0, "answer_relevancy": 1.0, '
                                '"citation_accuracy": 1.0}'
                            )
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=20, completion_tokens=15),
            )

    provider = OpenRouterProvider(
        _settings(),
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsCapture())),
        ),
        max_retries=1,
    )

    expected: dict[str, dict[str, Any] | None] = {
        "deepseek/deepseek-v4.1-flash": {"reasoning": {"effort": "none"}},
        "z-ai/glm-5.3-flash": {"reasoning": {"effort": "low"}},
        "qwen/qwen3.7-flash": {"reasoning": {"enabled": False}},
        "openai/gpt-5-mini": {"reasoning": {"effort": "minimal"}},
        "anthropic/claude-haiku-5.5": {"reasoning": {"effort": "none"}},
        "openai/gpt-4.1-mini": None,
        "deepseek/deepseek-v3.2": None,
    }

    for model_id, expected_extra in expected.items():
        await provider.generate_structured(
            prompt="Grade",
            system_prompt="Return JSON",
            response_model=_SingleSideJudgeOutput,
            model=model_id,
        )
        _ = [
            ev
            async for ev in provider.stream(
                prompt="Answer",
                system_prompt="System",
                model=model_id,
            )
        ]
        assert structured_extra_bodies[model_id] == expected_extra
        assert stream_extra_bodies[model_id] == expected_extra

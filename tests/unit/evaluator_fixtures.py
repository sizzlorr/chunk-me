"""Shared strictly typed fixtures and judge provider stub for evaluator unit tests."""

from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from chunk_me.schemas.retrieval import RetrievedChunk
from chunk_me.services.llm.base import LLMResult


def make_chunk(text: str, idx: int = 0) -> RetrievedChunk:
    """Build a minimal RetrievedChunk fixture for citation/evaluator tests."""
    cid = uuid4()
    return RetrievedChunk(
        chunk_id=cid,
        source_chunk_id=cid,
        chunk_level="standard",
        chunk_index=idx,
        content=text,
        token_count=12,
        page_number=1,
        section_path="Section",
        dense_score=0.9,
        sparse_score=0.4,
        rrf_score=0.032,
        rerank_score=0.95,
        raw_rank=idx + 1,
        final_rank=idx + 1,
    )


def judge_payload(**overrides: Any) -> dict[str, Any]:
    """Build a valid structured judge response dict with optional field overrides."""
    base: dict[str, Any] = {
        "abstention": "none",
        "unsupported_claims": [],
        "missing_details": [],
        "notes": "Grounded and complete.",
        "faithfulness": 1.0,
        "answer_relevancy": 1.0,
        "citation_accuracy": 1.0,
    }
    base.update(overrides)
    return base


class StubJudgeProvider:
    """Stub LLM provider returning scripted structured judge payloads or errors per side."""

    def __init__(
        self,
        *,
        payload: dict[str, Any] | None = None,
        payload_by_side: dict[str, dict[str, Any]] | None = None,
        error: Exception | None = None,
        error_by_side: dict[str, Exception] | None = None,
        input_tokens: int = 150,
        output_tokens: int = 60,
    ) -> None:
        self._payload = payload
        self._payload_by_side = payload_by_side or {}
        self._error = error
        self._error_by_side = error_by_side or {}
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self.calls: int = 0
        self.prompts: list[str] = []
        self.system_prompts: list[str] = []
        self.models: list[str] = []

    async def generate_structured[T: BaseModel](
        self,
        *,
        prompt: str,
        system_prompt: str,
        response_model: type[T],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        _ = temperature
        self.calls += 1
        self.prompts.append(prompt)
        self.system_prompts.append(system_prompt)
        self.models.append(model or "gemini-3.5-flash-lite")

        side = "b" if "(Side B" in prompt else "a"
        if side in self._error_by_side:
            raise self._error_by_side[side]
        if self._error is not None:
            raise self._error

        payload = self._payload_by_side.get(side, self._payload)
        assert payload is not None
        parsed = response_model.model_validate(payload)
        return LLMResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model=model or "gemini-3.5-flash-lite",
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
        )

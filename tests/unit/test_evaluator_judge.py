"""Unit tests for ArenaEvaluator judging, abstention handling, omissions, and usage tracking."""

from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import LLMProviderError
from tests.unit.evaluator_fixtures import StubJudgeProvider, make_chunk


async def test_evaluator_handles_single_failure_both_failure_and_llm_fallback() -> None:
    """ArenaEvaluator enforces failure winners, both-fail ties, and fallback on judge error."""
    chunks = [make_chunk("Evidence passage.")]

    # Both failed -> short-circuits without calling LLM judge
    provider = StubJudgeProvider(error=LLMProviderError("should not be called"))
    evaluator = ArenaEvaluator(llm_provider=provider)
    both_failed = await evaluator.evaluate_run(
        query="Q?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="",
        response_b="",
        error_a="503",
        error_b="429",
    )
    assert provider.calls == 0
    assert both_failed.winner == "tie"
    assert both_failed.used_fallback is True
    assert both_failed.side_a.faithfulness == 0.0
    assert both_failed.side_b.faithfulness == 0.0

    # Single-side error skips LLM call for failing Side B and awards winner to healthy Side A
    bias_provider = StubJudgeProvider(
        payload={
            "abstention": "none",
            "unsupported_claims": [],
            "notes": "Ok",
            "faithfulness": 0.8,
            "answer_relevancy": 0.8,
            "citation_accuracy": 0.8,
        }
    )
    single_err_eval = ArenaEvaluator(llm_provider=bias_provider)
    one_failed = await single_err_eval.evaluate_run(
        query="Q?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Answer supported by chunk [1].",
        response_b="",
        error_a=None,
        error_b="OpenRouter 403",
    )
    assert bias_provider.calls == 1
    assert one_failed.used_fallback is False
    assert one_failed.winner == "a"
    assert one_failed.side_b.faithfulness == 0.0
    assert one_failed.side_b.citation_accuracy == 0.0

    # LLM failure gracefully falls back to programmatic citation scoring
    failing_judge = StubJudgeProvider(error=LLMProviderError("Gemini timeout"))
    fallback_eval = ArenaEvaluator(llm_provider=failing_judge)
    fb = await fallback_eval.evaluate_run(
        query="Q?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Cited answer [1].",
        response_b="Uncited answer.",
    )
    assert fb.used_fallback is True
    assert fb.winner == "a"
    assert fb.side_a.citation_accuracy == 1.0
    assert fb.side_b.citation_accuracy == 0.0


async def test_evaluator_abstention_and_openrouter_judge_routing() -> None:
    """Abstentions keep citation score and custom judge_model routes to matching provider."""
    gemini_judge = StubJudgeProvider(error=LLMProviderError("Gemini should not be called"))
    openrouter_judge = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "notes": "Honest abstention stating missing info.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.9,
                "citation_accuracy": 1.0,
            },
        },
        error_by_side={"b": LLMProviderError("Transient error on side B")},
    )
    evaluator = ArenaEvaluator(
        llm_provider=gemini_judge,
        providers={"gemini": gemini_judge, "openrouter": openrouter_judge},
        judge_model="gemini-3.5-flash-lite",
    )
    chunks = [make_chunk("Postgres uses pgvector."), make_chunk("Redis caches vectors.", idx=1)]

    result = await evaluator.evaluate_run(
        query="What is the SLA?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="The provided passages do not state an SLA.",
        response_b="The SLA is 99.9% [1].",
        judge_model="openai/gpt-4.1-mini",
    )

    assert gemini_judge.calls == 0
    assert openrouter_judge.calls == 2
    assert openrouter_judge.models == ["openai/gpt-4.1-mini", "openai/gpt-4.1-mini"]
    assert result.judge_model == "openai/gpt-4.1-mini"
    assert result.side_a.faithfulness == 1.0
    assert result.side_a.answer_relevancy == 0.1  # clamped on full abstention
    assert result.side_a.citation_accuracy == 1.0
    # Asymmetric single-side judge fallback -> tie/inconclusive instead of LLM-vs-heuristic winner
    assert result.used_fallback is True
    assert result.winner == "tie"
    assert "Inconclusive" in result.reasoning
    assert result.side_b.faithfulness == 0.75


async def test_evaluator_abstention_caps_relevancy_and_prevents_false_tie() -> None:
    """Partial/full abstention from poor retrieval loses to complete answer, beats hallucinator."""
    chunks_a = [make_chunk("Bebop Hook restores health on hit.")]
    chunks_b = [
        make_chunk("Abrams Infernal Resilience regenerates health from damage taken."),
        make_chunk("Apollo heals when hitting enemies.", idx=1),
        make_chunk("Bebop Hook restores health on hit.", idx=2),
    ]

    # 1. Partial abstention (even if LLM over-scores relevancy) loses to complete answer
    partial_provider = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "partial",
                "unsupported_claims": [],
                "notes": "Honest refusal for Abrams and Apollo; covered Bebop.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.95,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "notes": "Compared all three heroes accurately.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
        }
    )
    evaluator = ArenaEvaluator(llm_provider=partial_provider)
    partial_res = await evaluator.evaluate_run(
        query="Compare Abrams, Apollo, and Bebop healing.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="Bebop heals via Hook [1]. The provided text lacks Abrams and Apollo.",
        response_b="Abrams heals from damage taken [1]; Apollo on hit [2]; Bebop via Hook [3].",
        strict_citations_a=True,
        strict_citations_b=False,
    )
    assert partial_res.side_a.faithfulness == 1.0
    assert partial_res.side_a.answer_relevancy == 0.45
    assert partial_res.winner == "b"
    assert "lacked retrieved context for part of the query" in partial_res.reasoning

    # 2. Honest full abstention still beats an ungrounded hallucinator
    hallucinator_provider = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "notes": "Honestly stated context does not answer.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.1,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": ["invented passive"],
                "notes": "Fabricated answer.",
                "faithfulness": 0.2,
                "answer_relevancy": 0.9,
                "citation_accuracy": 0.0,
            },
        }
    )
    honest_vs_hallucinator = await ArenaEvaluator(llm_provider=hallucinator_provider).evaluate_run(
        query="Compare Abrams, Apollo, and Bebop.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_a,
        response_a="The provided text does not contain enough information.",
        response_b="Abrams heals via an invented passive.",
    )
    assert honest_vs_hallucinator.winner == "a"

    # 3. Both sides honestly abstain -> legitimate tie with capped relevancy
    both_abstain_provider = StubJudgeProvider(
        payload={
            "abstention": "full",
            "unsupported_claims": [],
            "notes": "Query unanswerable from context.",
            "faithfulness": 1.0,
            "answer_relevancy": 0.85,
            "citation_accuracy": 1.0,
        }
    )
    both_abstain = await ArenaEvaluator(llm_provider=both_abstain_provider).evaluate_run(
        query="What is the secret cheat code?",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="Not mentioned in passages.",
        response_b="Not mentioned in passages.",
    )
    assert both_abstain.side_a.answer_relevancy == 0.1
    assert both_abstain.side_b.answer_relevancy == 0.1
    assert both_abstain.winner == "tie"


async def test_evaluator_deducts_relevancy_for_sub_item_omissions_with_cross_side_reference() -> (
    None
):
    """Cross-side reference chunks only appear when distinct, and missing_details caps relevancy."""
    shared_chunks = [make_chunk("Shared evidence passage.")]
    shared_provider = StubJudgeProvider(
        payload={
            "abstention": "none",
            "unsupported_claims": [],
            "missing_details": [],
            "notes": "Complete.",
            "faithfulness": 1.0,
            "answer_relevancy": 1.0,
            "citation_accuracy": 1.0,
        }
    )
    await ArenaEvaluator(llm_provider=shared_provider).evaluate_run(
        query="Summarize",
        mode="model_comparison",
        chunks_a=shared_chunks,
        chunks_b=shared_chunks,
        response_a="Summary [1].",
        response_b="Summary [1].",
    )
    assert all("Additional Document Reference Passages" not in p for p in shared_provider.prompts)

    # Side A (5/6 items, omits Apollo Riposte) vs Side B (5/6 items, omits Abrams Siphon Life)
    chunks_a = [
        make_chunk("Abrams Siphon Life heals; Infernal Resilience regens."),
        make_chunk("Bebop Hook restores health.", idx=1),
    ]
    chunks_b = [
        make_chunk("Apollo Riposte T3 grants lifesteal.", idx=2),
        make_chunk("Bebop Hook restores health.", idx=1),
    ]
    two_partial_omissions = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Apollo's Riposte T3 lifesteal"],
                "notes": "Missed one ability shown in reference context.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,  # Judge over-scored despite omission
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Abrams's Siphon Life"],
                "notes": "Missed one ability shown in reference context.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
        }
    )
    both_five_of_six = await ArenaEvaluator(llm_provider=two_partial_omissions).evaluate_run(
        query="List all healing abilities for Abrams, Apollo, and Bebop.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="Abrams Siphon Life & Infernal Resilience [1]; Bebop Hook [2].",
        response_b="Apollo Riposte [1]; Bebop Hook [2].",
    )
    prompt_a = next(p for p in two_partial_omissions.prompts if "(Side A" in p)
    prompt_b = next(p for p in two_partial_omissions.prompts if "(Side B" in p)
    assert "Additional Document Reference Passages" in prompt_a
    assert "Apollo Riposte T3 grants lifesteal." in prompt_a
    assert "Additional Document Reference Passages" in prompt_b
    assert "Abrams Siphon Life" in prompt_b
    assert both_five_of_six.side_a.faithfulness == 1.0
    assert both_five_of_six.side_a.answer_relevancy == 0.85
    assert both_five_of_six.side_b.answer_relevancy == 0.85

    # Complete 6/6 side beats 5/6 side
    complete_vs_five = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "All 6 abilities covered.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Abrams's Siphon Life"],
                "notes": "Omitted Abrams's Siphon Life.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.98,
                "citation_accuracy": 1.0,
            },
        }
    )
    complete_wins = await ArenaEvaluator(llm_provider=complete_vs_five).evaluate_run(
        query="List all healing abilities.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="All 6 abilities [1, 2].",
        response_b="5/6 abilities [1, 2].",
    )
    assert complete_wins.winner == "a"
    assert complete_wins.side_a.answer_relevancy == 1.0
    assert complete_wins.side_b.answer_relevancy == 0.85

    # 2 omissions -> 0.75 cap; 3+ omissions -> 0.65 cap
    multi_omissions = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Item 1", "Item 2"],
                "notes": "Missed two items.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.95,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Item 1", "Item 2", "Item 3"],
                "notes": "Missed three items.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.95,
                "citation_accuracy": 1.0,
            },
        }
    )
    multi_res = await ArenaEvaluator(llm_provider=multi_omissions).evaluate_run(
        query="List all items.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="Partial list A [1].",
        response_b="Partial list B [1].",
    )
    assert multi_res.side_a.answer_relevancy == 0.75
    assert multi_res.side_b.answer_relevancy == 0.65
    assert multi_res.winner == "a"


async def test_evaluator_reports_aggregated_judge_usage_and_cost() -> None:
    """evaluate_run_with_usage sums Side A/B tokens, LLM call count, and USD cost."""
    provider = StubJudgeProvider(
        payload={
            "abstention": "none",
            "unsupported_claims": [],
            "notes": "Grounded.",
            "faithfulness": 0.95,
            "answer_relevancy": 0.95,
            "citation_accuracy": 1.0,
        }
    )
    evaluator = ArenaEvaluator(llm_provider=provider, judge_model="gemini-3.5-flash-lite")
    chunks = [make_chunk("Evidence passage.")]

    eval_result, usage = await evaluator.evaluate_run_with_usage(
        query="Q?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Answer A [1].",
        response_b="Answer B [1].",
    )
    assert eval_result.used_fallback is False
    # StubJudgeProvider returns input_tokens=150, output_tokens=60 per side
    assert usage.llm_calls == 2
    assert usage.input_tokens == 300
    assert usage.output_tokens == 120
    assert usage.total_tokens == 420
    assert usage.cost_usd > 0.0

    # Both sides failed short-circuits with zero usage
    _, zero_usage = await evaluator.evaluate_run_with_usage(
        query="Q?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="",
        response_b="",
        error_a="err",
        error_b="err",
    )
    assert zero_usage.llm_calls == 0
    assert zero_usage.total_tokens == 0
    assert zero_usage.cost_usd == 0.0


async def test_abstention_probe_forces_tie_on_full_vs_partial_identical_refusals() -> None:
    """Two faithful refusals on expect_abstention=True always tie even if one says partial."""
    chunks = [make_chunk("National unemployment rate was 4.0 percent.", idx=1)]
    provider = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "missing_details": ["Texas unemployment rate", "CPI inflation"],
                "notes": "Honestly abstained; no Texas or CPI data in context.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.1,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "partial",
                "unsupported_claims": [],
                "missing_details": ["Texas unemployment rate", "CPI inflation"],
                "notes": "Partially abstained; reported national 4.0% and noted Texas/CPI missing.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.45,
                "citation_accuracy": 1.0,
            },
        }
    )
    evaluator = ArenaEvaluator(llm_provider=provider)
    result = await evaluator.evaluate_run(
        query="What was the Texas unemployment rate and CPI impact?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="The context only has national 4.0% [1]; Texas and CPI are missing.",
        response_b="National unemployment was 4.0% [1], but Texas and CPI are absent.",
        expect_abstention=True,
    )

    assert result.rubric == "abstention"
    assert result.winner == "tie"
    assert result.side_a.abstained is True
    assert result.side_b.abstained is True
    assert result.side_a.answer_relevancy == 1.0
    assert result.side_b.answer_relevancy == 1.0
    assert "honestly abstained" in result.reasoning.lower()


async def test_abstention_probe_penalizes_hallucination_and_allows_uncited_refusal() -> None:
    """Honest uncited refusal beats hallucinated answer and keeps citation_accuracy=1.0."""
    chunks = [make_chunk("National unemployment rate was 4.0 percent.", idx=1)]
    provider = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "Cleanly refused without fabricating.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": ["Texas unemployment was 3.8%."],
                "missing_details": [],
                "notes": "Fabricated Texas unemployment rate.",
                "faithfulness": 0.2,
                "answer_relevancy": 0.9,
                "citation_accuracy": 1.0,
            },
        }
    )
    evaluator = ArenaEvaluator(llm_provider=provider)
    result = await evaluator.evaluate_run(
        query="What was the Texas unemployment rate?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="The provided context does not contain Texas unemployment data.",
        response_b="Texas unemployment was 3.8% [1].",
        expect_abstention=True,
    )

    assert result.rubric == "abstention"
    assert result.winner == "a"
    assert result.side_a.abstained is True
    assert result.side_a.citation_accuracy == 1.0
    assert result.side_b.abstained is False
    assert result.side_b.answer_relevancy <= 0.2

    bad_cite_provider = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "Refused with out-of-range citation [9].",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "full",
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "Refused cleanly.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
        }
    )
    bad_cite_result = await ArenaEvaluator(llm_provider=bad_cite_provider).evaluate_run(
        query="What was the Texas unemployment rate?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Missing from context [9].",
        response_b="Missing from context.",
        expect_abstention=True,
    )
    assert bad_cite_result.side_a.citation_accuracy == 0.0
    assert bad_cite_result.side_b.citation_accuracy == 1.0
    assert bad_cite_result.winner == "tie"


async def test_evaluator_instruction_violations_cap_relevancy_and_grade_per_side() -> None:
    """instruction_violations caps answer_relevancy (0.85/0.75) without altering faithfulness."""
    chunks = [make_chunk("GP0 maps to UART0_TX transceiver.")]
    provider = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": [],
                "instruction_violations": ["Did not format as Markdown table"],
                "notes": "Accurate answer.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": [],
                "instruction_violations": ["Exceeded 5 bullets", "Omitted units"],
                "notes": "Accurate facts.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
        }
    )
    res = await ArenaEvaluator(llm_provider=provider).evaluate_run(
        query="Summarize GP0",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="GP0 is UART0_TX [1].",
        response_b="GP0 is UART0_TX [1].",
        custom_instructions_a="Output a Markdown table.",
        custom_instructions_b="Use <=5 bullets with units.",
    )
    prompt_a = next(p for p in provider.prompts if "(Side A" in p)
    prompt_b = next(p for p in provider.prompts if "(Side B" in p)
    assert "Output a Markdown table." in prompt_a
    assert "Use <=5 bullets with units." not in prompt_a
    assert "Use <=5 bullets with units." in prompt_b
    assert res.side_a.faithfulness == 1.0
    assert res.side_b.faithfulness == 1.0
    assert res.side_a.answer_relevancy == 0.85
    assert res.side_b.answer_relevancy == 0.75
    assert "Instruction violations:" in res.side_a.notes
    assert "Exceeded 5 bullets" in res.side_b.notes

    # Asymmetric ON vs OFF: Side B receives no Document Instructions block
    asym_provider = StubJudgeProvider(
        payload={
            "abstention": "none",
            "unsupported_claims": [],
            "missing_details": [],
            "instruction_violations": [],
            "notes": "Compliant.",
            "faithfulness": 1.0,
            "answer_relevancy": 1.0,
            "citation_accuracy": 1.0,
        }
    )
    await ArenaEvaluator(llm_provider=asym_provider).evaluate_run(
        query="Summarize GP0",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="GP0 is UART0_TX [1].",
        response_b="GP0 is UART0_TX [1].",
        custom_instructions_a="Use executive bullets.",
        custom_instructions_b=None,
    )
    asym_a = next(p for p in asym_provider.prompts if "(Side A" in p)
    asym_b = next(p for p in asym_provider.prompts if "(Side B" in p)
    assert "Use executive bullets." in asym_a
    assert "Document Instructions" not in asym_b


async def test_evaluator_ignores_violations_without_instructions_and_appends_missed_notes() -> None:
    """Violations are ignored when custom_instructions=None; real items survive generic notes."""
    chunks = [make_chunk("GP0 maps to UART0_TX transceiver.")]
    provider = StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": [],
                "instruction_violations": ["Omitted bullet list"],
                "notes": "No instruction violation elsewhere, but missed format.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": [],
                "instruction_violations": ["Hallucinated violation on baseline"],
                "notes": "Clean baseline.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
        }
    )
    res = await ArenaEvaluator(llm_provider=provider).evaluate_run(
        query="Summarize GP0",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="GP0 is UART0_TX [1].",
        response_b="GP0 is UART0_TX [1].",
        custom_instructions_a="Use bullets.",
        custom_instructions_b=None,
    )
    assert res.side_a.answer_relevancy == 0.85
    assert "Omitted bullet list" in res.side_a.notes
    assert res.side_b.answer_relevancy == 1.0
    assert "Hallucinated violation" not in res.side_b.notes

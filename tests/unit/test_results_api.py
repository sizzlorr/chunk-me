"""Unit tests for benchmark report schemas, failure taxonomy, permissions, and CRUD."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.db.models import BenchmarkReport
from chunk_me.schemas.arena import RetrievalSnapshot, SideMetrics
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.evals import ArenaEvalResult, CitationCheckResult, SideEvalScore
from chunk_me.schemas.results import (
    BenchmarkReportCreate,
    BenchmarkReportPayload,
    BenchmarkReportRunEntry,
    BenchmarkReportUpdate,
    validate_report_slug,
)
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrievedChunk
from chunk_me.services import results as results_service
from chunk_me.services.results import (
    ReportLimitExceededError,
    ReportPermissionError,
    classify_side_failure,
    compute_failure_taxonomy,
    compute_report_total_cost,
    create_report,
    serialize_report_summary,
    slugify_title,
    update_report,
)
from tests.conftest import FakeScalarResult


def _make_chunk(
    *,
    raw_rank: int,
    final_rank: int,
    page_number: int = 1,
    content: str = "Standard chunk content.",
) -> RetrievedChunk:
    cid = uuid4()
    return RetrievedChunk(
        chunk_id=cid,
        source_chunk_id=cid,
        chunk_level="standard",
        chunk_index=final_rank - 1,
        content=content,
        token_count=40,
        page_number=page_number,
        dense_score=0.82,
        sparse_score=0.45,
        rrf_score=0.032,
        rerank_score=0.9 if final_rank <= 2 else 0.12,
        raw_rank=raw_rank,
        final_rank=final_rank,
    )


def _make_snapshot(
    *,
    chunks: list[RetrievedChunk],
    near_miss_chunks: list[RetrievedChunk] | None = None,
    reranker_enabled: bool = True,
    rerank_cost_usd: float = 0.0,
) -> RetrievalSnapshot:
    return RetrievalSnapshot(
        chunks=chunks,
        near_miss_chunks=near_miss_chunks or [],
        telemetry=RetrievalTelemetry(
            embed_ms=4.0,
            db_search_ms=6.0,
            rerank_ms=8.0 if reranker_enabled else 0.0,
            total_ms=18.0,
            dense_candidates=6,
            sparse_candidates=4,
            fused_candidates=8,
            hydrated_candidates=8,
            reranker_enabled=reranker_enabled,
            rerank_cost_usd=rerank_cost_usd,
            strategy="recursive",
        ),
    )


def _make_side_eval(
    *,
    faithfulness: float = 0.95,
    relevancy: float = 0.95,
    citation_accuracy: float = 1.0,
    invalid_indices: list[int] | None = None,
    abstained: bool | None = False,
) -> SideEvalScore:
    inv = invalid_indices or []
    return SideEvalScore(
        faithfulness=faithfulness,
        answer_relevancy=relevancy,
        citation_accuracy=citation_accuracy,
        notes="Test eval notes",
        citation_check=CitationCheckResult(
            cited_indices=[1],
            valid_indices=[] if inv else [1],
            invalid_indices=inv,
            total_citations=1,
            has_citations=True,
            syntax_accuracy=0.0 if inv else 1.0,
        ),
        abstained=abstained,
    )


def _make_run_entry(
    *,
    eval_a: SideEvalScore | None = None,
    eval_b: SideEvalScore | None = None,
    retrieval_a: RetrievalSnapshot | None = None,
    retrieval_b: RetrievalSnapshot | None = None,
    rubric: str = "standard",
    expect_abstention: bool = False,
    expected_pages: list[int] | None = None,
    expected_facts: list[str] | None = None,
    cost_a: float = 0.001,
    cost_b: float = 0.002,
) -> BenchmarkReportRunEntry:
    eval_result: ArenaEvalResult | None = None
    if eval_a is not None and eval_b is not None:
        eval_result = ArenaEvalResult(
            side_a=eval_a,
            side_b=eval_b,
            winner="a",
            reasoning="Side A verdict",
            judge_model="gemini-3.5-flash-lite",
            eval_ms=110.0,
            rubric="abstention" if rubric == "abstention" else "standard",
        )
    return BenchmarkReportRunEntry(
        id=str(uuid4()),
        mode="strategy_comparison",
        query="What is the SLA uptime guarantee?",
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        retrieval_a=retrieval_a,
        retrieval_b=retrieval_b,
        response_a="Uptime is 99.95% [1].",
        response_b="Uptime is 99.95% [1].",
        metrics_a=SideMetrics(
            side="a",
            model="gemini-3.5-flash-lite",
            ttft_ms=120.0,
            total_ms=350.0,
            input_tokens=200,
            output_tokens=40,
            cost_usd=cost_a,
        ),
        metrics_b=SideMetrics(
            side="b",
            model="gemini-3.5-flash-lite",
            ttft_ms=150.0,
            total_ms=420.0,
            input_tokens=210,
            output_tokens=45,
            cost_usd=cost_b,
        ),
        eval_result=eval_result,
        expect_abstention=expect_abstention,
        expected_pages=expected_pages or [],
        expected_facts=expected_facts or [],
    )


def test_slug_validation_and_slugify_title() -> None:
    assert validate_report_slug("hybrid-vs-dense-2026") == "hybrid-vs-dense-2026"
    assert slugify_title("  Hybrid RRF vs Dense (30 Queries)! ") == "hybrid-rrf-vs-dense-30-queries"
    assert slugify_title("new") == "report-new"
    assert slugify_title("!!!") == "report-benchmark"

    for bad_slug in ("ab", "Uppercase-Slug", "has spaces", "new", "data", "api", "assets"):
        with pytest.raises(ValueError):
            validate_report_slug(bad_slug)


def test_benchmark_report_create_validation_and_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("chunk_me.schemas.results.MAX_REPORT_PAYLOAD_BYTES", 1024)
    sample_entry = _make_run_entry()
    payload = BenchmarkReportPayload(runs=[sample_entry])

    with pytest.raises(ValidationError):
        BenchmarkReportCreate(title="Both missing", document_filename="doc.pdf")

    with pytest.raises(ValidationError):
        BenchmarkReportCreate(
            title="Both provided",
            document_filename="doc.pdf",
            arena_run_ids=[uuid4()],
            payload=payload,
        )

    with pytest.raises(ValidationError):
        BenchmarkReportCreate(title="Missing filename", payload=payload)

    oversized_entry = _make_run_entry()
    oversized_entry.response_a = "x" * 1200
    with pytest.raises(ValidationError, match="10 MiB"):
        BenchmarkReportCreate(
            title="Too large",
            document_filename="doc.pdf",
            payload=BenchmarkReportPayload(runs=[oversized_entry]),
        )

    with pytest.raises(ValidationError, match="http"):
        BenchmarkReportRunEntry(
            **{
                **sample_entry.model_dump(mode="python"),
                "langfuse_trace_url": "javascript:alert(1)",
            }
        )

    valid_url_entry = BenchmarkReportRunEntry(
        **{
            **sample_entry.model_dump(mode="python"),
            "langfuse_trace_url": "https://cloud.langfuse.com/project/p1/traces/t1",
        }
    )
    assert valid_url_entry.langfuse_trace_url == "https://cloud.langfuse.com/project/p1/traces/t1"


def test_failure_taxonomy_classifies_all_five_buckets() -> None:
    relevant_chunk_nm_demoted = _make_chunk(
        raw_rank=1,
        final_rank=4,
        page_number=7,
        content="SLA uptime guarantee is 99.95% monthly.",
    )
    relevant_chunk_cutoff = _make_chunk(
        raw_rank=5,
        final_rank=4,
        page_number=8,
        content="SLA uptime guarantee is 99.95% monthly.",
    )
    relevant_chunk_hit = _make_chunk(
        raw_rank=1,
        final_rank=1,
        page_number=7,
        content="SLA uptime guarantee is 99.95% monthly.",
    )
    distractor_chunk = _make_chunk(
        raw_rank=2,
        final_rank=1,
        page_number=2,
        content="Unrelated appendix table.",
    )

    # 1. reranker_demotion (ground truth on page 7, raw_rank <= top_k=1, pushed to near_miss)
    entry_demotion = _make_run_entry(
        eval_a=_make_side_eval(faithfulness=0.9, relevancy=0.4),
        eval_b=_make_side_eval(faithfulness=0.95, relevancy=0.95),
        retrieval_a=_make_snapshot(
            chunks=[distractor_chunk],
            near_miss_chunks=[relevant_chunk_nm_demoted],
            reranker_enabled=True,
            rerank_cost_usd=0.0005,
        ),
        expected_pages=[7],
    )
    assert classify_side_failure(entry_demotion, "a") == "reranker_demotion"
    assert classify_side_failure(entry_demotion, "b") is None

    # 2. cutoff_miss (ground truth on page 8, raw_rank=5 > top_k=1, landed in near_miss)
    entry_cutoff = _make_run_entry(
        eval_a=_make_side_eval(faithfulness=0.9, relevancy=0.5),
        eval_b=_make_side_eval(faithfulness=0.95, relevancy=0.95),
        retrieval_a=_make_snapshot(
            chunks=[distractor_chunk],
            near_miss_chunks=[relevant_chunk_cutoff],
            reranker_enabled=False,
        ),
        expected_pages=[8],
    )
    assert classify_side_failure(entry_cutoff, "a") == "cutoff_miss"

    # 3. retrieval_or_chunking_miss (absent from both chunks and near_miss)
    entry_miss = _make_run_entry(
        eval_a=_make_side_eval(faithfulness=0.85, relevancy=0.3),
        eval_b=_make_side_eval(faithfulness=0.95, relevancy=0.95),
        retrieval_a=_make_snapshot(chunks=[distractor_chunk], near_miss_chunks=[]),
        expected_facts=["99.95%"],
    )
    assert classify_side_failure(entry_miss, "a") == "retrieval_or_chunking_miss"

    # 4. synthesis_or_citation_error (evidence retrieved, invalid citation or low faithfulness)
    entry_synth = _make_run_entry(
        eval_a=_make_side_eval(faithfulness=0.5, relevancy=0.8, invalid_indices=[9]),
        eval_b=_make_side_eval(faithfulness=0.95, relevancy=0.95),
        retrieval_a=_make_snapshot(chunks=[relevant_chunk_hit]),
        expected_pages=[7],
    )
    assert classify_side_failure(entry_synth, "a") == "synthesis_or_citation_error"

    # 5. abstention_error (probe failed when side answered / hallucinated)
    entry_abs = _make_run_entry(
        eval_a=_make_side_eval(faithfulness=0.3, relevancy=0.2, abstained=False),
        eval_b=_make_side_eval(faithfulness=1.0, relevancy=1.0, abstained=True),
        rubric="abstention",
        expect_abstention=True,
    )
    assert classify_side_failure(entry_abs, "a") == "abstention_error"
    assert classify_side_failure(entry_abs, "b") is None

    payload = BenchmarkReportPayload(
        runs=[entry_demotion, entry_cutoff, entry_miss, entry_synth, entry_abs]
    )
    summary = compute_failure_taxonomy(payload)
    assert summary.side_a.reranker_demotion == 1
    assert summary.side_a.cutoff_miss == 1
    assert summary.side_a.retrieval_or_chunking_miss == 1
    assert summary.side_a.synthesis_or_citation_error == 1
    assert summary.side_a.abstention_error == 1
    assert summary.side_a.total_failures == 5
    assert summary.side_b.total_failures == 0
    assert summary.combined.total_failures == 5
    assert compute_report_total_cost(payload) == pytest.approx(5 * (0.001 + 0.002) + 0.0005)

    # category == "abstention_probe" without expect_abstention flag behaves identically
    cat_abs_entry = _make_run_entry(
        eval_a=_make_side_eval(faithfulness=0.9, relevancy=0.9, abstained=False),
        eval_b=_make_side_eval(faithfulness=1.0, relevancy=1.0, abstained=True),
        expect_abstention=False,
    ).model_copy(update={"category": "abstention_probe"})
    assert classify_side_failure(cat_abs_entry, "a") == "abstention_error"
    assert classify_side_failure(cat_abs_entry, "b") is None

    # Malicious or negative experiment_meta values cannot poison summary stats
    enriched_meta = results_service._enrich_experiment_meta(
        {"run_count": -5, "total_cost_usd": -99.0, "custom_tag": "ok"},
        payload,
        summary,
        0.0155,
    )
    assert enriched_meta["run_count"] == 5
    assert enriched_meta["total_cost_usd"] == 0.0155
    assert enriched_meta["custom_tag"] == "ok"

    now = datetime.now(tz=UTC)
    corrupted_report = BenchmarkReport(
        id=uuid4(),
        slug="corrupted-meta",
        session_id="demo-a",
        is_public=False,
        title="Corrupted",
        document_filename="doc.pdf",
        experiment_meta={"run_count": -1, "total_cost_usd": True, "failure_taxonomy": {}},
        payload_json=payload.model_dump(mode="json"),
        conclusions_md="",
        created_at=now,
        updated_at=now,
    )
    serialized = serialize_report_summary(corrupted_report, None)
    assert serialized.run_count == 5
    assert serialized.total_cost_usd == pytest.approx(5 * (0.001 + 0.002) + 0.0005)


class _FakeResultsSession:
    """Thin AsyncSession fake executing real results repository.py SQL logic in memory."""

    def __init__(self, reports: dict[UUID, BenchmarkReport] | None = None) -> None:
        self.reports: dict[UUID, BenchmarkReport] = dict(reports or {})

    def add(self, obj: Any) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        now = datetime.now(tz=UTC)
        if getattr(obj, "created_at", None) is None:
            obj.created_at = now
        if getattr(obj, "updated_at", None) is None:
            obj.updated_at = now
        if isinstance(obj, BenchmarkReport):
            self.reports[obj.id] = obj

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def refresh(self, _obj: Any, attribute_names: Any = None) -> None:
        _ = attribute_names

    async def delete(self, obj: Any) -> None:
        if isinstance(obj, BenchmarkReport):
            self.reports.pop(obj.id, None)

    async def scalar(self, stmt: Any) -> Any:
        compiled = stmt.compile()
        sql = str(compiled)
        params = compiled.params

        if "count(benchmark_reports.id)" in sql.lower():
            sess_id = params.get("session_id_1")
            return sum(1 for r in self.reports.values() if r.session_id == sess_id)

        if "SELECT benchmark_reports.id" in sql and "SELECT benchmark_reports.id, " not in sql:
            slug = params.get("slug_1")
            excl = params.get("id_1")
            for r in self.reports.values():
                if r.slug == slug and (excl is None or r.id != excl):
                    return r.id
            return None

        if "WHERE benchmark_reports.id =" in sql:
            return self.reports.get(params.get("id_1"))

        if "WHERE benchmark_reports.slug =" in sql:
            slug = params.get("slug_1")
            return next((r for r in self.reports.values() if r.slug == slug), None)

        raise NotImplementedError(f"Unhandled scalar SQL in _FakeResultsSession: {sql}")

    async def scalars(self, stmt: Any) -> Any:
        compiled = stmt.compile()
        sql = str(compiled)
        params = compiled.params

        if "SELECT benchmark_reports.slug" in sql:
            base = params.get("slug_1")
            excl = params.get("id_1")
            like_prefix = str(params.get("slug_2", "")).rstrip("%")
            matched = [
                r.slug
                for r in self.reports.values()
                if r.slug is not None
                and (excl is None or r.id != excl)
                and (r.slug == base or (like_prefix and r.slug.startswith(like_prefix)))
            ]
            return FakeScalarResult(matched)

        if "FROM benchmark_reports" not in sql:
            raise NotImplementedError(f"Unhandled scalars SQL in _FakeResultsSession: {sql}")

        rows = list(self.reports.values())
        if "benchmark_reports.session_id =" in sql:
            assert " OR " in sql, f"Expected OR visibility filter in SQL, got: {sql}"
            sess_id = params.get("session_id_1")
            rows = [r for r in rows if r.is_public or r.session_id == sess_id]
        elif "benchmark_reports.is_public IS true" in sql:
            rows = [r for r in rows if r.is_public]
        rows.sort(key=lambda r: (r.created_at, str(r.id)), reverse=True)
        limit_clause = getattr(stmt, "_limit_clause", None)
        limit_value = getattr(limit_clause, "value", None)
        if isinstance(limit_value, int):
            rows = rows[:limit_value]
        return FakeScalarResult(rows)


async def test_results_api_permissions_visibility_and_crud(
    test_app: FastAPI,
    async_client: AsyncClient,
    auth_headers: Any,
) -> None:
    fake_db = _FakeResultsSession()

    async def fake_db_dep() -> AsyncIterator[AsyncSession]:
        yield cast(AsyncSession, fake_db)

    test_app.dependency_overrides[get_db_session] = fake_db_dep

    demo_headers_a = auth_headers(role="demo", session_id="demo-a")
    demo_headers_b = auth_headers(role="demo", session_id="demo-b")
    admin_headers = auth_headers(role="admin", session_id="admin")

    sample_payload = BenchmarkReportPayload(
        side_a_label="Baseline",
        side_b_label="Hybrid RRF",
        runs=[_make_run_entry(eval_a=_make_side_eval(), eval_b=_make_side_eval())],
    ).model_dump(mode="json")

    client = async_client
    try:
        unauth_post = await client.post(
            "/api/v1/results",
            json={"title": "Unauth", "document_filename": "a.pdf", "payload": sample_payload},
        )
        assert unauth_post.status_code == 401

        demo_pub = await client.post(
            "/api/v1/results",
            headers=demo_headers_a,
            json={
                "title": "Demo Public Attempt",
                "document_filename": "a.pdf",
                "is_public": True,
                "payload": sample_payload,
            },
        )
        assert demo_pub.status_code == 403

        demo_priv = await client.post(
            "/api/v1/results",
            headers=demo_headers_a,
            json={
                "title": "Demo Private Report",
                "document_filename": "a.pdf",
                "is_public": False,
                "conclusions_md": "Initial findings",
                "payload": sample_payload,
            },
        )
        assert demo_priv.status_code == 201
        priv_slug = demo_priv.json()["slug"]
        assert priv_slug == "demo-private-report"
        assert demo_priv.json()["is_owner"] is True

        admin_pub = await client.post(
            "/api/v1/results",
            headers=admin_headers,
            json={
                "title": "Public Benchmark",
                "slug": "public-bench-2026",
                "document_filename": "manual.pdf",
                "is_public": True,
                "conclusions_md": "## Winner\nSide B",
                "payload": sample_payload,
            },
        )
        assert admin_pub.status_code == 201
        assert admin_pub.json()["slug"] == "public-bench-2026"

        dup_resp = await client.post(
            "/api/v1/results",
            headers=admin_headers,
            json={
                "title": "Duplicate",
                "slug": "public-bench-2026",
                "document_filename": "manual.pdf",
                "payload": sample_payload,
            },
        )
        assert dup_resp.status_code == 409

        anon_list = await client.get("/api/v1/results")
        assert anon_list.status_code == 200
        assert [r["slug"] for r in anon_list.json()] == ["public-bench-2026"]

        owner_list = await client.get("/api/v1/results", headers=demo_headers_a)
        assert owner_list.status_code == 200
        assert {r["slug"] for r in owner_list.json()} == {"public-bench-2026", priv_slug}

        admin_list = await client.get("/api/v1/results", headers=admin_headers)
        assert admin_list.status_code == 200
        assert {r["slug"] for r in admin_list.json()} == {"public-bench-2026", priv_slug}

        anon_get_pub = await client.get("/api/v1/results/public-bench-2026")
        assert anon_get_pub.status_code == 200
        assert anon_get_pub.json()["is_owner"] is False

        assert (await client.get(f"/api/v1/results/{priv_slug}")).status_code == 404

        other_list = await client.get("/api/v1/results", headers=demo_headers_b)
        assert [r["slug"] for r in other_list.json()] == ["public-bench-2026"]
        assert (
            await client.get(f"/api/v1/results/{priv_slug}", headers=demo_headers_b)
        ).status_code == 404
        assert (
            await client.patch(
                f"/api/v1/results/{priv_slug}",
                headers=demo_headers_b,
                json={"title": "Hijack"},
            )
        ).status_code == 404

        assert (
            await client.patch(
                "/api/v1/results/public-bench-2026",
                headers=demo_headers_b,
                json={"title": "Vandalize"},
            )
        ).status_code == 403
        assert (
            await client.delete("/api/v1/results/public-bench-2026", headers=demo_headers_b)
        ).status_code == 403

        assert (
            await client.patch(
                f"/api/v1/results/{priv_slug}",
                headers=demo_headers_a,
                json={"is_public": True},
            )
        ).status_code == 403

        demo_edit = await client.patch(
            f"/api/v1/results/{priv_slug}",
            headers=demo_headers_a,
            json={"conclusions_md": "Updated notes"},
        )
        assert demo_edit.status_code == 200
        assert demo_edit.json()["conclusions_md"] == "Updated notes"

        too_big = await client.post(
            "/api/v1/results",
            headers={
                **demo_headers_a,
                "Content-Length": str(12 * 1024 * 1024),
                "Content-Type": "application/json",
            },
            content=b"{}",
        )
        assert too_big.status_code == 413

        assert (
            await client.delete(f"/api/v1/results/{priv_slug}", headers=demo_headers_a)
        ).status_code == 204
        assert (
            await client.get(f"/api/v1/results/{priv_slug}", headers=demo_headers_a)
        ).status_code == 404
    finally:
        test_app.dependency_overrides.clear()


async def test_results_chunked_post_limit_and_rate_limit_and_slug_policy(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    auth_headers: Any,
) -> None:
    fake_db = _FakeResultsSession()

    async def fake_db_dep() -> AsyncIterator[AsyncSession]:
        yield cast(AsyncSession, fake_db)

    test_app.dependency_overrides[get_db_session] = fake_db_dep
    prev_settings = test_app.state.settings
    test_app.state.settings = test_settings.model_copy(update={"max_demo_session_reports": 20})
    demo_headers = auth_headers(role="demo", session_id="demo-sec")
    sample_payload = BenchmarkReportPayload(
        runs=[_make_run_entry(eval_a=_make_side_eval(), eval_b=_make_side_eval())],
    ).model_dump(mode="json")

    async def _oversized_stream() -> AsyncIterator[bytes]:
        chunk = b"x" * (1024 * 1024)
        for _ in range(12):
            yield chunk

    try:
        chunked_resp = await async_client.post(
            "/api/v1/results",
            headers={**demo_headers, "Content-Type": "application/json"},
            content=_oversized_stream(),
        )
        assert chunked_resp.status_code == 413

        for idx in range(15):
            ok_resp = await async_client.post(
                "/api/v1/results",
                headers=demo_headers,
                json={
                    "title": f"Rate Limit Report {idx}",
                    "document_filename": "doc.pdf",
                    "payload": sample_payload,
                },
            )
            assert ok_resp.status_code == 201

        limited_resp = await async_client.post(
            "/api/v1/results",
            headers=demo_headers,
            json={
                "title": "Rate Limit Exceeded",
                "document_filename": "doc.pdf",
                "payload": sample_payload,
            },
        )
        assert limited_resp.status_code == 429
    finally:
        test_app.state.settings = prev_settings
        test_app.dependency_overrides.clear()

    # Real service functions reject non-admin custom slugs and enforce report count limits.
    demo_claims = SessionClaims(
        sub="session:demo-sec",
        session_id="demo-sec",
        role="demo",
        iat=1,
        exp=9999999999,
    )
    payload_model = BenchmarkReportPayload(
        runs=[_make_run_entry(eval_a=_make_side_eval(), eval_b=_make_side_eval())],
    )
    with pytest.raises(ReportPermissionError, match="custom report slugs"):
        await create_report(
            cast(AsyncSession, object()),
            body=BenchmarkReportCreate(
                title="Squatted Slug",
                slug="squatted-slug",
                document_filename="doc.pdf",
                payload=payload_model,
            ),
            session=demo_claims,
            settings=test_settings,
        )

    class _CountingDb:
        async def scalar(self, _stmt: Any) -> int:
            return test_settings.max_demo_session_reports

    with pytest.raises(ReportLimitExceededError, match="report limit"):
        await create_report(
            cast(AsyncSession, _CountingDb()),
            body=BenchmarkReportCreate(
                title="Too Many Reports",
                document_filename="doc.pdf",
                payload=payload_model,
            ),
            session=demo_claims,
            settings=test_settings,
        )

    existing_report = BenchmarkReport(
        id=uuid4(),
        slug="owned-report",
        session_id="demo-sec",
        is_public=False,
        title="Owned",
        document_filename="doc.pdf",
        experiment_meta={},
        payload_json=payload_model.model_dump(mode="json"),
        conclusions_md="",
        created_at=datetime.now(tz=UTC),
        updated_at=datetime.now(tz=UTC),
    )

    class _LookupDb:
        async def scalar(self, _stmt: Any) -> BenchmarkReport:
            return existing_report

    with pytest.raises(ReportPermissionError, match="custom report slugs"):
        await update_report(
            cast(AsyncSession, _LookupDb()),
            id_or_slug="owned-report",
            body=BenchmarkReportUpdate(slug="new-custom-slug"),
            session=demo_claims,
        )

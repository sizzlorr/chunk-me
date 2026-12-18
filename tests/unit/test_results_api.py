"""Unit tests for benchmark report schemas, failure taxonomy, permissions, and SEO."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.db.models import BenchmarkReport
from chunk_me.main import create_app
from chunk_me.schemas.arena import RetrievalSnapshot, SideMetrics
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.evals import ArenaEvalResult, CitationCheckResult, SideEvalScore
from chunk_me.schemas.results import (
    MAX_REPORT_PAYLOAD_BYTES,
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
    ReportNotFoundError,
    ReportPermissionError,
    ReportSlugConflictError,
    classify_side_failure,
    compute_failure_taxonomy,
    compute_report_total_cost,
    create_report,
    serialize_report_detail,
    serialize_report_summary,
    slugify_title,
    update_report,
)
from tests.conftest import FakeAsyncEngine, FakeRedis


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


def test_benchmark_report_create_validation_and_bounds() -> None:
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
    oversized_entry.response_a = "x" * (MAX_REPORT_PAYLOAD_BYTES + 100)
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


class _InMemoryReportStore:
    def __init__(self) -> None:
        self.reports: dict[UUID, BenchmarkReport] = {}

    def _find(self, id_or_slug: str) -> BenchmarkReport | None:
        try:
            uid = UUID(id_or_slug)
            return self.reports.get(uid)
        except ValueError:
            return next((r for r in self.reports.values() if r.slug == id_or_slug), None)

    def _visible(self, report: BenchmarkReport, session: SessionClaims | None) -> bool:
        if report.is_public:
            return True
        if session is None:
            return False
        return session.role == "admin" or report.session_id == session.session_id

    async def list_reports(
        self,
        _db: AsyncSession,
        *,
        session: SessionClaims | None,
        limit: int = 50,
    ) -> list[Any]:
        items = [r for r in self.reports.values() if self._visible(r, session)]
        items.sort(key=lambda r: r.created_at, reverse=True)
        return [serialize_report_summary(r, session) for r in items[:limit]]

    async def get_report_for_session(
        self,
        _db: AsyncSession,
        *,
        id_or_slug: str,
        session: SessionClaims | None,
    ) -> Any:
        report = self._find(id_or_slug)
        if report is None or not self._visible(report, session):
            raise ReportNotFoundError("not found")
        return serialize_report_detail(report, session)

    async def create_report(
        self,
        _db: AsyncSession,
        *,
        body: BenchmarkReportCreate,
        session: SessionClaims,
        settings: Settings,
        observability: Any = None,
    ) -> Any:
        _ = (settings, observability)
        if body.is_public and session.role != "admin":
            raise ReportPermissionError("Only admin sessions can publish public benchmark reports.")
        assert body.payload is not None
        slug = body.slug or slugify_title(body.title)
        if any(r.slug == slug for r in self.reports.values()):
            raise ReportSlugConflictError("slug conflict")
        now = datetime.now(tz=UTC)
        report = BenchmarkReport(
            id=uuid4(),
            slug=slug,
            session_id=session.session_id,
            is_public=body.is_public,
            title=body.title,
            document_filename=body.document_filename or "doc.pdf",
            experiment_meta=dict(body.experiment_meta),
            payload_json=body.payload.model_dump(mode="json"),
            conclusions_md=body.conclusions_md,
            created_at=now,
            updated_at=now,
        )
        self.reports[report.id] = report
        return serialize_report_detail(report, session)

    async def update_report(
        self,
        _db: AsyncSession,
        *,
        id_or_slug: str,
        body: Any,
        session: SessionClaims,
    ) -> Any:
        report = self._find(id_or_slug)
        if report is None:
            raise ReportNotFoundError("not found")
        is_owner = session.role == "admin" or report.session_id == session.session_id
        if not is_owner:
            if not report.is_public:
                raise ReportNotFoundError("not found")
            raise ReportPermissionError("forbidden")
        if body.is_public is True and session.role != "admin":
            raise ReportPermissionError("Only admin sessions can publish public benchmark reports.")
        if body.title is not None:
            report.title = body.title
        if body.slug is not None:
            if any(r.slug == body.slug and r.id != report.id for r in self.reports.values()):
                raise ReportSlugConflictError("slug conflict")
            report.slug = body.slug
        if body.is_public is not None:
            report.is_public = body.is_public
        if body.conclusions_md is not None:
            report.conclusions_md = body.conclusions_md
        report.updated_at = datetime.now(tz=UTC)
        return serialize_report_detail(report, session)

    async def delete_report(
        self,
        _db: AsyncSession,
        *,
        id_or_slug: str,
        session: SessionClaims,
    ) -> None:
        report = self._find(id_or_slug)
        if report is None:
            raise ReportNotFoundError("not found")
        is_owner = session.role == "admin" or report.session_id == session.session_id
        if not is_owner:
            if not report.is_public:
                raise ReportNotFoundError("not found")
            raise ReportPermissionError("forbidden")
        self.reports.pop(report.id, None)


async def test_results_api_permissions_visibility_and_crud(
    test_app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _InMemoryReportStore()

    async def fake_db_dep() -> AsyncIterator[AsyncSession]:
        yield cast(AsyncSession, object())

    test_app.dependency_overrides[get_db_session] = fake_db_dep
    monkeypatch.setattr("chunk_me.api.v1.results.list_reports", store.list_reports)
    monkeypatch.setattr(
        "chunk_me.api.v1.results.get_report_for_session", store.get_report_for_session
    )
    monkeypatch.setattr("chunk_me.api.v1.results.create_report", store.create_report)
    monkeypatch.setattr("chunk_me.api.v1.results.update_report", store.update_report)
    monkeypatch.setattr("chunk_me.api.v1.results.delete_report", store.delete_report)
    _ = results_service

    demo_token_a, _ = create_access_token(test_settings, "demo", session_id="demo-a")
    demo_token_b, _ = create_access_token(test_settings, "demo", session_id="demo-b")
    admin_token, _ = create_access_token(test_settings, "admin")

    sample_payload = BenchmarkReportPayload(
        side_a_label="Baseline",
        side_b_label="Hybrid RRF",
        runs=[_make_run_entry(eval_a=_make_side_eval(), eval_b=_make_side_eval())],
    ).model_dump(mode="json")

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://testserver"
    ) as client:
        # Unauthenticated POST denied
        unauth_post = await client.post(
            "/api/v1/results",
            json={"title": "Unauth", "document_filename": "a.pdf", "payload": sample_payload},
        )
        assert unauth_post.status_code == 401

        # Demo cannot publish public report (403)
        demo_pub = await client.post(
            "/api/v1/results",
            headers={"Authorization": f"Bearer {demo_token_a}"},
            json={
                "title": "Demo Public Attempt",
                "document_filename": "a.pdf",
                "is_public": True,
                "payload": sample_payload,
            },
        )
        assert demo_pub.status_code == 403

        # Demo creates private report (201)
        demo_priv = await client.post(
            "/api/v1/results",
            headers={"Authorization": f"Bearer {demo_token_a}"},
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

        # Admin creates public report (201)
        admin_pub = await client.post(
            "/api/v1/results",
            headers={"Authorization": f"Bearer {admin_token}"},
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

        # Duplicate slug returns 409
        dup_resp = await client.post(
            "/api/v1/results",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "title": "Duplicate",
                "slug": "public-bench-2026",
                "document_filename": "manual.pdf",
                "payload": sample_payload,
            },
        )
        assert dup_resp.status_code == 409

        # Unauthenticated GET list sees public only; private lookup returns 404
        anon_list = await client.get("/api/v1/results")
        assert anon_list.status_code == 200
        assert [r["slug"] for r in anon_list.json()] == ["public-bench-2026"]

        anon_get_pub = await client.get("/api/v1/results/public-bench-2026")
        assert anon_get_pub.status_code == 200
        assert anon_get_pub.json()["is_owner"] is False

        anon_get_priv = await client.get(f"/api/v1/results/{priv_slug}")
        assert anon_get_priv.status_code == 404

        # Other demo session B cannot see or mutate demo A's private report (404)
        other_list = await client.get(
            "/api/v1/results",
            headers={"Authorization": f"Bearer {demo_token_b}"},
        )
        assert [r["slug"] for r in other_list.json()] == ["public-bench-2026"]
        assert (
            await client.get(
                f"/api/v1/results/{priv_slug}",
                headers={"Authorization": f"Bearer {demo_token_b}"},
            )
        ).status_code == 404
        assert (
            await client.patch(
                f"/api/v1/results/{priv_slug}",
                headers={"Authorization": f"Bearer {demo_token_b}"},
                json={"title": "Hijack"},
            )
        ).status_code == 404

        # Demo B cannot edit or delete admin's public report (403)
        assert (
            await client.patch(
                "/api/v1/results/public-bench-2026",
                headers={"Authorization": f"Bearer {demo_token_b}"},
                json={"title": "Vandalize"},
            )
        ).status_code == 403
        assert (
            await client.delete(
                "/api/v1/results/public-bench-2026",
                headers={"Authorization": f"Bearer {demo_token_b}"},
            )
        ).status_code == 403

        # Demo A can edit own conclusions, cannot flip is_public=True
        demo_flip = await client.patch(
            f"/api/v1/results/{priv_slug}",
            headers={"Authorization": f"Bearer {demo_token_a}"},
            json={"is_public": True},
        )
        assert demo_flip.status_code == 403

        demo_edit = await client.patch(
            f"/api/v1/results/{priv_slug}",
            headers={"Authorization": f"Bearer {demo_token_a}"},
            json={"conclusions_md": "Updated notes"},
        )
        assert demo_edit.status_code == 200
        assert demo_edit.json()["conclusions_md"] == "Updated notes"

        # Early Content-Length > 11 MiB returns 413
        too_big = await client.post(
            "/api/v1/results",
            headers={
                "Authorization": f"Bearer {demo_token_a}",
                "Content-Length": str(12 * 1024 * 1024),
                "Content-Type": "application/json",
            },
            content=b"{}",
        )
        assert too_big.status_code == 413

        # Demo A can delete own report
        del_resp = await client.delete(
            f"/api/v1/results/{priv_slug}",
            headers={"Authorization": f"Bearer {demo_token_a}"},
        )
        assert del_resp.status_code == 204
        assert (
            await client.get(
                f"/api/v1/results/{priv_slug}",
                headers={"Authorization": f"Bearer {demo_token_a}"},
            )
        ).status_code == 404


async def test_spa_results_detail_seo_and_api_isolation(
    tmp_path: Any,
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        (
            "<!doctype html><html><head>"
            "<!-- SEO_META_START --><title>Default</title><!-- SEO_META_END -->"
            "</head><body><div id='root'></div></body></html>"
        ),
        encoding="utf-8",
    )

    spa_settings = test_settings.model_copy(
        update={
            "serve_static": True,
            "static_dir": str(dist_dir),
            "allow_iframe_embedding": True,
        }
    )
    app = create_app(spa_settings)
    app.state.redis_client = cast(Redis, fake_redis)
    app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    headers = {"Host": "chunkme.example.com", "X-Forwarded-Proto": "https"}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        dir_resp = await client.get("/results", headers=headers)
        assert dir_resp.status_code == 200
        assert (
            '<link rel="canonical" href="https://chunkme.example.com/results" />' in dir_resp.text
        )
        assert '/data/results.json" as="fetch"' in dir_resp.text

        detail_resp = await client.get("/results/my-benchmark-slug", headers=headers)
        assert detail_resp.status_code == 200
        assert (
            '<link rel="canonical" href="https://chunkme.example.com/results/my-benchmark-slug" />'
            in detail_resp.text
        )
        assert "Benchmark Report: my-benchmark-slug" in detail_resp.text
        assert "/data/results.json" not in detail_resp.text

        missing_api = await client.get("/api/v1/does-not-exist")
        assert missing_api.status_code == 404
        assert missing_api.json()["detail"] == "Not Found"


async def test_results_chunked_post_limit_and_rate_limit_and_slug_policy(
    test_app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _InMemoryReportStore()

    async def fake_db_dep() -> AsyncIterator[AsyncSession]:
        yield cast(AsyncSession, object())

    test_app.dependency_overrides[get_db_session] = fake_db_dep
    monkeypatch.setattr("chunk_me.api.v1.results.create_report", store.create_report)

    demo_token, _ = create_access_token(test_settings, "demo", session_id="demo-sec")
    sample_payload = BenchmarkReportPayload(
        runs=[_make_run_entry(eval_a=_make_side_eval(), eval_b=_make_side_eval())],
    ).model_dump(mode="json")

    async def _oversized_stream() -> AsyncIterator[bytes]:
        chunk = b"x" * (1024 * 1024)
        for _ in range(12):
            yield chunk

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://testserver"
    ) as client:
        # Chunked streaming POST without Content-Length exceeding 11 MiB returns 413
        chunked_resp = await client.post(
            "/api/v1/results",
            headers={
                "Authorization": f"Bearer {demo_token}",
                "Content-Type": "application/json",
            },
            content=_oversized_stream(),
        )
        assert chunked_resp.status_code == 413

        # POST /api/v1/results enforces session write rate limit (15 / 60s)
        for idx in range(15):
            ok_resp = await client.post(
                "/api/v1/results",
                headers={"Authorization": f"Bearer {demo_token}"},
                json={
                    "title": f"Rate Limit Report {idx}",
                    "document_filename": "doc.pdf",
                    "payload": sample_payload,
                },
            )
            assert ok_resp.status_code == 201

        limited_resp = await client.post(
            "/api/v1/results",
            headers={"Authorization": f"Bearer {demo_token}"},
            json={
                "title": "Rate Limit Exceeded",
                "document_filename": "doc.pdf",
                "payload": sample_payload,
            },
        )
        assert limited_resp.status_code == 429

    # Real service functions reject non-admin custom slugs and enforce report count limits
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

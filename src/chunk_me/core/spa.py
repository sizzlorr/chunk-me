"""Static Vite SPA serving, immutable asset caching, SEO meta injection, and sitemap routes."""

import html
import json
import re
import urllib.parse
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

from chunk_me.core.config import Settings
from chunk_me.core.logging import get_logger
from chunk_me.core.rate_limit import is_trusted_proxy
from chunk_me.schemas.results import SLUG_PATTERN

_SEO_META_START = "<!-- SEO_META_START -->"
_SEO_META_END = "<!-- SEO_META_END -->"
_SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9.\-:\[\]]+$")


class ImmutableAssetsStaticFiles(StaticFiles):
    """Serve Vite content-hashed assets under ``/assets`` with long-lived caching."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200 and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def _extract_host_without_port(host: str) -> str:
    lowered = host.lower()
    if lowered.startswith("["):
        end_bracket = lowered.find("]")
        if end_bracket != -1:
            return lowered[: end_bracket + 1]
    if ":" in lowered:
        return lowered.rsplit(":", 1)[0]
    return lowered


def resolve_public_origin(request: Request, settings: Settings) -> str:
    """Resolve the public ``scheme://host`` origin safely using config and trusted proxies."""
    if settings.public_base_url:
        return settings.public_base_url

    peer_host = request.client.host if (request.client is not None and request.client.host) else ""
    from_trusted_proxy = is_trusted_proxy(peer_host, settings.trusted_proxy_cidrs)

    if from_trusted_proxy:
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        scheme = forwarded_proto if forwarded_proto in {"http", "https"} else request.url.scheme
        forwarded_host = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
        raw_host = forwarded_host or request.headers.get("host", "").strip() or request.url.netloc
    else:
        scheme = request.url.scheme
        raw_host = request.headers.get("host", "").strip() or request.url.netloc

    fallback_host = settings.allowed_public_hosts[0] if settings.allowed_public_hosts else ""
    clean_host = (
        raw_host if _SAFE_HOST_RE.match(raw_host) else (fallback_host or request.url.netloc)
    )

    if settings.allowed_public_hosts:
        allowed = set(settings.allowed_public_hosts)
        host_lower = clean_host.lower()
        host_only = _extract_host_without_port(clean_host)
        if host_lower not in allowed and host_only not in allowed:
            clean_host = settings.allowed_public_hosts[0]

    return f"{scheme}://{clean_host}".rstrip("/")


def render_seo_meta_block(path: str, origin: str) -> str:
    """Render route-specific canonical, Open Graph, Twitter, and JSON-LD tags."""
    clean_path = "/" + path.strip("/")
    if clean_path == "/results":
        title = "RAG Chunking Strategy Benchmark Results — ChunkMe"
        description = (
            "Interactive head-to-head RAG chunking benchmark across 6 strategies and 30 queries "
            "comparing faithfulness, answer relevancy, latency, and cost."
        )
        og_type = "article"
        canonical_url = f"{origin}/results"
        image_url = f"{origin}/og-results.png"
        image_alt = "ChunkMe Controlled RAG Chunking Strategy Benchmark Results"
        ld_payload: dict[str, str] = {
            "@context": "https://schema.org",
            "@type": "TechArticle",
            "headline": title,
            "description": description,
            "url": canonical_url,
            "image": image_url,
        }
    elif clean_path.startswith("/results/"):
        report_ref = clean_path.removeprefix("/results/").strip("/")
        safe_ref = urllib.parse.quote(report_ref, safe="-_")
        title = (
            f"Benchmark Report: {report_ref} — ChunkMe"
            if SLUG_PATTERN.match(report_ref)
            else "Benchmark Report — ChunkMe"
        )
        description = (
            "Persisted ChunkMe RAG benchmark report with stage latency, cost Pareto, "
            "failure taxonomy, and retrieved chunk / near-miss drill-down."
        )
        og_type = "article"
        canonical_url = f"{origin}/results/{safe_ref}"
        image_url = f"{origin}/og-results.png"
        image_alt = "ChunkMe Persisted RAG Benchmark Report"
        ld_payload = {
            "@context": "https://schema.org",
            "@type": "TechArticle",
            "headline": title,
            "description": description,
            "url": canonical_url,
            "image": image_url,
        }
    else:
        title = "ChunkMe — Adaptive RAG & Model Arena Workbench"
        description = (
            "Side-by-side RAG experimentation workbench comparing chunking strategies, "
            "pgvector + BM25 hybrid retrieval, FlashRank reranking, and LLM-as-a-Judge evaluation."
        )
        og_type = "website"
        canonical_url = f"{origin}/"
        image_url = f"{origin}/og-image.png"
        image_alt = "ChunkMe Adaptive RAG & Model Arena Workbench"
        ld_payload = {
            "@context": "https://schema.org",
            "@type": "SoftwareApplication",
            "name": "ChunkMe",
            "applicationCategory": "DeveloperApplication",
            "operatingSystem": "Web",
            "description": description,
            "url": canonical_url,
            "image": image_url,
        }

    esc_title = html.escape(title, quote=True)
    esc_desc = html.escape(description, quote=True)
    esc_url = html.escape(canonical_url, quote=True)
    esc_img = html.escape(image_url, quote=True)
    esc_alt = html.escape(image_alt, quote=True)
    json_ld = json.dumps(ld_payload, indent=2).replace("</", "<\\/")

    tags = [
        _SEO_META_START,
        f"<title>{esc_title}</title>",
        f'<meta name="description" content="{esc_desc}" />',
        f'<link rel="canonical" href="{esc_url}" />',
        f'<meta property="og:type" content="{og_type}" />',
        '<meta property="og:site_name" content="ChunkMe" />',
        f'<meta property="og:title" content="{esc_title}" />',
        f'<meta property="og:description" content="{esc_desc}" />',
        f'<meta property="og:url" content="{esc_url}" />',
        f'<meta property="og:image" content="{esc_img}" />',
        '<meta property="og:image:width" content="1200" />',
        '<meta property="og:image:height" content="630" />',
        f'<meta property="og:image:alt" content="{esc_alt}" />',
        '<meta name="twitter:card" content="summary_large_image" />',
        f'<meta name="twitter:title" content="{esc_title}" />',
        f'<meta name="twitter:description" content="{esc_desc}" />',
        f'<meta name="twitter:image" content="{esc_img}" />',
        f'<meta name="twitter:image:alt" content="{esc_alt}" />',
        f'<script type="application/ld+json">\n{json_ld}\n    </script>',
    ]
    if clean_path == "/results":
        tags.append(
            '<link rel="preload" href="/data/results.json" as="fetch" crossorigin="anonymous" />'
        )
    tags.append(_SEO_META_END)
    return "\n    ".join(tags)


def inject_route_seo(index_template: str, path: str, origin: str) -> str | None:
    """Replace the SEO marker slice in ``index.html`` for the requested route."""
    start = index_template.find(_SEO_META_START)
    end = index_template.find(_SEO_META_END)
    if start == -1 or end == -1 or start >= end:
        return None
    end_exclusive = end + len(_SEO_META_END)
    return (
        index_template[:start]
        + render_seo_meta_block(path, origin)
        + index_template[end_exclusive:]
    )


def mount_static_spa(application: FastAPI, settings: Settings) -> None:
    """Serve the compiled Vite React SPA and static assets when ``SERVE_STATIC=true``."""
    if not settings.serve_static:
        return

    logger = get_logger(__name__)
    static_root = Path(settings.static_dir).resolve()
    index_html = static_root / "index.html"
    if not index_html.is_file():
        logger.warning("static_spa_dir_missing", static_dir=str(static_root))
        return

    index_template = index_html.read_text(encoding="utf-8")

    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        application.mount(
            "/assets",
            ImmutableAssetsStaticFiles(directory=str(assets_dir)),
            name="spa-assets",
        )

    @application.get("/robots.txt", include_in_schema=False)
    async def robots_txt(request: Request) -> PlainTextResponse:
        """Serve crawler directives pointing to the dynamic sitemap URL."""
        origin = resolve_public_origin(request, settings)
        body = f"User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {origin}/sitemap.xml\n"
        return PlainTextResponse(body)

    @application.get("/sitemap.xml", include_in_schema=False)
    async def sitemap_xml(request: Request) -> Response:
        """Serve XML sitemap for public ChunkMe entrypoints."""
        origin = html.escape(resolve_public_origin(request, settings), quote=True)
        xml_body = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            "  <url>\n"
            f"    <loc>{origin}/</loc>\n"
            "    <changefreq>weekly</changefreq>\n"
            "    <priority>0.8</priority>\n"
            "  </url>\n"
            "  <url>\n"
            f"    <loc>{origin}/results</loc>\n"
            "    <changefreq>weekly</changefreq>\n"
            "    <priority>1.0</priority>\n"
            "  </url>\n"
            "</urlset>\n"
        )
        return Response(content=xml_body, media_type="application/xml; charset=utf-8")

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str, request: Request) -> Response:
        """Serve static files under ``static_dir`` or fall back to ``index.html``."""
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")

        if full_path:
            candidate = (static_root / full_path).resolve()
            if candidate.is_relative_to(static_root) and candidate.is_file():
                return FileResponse(candidate, headers={"Cache-Control": "public, max-age=300"})

        rendered = inject_route_seo(
            index_template, full_path, resolve_public_origin(request, settings)
        )
        if rendered is not None:
            return HTMLResponse(content=rendered, headers={"Cache-Control": "no-cache"})
        return FileResponse(index_html, headers={"Cache-Control": "no-cache"})

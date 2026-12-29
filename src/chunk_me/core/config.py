"""Application configuration loaded via pydantic-settings."""

import ipaddress
import json
import secrets
from functools import lru_cache
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine.url import make_url

from chunk_me.core.model_catalog import FlashRankModel, get_model_spec


class Settings(BaseSettings):
    """Typed runtime configuration validated at application startup."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ChunkMe"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "production"] = "development"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Database (SQLAlchemy asyncpg + Neon-ready pooling; set credentials via .env / DATABASE_URL)
    database_url: SecretStr = SecretStr("postgresql+asyncpg://localhost:5432/chunkme")
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_recycle_seconds: int = Field(default=300, ge=30)

    # Redis (local redis:// or Upstash TLS rediss://)
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")

    # Auth & Security (HF Spaces iframe-compatible Bearer JWT)
    demo_passcode: SecretStr | None = None
    admin_passcode: SecretStr | None = None
    # Ephemeral per-process random fallback for local dev/tests; required explicitly in prod.
    jwt_secret_key: SecretStr = Field(default_factory=lambda: SecretStr(secrets.token_urlsafe(48)))
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_ttl_hours: int = Field(default=24, ge=1, le=720)
    admin_jwt_ttl_hours: int = Field(default=4, ge=1, le=24)
    rate_limit_requests_per_minute: int = Field(default=30, ge=1, le=1000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    health_cache_ttl_seconds: float = Field(default=5.0, ge=0.0, le=60.0)

    # Optional AI & Observability credentials (populated in later milestones)
    gemini_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_project_id: str | None = None
    otel_service_name: str = "chunk-me-api"

    # Ingestion & Embeddings (Milestone 2)
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    max_pdf_pages: int = Field(default=250, ge=1, le=5000)
    pdf_parse_timeout_seconds: float = Field(default=45.0, gt=0.0)
    max_demo_session_documents: int = Field(default=5, ge=1, le=100)
    max_demo_session_reports: int = Field(default=10, ge=1, le=200)
    embedding_model: str = "gemini-embedding-001"
    openrouter_embedding_model: str = "openai/text-embedding-3-small"
    embedding_dimensions: int = Field(default=768, ge=128, le=3072)
    embedding_batch_size: int = Field(default=64, ge=1, le=100)
    embedding_concurrency: int = Field(default=4, ge=1, le=32)
    embedding_cache_ttl_seconds: int = Field(default=60 * 60 * 24 * 7, ge=60)
    embedding_timeout_seconds: float = Field(default=30.0, gt=0.0)

    # Hybrid Retrieval & FlashRank Reranking (Milestone 3 & Milestone 16)
    flashrank_model_name: FlashRankModel = "ms-marco-MiniLM-L-12-v2"
    flashrank_cache_dir: str = ".cache/flashrank"
    flashrank_max_length: int = Field(default=512, ge=64, le=2048)
    flashrank_timeout_seconds: float = Field(default=8.0, gt=0.0)
    flashrank_prewarm: bool = True
    flashrank_max_loaded_models: int = Field(default=2, ge=1, le=5)
    llm_reranker_model: str = "gemini-3.5-flash-lite"
    llm_reranker_timeout_seconds: float = Field(default=15.0, gt=0.0)
    llm_reranker_max_candidate_tokens: int = Field(default=1500, ge=128, le=8192)
    llm_reranker_concurrency: int = Field(default=4, ge=1, le=32)
    retrieval_candidate_multiplier: int = Field(default=4, ge=1, le=20)
    retrieval_min_candidates: int = Field(default=30, ge=5, le=200)
    retrieval_rerank_pool_multiplier: int = Field(default=3, ge=1, le=20)
    retrieval_min_rerank_pool: int = Field(default=20, ge=1, le=200)

    # LangGraph Profiler Agent & Session Lifecycle (Milestone 4)
    profiler_model: str = "gemini-3.5-flash-lite"
    llm_timeout_seconds: float = Field(default=45.0, gt=0.0)
    session_document_ttl_hours: int = Field(default=24, ge=1, le=720)

    # OpenRouter & Dual-Mode Arena (Milestone 5)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_site_url: str = "https://chunkme.local"
    openrouter_app_name: str = "ChunkMe Workbench"
    arena_llm_concurrency: int = Field(default=6, ge=1, le=32)
    arena_stream_timeout_seconds: float = Field(default=90.0, gt=0.0)

    # Observability & Live Arena Evaluation (Milestone 6)
    judge_model: str = "gemini-3.5-flash-lite"
    eval_timeout_seconds: float = Field(default=40.0, gt=0.0)

    # Production Hardening & Single-Container Deployment (Milestone 7)
    serve_static: bool = False
    static_dir: str = "frontend/dist"
    daily_budget_usd_cap: float = Field(default=5.0, ge=0.0)
    session_cleanup_interval_seconds: int = Field(default=21600, ge=10)
    session_cleanup_enabled: bool = True
    stale_index_timeout_seconds: int = Field(default=900, ge=60)
    private_report_ttl_days: int = Field(default=30, ge=1, le=365)
    auto_seed_demo: bool = False

    # PDF Figure Extraction & Multimodal Vision Indexing (Milestone 15)
    vision_primary_model: str = "gemini-3.5-flash-lite"
    vision_fallback_model: str = "openai/gpt-4.1-mini"
    vision_concurrency: int = Field(default=2, ge=1, le=8)
    vision_timeout_seconds: float = Field(default=25.0, gt=0.0)
    vision_cache_ttl_seconds: int = Field(default=60 * 60 * 24 * 7, ge=60)

    # CORS, Public Origin & Iframe compatibility
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://localhost:8000"]
    )
    allow_iframe_embedding: bool = True
    public_base_url: str | None = None
    allowed_public_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    trusted_proxy_cidrs: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "127.0.0.1/32",
            "::1/128",
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
        ]
    )

    @field_validator("trusted_proxy_cidrs", mode="before")
    @classmethod
    def parse_and_validate_trusted_proxy_cidrs(cls, value: Any) -> list[str]:
        """Parse JSON/CSV proxy CIDR lists and validate each IP network or '*' entry."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                loaded = json.loads(stripped)
                if not isinstance(loaded, list):
                    raise ValueError("trusted_proxy_cidrs JSON value must be a list")
                items = [str(part).strip() for part in loaded if str(part).strip()]
            else:
                items = [part.strip() for part in stripped.split(",") if part.strip()]
        elif isinstance(value, list | tuple | set):
            items = [str(part).strip() for part in value if str(part).strip()]
        else:
            raise ValueError("trusted_proxy_cidrs must be a list or comma-separated CIDR string")

        for entry in items:
            if entry == "*":
                continue
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(f"Invalid trusted proxy CIDR '{entry}'") from exc
        return items

    @field_validator("public_base_url", mode="before")
    @classmethod
    def validate_public_base_url(cls, value: Any) -> str | None:
        """Normalize and validate an explicit public ``scheme://host`` origin URL."""
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("public_base_url must be a URL string")
        stripped = value.strip().rstrip("/")
        if not stripped:
            return None
        if any(ch.isspace() for ch in stripped):
            raise ValueError("public_base_url must not contain whitespace")
        parsed = urlsplit(stripped)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError("public_base_url must use http:// or https:// with a valid host")
        if parsed.path or parsed.query or parsed.fragment:
            raise ValueError("public_base_url must not include a path, query, or fragment")
        return f"{parsed.scheme.lower()}://{parsed.netloc}"

    @field_validator("allowed_public_hosts", mode="before")
    @classmethod
    def parse_and_validate_allowed_public_hosts(cls, value: Any) -> list[str]:
        """Parse JSON/CSV allowed public hosts and reject unsafe host characters."""
        if value is None:
            return []
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                loaded = json.loads(stripped)
                if not isinstance(loaded, list):
                    raise ValueError("allowed_public_hosts JSON value must be a list")
                items = [str(part).strip().lower() for part in loaded if str(part).strip()]
            else:
                items = [part.strip().lower() for part in stripped.split(",") if part.strip()]
        elif isinstance(value, list | tuple | set):
            items = [str(part).strip().lower() for part in value if str(part).strip()]
        else:
            raise ValueError("allowed_public_hosts must be a list or comma-separated host string")

        forbidden = set("/\\@?#<>\"'\r\n")
        for host in items:
            if any(ch.isspace() or ch in forbidden for ch in host):
                raise ValueError(f"Invalid allowed public host '{host}'")
        return items

    @field_validator("llm_reranker_model")
    @classmethod
    def validate_llm_reranker_model(cls, value: str) -> str:
        """Validate that the configured LLM listwise reranker belongs to ``MODEL_CATALOG``."""
        if get_model_spec(value) is None:
            raise ValueError(f"Unsupported llm_reranker_model '{value}'.")
        return value

    @field_validator("vision_primary_model", "vision_fallback_model")
    @classmethod
    def validate_vision_model(cls, value: str) -> str:
        """Validate that configured Vision models belong to ``MODEL_CATALOG``."""
        if get_model_spec(value) is None:
            raise ValueError(f"Unsupported vision model '{value}'.")
        return value

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        """Ensure the primary SQLAlchemy DSN uses the asyncpg driver."""
        if not value.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("database_url must start with 'postgresql+asyncpg://'")
        return value

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: SecretStr) -> SecretStr:
        """Accept standard redis:// and Upstash TLS rediss:// connection strings."""
        if not value.get_secret_value().startswith(("redis://", "rediss://")):
            raise ValueError("redis_url must start with 'redis://' or 'rediss://'")
        return value

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        """Require explicit, strong credentials when running in production."""
        if self.app_env == "production":
            if self.debug:
                raise ValueError("debug must be False in production")

            required_fields = (
                "database_url",
                "redis_url",
                "demo_passcode",
                "jwt_secret_key",
                "gemini_api_key",
            )
            missing = [name for name in required_fields if name not in self.model_fields_set]
            if missing:
                raise ValueError(f"Missing explicit production settings: {', '.join(missing)}")

            db_parsed = make_url(self.database_url.get_secret_value())
            raw_sslmode = db_parsed.query.get("sslmode")
            sslmode = raw_sslmode.lower() if isinstance(raw_sslmode, str) else ""
            if sslmode not in {"require", "verify-ca", "verify-full"}:
                raise ValueError("database_url must enable TLS via sslmode in production")

            if not self.redis_url.get_secret_value().startswith("rediss://"):
                raise ValueError("redis_url must use TLS (rediss://) in production")

            demo_secret = (
                self.demo_passcode.get_secret_value().strip()
                if self.demo_passcode is not None
                else ""
            )
            if len(demo_secret) < 8 or "replace-with-" in demo_secret.lower():
                raise ValueError(
                    "demo_passcode must be at least 8 characters and not a placeholder "
                    "in production"
                )
            if self.admin_passcode is not None:
                admin_secret = self.admin_passcode.get_secret_value().strip()
                if len(admin_secret) < 12 or "replace-with-" in admin_secret.lower():
                    raise ValueError(
                        "admin_passcode must be at least 12 characters and not a placeholder "
                        "in production"
                    )
            gemini_secret = (
                self.gemini_api_key.get_secret_value().strip()
                if self.gemini_api_key is not None
                else ""
            )
            if not gemini_secret or "replace-with-" in gemini_secret.lower():
                raise ValueError("gemini_api_key must not be empty or a placeholder in production")
            jwt_secret = self.jwt_secret_key.get_secret_value()
            if len(jwt_secret) < 32 or "replace-with-" in jwt_secret.lower():
                raise ValueError(
                    "jwt_secret_key must be at least 32 characters and not a placeholder "
                    "in production"
                )
            if any(origin.strip() == "*" for origin in self.cors_origins):
                raise ValueError("cors_origins must not contain wildcard '*' in production")
        return self

    @property
    def checkpoint_database_url(self) -> str:
        """Derive a psycopg-compatible DSN for LangGraph's AsyncPostgresSaver.

        SQLAlchemy async requires ``postgresql+asyncpg://``, whereas LangGraph's
        Postgres checkpointer uses ``psycopg`` (``postgresql://``). Preserves
        query parameters such as Neon's ``sslmode=require``.
        """
        parsed = make_url(self.database_url.get_secret_value())
        return parsed.set(drivername="postgresql").render_as_string(hide_password=False)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings loaded from environment / .env."""
    return Settings()

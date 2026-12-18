"""Unit tests for configuration, URL derivation, and Neon/Upstash readiness."""

import ssl

import pytest
from psycopg_pool import AsyncConnectionPool
from pydantic import SecretStr, ValidationError

from chunk_me.core.config import Settings
from chunk_me.core.database import create_checkpoint_pool, prepare_asyncpg_engine_args
from chunk_me.core.security import verify_passcode


def test_checkpoint_database_url_preserves_neon_sslmode() -> None:
    settings = Settings(
        database_url=SecretStr(
            "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb?sslmode=require"
        )
    )
    assert (
        settings.checkpoint_database_url
        == "postgresql://user:pass@ep-cool-123.neon.tech:5432/neondb?sslmode=require"
    )


def test_prepare_asyncpg_engine_args_maps_sslmode_to_connect_args() -> None:
    clean_url, connect_args = prepare_asyncpg_engine_args(
        "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb"
        "?sslmode=require&channel_binding=require"
    )
    assert clean_url == "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb"
    assert connect_args == {"ssl": "require"}


def test_prepare_asyncpg_engine_args_local_url_has_empty_connect_args() -> None:
    clean_url, connect_args = prepare_asyncpg_engine_args(
        "postgresql+asyncpg://chunkme:chunkme@localhost:5432/chunkme"
    )
    assert clean_url == "postgresql+asyncpg://chunkme:chunkme@localhost:5432/chunkme"
    assert connect_args == {}


def test_redis_url_accepts_tls_rediss_scheme() -> None:
    settings = Settings(redis_url=SecretStr("rediss://default:secret@example.upstash.io:6379"))
    assert settings.redis_url.get_secret_value().startswith("rediss://")


def test_invalid_database_and_redis_schemes_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(database_url=SecretStr("postgresql://user:pass@localhost:5432/db"))

    with pytest.raises(ValidationError):
        Settings(redis_url=SecretStr("http://localhost:6379/0"))


def test_default_database_url_has_no_embedded_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = Settings()
    raw_url = settings.database_url.get_secret_value()
    assert raw_url == "postgresql+asyncpg://localhost:5432/chunkme"
    assert "@" not in raw_url


def test_demo_passcode_defaults_to_none_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEMO_PASSCODE", raising=False)
    monkeypatch.delenv("ADMIN_PASSCODE", raising=False)
    settings = Settings()
    assert settings.demo_passcode is None
    assert verify_passcode("chunkme-demo", settings) is None
    assert verify_passcode("", settings) is None


def test_secrets_are_masked_in_settings_repr() -> None:
    settings = Settings(
        database_url=SecretStr("postgresql+asyncpg://dbuser:super_db_secret@host:5432/db"),
        redis_url=SecretStr("rediss://default:super_redis_secret@host:6379"),
        demo_passcode=SecretStr("super_demo_secret"),
        jwt_secret_key=SecretStr("super_jwt_secret_key_at_least_32_characters"),
    )
    rendered = repr(settings)
    for secret in (
        "super_db_secret",
        "super_redis_secret",
        "super_demo_secret",
        "super_jwt_secret_key_at_least_32_characters",
    ):
        assert secret not in rendered


def test_ephemeral_dev_jwt_secret_is_random_per_instance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    first = Settings()
    second = Settings()

    first_secret = first.jwt_secret_key.get_secret_value()
    second_secret = second.jwt_secret_key.get_secret_value()
    assert len(first_secret) >= 32
    assert first_secret != second_secret


def test_production_requires_explicit_credentials_and_strong_jwt_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEBUG", "false")
    for env_key in (
        "DATABASE_URL",
        "REDIS_URL",
        "DEMO_PASSCODE",
        "JWT_SECRET_KEY",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(env_key, raising=False)

    # Missing explicit database_url / redis_url / demo_passcode / jwt_secret_key / gemini_api_key
    with pytest.raises(ValidationError):
        Settings(app_env="production")

    # Missing jwt_secret_key and gemini_api_key
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            database_url=SecretStr(
                "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
            ),
            redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
            demo_passcode=SecretStr("strong-passcode"),
        )

    # Short demo_passcode (< 8 chars)
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            database_url=SecretStr(
                "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
            ),
            redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
            demo_passcode=SecretStr("short"),
            jwt_secret_key=SecretStr("a-very-strong-production-secret-key-32+"),
            gemini_api_key=SecretStr("AIza-test-prod-key"),
        )

    # Short jwt_secret_key
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            database_url=SecretStr(
                "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
            ),
            redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
            demo_passcode=SecretStr("strong-passcode"),
            jwt_secret_key=SecretStr("too-short"),
            gemini_api_key=SecretStr("AIza-test-prod-key"),
        )

    # Missing / blank gemini_api_key
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            database_url=SecretStr(
                "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
            ),
            redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
            demo_passcode=SecretStr("strong-passcode"),
            jwt_secret_key=SecretStr("a-very-strong-production-secret-key-32+"),
            gemini_api_key=SecretStr("   "),
        )

    monkeypatch.setenv("JWT_SECRET_KEY", "a-very-strong-production-secret-key-32+")
    prod_settings = Settings(
        app_env="production",
        database_url=SecretStr(
            "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
        ),
        redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
        demo_passcode=SecretStr("strong-passcode"),
        gemini_api_key=SecretStr("AIza-test-prod-key"),
    )
    assert prod_settings.app_env == "production"


def test_create_checkpoint_pool_enables_neon_pre_ping_and_idle_recycling() -> None:
    settings = Settings(
        database_url=SecretStr(
            "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb?sslmode=require"
        ),
        db_pool_recycle_seconds=300,
    )
    pool = create_checkpoint_pool(settings)

    assert pool.min_size == 0
    assert pool.max_size == 5
    assert pool.max_lifetime == 300.0
    assert pool.max_idle == 180.0
    assert pool._check is AsyncConnectionPool.check_connection
    assert isinstance(pool.kwargs, dict)
    assert pool.kwargs["autocommit"] is True
    assert pool.kwargs["prepare_threshold"] == 0
    assert pool.kwargs["keepalives"] == 1
    assert pool.kwargs["keepalives_idle"] == 30


def test_trusted_proxy_cidrs_parsing_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRUSTED_PROXY_CIDRS", raising=False)
    default_settings = Settings()
    assert "127.0.0.1/32" in default_settings.trusted_proxy_cidrs
    assert "10.0.0.0/8" in default_settings.trusted_proxy_cidrs

    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "127.0.0.1/32, 10.20.0.0/16")
    csv_settings = Settings()
    assert csv_settings.trusted_proxy_cidrs == ["127.0.0.1/32", "10.20.0.0/16"]

    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "*")
    wildcard_settings = Settings()
    assert wildcard_settings.trusted_proxy_cidrs == ["*"]

    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "127.0.0.1/32,not-a-cidr")
    with pytest.raises(ValidationError):
        Settings()


def test_retrieval_settings_cleanup_and_rerank_pool_defaults() -> None:
    """Dead retrieval settings are removed and rerank pool defaults/bounds validate cleanly."""
    settings = Settings()
    assert not hasattr(settings, "retrieval_default_top_k")
    assert not hasattr(settings, "retrieval_rrf_k")
    assert settings.retrieval_rerank_pool_multiplier == 3
    assert settings.retrieval_min_rerank_pool == 20

    custom = Settings(retrieval_rerank_pool_multiplier=5, retrieval_min_rerank_pool=40)
    assert custom.retrieval_rerank_pool_multiplier == 5
    assert custom.retrieval_min_rerank_pool == 40

    with pytest.raises(ValidationError):
        Settings(retrieval_rerank_pool_multiplier=0)
    with pytest.raises(ValidationError):
        Settings(retrieval_min_rerank_pool=250)


def test_admin_passcode_and_admin_jwt_ttl_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", "a-very-strong-production-secret-key-32+")
    with pytest.raises(ValidationError, match="admin_passcode"):
        Settings(
            app_env="production",
            database_url=SecretStr(
                "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
            ),
            redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
            demo_passcode=SecretStr("strong-passcode"),
            admin_passcode=SecretStr("too-short"),
            gemini_api_key=SecretStr("AIza-test-prod-key"),
        )

    prod_admin = Settings(
        app_env="production",
        database_url=SecretStr(
            "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
        ),
        redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
        demo_passcode=SecretStr("strong-passcode"),
        admin_passcode=SecretStr("strong-admin-12+"),
        gemini_api_key=SecretStr("AIza-test-prod-key"),
    )
    assert prod_admin.admin_jwt_ttl_hours == 4

    with pytest.raises(ValidationError):
        Settings(admin_jwt_ttl_hours=0)
    with pytest.raises(ValidationError):
        Settings(admin_jwt_ttl_hours=25)


def test_public_base_url_and_allowed_public_hosts_validation() -> None:
    valid = Settings(
        public_base_url="HTTPS://ChunkMe.Example.com:8443/",
        allowed_public_hosts="ChunkMe.Example.com, localhost:8000",  # type: ignore[arg-type]
    )
    assert valid.public_base_url == "https://ChunkMe.Example.com:8443"
    assert valid.allowed_public_hosts == ["chunkme.example.com", "localhost:8000"]

    json_hosts = Settings(
        allowed_public_hosts='["app.chunkme.dev", "staging.chunkme.dev"]',  # type: ignore[arg-type]
    )
    assert json_hosts.allowed_public_hosts == ["app.chunkme.dev", "staging.chunkme.dev"]

    assert Settings(public_base_url="   ").public_base_url is None

    for bad_url in (
        "ftp://chunkme.example.com",
        "https://chunkme.example.com/subpath",
        "https://chunkme.example.com\r\nX-Injected: 1",
    ):
        with pytest.raises(ValidationError):
            Settings(public_base_url=bad_url)

    for bad_host in ("bad/host", "evil.com@good.com", "host\r\nHeader: 1"):
        with pytest.raises(ValidationError):
            Settings(allowed_public_hosts=[bad_host])


def test_prepare_asyncpg_engine_args_preserves_ssl_verification() -> None:
    _, verify_full_args = prepare_asyncpg_engine_args(
        "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb?sslmode=verify-full"
    )
    verify_full_ctx = verify_full_args["ssl"]
    assert isinstance(verify_full_ctx, ssl.SSLContext)
    assert verify_full_ctx.verify_mode == ssl.CERT_REQUIRED
    assert verify_full_ctx.check_hostname is True

    _, verify_ca_args = prepare_asyncpg_engine_args(
        "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb?sslmode=verify-ca"
    )
    verify_ca_ctx = verify_ca_args["ssl"]
    assert isinstance(verify_ca_ctx, ssl.SSLContext)
    assert verify_ca_ctx.verify_mode == ssl.CERT_REQUIRED
    assert verify_ca_ctx.check_hostname is False


def test_production_rejects_debug_non_tls_urls_placeholders_and_wildcard_cors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", "a-very-strong-production-secret-key-32+")
    base_kwargs: dict[str, object] = {
        "app_env": "production",
        "database_url": SecretStr(
            "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=verify-full"
        ),
        "redis_url": SecretStr("rediss://default:pass@example.upstash.io:6379"),
        "demo_passcode": SecretStr("strong-passcode"),
        "gemini_api_key": SecretStr("AIza-test-prod-key"),
    }

    with pytest.raises(ValidationError, match="debug"):
        Settings(**{**base_kwargs, "debug": True})  # type: ignore[arg-type]

    with pytest.raises(ValidationError, match="sslmode"):
        Settings(
            **{
                **base_kwargs,
                "database_url": SecretStr(
                    "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb"
                ),
            }  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError, match="rediss://"):
        Settings(
            **{
                **base_kwargs,
                "redis_url": SecretStr("redis://localhost:6379/0"),
            }  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError, match="placeholder"):
        Settings(
            **{
                **base_kwargs,
                "demo_passcode": SecretStr("replace-with-strong-passcode"),
            }  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError, match="cors_origins"):
        Settings(**{**base_kwargs, "cors_origins": ["*"]})  # type: ignore[arg-type]

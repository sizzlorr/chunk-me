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


@pytest.mark.parametrize(
    ("url", "expected_url", "expected_ssl"),
    [
        (
            "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb"
            "?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb",
            "require",
        ),
        (
            "postgresql+asyncpg://chunkme:chunkme@localhost:5432/chunkme",
            "postgresql+asyncpg://chunkme:chunkme@localhost:5432/chunkme",
            None,
        ),
        (
            "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb?sslmode=verify-full",
            "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb",
            "verify-full",
        ),
        (
            "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb?sslmode=verify-ca",
            "postgresql+asyncpg://user:pass@ep-cool-123.neon.tech:5432/neondb",
            "verify-ca",
        ),
    ],
)
def test_prepare_asyncpg_engine_args_maps_sslmode(
    url: str,
    expected_url: str,
    expected_ssl: str | None,
) -> None:
    clean_url, connect_args = prepare_asyncpg_engine_args(url)
    assert clean_url == expected_url
    if expected_ssl is None:
        assert connect_args == {}
    elif expected_ssl == "require":
        assert connect_args == {"ssl": "require"}
    else:
        ctx = connect_args["ssl"]
        assert isinstance(ctx, ssl.SSLContext)
        assert ctx.verify_mode == ssl.CERT_REQUIRED
        assert ctx.check_hostname is (expected_ssl == "verify-full")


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


def _valid_prod_kwargs() -> dict[str, object]:
    return {
        "app_env": "production",
        "database_url": SecretStr(
            "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=verify-full"
        ),
        "redis_url": SecretStr("rediss://default:pass@example.upstash.io:6379"),
        "demo_passcode": SecretStr("strong-passcode"),
        "gemini_api_key": SecretStr("AIza-test-prod-key"),
    }


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"demo_passcode": SecretStr("short")}, "demo_passcode"),
        ({"jwt_secret_key": SecretStr("too-short")}, "jwt_secret_key"),
        ({"gemini_api_key": SecretStr("   ")}, "gemini_api_key"),
        ({"admin_passcode": SecretStr("too-short")}, "admin_passcode"),
        ({"debug": True}, "debug"),
        (
            {"database_url": SecretStr("postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb")},
            "sslmode",
        ),
        ({"redis_url": SecretStr("redis://localhost:6379/0")}, "rediss://"),
        ({"demo_passcode": SecretStr("replace-with-strong-passcode")}, "placeholder"),
        ({"cors_origins": ["*"]}, "cors_origins"),
    ],
)
def test_production_validators_reject_unsafe_settings(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, object],
    match: str,
) -> None:
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", "a-very-strong-production-secret-key-32+")
    with pytest.raises(ValidationError, match=match):
        Settings(**{**_valid_prod_kwargs(), **overrides})  # type: ignore[arg-type]


def test_production_accepts_valid_config_and_rejects_empty(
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

    with pytest.raises(ValidationError):
        Settings(app_env="production")

    monkeypatch.setenv("JWT_SECRET_KEY", "a-very-strong-production-secret-key-32+")
    prod_settings = Settings(
        **{**_valid_prod_kwargs(), "admin_passcode": SecretStr("strong-admin-12+")}  # type: ignore[arg-type]
    )
    assert prod_settings.app_env == "production"
    assert prod_settings.admin_jwt_ttl_hours == 4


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


def test_session_cleanup_defaults_and_stale_index_timeout_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SESSION_CLEANUP_INTERVAL_SECONDS", raising=False)
    monkeypatch.delenv("STALE_INDEX_TIMEOUT_SECONDS", raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.session_cleanup_interval_seconds == 21600
    assert settings.stale_index_timeout_seconds == 900

    with pytest.raises(ValidationError):
        Settings(_env_file=None, stale_index_timeout_seconds=30)  # type: ignore[call-arg]

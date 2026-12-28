"""Local-dev-only helper to push a persisted benchmark report to ``PUBLIC_BASE_URL``."""

from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import Settings
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.results import (
    ProdPublishConfigResponse,
    PublishToProdRequest,
    PublishToProdResponse,
)
from chunk_me.services.results.repository import get_report_for_session

_REMOTE_TIMEOUT = httpx.Timeout(60.0, connect=15.0)
_FORWARDED_ERROR_STATUSES = frozenset({400, 401, 403, 413, 422, 429})


class ProdPublishError(Exception):
    """Error raised when pushing a local benchmark report to production fails."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _extract_remote_detail(response: httpx.Response, fallback: str) -> str:
    try:
        payload: Any = response.json()
    except ValueError:
        return fallback
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, str) and detail.strip():
            return detail.strip()
    return fallback


def _build_response(
    data: dict[str, Any],
    *,
    target_base_url: str,
    default_is_public: bool,
    action: str,
) -> PublishToProdResponse:
    raw_id = data.get("id")
    if raw_id is None:
        raise ProdPublishError(502, "Production returned a report payload without an id.")
    try:
        report_id = UUID(str(raw_id))
    except ValueError as exc:
        raise ProdPublishError(502, "Production returned an invalid report id.") from exc

    raw_slug = data.get("slug")
    resolved_slug = raw_slug.strip() if isinstance(raw_slug, str) and raw_slug.strip() else None
    is_public = bool(data.get("is_public", default_is_public))
    path_segment = resolved_slug or str(report_id)
    literal_action: str = "updated" if action == "updated" else "created"
    return PublishToProdResponse(
        id=report_id,
        slug=resolved_slug,
        is_public=is_public,
        target_base_url=target_base_url,
        remote_url=f"{target_base_url}/results/{path_segment}",
        action="updated" if literal_action == "updated" else "created",
    )


def get_prod_publish_config(settings: Settings) -> ProdPublishConfigResponse:
    """Return whether local-dev ``Publish to Prod`` is enabled for the active process."""
    enabled = settings.app_env == "development" and settings.public_base_url is not None
    if not enabled:
        return ProdPublishConfigResponse(
            enabled=False,
            target_base_url=None,
            has_default_passcode=False,
        )
    has_default_passcode = bool(
        settings.admin_passcode and settings.admin_passcode.get_secret_value().strip()
    )
    return ProdPublishConfigResponse(
        enabled=True,
        target_base_url=settings.public_base_url,
        has_default_passcode=has_default_passcode,
    )


def _resolve_prod_passcode(body: PublishToProdRequest, settings: Settings) -> str:
    if body.passcode is not None:
        supplied = body.passcode.get_secret_value().strip()
        if supplied:
            return supplied
    if settings.admin_passcode is not None:
        configured = settings.admin_passcode.get_secret_value().strip()
        if configured:
            return configured
    raise ProdPublishError(
        400,
        "Provide a production admin passcode or configure ADMIN_PASSCODE in .env.",
    )


async def _login_remote(
    client: httpx.AsyncClient,
    *,
    target: str,
    passcode: str,
    require_admin: bool,
) -> str:
    try:
        resp = await client.post(
            f"{target}/api/v1/auth/login",
            json={"passcode": passcode},
        )
    except httpx.HTTPError as exc:
        raise ProdPublishError(
            502,
            f"Could not reach production server at {target}: {type(exc).__name__}",
        ) from exc

    if resp.status_code == 401:
        raise ProdPublishError(401, "Production rejected the admin passcode.")
    if resp.status_code < 200 or resp.status_code >= 300:
        raise ProdPublishError(502, f"Production login failed (HTTP {resp.status_code}).")

    try:
        data: Any = resp.json()
    except ValueError as exc:
        raise ProdPublishError(502, "Production login returned an invalid token payload.") from exc

    if not isinstance(data, dict):
        raise ProdPublishError(502, "Production login returned an invalid token payload.")
    access_token = data.get("access_token")
    role = data.get("role")
    if not isinstance(access_token, str) or not access_token.strip():
        raise ProdPublishError(502, "Production login returned an invalid token payload.")
    if require_admin and role != "admin":
        raise ProdPublishError(
            403,
            "Passcode does not grant admin role on production; public publishing requires an "
            "admin passcode.",
        )
    return access_token


async def _send_publish_requests(
    client: httpx.AsyncClient,
    *,
    target: str,
    passcode: str,
    target_slug: str | None,
    body: PublishToProdRequest,
    create_payload: dict[str, Any],
    update_payload: dict[str, Any],
) -> PublishToProdResponse:
    access_token = await _login_remote(
        client,
        target=target,
        passcode=passcode,
        require_admin=body.is_public,
    )
    headers = {"Authorization": f"Bearer {access_token}"}

    try:
        create_resp = await client.post(
            f"{target}/api/v1/results",
            headers=headers,
            json=create_payload,
        )
    except httpx.HTTPError as exc:
        raise ProdPublishError(
            502,
            f"Could not reach production server at {target}: {type(exc).__name__}",
        ) from exc

    if create_resp.status_code in {200, 201}:
        try:
            created_data: Any = create_resp.json()
        except ValueError as exc:
            raise ProdPublishError(502, "Production returned an invalid report response.") from exc
        if not isinstance(created_data, dict):
            raise ProdPublishError(502, "Production returned an invalid report response.")
        return _build_response(
            created_data,
            target_base_url=target,
            default_is_public=body.is_public,
            action="created",
        )

    if create_resp.status_code == 409:
        if body.overwrite_existing and target_slug:
            try:
                patch_resp = await client.patch(
                    f"{target}/api/v1/results/{quote(target_slug, safe='')}",
                    headers=headers,
                    json=update_payload,
                )
            except httpx.HTTPError as exc:
                raise ProdPublishError(
                    502,
                    f"Could not reach production server at {target}: {type(exc).__name__}",
                ) from exc

            if patch_resp.status_code == 200:
                try:
                    updated_data: Any = patch_resp.json()
                except ValueError as exc:
                    raise ProdPublishError(
                        502,
                        "Production returned an invalid report response.",
                    ) from exc
                if not isinstance(updated_data, dict):
                    raise ProdPublishError(502, "Production returned an invalid report response.")
                return _build_response(
                    updated_data,
                    target_base_url=target,
                    default_is_public=body.is_public,
                    action="updated",
                )

            detail = _extract_remote_detail(
                patch_resp,
                f"Production update failed (HTTP {patch_resp.status_code}).",
            )
            raise ProdPublishError(502, detail)

        slug_label = target_slug or "(unspecified)"
        raise ProdPublishError(
            409,
            f"Slug '{slug_label}' already exists on production. Enable "
            "'Update existing report if slug exists' or choose a different slug.",
        )

    if create_resp.status_code in _FORWARDED_ERROR_STATUSES:
        detail = _extract_remote_detail(
            create_resp,
            f"Production publish rejected (HTTP {create_resp.status_code}).",
        )
        raise ProdPublishError(create_resp.status_code, detail)

    raise ProdPublishError(502, f"Production publish failed (HTTP {create_resp.status_code}).")


async def publish_report_to_prod(
    db: AsyncSession,
    *,
    id_or_slug: str,
    body: PublishToProdRequest,
    session: SessionClaims,
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
) -> PublishToProdResponse:
    """Push a local persisted benchmark report to ``settings.public_base_url``."""
    if settings.app_env != "development":
        raise ProdPublishError(
            403,
            "Publish to production is only available in local development.",
        )
    if not settings.public_base_url:
        raise ProdPublishError(400, "PUBLIC_BASE_URL is not configured.")

    passcode = _resolve_prod_passcode(body, settings)
    report = await get_report_for_session(db, id_or_slug=id_or_slug, session=session)

    target = settings.public_base_url.rstrip("/")
    target_slug = body.slug or report.slug
    create_payload: dict[str, Any] = {
        "title": report.title,
        "slug": target_slug,
        "document_filename": report.document_filename,
        "is_public": body.is_public,
        "conclusions_md": report.conclusions_md,
        "experiment_meta": report.experiment_meta,
        "side_a_label": report.payload.side_a_label,
        "side_b_label": report.payload.side_b_label,
        "payload": report.payload.model_dump(mode="json"),
    }
    update_payload: dict[str, Any] = {
        "title": report.title,
        "is_public": body.is_public,
        "conclusions_md": report.conclusions_md,
        "experiment_meta": report.experiment_meta,
    }

    if http_client is not None:
        return await _send_publish_requests(
            http_client,
            target=target,
            passcode=passcode,
            target_slug=target_slug,
            body=body,
            create_payload=create_payload,
            update_payload=update_payload,
        )

    async with httpx.AsyncClient(timeout=_REMOTE_TIMEOUT) as client:
        return await _send_publish_requests(
            client,
            target=target,
            passcode=passcode,
            target_slug=target_slug,
            body=body,
            create_payload=create_payload,
            update_payload=update_payload,
        )

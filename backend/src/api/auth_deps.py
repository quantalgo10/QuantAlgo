"""
Shared auth dependencies for trading/session mutations.

Accepts either:
  - X-API-Key matching configured API_KEY
  - X-Session-Id of a live user login session
  - ALLOW_INSECURE_LOCAL=1 on localhost in non-production only
"""
from __future__ import annotations

import logging
import os

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)


def _request_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"


async def require_user_session_or_api_key(request: Request) -> bool:
    """Protect start/stop/square-off style endpoints used by the logged-in UI."""
    provided_key = (request.headers.get("X-API-Key") or "").strip()
    expected_key = (os.getenv("API_KEY") or "").strip()
    placeholder = {"", "change_me_before_production"}
    is_production = os.getenv("ENVIRONMENT", "development").lower() == "production"
    remote_ip = _request_ip(request)

    if expected_key not in placeholder and provided_key == expected_key:
        return True

    session_id = (
        request.headers.get("X-Session-Id")
        or request.headers.get("X-Session-ID")
        or ""
    ).strip()
    if session_id:
        try:
            from src.data.user_repository import get_repository

            repo = get_repository()
            if repo.touch_session(session_id):
                return True
        except Exception as exc:
            logger.warning(f"[AUTH] session validation error: {exc}")

    allow_insecure = (
        not is_production
        and os.getenv("ALLOW_INSECURE_LOCAL", "0").lower() in {"1", "true", "yes"}
        and remote_ip in {"127.0.0.1", "::1"}
    )
    if allow_insecure:
        logger.warning(
            "[AUTH] ALLOW_INSECURE_LOCAL — bypassing session/API key on localhost (DEV ONLY)"
        )
        return True

    logger.warning(
        f"[AUTH] Unauthorized session route from {remote_ip} "
        f"(key={'yes' if provided_key else 'no'}, session={'yes' if session_id else 'no'})"
    )
    raise HTTPException(status_code=401, detail="Unauthorized")

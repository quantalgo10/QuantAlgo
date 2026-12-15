"""Broker integration endpoints (AngelOne SmartAPI)."""
from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timedelta
from typing import Any, Optional
from urllib.parse import quote

import requests
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse, HTMLResponse
from pydantic import BaseModel

from src.data.user_repository import UserRepository, get_repository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/brokers", tags=["Brokers"])

ANGEL_LOGIN_URL = os.getenv("ANGELONE_LOGIN_URL", "https://smartapi.angelbroking.com/publisher-login")
ANGEL_SESSION_URL = os.getenv("ANGELONE_SESSION_URL", "https://smartapi.angelbroking.com/v4/token")
ANGEL_API_KEY = os.getenv("ANGELONE_API_KEY")
ANGEL_API_SECRET = os.getenv("ANGELONE_API_SECRET")
PUBLIC_API_BASE = os.getenv("PUBLIC_API_BASE_URL", "http://localhost:8000")
FRONTEND_BASE_URL = os.getenv("FRONTEND_APP_URL", "http://localhost:5173")

BROKER_CODE = "angelone"


def get_repo() -> UserRepository:
    return get_repository()


class BrokerLoginRequest(BaseModel):
    username: str


class BrokerDisconnectRequest(BaseModel):
    username: str


def _assert_credentials() -> None:
    if not ANGEL_API_KEY or not ANGEL_API_SECRET:
        raise HTTPException(status_code=500, detail="AngelOne API credentials are not configured")


def _build_callback_url(state_token: str) -> str:
    base = PUBLIC_API_BASE.rstrip("/")
    return f"{base}/api/brokers/angel/callback?state={state_token}"


@router.post("/angel/login-url")
async def angel_login_url(
    payload: BrokerLoginRequest,
    repo: UserRepository = Depends(get_repo),
):
    _assert_credentials()
    user_row = repo.get_user_by_username(payload.username)
    if not user_row:
        raise HTTPException(status_code=404, detail="Unknown username")

    state_token = secrets.token_urlsafe(24)
    repo.upsert_broker_state(payload.username, BROKER_CODE, state_token)

    callback_url = _build_callback_url(state_token)
    encoded_callback = quote(callback_url, safe="")
    login_url = f"{ANGEL_LOGIN_URL}?api_key={ANGEL_API_KEY}&redirect_url={encoded_callback}"

    logger.info("AngelOne login initialized for %s", payload.username)
    return {"url": login_url}


def _parse_expiry(raw_value: Optional[str]) -> Optional[datetime]:
    if not raw_value:
        return None
    try:
        # SmartAPI sometimes returns epoch seconds, other times ISO strings
        if raw_value.isdigit():
            return datetime.utcfromtimestamp(int(raw_value))
        return datetime.fromisoformat(raw_value.replace("Z", "+00:00"))
    except Exception:
        return datetime.utcnow() + timedelta(hours=24)


def _exchange_request_token(request_token: str) -> dict[str, Any]:
    _assert_credentials()
    payload = {
        "apiKey": ANGEL_API_KEY,
        "apiSecret": ANGEL_API_SECRET,
        "requestToken": request_token,
    }
    try:
        response = requests.post(
            ANGEL_SESSION_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        logger.exception("AngelOne token exchange failed")
        raise HTTPException(status_code=502, detail="AngelOne request failed") from exc
    except ValueError as exc:  # JSON decode
        logger.exception("AngelOne token parsing failed")
        raise HTTPException(status_code=502, detail="Invalid response from AngelOne") from exc

    if isinstance(data, dict) and not data.get("status", True):
        raise HTTPException(status_code=400, detail=data.get("message", "AngelOne rejected token"))

    return data


@router.get("/angel/callback", response_class=HTMLResponse)
async def angel_callback(
    request_token: Optional[str] = Query(default=None),
    auth_token: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
):
    """
    Handle Angel One Publisher API callback.
    Returns HTML with client-side redirect for better reliability.
    """
    print("ANGEL CALLBACK RECEIVED")  # Debug print
    
    # Use explicit URL construction to avoid env var issues
    base_url = os.getenv(
        "FRONTEND_APP_URL",
        os.getenv("QUANTALGO_APP_URL", "https://quantalgo.rudrapriyam.in"),
    ).rstrip('/')
    redirect_url = f"{base_url}/broker-success?status=success&broker=angelone"
    
    # Check for errors
    if error:
        redirect_url = f"{base_url}/broker-success?status=error&reason={error}"
    elif not (auth_token or request_token):
        redirect_url = f"{base_url}/broker-success?status=error&reason=missing_token"

    return f"""
    <html>
        <head>
            <title>QuantAlgo - Broker Connected</title>
            <meta http-equiv="refresh" content="2;url={redirect_url}" />
            <style>
                body {{ font-family: -apple-system, sans-serif; background: #0f172a; color: white; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }}
                .card {{ background: #1e293b; padding: 2rem; border-radius: 1rem; text-align: center; border: 1px solid #334155; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.5); }}
                h1 {{ color: #a78bfa; margin-bottom: 0.5rem; }}
                p {{ color: #94a3b8; }}
                .loader {{ border: 3px solid #334155; border-top: 3px solid #a78bfa; border-radius: 50%; width: 24px; height: 24px; animation: spin 1s linear infinite; margin: 1rem auto; }}
                @keyframes spin {{ 0% {{ transform: rotate(0deg); }} 100% {{ transform: rotate(360deg); }} }}
            </style>
        </head>
        <body>
            <div class="card">
                <h1>Broker Connected!</h1>
                <div class="loader"></div>
                <p>Redirecting you back to settings...</p>
                <p style="font-size: 0.8rem; opacity: 0.7">If not redirected automatically, <a href="{redirect_url}" style="color: #a78bfa">click here</a>.</p>
            </div>
            <script>
                setTimeout(function() {{
                    window.location.href = "{redirect_url}";
                }}, 1500);
            </script>
        </body>
    </html>
    """


@router.get("/angel/status")
async def angel_status(
    username: str = Query(..., description="QuantAlgo username"),
    repo: UserRepository = Depends(get_repo),
):
    record = repo.get_broker_status(username, BROKER_CODE)
    if not record:
        return {"linked": False, "broker": BROKER_CODE}

    return {
        "linked": bool(record.get("linked_at")),
        "broker": BROKER_CODE,
        "linked_at": record.get("linked_at").isoformat() if record.get("linked_at") else None,
        "expires_at": record.get("expires_at").isoformat() if record.get("expires_at") else None,
        "has_access_token": bool(record.get("has_access_token")),
        "metadata": record.get("metadata"),
    }


@router.post("/angel/disconnect")
async def angel_disconnect(
    payload: BrokerDisconnectRequest,
    repo: UserRepository = Depends(get_repo),
):
    repo.clear_broker_credentials(payload.username, BROKER_CODE)
    return {"success": True}

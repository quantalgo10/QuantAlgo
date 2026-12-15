"""Fix Angel's SmartAPI client address headers.

smartapi-python always sends X-ClientPublicIP=106.193.147.98 and
X-ClientLocalIP=127.0.0.1 (class-level try/finally hard-codes those values;
constructor args are ignored). Call apply_real_client_address() immediately
after SmartConnect(...).

Prefer explicit env (VPS / Angel static IP) over ipify — Docker often mis-detects.
"""
from __future__ import annotations

import logging
import os
import socket

import requests

logger = logging.getLogger(__name__)

_public_ip = None


def _resolve_public_ip() -> str | None:
    """Return the public IP Angel should see for this runtime."""
    for key in (
        "CLIENT_PUBLIC_IP",
        "ANGEL_TRADING_STATIC_IP",
        "VPS_IP",
        "PUBLIC_IP",
    ):
        value = (os.getenv(key) or "").strip()
        if value and value.replace(".", "").isdigit():
            return value
        # allow normal IPv4 with dots
        if value and all(part.isdigit() and 0 <= int(part) <= 255 for part in value.split(".")) and value.count(".") == 3:
            return value

    try:
        return requests.get("https://api.ipify.org", timeout=5).text.strip()
    except Exception as exc:
        logger.warning("Could not detect public IP via ipify: %s", exc)
        return None


def _resolve_local_ip() -> str:
    env_local = (os.getenv("CLIENT_LOCAL_IP") or "").strip()
    if env_local:
        return env_local
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def apply_real_client_address(api) -> None:
    """Overwrite the SDK's hard-coded client IPs with this machine's addresses."""
    global _public_ip
    local_ip = _resolve_local_ip()
    if not _public_ip:
        _public_ip = _resolve_public_ip()

    if _public_ip:
        api.clientPublicIp = _public_ip
        api.clientPublicIP = _public_ip

    api.clientLocalIp = local_ip
    api.clientLocalIP = local_ip

    logger.info(
        "Angel client address set public=%s local=%s",
        getattr(api, "clientPublicIp", ""),
        local_ip,
    )

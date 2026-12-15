"""The SDK hard-codes a fake client IP. Our helper must replace it before any call."""
import socket

from src.brokers import angel_client


class _Api:
    clientPublicIp = "106.193.147.98"
    clientLocalIp = "127.0.0.1"
    clientPublicIP = "106.193.147.98"
    clientLocalIP = "127.0.0.1"


def test_apply_real_client_address_replaces_sdk_defaults(monkeypatch):
    angel_client._public_ip = None
    monkeypatch.setattr(socket, "gethostbyname", lambda _host: "192.168.1.13")

    class _Resp:
        text = "203.0.113.10"

    monkeypatch.setattr(angel_client.requests, "get", lambda *a, **k: _Resp())
    api = _Api()
    angel_client.apply_real_client_address(api)
    assert api.clientPublicIp == "203.0.113.10"
    assert api.clientPublicIP == "203.0.113.10"
    assert api.clientLocalIp == "192.168.1.13"
    assert api.clientLocalIP == "192.168.1.13"


def test_public_ip_lookup_failure_still_sets_local(monkeypatch):
    angel_client._public_ip = None
    monkeypatch.setattr(socket, "gethostbyname", lambda _host: "10.0.0.5")
    monkeypatch.delenv("CLIENT_PUBLIC_IP", raising=False)
    monkeypatch.delenv("ANGEL_TRADING_STATIC_IP", raising=False)
    monkeypatch.delenv("VPS_IP", raising=False)
    monkeypatch.delenv("PUBLIC_IP", raising=False)

    def _boom(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(angel_client.requests, "get", _boom)
    api = _Api()
    angel_client.apply_real_client_address(api)
    assert api.clientPublicIp == "106.193.147.98"
    assert api.clientLocalIp == "10.0.0.5"


def test_env_vps_ip_preferred_over_ipify(monkeypatch):
    angel_client._public_ip = None
    monkeypatch.setenv("ANGEL_TRADING_STATIC_IP", "5.223.57.161")
    monkeypatch.setattr(socket, "gethostbyname", lambda _host: "172.18.0.5")

    class _Resp:
        text = "203.0.113.10"

    monkeypatch.setattr(angel_client.requests, "get", lambda *a, **k: _Resp())
    api = _Api()
    angel_client.apply_real_client_address(api)
    assert api.clientPublicIp == "5.223.57.161"
    assert api.clientPublicIP == "5.223.57.161"

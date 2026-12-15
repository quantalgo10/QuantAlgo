"""
Single-session policy: Angel allows one active session per API key + client code.
A second generateSession() invalidates the first session and the WebSocket on it,
so the feed must never log in again while today's session is still valid.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.ws_handler import crude_atm_websocket as ws_mod
from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket


def _ws_with_session(session_day):
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.api_key = "k"
    ws.client_code = "C1"
    ws.password = "p"
    ws.totp_secret = "JBSWY3DPEHPK3PXP"
    ws.app = SimpleNamespace()
    ws.sio = MagicMock()
    ws.live_engine = None
    ws.smartapi = MagicMock(name="existing_smartapi")
    ws.jwt_token = "Bearer existing.jwt"
    ws.feed_token = "feed-existing"
    ws._session_day = session_day
    return ws


def _fresh_login_mocks():
    fake_smart = MagicMock(name="new_smartapi")
    fake_smart.generateSession.return_value = {
        "status": True,
        "data": {"jwtToken": "Bearer new.jwt", "feedToken": "feed-new", "refreshToken": "r"},
    }
    return fake_smart


def test_login_reuses_todays_session_without_generate_session():
    ws = _ws_with_session(datetime.now().date())
    existing = ws.smartapi

    with patch.object(ws_mod, "SmartConnect") as sc_cls:
        assert ws.login() is True

    existing.generateSession.assert_not_called()
    sc_cls.assert_not_called()
    assert ws.smartapi is existing


def test_login_relogs_when_session_is_from_a_previous_day():
    yesterday = datetime.now().date() - timedelta(days=1)
    ws = _ws_with_session(yesterday)
    existing = ws.smartapi
    existing.generateSession.return_value = _fresh_login_mocks().generateSession.return_value

    with patch.object(ws_mod, "get_angel_greeks_api", return_value=MagicMock()), \
         patch.object(ws_mod, "Broker", return_value=MagicMock()):
        assert ws.login() is True

    # Same SmartConnect object is reused, so the Broker sees the new tokens too.
    existing.generateSession.assert_called_once()
    assert ws.smartapi is existing


def test_forced_login_reuses_smartconnect_object():
    ws = _ws_with_session(datetime.now().date())
    existing = ws.smartapi
    existing.generateSession.return_value = _fresh_login_mocks().generateSession.return_value

    with patch.object(ws_mod, "SmartConnect") as sc_cls, \
         patch.object(ws_mod, "get_angel_greeks_api", return_value=MagicMock()), \
         patch.object(ws_mod, "Broker", return_value=MagicMock()):
        assert ws.login(force=True) is True

    sc_cls.assert_not_called()
    existing.generateSession.assert_called_once()


def test_first_login_creates_smartconnect_and_records_session_day():
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.api_key = "k"
    ws.client_code = "C1"
    ws.password = "p"
    ws.totp_secret = "JBSWY3DPEHPK3PXP"
    ws.app = SimpleNamespace()
    ws.sio = MagicMock()
    ws.live_engine = None
    fake_smart = _fresh_login_mocks()

    with patch.object(ws_mod, "SmartConnect", return_value=fake_smart) as sc_cls, \
         patch.object(ws_mod, "get_angel_greeks_api", return_value=MagicMock()), \
         patch.object(ws_mod, "Broker", return_value=MagicMock()):
        assert ws.login() is True

    sc_cls.assert_called_once()
    assert ws._session_day == datetime.now().date()

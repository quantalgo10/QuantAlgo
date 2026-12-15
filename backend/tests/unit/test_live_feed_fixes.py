"""
Regression tests for live-market feed, AG8001 token-prefix, and instrument-upsert fixes.
"""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.brokers.broker import Broker
from src.ws_handler import crude_atm_websocket as ws_mod
from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket


def test_ws_login_strips_bearer_prefix_before_set_access_token():
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.api_key = "k"
    ws.client_code = "C1"
    ws.password = "p"
    ws.totp_secret = "JBSWY3DPEHPK3PXP"
    ws.app = SimpleNamespace()
    ws.sio = MagicMock()
    ws.live_engine = None

    fake_smart = MagicMock()
    fake_smart.generateSession.return_value = {
        "status": True,
        "data": {
            "jwtToken": "Bearer raw.jwt.token",
            "feedToken": "feed123",
            "refreshToken": "ref123",
        },
    }

    with patch.object(ws_mod, "SmartConnect", return_value=fake_smart), \
         patch.object(ws_mod, "get_angel_greeks_api", return_value=MagicMock()), \
         patch.object(ws_mod, "Broker", return_value=MagicMock()):
        assert ws.login() is True

    fake_smart.setAccessToken.assert_called_once_with("raw.jwt.token")


def test_broker_refresh_session_strips_bearer_prefix():
    fake_smart = MagicMock()
    fake_smart.generateSession.return_value = {
        "status": True,
        "data": {
            "jwtToken": "Bearer refreshed.jwt.token",
            "feedToken": "feed456",
            "refreshToken": "ref456",
        },
    }
    broker = Broker(fake_smart)
    broker._login_params = {
        "client_code": "C1",
        "password": "p",
        "totp_secret": "JBSWY3DPEHPK3PXP",
    }

    with patch("src.brokers.angel_greeks.get_angel_greeks_api", return_value=MagicMock()):
        assert broker._refresh_session() is True

    fake_smart.setAccessToken.assert_called_once_with("refreshed.jwt.token")


def test_broker_get_positions_backs_off_after_failed_init():
    fake_smart = MagicMock()
    broker = Broker(fake_smart)
    broker._positions_initialized = False
    broker.initialize_positions = MagicMock(return_value=False)

    # First call attempts init; rapid subsequent calls within 30s must NOT hammer getPosition
    broker.get_positions(force_refresh=False)
    broker.get_positions(force_refresh=False)
    broker.get_positions(force_refresh=False)
    assert broker.initialize_positions.call_count == 1


def test_bootstrap_historical_defaults_to_ce_pe_only_short_window():
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.smartapi = MagicMock()
    ws.smartapi.getCandleData.return_value = {"status": True, "data": []}
    ws.token_type_map = {"26000": "SPOT", "47895": "CE", "47896": "PE"}
    ws.symbol_manager = SimpleNamespace(exchange="NFO", spot_exchange="NSE")
    ws.tick_buffer = []
    ws.strategy_ce = None
    ws.strategy_pe = None
    ws._bootstrap_retry_scheduled = True  # don't spawn Timer in unit test

    with patch.dict(
        "os.environ",
        {"ANGEL_BOOTSTRAP_GAP_SEC": "0", "ANGEL_BOOTSTRAP_MINUTES": "90"},
        clear=False,
    ):
        with patch("src.ws_handler.crude_atm_websocket.time.sleep", return_value=None):
            ws.bootstrap_historical_data()

    calls = [c.args[0] for c in ws.smartapi.getCandleData.call_args_list]
    tokens = {c["symboltoken"] for c in calls}
    assert tokens == {"47895", "47896"}  # CE/PE only — no SPOT
    assert all(c["exchange"] == "NFO" for c in calls)
    # Primary window ~90 minutes (IST); may also attempt previous session
    from datetime import datetime
    primary = [c for c in calls if c["symboltoken"] == "47895"][0]
    start = datetime.strptime(primary["fromdate"], "%Y-%m-%d %H:%M")
    end = datetime.strptime(primary["todate"], "%Y-%m-%d %H:%M")
    assert 30 <= (end - start).total_seconds() / 60 <= 180


def test_angel_history_windows_use_ist_not_server_local():
    """VPS is UTC — Angel fromdate/todate must still be Asia/Kolkata wall clock."""
    import pytz
    from datetime import datetime, timedelta

    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ist = pytz.timezone("Asia/Kolkata")
    # Simulate "now" mid-session IST while server could be UTC
    fake_now = ist.localize(datetime(2026, 12, 9, 10, 5, 0))
    with patch("src.ws_handler.crude_atm_websocket._now_ist", return_value=fake_now):
        windows = ws._angel_history_windows(90, "NFO")
    assert windows
    start, end = windows[0]
    assert end.tzinfo is not None
    assert str(end.tzinfo) in ("Asia/Kolkata", "IST") or end.utcoffset() == timedelta(hours=5, minutes=30)
    assert end.hour == 10 and end.minute == 5
    # Primary window clamps to cash open (09:15) — 10:05−90m would be pre-open
    assert start.hour == 9 and start.minute == 15
    assert (end - start).total_seconds() / 60 == 50
    # Near open / force path also attaches prior weekday session
    assert len(windows) >= 2


def test_bootstrap_historical_spot_uses_nse_when_requested():
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.smartapi = MagicMock()
    ws.smartapi.getCandleData.return_value = {"status": True, "data": []}
    ws.token_type_map = {"26000": "SPOT", "47895": "CE"}
    ws.symbol_manager = SimpleNamespace(exchange="NFO", spot_exchange="NSE")
    ws.tick_buffer = []
    ws.strategy_ce = None
    ws.strategy_pe = None
    ws._bootstrap_retry_scheduled = True

    with patch.dict("os.environ", {"ANGEL_BOOTSTRAP_GAP_SEC": "0"}, clear=False):
        with patch("src.ws_handler.crude_atm_websocket.time.sleep", return_value=None):
            ws.bootstrap_historical_data(token_types=("SPOT", "CE"))

    calls = [c.args[0] for c in ws.smartapi.getCandleData.call_args_list]
    by_tok = {c["symboltoken"]: c["exchange"] for c in calls}
    assert by_tok["26000"] == "NSE"
    # Index SPOT also tries REST candle alias when WS token returns empty
    assert by_tok.get("99926000") == "NSE"
    assert by_tok["47895"] == "NFO"


def test_bootstrap_retries_on_angel_rate_limit_then_succeeds():
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.smartapi = MagicMock()
    # First call rate-limited, second returns one bar
    bar = ["2026-12-04T09:30:00+05:30", 100, 101, 99, 100.5, 10]
    ws.smartapi.getCandleData.side_effect = [
        Exception("Couldn't parse JSON: b'Access denied because of exceeding access rate'"),
        {"status": True, "data": [bar]},
    ]
    ws.token_type_map = {"47895": "CE"}
    ws.symbol_manager = SimpleNamespace(exchange="NFO", spot_exchange="NSE")
    ws.tick_buffer = []
    ws.strategy_ce = MagicMock()
    ws.strategy_ce.bootstrap_candles = MagicMock(return_value=True)
    ws.strategy_pe = None
    ws._bootstrap_retry_scheduled = True

    with patch.dict("os.environ", {"ANGEL_BOOTSTRAP_GAP_SEC": "0"}, clear=False):
        with patch("src.ws_handler.crude_atm_websocket.time.sleep", return_value=None):
            ws.bootstrap_historical_data(token_types=("CE",))

    assert ws.smartapi.getCandleData.call_count == 2
    ws.strategy_ce.bootstrap_candles.assert_called_once()


def test_indicator_bootstrap_skips_angel_when_local_candles_enough():
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.smartapi = MagicMock()
    ws.token_type_map = {"1": "CE", "2": "PE"}
    ws.strategy_ce = SimpleNamespace(data=list(range(30)))
    ws.strategy_pe = SimpleNamespace(data=list(range(30)))
    ws._bootstrap_candles_from_recorded_ticks = MagicMock(return_value=2)
    ws.bootstrap_historical_data = MagicMock()

    ws._bootstrap_indicator_candles()

    ws._bootstrap_candles_from_recorded_ticks.assert_called_once()
    ws.bootstrap_historical_data.assert_not_called()


def test_historical_bootstrap_hybrid_is_wired_at_startup_and_phase2():
    """Phase-2: history then CE/PE subscribe; startup may still defer Angel until CE/PE exist."""
    src = Path(__file__).resolve().parents[2] / "src" / "ws_handler" / "crude_atm_websocket.py"
    text = src.read_text(encoding="utf-8")
    assert "_phase2_history_then_subscribe" in text
    assert "self._bootstrap_indicator_candles(defer_angel=False)" in text
    assert "Phase 2 step 1/3" in text
    assert "Phase 2 step 2/3" in text
    assert "_bootstrap_candles_from_questdb" in text
    assert "ENABLE_HISTORICAL_BOOTSTRAP" in text
    assert "ANGEL_BOOTSTRAP_MINUTES" in text
    assert "token_types=('CE', 'PE')" in text or 'token_types=("CE", "PE")' in text


def test_deferred_angel_not_scheduled_before_ce_pe():
    """SPOT-only startup must not consume the deferred-Angel slot before Phase-2."""
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.token_type_map = {"999": "SPOT"}
    ws.strategy_ce = SimpleNamespace(data=[])
    ws.strategy_pe = SimpleNamespace(data=[])
    ws._angel_bootstrap_deferred = False

    ws._schedule_deferred_angel_bootstrap(delay_sec=10)

    assert ws._angel_bootstrap_deferred is False


def test_phase2_history_then_subscribe_order():
    """ATM CE/PE: Angel history runs before websocket.subscribe; OC last."""
    ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
    ws.instrument_name = "NIFTY"
    ws.atm_strike = 25650
    ws.ce_info = {"token": "1"}
    ws.pe_info = {"token": "2"}
    ws.websocket = MagicMock()
    ws._angel_bootstrap_deferred = False
    ws._phase2_subscribed = False
    # Gate passes immediately (≥20 bars)
    ws.strategy_ce = SimpleNamespace(data=list(range(25)))
    ws.strategy_pe = SimpleNamespace(data=list(range(25)))
    order = []

    def _boot(defer_angel=False):
        order.append(("history", defer_angel))

    def _sub(*args, **kwargs):
        order.append(("subscribe", args[0] if args else None))

    def _oc():
        order.append(("oc",))

    ws._bootstrap_indicator_candles = _boot
    ws._run_angel_candle_bootstrap = MagicMock()
    ws._publish_streaming_subscription_metrics = MagicMock()
    ws.websocket.subscribe = _sub
    ws._schedule_option_chain_subscribe = _oc

    with patch.dict(
        "os.environ",
        {"PHASE2_OC_GAP_SEC": "0", "PHASE2_ANGEL_PREWAIT_SEC": "0", "PHASE2_HISTORY_GATE_SEC": "30"},
        clear=False,
    ):
        with patch("src.ws_handler.crude_atm_websocket.time.sleep", return_value=None):
            ws._phase2_history_then_subscribe(
                [{"exchangeType": 2, "tokens": ["1"]}, {"exchangeType": 2, "tokens": ["2"]}]
            )

    assert order[0] == ("history", False)
    assert order[1][0] == "subscribe"
    assert order[2] == ("oc",)
    assert ws._phase2_subscribed is True


def test_instrument_loader_upserts_symbol_on_token_conflict():
    src = Path(__file__).resolve().parents[2] / "src" / "data" / "instrument_loader.py"
    text = src.read_text(encoding="utf-8")
    assert "ON CONFLICT (token) DO UPDATE SET updated_date = EXCLUDED.updated_date" not in text
    assert "symbol = EXCLUDED.symbol" in text

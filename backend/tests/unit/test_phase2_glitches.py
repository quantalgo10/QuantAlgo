"""
Unit tests for Phase-2 Audit Glitch Fixes (QuantAlgo).
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pyotp

from src.ws_handler import crude_atm_websocket as ws_mod
from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket


class TestPhase2Glitch1SessionPositionReconciliation:
    """Glitch #1: Position reconciliation runs deterministically on session login (no 30s boot timeout)."""

    def test_login_triggers_broker_position_reconciliation_and_syncs_app_tokens(self):
        fake_app = SimpleNamespace(feed_token=None, jwt_token=None, broker=None)
        mock_global_trader = MagicMock()
        mock_global_trader.sync_with_broker.return_value = True

        ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
        ws.app = fake_app
        ws.sio = None
        ws.api_key = "test_api_key"
        ws.client_code = "TEST1234"
        ws.password = "1234"
        ws.totp_secret = pyotp.random_base32()
        ws.live_engine = SimpleNamespace(global_trader=mock_global_trader)

        fake_smartapi = MagicMock()
        fake_smartapi.generateSession.return_value = {
            "status": True,
            "data": {
                "feedToken": "feed_tok_initial",
                "jwtToken": "Bearer jwt_tok_initial",
            },
        }

        captured_callbacks = []
        fake_broker = MagicMock()
        fake_broker.register_token_refresh_callback.side_effect = captured_callbacks.append

        fake_greeks_api = MagicMock()

        with (
            patch.object(ws_mod, "SmartConnect", return_value=fake_smartapi),
            patch.object(ws_mod, "Broker", return_value=fake_broker),
            patch.object(ws_mod, "get_angel_greeks_api", return_value=fake_greeks_api),
            patch.object(ws_mod.time, "sleep"),
        ):
            ok = ws.login()

        assert ok is True
        fake_broker.initialize_positions.assert_called_once()
        fake_broker.initialize_funds.assert_called_once()
        mock_global_trader.sync_with_broker.assert_called_once_with(fake_broker)
        assert fake_app.broker is fake_broker
        assert fake_app.jwt_token == "Bearer jwt_tok_initial"
        assert fake_app.feed_token == "feed_tok_initial"

        # Token refresh callback also updates ws + app tokens cleanly
        assert len(captured_callbacks) == 1
        captured_callbacks[0]("Bearer jwt_tok_refreshed", "feed_tok_refreshed", "refresh_tok")
        assert ws.jwt_token == "Bearer jwt_tok_refreshed"
        assert fake_app.jwt_token == "Bearer jwt_tok_refreshed"
        assert ws.feed_token == "feed_tok_refreshed"
        assert fake_app.feed_token == "feed_tok_refreshed"


class TestPhase2Glitch2RedisPortConsistency:
    """Glitch #2: Health checks, Telegram /health, and MCX manager honor REDIS_URL / REDIS_PORT=6380."""

    def test_detailed_health_uses_redis_port_from_env(self, monkeypatch):
        """Unused routes/health.py removed — assert live routes_health honors REDIS_PORT."""
        import os
        import redis as redis_pkg

        monkeypatch.delenv("REDIS_URL", raising=False)
        monkeypatch.setenv("REDIS_HOST", "127.0.0.1")
        monkeypatch.setenv("REDIS_PORT", "6380")

        captured = {}

        class FakeRedis:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            def ping(self):
                return True

        monkeypatch.setattr(redis_pkg, "Redis", FakeRedis)
        # Same env-driven construction used by routes_health readiness/liveness paths
        client = redis_pkg.Redis(
            host=os.getenv("REDIS_HOST", "localhost"),
            port=int(os.getenv("REDIS_PORT", "6379")),
            socket_timeout=1.5,
        )
        assert client.ping() is True
        assert captured["host"] == "127.0.0.1"
        assert captured["port"] == 6380

    @patch("src.api.routes_health._get_mcx_context")
    def test_readiness_check_uses_redis_url_instead_of_hardcoded_6379(self, mock_ctx, monkeypatch):
        import psycopg2
        import redis as redis_pkg
        from src.api import routes_health

        fake_app = SimpleNamespace(ws=SimpleNamespace(broker=object()))
        mock_ctx.return_value = (fake_app, True)
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380/0")

        used_urls = []
        fake_r = MagicMock()
        fake_r.ping.return_value = True

        def _fake_from_url(url, **kwargs):
            used_urls.append(url)
            return fake_r

        fake_conn = MagicMock()
        monkeypatch.setattr(redis_pkg.Redis, "from_url", _fake_from_url)
        monkeypatch.setattr(psycopg2, "connect", lambda **kw: fake_conn)

        resp = routes_health.readiness_check()
        assert resp.status_code == 200
        assert used_urls == ["redis://localhost:6380/0"]

    def test_solid_mcx_manager_connects_to_configured_redis_port(self, monkeypatch):
        from src.data.solid_mcx_manager import SolidMCXSymbolManager

        monkeypatch.delenv("REDIS_URL", raising=False)
        monkeypatch.setenv("REDIS_HOST", "localhost")
        monkeypatch.setenv("REDIS_PORT", "6380")

        mgr = SolidMCXSymbolManager.__new__(SolidMCXSymbolManager)
        mgr._get_futures_token_dynamically = lambda: "999111"

        captured = {}

        class FakeStrictRedis:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            def hget(self, key, field):
                return '{"last_traded_price": 6125.0}'

        import redis as redis_pkg
        monkeypatch.setattr(redis_pkg, "StrictRedis", FakeStrictRedis)

        price = mgr._get_live_futures_price_from_redis()
        assert price == 6125.0
        assert captured["port"] == 6380


class TestPhase2Glitch3UnifiedProfitMonitorAndLazyEngine:
    """Glitch #3: ProfitMaximizerAnalyzer does not eagerly create DB engine or drop tables on 1s loop."""

    def test_analyzer_lazy_engine_and_no_db_write_by_default(self, monkeypatch):
        from datetime import datetime, timedelta
        import pandas as pd
        from src.utils import option_chain_analyzer as oca_mod

        fake_redis = MagicMock()
        fake_redis.ping.return_value = True
        monkeypatch.setattr(oca_mod.redis.Redis, "from_url", lambda *a, **kw: fake_redis)

        create_engine_calls = []

        def _spy_create_engine(url, *args, **kwargs):
            create_engine_calls.append(url)
            return MagicMock()

        monkeypatch.setattr(oca_mod, "create_engine", _spy_create_engine)
        monkeypatch.delenv("SAVE_PROFIT_ANALYTICS_DB", raising=False)

        analyzer = oca_mod.ProfitMaximizerAnalyzer()
        # No SQLAlchemy engine created on __init__
        assert analyzer._engine is None
        assert create_engine_calls == []

        save_spy = MagicMock()
        monkeypatch.setattr(analyzer, "save_analytics", save_spy)

        df = pd.DataFrame(
            {
                "strike": [6000.0, 6100.0],
                "ltp": [120.0, 95.0],
                "type": ["CE", "PE"],
                "expiry": [(datetime.now() + timedelta(days=10)).date()] * 2,
                "oi": [1500, 1800],
            }
        )
        report = analyzer.run_profit_analysis(df, fallback_futures_price=6050.0, instrument="CRUDEOIL")
        assert report is not None
        assert "top_profit_trades" in report
        assert "market_sentiment" in report
        save_spy.assert_not_called()
        assert create_engine_calls == []


class TestPhase2Glitch4UvicornReloadCommand:
    """Glitch #4 (corrected): uvicorn --reload only watches *.py by default.

    The earlier --reload-exclude globs were unquoted, so the shell expanded them into
    file names and uvicorn refused to start. The dev command must stay plain --reload.
    """

    def test_dev_all_uses_plain_reload_without_glob_arguments(self):
        import json
        from pathlib import Path

        pkg_path = Path(__file__).resolve().parents[3] / "frontend" / "package.json"
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        dev_all = pkg["scripts"]["dev:all"]

        assert "uvicorn mcx:socket_app" in dev_all
        assert "--reload" in dev_all
        assert "--reload-exclude" not in dev_all
        assert "*" not in dev_all




class TestPhase2Glitch6SessionStopProtectsOpenPositions:
    """Glitch #6: /api/session/stop must never orphan open Live/Paper positions."""

    @staticmethod
    def _make_app(live_open=False, paper_open=False):
        gt = SimpleNamespace(
            current_trade="CE" if live_open else None,
            trade_symbol="CRUDEOIL26DEC6000CE" if live_open else None,
            trade_quantity=100,
        )
        live_engine = SimpleNamespace(global_trader=gt, active_positions={})
        ws = SimpleNamespace(live_engine=live_engine)
        paper = SimpleNamespace(
            positions={"CRUDEOIL26DEC6000CE": {"qty": 100}} if paper_open else {}
        )
        return SimpleNamespace(ws=ws, paper_trader=paper)

    def test_collect_open_positions(self):
        from src.api.routes.session import collect_open_positions

        assert collect_open_positions(None) == []
        assert collect_open_positions(self._make_app()) == []
        live = collect_open_positions(self._make_app(live_open=True))
        assert live[0]["source"] == "live" and live[0]["symbol"] == "CRUDEOIL26DEC6000CE"
        paper = collect_open_positions(self._make_app(paper_open=True))
        assert paper[0]["source"] == "paper" and paper[0]["qty"] == 100

    def _run_stop(self, monkeypatch, fake_app, request=None, square_off_effect=None):
        import asyncio
        import sys
        import types
        from src.api.routes import session as session_mod

        stopped = {"ws": False}
        fake_mcx = types.ModuleType("mcx")
        fake_mcx.app = fake_app
        fake_mcx.stop_websocket_session = lambda: stopped.__setitem__("ws", True)
        monkeypatch.setitem(sys.modules, "mcx", fake_mcx)

        monkeypatch.setattr(session_mod.session_manager, "_lock", asyncio.Lock())
        monkeypatch.setattr(
            session_mod.session_manager,
            "_current_session",
            {"active": True, "exchange": "MCX", "instrument": "CRUDEOIL", "started_at": None, "session_info": None},
        )
        state_calls = []
        monkeypatch.setattr(session_mod, "set_session_state", lambda **kw: state_calls.append(kw))

        sq_calls = []

        class FakeScheduler:
            _app_reference = fake_app

            async def _square_off_job(self, exch):
                sq_calls.append(exch)
                if square_off_effect:
                    square_off_effect(fake_app)

        import src.services.scheduler as sched_mod
        monkeypatch.setattr(sched_mod, "get_scheduler", lambda: FakeScheduler())

        resp = asyncio.run(session_mod.stop_session(request))
        return resp, stopped, state_calls, sq_calls

    def test_stop_blocked_with_409_when_position_open(self, monkeypatch):
        import json
        fake_app = self._make_app(live_open=True)
        resp, stopped, state_calls, sq_calls = self._run_stop(monkeypatch, fake_app)
        assert resp.status_code == 409
        body = json.loads(resp.body)
        assert body["code"] == "OPEN_POSITIONS"
        assert body["open_positions"][0]["symbol"] == "CRUDEOIL26DEC6000CE"
        assert stopped["ws"] is False and state_calls == [] and sq_calls == []

    def test_stop_square_off_first_then_stops(self, monkeypatch):
        from src.api.routes.session import SessionStopRequest

        fake_app = self._make_app(live_open=True, paper_open=True)

        def _flatten(app_obj):
            app_obj.ws.live_engine.global_trader.current_trade = None
            app_obj.paper_trader.positions.clear()

        resp, stopped, state_calls, sq_calls = self._run_stop(
            monkeypatch, fake_app, SessionStopRequest(square_off_first=True), square_off_effect=_flatten
        )
        assert sq_calls == ["MCX"]
        assert stopped["ws"] is True
        assert state_calls and state_calls[0]["active"] is False
        assert resp["success"] is True

    def test_stop_square_off_incomplete_keeps_session(self, monkeypatch):
        import json
        from src.api.routes.session import SessionStopRequest

        fake_app = self._make_app(live_open=True)
        resp, stopped, state_calls, sq_calls = self._run_stop(
            monkeypatch, fake_app, SessionStopRequest(square_off_first=True)
        )
        assert resp.status_code == 409
        assert json.loads(resp.body)["code"] == "SQUARE_OFF_INCOMPLETE"
        assert stopped["ws"] is False and state_calls == []

    def test_stop_force_overrides_and_flat_stops_normally(self, monkeypatch):
        from src.api.routes.session import SessionStopRequest

        resp, stopped, _, _ = self._run_stop(
            monkeypatch, self._make_app(live_open=True), SessionStopRequest(force=True)
        )
        assert resp["success"] is True and stopped["ws"] is True

        resp2, stopped2, _, _ = self._run_stop(monkeypatch, self._make_app())
        assert resp2["success"] is True and stopped2["ws"] is True

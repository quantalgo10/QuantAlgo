"""Finish half-done plumbing: ErrorTracker DB host + ProfitMaximizer FUT Redis keys."""

import json
from unittest.mock import MagicMock

from src.repositories import error_tracker_db as etdb
from src.utils import option_chain_analyzer as oca_mod


class TestErrorTrackerDatabaseUrl:
    def test_prefers_db_host_postgres_over_localhost_database_url(self, monkeypatch):
        monkeypatch.setenv(
            "DATABASE_URL",
            "postgresql://postgres:postgres@localhost:5432/quantalgo_db",
        )
        monkeypatch.setenv("DB_HOST", "postgres")
        monkeypatch.setenv("DB_USER", "postgres")
        monkeypatch.setenv("DB_PASSWORD", "postgres")
        monkeypatch.setenv("DB_PORT", "5432")
        monkeypatch.setenv("DB_NAME", "quantalgo_db")

        url = etdb.resolve_error_tracker_database_url()
        assert "@postgres:5432/" in url
        assert "@localhost:" not in url

    def test_keeps_explicit_non_local_database_url(self, monkeypatch):
        monkeypatch.setenv(
            "DATABASE_URL",
            "postgresql://u:p@db.internal:5432/quantalgo_db",
        )
        monkeypatch.setenv("DB_HOST", "postgres")
        url = etdb.resolve_error_tracker_database_url()
        assert url == "postgresql://u:p@db.internal:5432/quantalgo_db"


class TestProfitMaximizerFuturesLookup:
    def test_reads_instrument_option_chain_snapshot(self, monkeypatch):
        fake_redis = MagicMock()
        fake_redis.ping.return_value = True
        snap = {"fut_ltp": 7716.5, "instrument": "CRUDEOIL"}
        fake_redis.get.side_effect = lambda key: (
            json.dumps(snap) if key == "crudeoil:option_chain" else None
        )
        monkeypatch.setattr(oca_mod.redis.Redis, "from_url", lambda *a, **kw: fake_redis)

        analyzer = oca_mod.ProfitMaximizerAnalyzer()
        analyzer.redis_client = fake_redis

        # No fallback_price — must find live snapshot key (not CRUDEOIL_FUT_LTP)
        px = analyzer.get_futures_price(instrument="CRUDEOIL")
        assert px == 7716.5
        fake_redis.get.assert_any_call("crudeoil:option_chain")

    def test_nifty_snapshot_key_not_crude_only(self, monkeypatch):
        fake_redis = MagicMock()
        fake_redis.ping.return_value = True

        def _get(key):
            if key == "nifty:option_chain":
                return json.dumps({"fut_ltp": 24500.0})
            return None

        fake_redis.get.side_effect = _get
        monkeypatch.setattr(oca_mod.redis.Redis, "from_url", lambda *a, **kw: fake_redis)

        analyzer = oca_mod.ProfitMaximizerAnalyzer()
        analyzer.redis_client = fake_redis
        px = analyzer.get_futures_price(instrument="NIFTY")
        assert px == 24500.0

    def test_missing_fut_is_warning_not_error_flood(self, monkeypatch, caplog):
        import logging
        import sys
        import types

        fake_redis = MagicMock()
        fake_redis.ping.return_value = True
        fake_redis.get.return_value = None
        monkeypatch.setattr(oca_mod.redis.Redis, "from_url", lambda *a, **kw: fake_redis)
        monkeypatch.setattr(oca_mod, "_last_fut_miss_log_ts", 0.0)
        monkeypatch.delenv("FALLBACK_FUT_LTP", raising=False)

        stub = types.ModuleType("src.data.solid_symbol_manager")

        class _Mgr:
            def get_current_underlying_price(self):
                return None

            def close(self):
                pass

        stub.SolidSymbolManager = _Mgr
        monkeypatch.setitem(sys.modules, "src.data.solid_symbol_manager", stub)

        analyzer = oca_mod.ProfitMaximizerAnalyzer()
        analyzer.redis_client = fake_redis

        with caplog.at_level(logging.DEBUG):
            assert analyzer.get_futures_price(instrument="CRUDEOIL") is None

        assert any("No futures price" in r.message for r in caplog.records)
        assert not any(r.levelno >= logging.ERROR for r in caplog.records)

"""
Regression tests: SolidSymbolManager must not log FATAL errors (or call a stub)
when there is no live tick. Outside market hours that is expected, not an error.
"""
import logging
from unittest.mock import MagicMock, patch

import pytest

from src.data.solid_symbol_manager import SolidSymbolManager


def _mgr(exchange="MCX", index_spot=False):
    """Build a manager without touching the database or Redis."""
    mgr = SolidSymbolManager.__new__(SolidSymbolManager)
    mgr.instrument_name = "CRUDEOIL"
    mgr.exchange = exchange
    mgr.use_index_spot = index_spot
    mgr.price_divisor = 100
    mgr.futures_info = {"token": "424242", "symbol": "CRUDEOIL26DECFUT"}
    mgr.redis_client = MagicMock()
    mgr.redis_client.hget.return_value = None  # no live tick
    return mgr


def test_stub_fatal_method_removed():
    assert not hasattr(SolidSymbolManager, "_calculate_market_based_atm")


def test_no_tick_while_market_closed_is_info_not_error(caplog):
    mgr = _mgr()
    with patch.object(mgr, "_market_is_open_for_exchange", return_value=False), \
         caplog.at_level(logging.DEBUG, logger="src.data.solid_symbol_manager"):
        assert mgr._get_live_futures_price() is None

    levels = [r.levelno for r in caplog.records if r.name == "src.data.solid_symbol_manager"]
    assert levels, "expected one log line"
    assert max(levels) == logging.INFO
    assert not any("FATAL" in r.getMessage() for r in caplog.records)


def test_no_tick_while_market_open_is_warning_not_error(caplog):
    mgr = _mgr()
    with patch.object(mgr, "_market_is_open_for_exchange", return_value=True), \
         caplog.at_level(logging.DEBUG, logger="src.data.solid_symbol_manager"):
        assert mgr._get_live_futures_price() is None

    levels = [r.levelno for r in caplog.records if r.name == "src.data.solid_symbol_manager"]
    assert levels and max(levels) == logging.WARNING


def test_repeated_reads_are_throttled_to_one_log_line(caplog):
    mgr = _mgr()
    with patch.object(mgr, "_market_is_open_for_exchange", return_value=False), \
         caplog.at_level(logging.DEBUG, logger="src.data.solid_symbol_manager"):
        for _ in range(10):  # spot_price is read on every access
            assert mgr._get_live_futures_price() is None

    lines = [r for r in caplog.records if r.name == "src.data.solid_symbol_manager"]
    assert len(lines) == 1


def test_live_tick_still_returns_price():
    mgr = _mgr()
    mgr.redis_client.hget.return_value = '{"last_traded_price": 6000000}'  # paise
    with patch.object(mgr, "_market_is_open_for_exchange", return_value=True):
        price = mgr._get_live_futures_price()
    assert price == pytest.approx(60000.0)


def test_normalize_live_price_divides_undivided_paise():
    assert SolidSymbolManager._normalize_live_price_rupees(8_402_500) == pytest.approx(84_025.0)
    assert SolidSymbolManager._normalize_live_price_rupees(84_025) == pytest.approx(84_025.0)


def test_finalize_with_live_price_rejects_paise_as_rupees_atm():
    """Undivided SENSEX paise must not snap ATM to the top strike board."""
    mgr = SolidSymbolManager.__new__(SolidSymbolManager)
    mgr.instrument_name = "SENSEX"
    mgr.db_name = "SENSEX"
    mgr.exchange = "BFO"
    mgr.options_exchange = "BFO"
    mgr.options_type = "OPTIDX"
    mgr.use_index_spot = True
    mgr.atm_interval = 100
    mgr.strike_divisor = 1
    mgr._awaiting_live_price = True

    ce = {"symbol": "SENSEX26D0384000CE", "token": "1", "expiry": "2026-12-03"}
    pe = {"symbol": "SENSEX26D0384000PE", "token": "2", "expiry": "2026-12-03"}

    with patch("src.data.solid_symbol_manager.get_atm_options", return_value=(ce, pe)) as mock_atm:
        assert mgr.finalize_with_live_price(8_402_500) is True
        assert mgr.atm_strike == 84000
        mock_atm.assert_called_once()
        assert mock_atm.call_args.args[1] == 84000

"""
Regression tests for the high-risk trading fixes:
  1. Partial exits are whole lots, never units.
  2. Buying an option requires the full premium in cash.
  3. A failed partial sell is retried, not recorded as done.
  4. A failing auto-exit check is logged loudly (not swallowed at DEBUG).
"""
import logging
from unittest.mock import MagicMock, patch

import pytest

from src.core.exit_rules import partial_exit_quantity
from src.validators.order_validator import OrderValidator


# ---------------------------------------------------------------- 1. lot rounding

@pytest.mark.parametrize(
    "qty, lot, pct, expected",
    [
        (300, 100, 0.5, 100),   # 3 lots, 50% -> floor(1.5)=1 lot
        (200, 100, 0.5, 100),   # 2 lots -> sell 1 lot
        (400, 100, 0.5, 200),   # 4 lots -> sell 2 lots
        (100, 100, 0.5, 0),     # one lot cannot be partly exited
        (150, 100, 0.5, 0),     # not a whole number of lots
        (0, 100, 0.5, 0),       # nothing held
        (200, None, 0.5, 0),    # unknown lot size -> no partial
        (200, 0, 0.5, 0),       # invalid lot size
        (200, 100, 1.0, 0),     # 100% is not a partial
        (200, 100, 0.0, 0),     # 0% is not a partial
    ],
)
def test_partial_exit_is_whole_lots(qty, lot, pct, expected):
    assert partial_exit_quantity(qty, lot, pct) == expected


def test_partial_exit_never_returns_units_for_crude_one_lot():
    # The old code halved 100 units to 50 - an order no exchange accepts.
    assert partial_exit_quantity(100, 100, 0.5) == 0


# ---------------------------------------------------------------- 2. margin

def _broker(available_cash, lot_size=100):
    broker = MagicMock()
    broker.searchScrip.return_value = {"status": True, "data": [{"symbol": "CRUDEOIL26DEC5500PE"}]}
    broker.rmsLimit.return_value = {"status": True, "data": {"availablecash": str(available_cash)}}
    broker.getMarketData.return_value = {"status": True, "data": [{"lotsize": str(lot_size)}]}
    return broker


def test_option_buy_margin_is_full_premium():
    validator = OrderValidator(_broker(available_cash=0))
    assert validator._calculate_margin("CRUDEOIL26DEC5500PE", 100, 100.0, "MCX", side="BUY") == 10000.0


def test_futures_margin_unchanged_by_option_rule():
    # Futures are margined, not paid in full: the percentage estimate still applies.
    validator = OrderValidator(_broker(available_cash=0))
    assert validator._calculate_margin("CRUDEOIL26JANFUT", 100, 5500.0, "MCX", side="BUY") == pytest.approx(55000.0)


def test_option_buy_rejected_when_cash_only_covers_ten_percent():
    # Premium 100 x 100 units = 10,000. Cash of 5,000 covers the old 10% estimate
    # (1,000) but not the real premium, so the order must be blocked.
    validator = OrderValidator(_broker(available_cash=5000))
    ok, msg = validator.validate_order("CRUDEOIL26DEC5500PE", 100, 100.0, order_type="BUY", exchange="MCX")
    assert ok is False
    assert "Insufficient margin" in msg


def test_option_buy_allowed_when_cash_covers_premium():
    validator = OrderValidator(_broker(available_cash=10500))
    ok, msg = validator.validate_order("CRUDEOIL26DEC5500PE", 100, 100.0, order_type="BUY", exchange="MCX")
    assert ok, msg


def test_unknown_side_uses_strictest_requirement():
    validator = OrderValidator(_broker(available_cash=5000))
    ok, _ = validator.validate_order("CRUDEOIL26DEC5500PE", 100, 100.0, order_type="WEIRD", exchange="MCX")
    assert ok is False


# ---------------------------------------------------------- 3 & 4. auto-exit

def _bare_trader():
    from src.trading.paper_trader import PaperTrader

    trader = PaperTrader.__new__(PaperTrader)  # skip __init__ (no DB / Redis)
    trader.stats = {}
    trader.execute_signal = MagicMock(return_value=None)
    trader._notify_position_closed = MagicMock()
    return trader


def _position(**overrides):
    base = {
        "qty": 200,
        "lot_size": 100,
        "avg_price": 100.0,
        "current_price": 160.0,
        "partial_target_price": 150.0,
        "partial_exit_pct": 0.5,
        "partial_done": False,
        "trail_active": False,
        "sl_price": 80.0,
        "tp_price": None,
        "trailing_dist": None,
        "peak_price": 160.0,
    }
    base.update(overrides)
    return base


def test_failed_partial_sell_is_retried_not_marked_done():
    trader = _bare_trader()  # execute_signal returns None = sell failed
    pos = _position()
    trader._check_auto_exits("CRUDEOIL26DEC5500PE", pos)

    trader.execute_signal.assert_called_once()
    args, kwargs = trader.execute_signal.call_args
    assert args[0] == "SELL" and args[3] == 100  # one whole lot, not 100 units
    assert pos["partial_done"] is False
    assert pos["trail_active"] is False
    assert pos["sl_price"] == 80.0  # stop not moved to breakeven


def test_successful_partial_sell_moves_stop_and_starts_trail():
    trader = _bare_trader()
    trader.execute_signal.return_value = "PAPER-AUTO-1"
    pos = _position()
    trader._check_auto_exits("CRUDEOIL26DEC5500PE", pos)

    assert pos["partial_done"] is True
    assert pos["trail_active"] is True
    assert pos["sl_price"] == 100.0  # breakeven = avg price


def test_partial_without_lot_size_holds_full_position():
    # Positions opened without a lot size are not split (the lot is never guessed).
    trader = _bare_trader()
    pos = _position(lot_size=None)
    trader._check_auto_exits("CRUDEOIL26DEC5500PE", pos)

    trader.execute_signal.assert_not_called()  # no sell attempted
    assert pos["partial_done"] is True          # logged once, not retried every tick


def test_auto_exit_exception_is_logged_as_error(caplog):
    trader = _bare_trader()
    pos = _position(partial_done=True, trail_active=True, trailing_dist=0.1)

    with patch("src.core.exit_rules.profit_ladder_trail_distance", side_effect=RuntimeError("boom")), \
         caplog.at_level(logging.DEBUG):
        trader._check_auto_exits("CRUDEOIL26DEC5500PE", pos)

    assert trader.stats.get("auto_exit_errors") == 1
    errors = [r for r in caplog.records if r.levelno == logging.ERROR and "FAILED" in r.getMessage()]
    assert errors, "auto-exit failure must be logged at ERROR level"

"""
Profit report went "Stale Data" because nothing refreshed '<instrument>:option_chain'
in Redis (30s TTL, written only when a browser polled /api/option_chain).
The profit loop now rebuilds the snapshot itself when it is missing or old.
"""
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import mcx


def test_snapshot_missing_needs_refresh():
    assert mcx._snapshot_needs_refresh(None, 30) is True


def test_fresh_snapshot_does_not_need_refresh():
    snap = {"ts": int(time.time()) - 2}
    assert mcx._snapshot_needs_refresh(snap, 30) is False


def test_old_snapshot_needs_refresh_before_it_turns_stale():
    # Refresh once the snapshot is older than a third of the 30s stale window (10s),
    # so the report never reaches the stale threshold.
    snap = {"ts": int(time.time()) - 15}
    assert mcx._snapshot_needs_refresh(snap, 30) is True


def test_refresh_builds_snapshot_from_live_underlying():
    app_ref = SimpleNamespace(ws=SimpleNamespace(_current_underlying_price=7731.0))
    mcx._last_oc_refresh_attempt = 0.0
    with patch("src.data.live_option_chain.update_option_chain_in_redis", return_value=True) as upd:
        assert mcx._refresh_option_chain_snapshot(app_ref, "CRUDEOIL", "MCX") is True
    upd.assert_called_once_with("CRUDEOIL", "MCX", 7731.0, num_strikes=12)


def test_refresh_is_rate_limited():
    app_ref = SimpleNamespace(ws=SimpleNamespace(_live_spot_price=25950.0))
    mcx._last_oc_refresh_attempt = 0.0
    with patch("src.data.live_option_chain.update_option_chain_in_redis", return_value=True) as upd:
        mcx._refresh_option_chain_snapshot(app_ref, "NIFTY", "NFO")
        mcx._refresh_option_chain_snapshot(app_ref, "NIFTY", "NFO")
        mcx._refresh_option_chain_snapshot(app_ref, "NIFTY", "NFO")
    assert upd.call_count == 1


def test_refresh_skips_when_no_live_underlying():
    app_ref = SimpleNamespace(ws=None)
    mcx._last_oc_refresh_attempt = 0.0
    with patch("src.data.live_option_chain.update_option_chain_in_redis") as upd:
        assert mcx._refresh_option_chain_snapshot(app_ref, "CRUDEOIL", "MCX") is False
    upd.assert_not_called()

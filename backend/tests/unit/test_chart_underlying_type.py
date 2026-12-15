"""Chart hydrate must use instruments underlying_source (SPOT vs FUT), not hardcode FUT."""

from types import SimpleNamespace

import pytest


def _load_resolve():
    """Import helper without requiring a live stack when possible."""
    import importlib
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parents[2]
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    # Prefer importing the symbol from mcx if already loaded; otherwise load module.
    if "mcx" in sys.modules:
        return sys.modules["mcx"]._resolve_chart_underlying_type
    # Heavy import — skip in environments that cannot boot mcx.
    try:
        mcx = importlib.import_module("mcx")
        return mcx._resolve_chart_underlying_type
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"mcx import unavailable: {exc}")


def test_resolve_uses_ws_underlying_source_spot():
    resolve = _load_resolve()
    ws = SimpleNamespace(_underlying_source="SPOT", symbol_manager=None)
    assert resolve(ws) == "SPOT"


def test_resolve_uses_ws_underlying_source_fut():
    resolve = _load_resolve()
    ws = SimpleNamespace(_underlying_source="FUT", symbol_manager=None)
    assert resolve(ws) == "FUT"


def test_resolve_falls_back_to_symbol_manager_index_spot():
    resolve = _load_resolve()
    sm = SimpleNamespace(use_index_spot=True)
    ws = SimpleNamespace(_underlying_source=None, symbol_manager=sm)
    assert resolve(ws) == "SPOT"


def test_resolve_defaults_to_fut_for_mcx():
    resolve = _load_resolve()
    sm = SimpleNamespace(use_index_spot=False)
    ws = SimpleNamespace(_underlying_source=None, symbol_manager=sm)
    assert resolve(ws) == "FUT"

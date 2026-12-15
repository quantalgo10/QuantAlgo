"""strategy_config ensure-on-boot + entry_quality category."""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def test_entry_quality_in_categories():
    from src.core.strategy_config_manager import StrategyConfigManager

    assert "entry_quality" in StrategyConfigManager.CATEGORIES


def test_ensure_sql_creates_both_tables():
    from src.core.strategy_config_manager import ENSURE_STRATEGY_CONFIG_SQL

    sql = ENSURE_STRATEGY_CONFIG_SQL.lower()
    assert "create table if not exists strategy_config" in sql
    assert "create table if not exists strategy_config_history" in sql
    assert "category" in sql


def test_json_has_entry_quality_block():
    path = Path("src/config/strategy_params.json")
    if not path.exists():
        import pytest
        pytest.skip("strategy_params.json not found")
    import json

    cfg = json.loads(path.read_text(encoding="utf-8"))
    eq = cfg.get("entry_quality") or {}
    assert eq.get("enabled") is True
    assert "bands" in eq
    assert "weights" in eq

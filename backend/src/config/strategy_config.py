#!/usr/bin/env python3
"""
DEPRECATED — NOT the live trading SSOT.

Live path uses: Postgres via `src.core.strategy_config_manager` seeded from
`src/config/strategy_params.json` (HighWinRateStrategy).

This module loads `backend/config/strategy_params_v2.json` (point-based schema).
Do not wire it into signal generation / SignalExecutor / live_engine.
Kept only for legacy scripts/docs until removed.
"""

import json
import logging
import os
from datetime import datetime, time as dt_time
from pathlib import Path
from typing import Any, Dict, Optional

import pytz

logger = logging.getLogger(__name__)

IST = pytz.timezone('Asia/Kolkata')


class StrategyConfigLoader:
    """
    📊 MULTI-EXCHANGE STRATEGY CONFIG LOADER
    
    Loads strategy parameters with fallback chain:
    1. Instrument-specific params (e.g., CRUDEOIL under MCX)
    2. Exchange default params (e.g., MCX default)
    3. Global default params
    """
    
    def __init__(self, config_path: str = None):
        """
        Initialize config loader.
        
        Args:
            config_path: Path to strategy_params_v2.json
        """
        if config_path is None:
            # Try multiple locations
            possible_paths = [
                Path(__file__).parent.parent.parent / 'config' / 'strategy_params_v2.json',
                Path(__file__).parent.parent / 'config' / 'strategy_params_v2.json',
                Path('config') / 'strategy_params_v2.json',
                Path('backend') / 'config' / 'strategy_params_v2.json',
            ]
            
            for p in possible_paths:
                if p.exists():
                    config_path = str(p)
                    break
        
        self._config_path = config_path
        self._config: Optional[Dict] = None
        self._load_config()
    
    def _load_config(self):
        """Load configuration from JSON file"""
        if not self._config_path or not Path(self._config_path).exists():
            logger.warning(f"Strategy config not found at {self._config_path}, using defaults")
            self._config = self._get_default_config()
            return
        
        try:
            with open(self._config_path, 'r') as f:
                self._config = json.load(f)
            logger.info(f"📊 Strategy config loaded from {self._config_path}")
        except Exception as e:
            logger.error(f"Failed to load strategy config: {e}")
            self._config = self._get_default_config()
    
    def _get_default_config(self) -> Dict:
        """Return minimal default configuration"""
        return {
            "default": {
                "macd_fast": 12,
                "macd_slow": 26,
                "macd_signal": 9,
                "rsi_period": 14,
                "rsi_overbought": 70,
                "rsi_oversold": 30,
                "atr_period": 14,
                "atr_multiplier": 2.0,
                "sl_points": 50,
                "target_points": 100,
                "trailing_sl_points": 30,
                "max_trades_per_day": 5,
                "min_trade_interval_seconds": 300,
                "position_sizing": "half_kelly",
                "max_risk_percent": 2.0
            },
            "exchanges": {},
            "time_based_overrides": {},
            "risk_management": {}
        }
    
    def reload(self):
        """Reload configuration from file"""
        self._load_config()
    
    def get_params(
        self,
        instrument: str,
        exchange: str,
        apply_time_overrides: bool = True
    ) -> Dict[str, Any]:
        """
        Get strategy parameters for an instrument with fallback chain.
        
        Args:
            instrument: Instrument name (e.g., 'CRUDEOIL', 'NIFTY')
            exchange: Exchange code (e.g., 'MCX', 'NFO', 'BFO')
            apply_time_overrides: Apply time-of-day adjustments
        
        Returns:
            Merged parameter dictionary
        """
        instrument = instrument.upper()
        exchange = exchange.upper()
        
        # Start with global defaults
        params = dict(self._config.get('default', {}))
        
        # Merge exchange defaults
        exchanges = self._config.get('exchanges', {})
        if exchange in exchanges:
            exchange_config = exchanges[exchange]
            exchange_defaults = exchange_config.get('default', {})
            params.update({k: v for k, v in exchange_defaults.items() if not k.startswith('_')})
            
            # Merge instrument-specific params
            instruments = exchange_config.get('instruments', {})
            if instrument in instruments:
                inst_params = instruments[instrument]
                params.update({k: v for k, v in inst_params.items() if not k.startswith('_')})
        
        # Apply time-based overrides
        if apply_time_overrides:
            params = self._apply_time_overrides(params)
        
        # Add metadata
        params['_exchange'] = exchange
        params['_instrument'] = instrument
        params['_loaded_at'] = datetime.now(IST).isoformat()
        
        return params
    
    def _apply_time_overrides(self, params: Dict) -> Dict:
        """Apply time-of-day parameter adjustments"""
        overrides = self._config.get('time_based_overrides', {})
        if not overrides:
            return params
        
        now = datetime.now(IST).time()
        
        for name, override in overrides.items():
            if name.startswith('_') or not override.get('enabled', False):
                continue
            
            try:
                start = dt_time.fromisoformat(override.get('start_time', '00:00'))
                end = dt_time.fromisoformat(override.get('end_time', '23:59'))
                
                if start <= now <= end:
                    logger.debug(f"Applying time override: {name}")
                    
                    # Apply adjustments
                    if 'atr_multiplier_adjust' in override:
                        params['atr_multiplier'] = params.get('atr_multiplier', 2.0) * override['atr_multiplier_adjust']
                    
                    if 'min_trade_interval_seconds' in override:
                        params['min_trade_interval_seconds'] = max(
                            params.get('min_trade_interval_seconds', 300),
                            override['min_trade_interval_seconds']
                        )
                    
                    if 'rsi_overbought_adjust' in override:
                        params['rsi_overbought'] = params.get('rsi_overbought', 70) + override['rsi_overbought_adjust']
                    
                    if 'rsi_oversold_adjust' in override:
                        params['rsi_oversold'] = params.get('rsi_oversold', 30) + override['rsi_oversold_adjust']
                    
                    if 'new_entries_allowed' in override:
                        params['new_entries_allowed'] = override['new_entries_allowed']
                    
                    params['_time_override'] = name
                    
            except Exception as e:
                logger.warning(f"Failed to apply time override {name}: {e}")
        
        return params
    
    def get_risk_management(self) -> Dict[str, Any]:
        """Get global risk management settings"""
        return self._config.get('risk_management', {})
    
    def get_all_instruments(self) -> Dict[str, list]:
        """Get all configured instruments by exchange"""
        result = {}
        for exchange, config in self._config.get('exchanges', {}).items():
            if not exchange.startswith('_'):
                instruments = list(config.get('instruments', {}).keys())
                result[exchange] = [i for i in instruments if not i.startswith('_')]
        return result
    
    def validate_instrument(self, instrument: str, exchange: str) -> bool:
        """Check if instrument has specific configuration"""
        exchange = exchange.upper()
        instrument = instrument.upper()
        
        exchanges = self._config.get('exchanges', {})
        if exchange in exchanges:
            instruments = exchanges[exchange].get('instruments', {})
            return instrument in instruments
        return False


# =============================================================================
# SINGLETON
# =============================================================================

_config_loader: Optional[StrategyConfigLoader] = None


def get_strategy_config() -> StrategyConfigLoader:
    """Get or create the strategy config loader singleton"""
    global _config_loader
    if _config_loader is None:
        _config_loader = StrategyConfigLoader()
    return _config_loader


def get_strategy_params(
    instrument: str,
    exchange: str,
    apply_time_overrides: bool = True
) -> Dict[str, Any]:
    """
    DEPRECATED: returns v2 JSON params — NOT used by HighWinRateStrategy.
    Prefer: `from src.core.strategy_config_manager import config_manager`.
    """
    logger.warning(
        "DEPRECATED get_strategy_params(%s,%s) — v2 JSON is not live SSOT; "
        "use strategy_config_manager / strategy_params.json",
        instrument,
        exchange,
    )
    return get_strategy_config().get_params(instrument, exchange, apply_time_overrides)


# =============================================================================
# CLI TEST
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    
    loader = StrategyConfigLoader()
    
    print("\n" + "="*60)
    print("MULTI-EXCHANGE STRATEGY CONFIG")
    print("="*60)
    
    # Test different instruments
    test_cases = [
        ('CRUDEOIL', 'MCX'),
        ('NIFTY', 'NFO'),
        ('BANKNIFTY', 'NFO'),
        ('SENSEX', 'BFO'),
        ('UNKNOWN', 'MCX'),  # Should use exchange defaults
        ('UNKNOWN', 'UNKNOWN'),  # Should use global defaults
    ]
    
    for instrument, exchange in test_cases:
        params = loader.get_params(instrument, exchange, apply_time_overrides=False)
        print(f"\n📊 {instrument} @ {exchange}:")
        print(f"   MACD: {params.get('macd_fast')}/{params.get('macd_slow')}/{params.get('macd_signal')}")
        print(f"   RSI: {params.get('rsi_period')} (OB: {params.get('rsi_overbought')}, OS: {params.get('rsi_oversold')})")
        print(f"   SL/Target: {params.get('sl_points')}/{params.get('target_points')} points")
        print(f"   Lot size: {params.get('lot_size', 'default')}")
        print(f"   Max trades/day: {params.get('max_trades_per_day')}")
        print(f"   Position sizing: {params.get('position_sizing')}")
    
    print("\n📋 All configured instruments:")
    for exchange, instruments in loader.get_all_instruments().items():
        print(f"   {exchange}: {', '.join(instruments)}")
    
    print("\n⚠️ Risk Management:")
    rm = loader.get_risk_management()
    print(f"   Max daily loss: ₹{rm.get('global_max_daily_loss', 'N/A')}")
    print(f"   Circuit breaker: {rm.get('circuit_breaker', {}).get('consecutive_losses', 'N/A')} losses")
    
    print("\n" + "="*60)

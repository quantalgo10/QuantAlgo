#!/usr/bin/env python3
"""
📊 POSITION SIZER v1.0 - Risk-Adjusted Position Sizing
========================================================

Implements multiple position sizing strategies:
1. Kelly Criterion - Optimal bet sizing based on win rate and payoff
2. Fixed Fractional - Risk fixed % of capital per trade
3. ATR-Based - Size based on volatility (ATR)
4. Fixed Lot - Simple fixed quantity (legacy)

Usage:
    from src.trading.position_sizer import PositionSizer, SizingMethod
    
    sizer = PositionSizer(
        account_balance=500000,
        max_risk_per_trade=0.02,  # 2% max risk
        method=SizingMethod.KELLY
    )
    
    qty = sizer.calculate_quantity(
        instrument='CRUDEOIL',
        exchange='MCX',
        entry_price=100.0,
        stop_loss_price=95.0,
        win_rate=0.55,
        avg_win=40.0,
        avg_loss=20.0
    )
"""

import logging
import math
import os
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


class SizingMethod(Enum):
    """Position sizing methods"""
    FIXED_LOT = "fixed_lot"          # Legacy: Fixed quantity
    FIXED_FRACTIONAL = "fixed_frac"  # Risk X% of capital
    KELLY = "kelly"                  # Kelly Criterion
    HALF_KELLY = "half_kelly"        # Conservative Kelly (50%)
    ATR_BASED = "atr_based"          # Volatility-adjusted


@dataclass
class PositionSize:
    """Result of position size calculation"""
    quantity: int
    lots: int
    lot_size: int
    risk_amount: float
    risk_percent: float
    method_used: str
    kelly_fraction: Optional[float] = None
    notes: str = ""


class PositionSizer:
    """
    🎯 POSITION SIZER - Risk-Adjusted Quantity Calculator
    
    Calculates optimal position size based on:
    - Account balance
    - Risk tolerance
    - Win rate & payoff ratio
    - Instrument lot size
    - Stop loss distance
    """
    
    # Default lot sizes by instrument (fallback if not in config)
    DEFAULT_LOT_SIZES = {
        # MCX
        'CRUDEOIL': 100,
        'CRUDEOILM': 10,
        'NATURALGAS': 1250,
        'GOLD': 100,
        'GOLDM': 10,
        'SILVER': 30,
        'SILVERM': 5,
        'COPPER': 2500,
        'ZINC': 5000,
        'ALUMINIUM': 5000,
        # NFO
        'NIFTY': 75,
        'BANKNIFTY': 15,
        'FINNIFTY': 40,
        'MIDCPNIFTY': 75,
        # BFO
        'SENSEX': 10,
        'BANKEX': 15,
    }
    
    def __init__(
        self,
        account_balance: float = 500000.0,
        max_risk_per_trade: float = 0.02,  # 2% default
        method: SizingMethod = SizingMethod.HALF_KELLY,
        max_position_pct: float = 0.25,  # Max 25% of capital in one trade
        min_lots: int = 1,
        max_lots: int = 10
    ):
        """
        Initialize position sizer.
        
        Args:
            account_balance: Current account balance
            max_risk_per_trade: Maximum % of capital to risk per trade (0.02 = 2%)
            method: Sizing method to use
            max_position_pct: Maximum position size as % of capital
            min_lots: Minimum lots per trade
            max_lots: Maximum lots per trade
        """
        self.account_balance = account_balance
        self.max_risk_per_trade = max_risk_per_trade
        self.method = method
        self.max_position_pct = max_position_pct
        self.min_lots = min_lots
        self.max_lots = max_lots
        
        # Load from env if available
        self._load_from_env()
        
        logger.info(f"📊 PositionSizer initialized: method={method.value}, "
                    f"max_risk={max_risk_per_trade*100:.1f}%, "
                    f"balance=₹{account_balance:,.0f}")
    
    def _load_from_env(self):
        """Load configuration from environment variables"""
        if os.getenv('POSITION_SIZING_METHOD'):
            try:
                self.method = SizingMethod(os.getenv('POSITION_SIZING_METHOD'))
            except ValueError:
                logger.warning(f"Invalid POSITION_SIZING_METHOD, using {self.method.value}")
        
        if os.getenv('MAX_RISK_PER_TRADE'):
            try:
                self.max_risk_per_trade = float(os.getenv('MAX_RISK_PER_TRADE'))
            except ValueError:
                pass
        
        if os.getenv('MAX_LOTS_PER_TRADE'):
            try:
                self.max_lots = int(os.getenv('MAX_LOTS_PER_TRADE'))
            except ValueError:
                pass
    
    def get_lot_size(self, instrument: str, exchange: str = None) -> int:
        """Get lot size for an instrument"""
        instrument_upper = instrument.upper()
        
        # Try to load from instruments.json config
        try:
            from src.data.solid_symbol_manager import InstrumentConfig
            config = InstrumentConfig()
            inst_config = config.get_instrument_config(exchange or 'MCX', instrument_upper)
            if inst_config and 'lot_size' in inst_config:
                return inst_config['lot_size']
        except Exception as e:
            logger.debug(f"Could not load lot size from config: {e}")
        
        # Fallback to defaults
        return self.DEFAULT_LOT_SIZES.get(instrument_upper, 100)
    
    def calculate_kelly_fraction(
        self,
        win_rate: float,
        avg_win: float,
        avg_loss: float
    ) -> float:
        """
        Calculate Kelly Criterion fraction.
        
        Kelly % = W - [(1-W) / R]
        Where:
            W = Win probability (e.g., 0.55 for 55%)
            R = Win/Loss ratio (avg_win / avg_loss)
        
        Args:
            win_rate: Probability of winning (0-1)
            avg_win: Average winning trade amount
            avg_loss: Average losing trade amount (positive number)
        
        Returns:
            Kelly fraction (can be negative if edge is negative)
        """
        if avg_loss <= 0:
            logger.warning("avg_loss must be positive, returning 0")
            return 0.0
        
        if win_rate <= 0 or win_rate >= 1:
            logger.warning(f"Invalid win_rate {win_rate}, should be 0-1")
            return 0.0
        
        # Win/Loss ratio
        R = avg_win / avg_loss
        
        # Kelly formula
        kelly = win_rate - ((1 - win_rate) / R)
        
        return kelly
    
    def calculate_quantity(
        self,
        instrument: str,
        entry_price: float,
        stop_loss_price: float,
        exchange: str = 'MCX',
        win_rate: float = 0.50,
        avg_win: float = None,
        avg_loss: float = None,
        atr: float = None,
        **kwargs
    ) -> PositionSize:
        """
        Calculate position size based on configured method.
        
        Args:
            instrument: Instrument name (e.g., 'CRUDEOIL')
            entry_price: Entry price
            stop_loss_price: Stop loss price
            exchange: Exchange code
            win_rate: Historical win rate (for Kelly)
            avg_win: Average winning trade (for Kelly)
            avg_loss: Average losing trade (for Kelly)
            atr: Current ATR (for ATR-based sizing)
        
        Returns:
            PositionSize object with calculated quantity
        """
        lot_size = self.get_lot_size(instrument, exchange)
        risk_per_unit = abs(entry_price - stop_loss_price)
        
        if risk_per_unit <= 0:
            logger.warning("Risk per unit is 0, using minimum lots")
            return PositionSize(
                quantity=lot_size * self.min_lots,
                lots=self.min_lots,
                lot_size=lot_size,
                risk_amount=0,
                risk_percent=0,
                method_used=self.method.value,
                notes="Risk per unit was 0, used minimum lots"
            )
        
        # Calculate based on method
        if self.method == SizingMethod.FIXED_LOT:
            return self._fixed_lot_sizing(instrument, lot_size, entry_price, risk_per_unit)
        
        elif self.method == SizingMethod.FIXED_FRACTIONAL:
            return self._fixed_fractional_sizing(
                instrument, lot_size, entry_price, risk_per_unit
            )
        
        elif self.method in (SizingMethod.KELLY, SizingMethod.HALF_KELLY):
            return self._kelly_sizing(
                instrument, lot_size, entry_price, risk_per_unit,
                win_rate, avg_win, avg_loss
            )
        
        elif self.method == SizingMethod.ATR_BASED:
            return self._atr_sizing(
                instrument, lot_size, entry_price, risk_per_unit, atr
            )
        
        else:
            # Fallback to fixed lot
            return self._fixed_lot_sizing(instrument, lot_size, entry_price, risk_per_unit)
    
    def _fixed_lot_sizing(
        self,
        instrument: str,
        lot_size: int,
        entry_price: float,
        risk_per_unit: float
    ) -> PositionSize:
        """Fixed lot sizing - always trade 1 lot"""
        lots = 1
        quantity = lot_size * lots
        risk_amount = risk_per_unit * quantity
        risk_percent = risk_amount / self.account_balance
        
        return PositionSize(
            quantity=quantity,
            lots=lots,
            lot_size=lot_size,
            risk_amount=risk_amount,
            risk_percent=risk_percent,
            method_used=SizingMethod.FIXED_LOT.value,
            notes=f"Fixed 1 lot for {instrument}"
        )
    
    def _fixed_fractional_sizing(
        self,
        instrument: str,
        lot_size: int,
        entry_price: float,
        risk_per_unit: float
    ) -> PositionSize:
        """
        Fixed fractional sizing - risk X% of capital per trade.
        
        Position Size = (Account * Risk%) / Risk Per Unit
        """
        max_risk_amount = self.account_balance * self.max_risk_per_trade
        
        # Calculate units we can trade
        units = max_risk_amount / risk_per_unit
        
        # Convert to lots
        lots = int(units / lot_size)
        lots = max(self.min_lots, min(lots, self.max_lots))
        
        quantity = lot_size * lots
        actual_risk = risk_per_unit * quantity
        risk_percent = actual_risk / self.account_balance
        
        return PositionSize(
            quantity=quantity,
            lots=lots,
            lot_size=lot_size,
            risk_amount=actual_risk,
            risk_percent=risk_percent,
            method_used=SizingMethod.FIXED_FRACTIONAL.value,
            notes=f"Risking {self.max_risk_per_trade*100:.1f}% = ₹{max_risk_amount:,.0f}"
        )
    
    def _kelly_sizing(
        self,
        instrument: str,
        lot_size: int,
        entry_price: float,
        risk_per_unit: float,
        win_rate: float,
        avg_win: float,
        avg_loss: float
    ) -> PositionSize:
        """
        Kelly Criterion sizing - optimal bet size based on edge.
        """
        # Default values if not provided
        if avg_win is None:
            avg_win = risk_per_unit * 2  # Assume 2:1 RR
        if avg_loss is None:
            avg_loss = risk_per_unit
        
        # Calculate Kelly fraction
        kelly = self.calculate_kelly_fraction(win_rate, avg_win, avg_loss)
        
        # Apply half-Kelly for safety
        if self.method == SizingMethod.HALF_KELLY:
            kelly = kelly / 2
        
        # Kelly can be negative (don't trade) or > 1 (over-leverage)
        if kelly <= 0:
            logger.warning(f"Kelly fraction is {kelly:.2f} (negative edge), using minimum")
            return PositionSize(
                quantity=lot_size * self.min_lots,
                lots=self.min_lots,
                lot_size=lot_size,
                risk_amount=risk_per_unit * lot_size * self.min_lots,
                risk_percent=0,
                method_used=self.method.value,
                kelly_fraction=kelly,
                notes=f"Negative edge (Kelly={kelly:.2f}), trading minimum"
            )
        
        # Cap Kelly at max risk per trade
        kelly = min(kelly, self.max_risk_per_trade * 5)  # Max 5x the base risk
        
        # Calculate position size
        risk_amount = self.account_balance * kelly
        units = risk_amount / risk_per_unit
        lots = int(units / lot_size)
        lots = max(self.min_lots, min(lots, self.max_lots))
        
        quantity = lot_size * lots
        actual_risk = risk_per_unit * quantity
        risk_percent = actual_risk / self.account_balance
        
        return PositionSize(
            quantity=quantity,
            lots=lots,
            lot_size=lot_size,
            risk_amount=actual_risk,
            risk_percent=risk_percent,
            method_used=self.method.value,
            kelly_fraction=kelly,
            notes=f"Kelly={kelly:.2%}, Win Rate={win_rate:.1%}, RR={avg_win/avg_loss:.1f}"
        )
    
    def _atr_sizing(
        self,
        instrument: str,
        lot_size: int,
        entry_price: float,
        risk_per_unit: float,
        atr: float
    ) -> PositionSize:
        """
        ATR-based sizing - adjust for volatility.
        
        Higher ATR = smaller position (more volatile)
        Lower ATR = larger position (less volatile)
        """
        if atr is None or atr <= 0:
            logger.warning("ATR not provided, falling back to fixed fractional")
            return self._fixed_fractional_sizing(
                instrument, lot_size, entry_price, risk_per_unit
            )
        
        # Target risk as % of capital
        target_risk = self.account_balance * self.max_risk_per_trade
        
        # Adjust risk per unit based on ATR
        # If ATR is high, use ATR as risk; if provided SL is wider, use that
        effective_risk = max(risk_per_unit, atr)
        
        # Calculate position
        units = target_risk / effective_risk
        lots = int(units / lot_size)
        lots = max(self.min_lots, min(lots, self.max_lots))
        
        quantity = lot_size * lots
        actual_risk = effective_risk * quantity
        risk_percent = actual_risk / self.account_balance
        
        return PositionSize(
            quantity=quantity,
            lots=lots,
            lot_size=lot_size,
            risk_amount=actual_risk,
            risk_percent=risk_percent,
            method_used=SizingMethod.ATR_BASED.value,
            notes=f"ATR={atr:.2f}, Effective Risk={effective_risk:.2f}"
        )
    
    def update_balance(self, new_balance: float):
        """Update account balance after P&L"""
        old_balance = self.account_balance
        self.account_balance = new_balance
        logger.info(f"📊 Balance updated: ₹{old_balance:,.0f} → ₹{new_balance:,.0f}")
    
    def get_stats(self) -> Dict[str, Any]:
        """Get current sizer configuration"""
        return {
            'method': self.method.value,
            'account_balance': self.account_balance,
            'max_risk_per_trade': self.max_risk_per_trade,
            'max_risk_amount': self.account_balance * self.max_risk_per_trade,
            'max_position_pct': self.max_position_pct,
            'min_lots': self.min_lots,
            'max_lots': self.max_lots
        }


# =============================================================================
# SINGLETON INSTANCE
# =============================================================================

_position_sizer: Optional[PositionSizer] = None


def get_position_sizer(
    account_balance: float = None,
    method: SizingMethod = None,
    **kwargs
) -> PositionSizer:
    """Get or create the global position sizer instance"""
    global _position_sizer
    
    if _position_sizer is None:
        _position_sizer = PositionSizer(
            account_balance=account_balance or 500000.0,
            method=method or SizingMethod.HALF_KELLY,
            **kwargs
        )
    elif account_balance:
        _position_sizer.update_balance(account_balance)
    
    return _position_sizer


# =============================================================================
# QUICK TEST
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    sizer = PositionSizer(
        account_balance=500000,
        max_risk_per_trade=0.02,
        method=SizingMethod.HALF_KELLY
    )
    
    # Test scenarios
    print("\n" + "="*60)
    print("POSITION SIZING TESTS")
    print("="*60)
    
    # Scenario 1: CRUDEOIL with 55% win rate
    result = sizer.calculate_quantity(
        instrument='CRUDEOIL',
        exchange='MCX',
        entry_price=5500,
        stop_loss_price=5450,  # 50 point SL
        win_rate=0.55,
        avg_win=100,  # Average win ₹100
        avg_loss=50   # Average loss ₹50
    )
    print(f"\n📊 CRUDEOIL (55% WR, 2:1 RR):")
    print(f"   Lots: {result.lots}, Qty: {result.quantity}")
    print(f"   Risk: ₹{result.risk_amount:,.0f} ({result.risk_percent:.2%})")
    print(f"   Kelly: {result.kelly_fraction:.2%}" if result.kelly_fraction else "")
    print(f"   Notes: {result.notes}")
    
    # Scenario 2: NIFTY with 50% win rate
    result = sizer.calculate_quantity(
        instrument='NIFTY',
        exchange='NFO',
        entry_price=24000,
        stop_loss_price=23900,  # 100 point SL
        win_rate=0.50,
        avg_win=150,
        avg_loss=100
    )
    print(f"\n📊 NIFTY (50% WR, 1.5:1 RR):")
    print(f"   Lots: {result.lots}, Qty: {result.quantity}")
    print(f"   Risk: ₹{result.risk_amount:,.0f} ({result.risk_percent:.2%})")
    print(f"   Notes: {result.notes}")
    
    # Scenario 3: Poor win rate
    result = sizer.calculate_quantity(
        instrument='BANKNIFTY',
        exchange='NFO',
        entry_price=51000,
        stop_loss_price=50800,
        win_rate=0.40,  # 40% win rate
        avg_win=200,
        avg_loss=200    # 1:1 RR
    )
    print(f"\n📊 BANKNIFTY (40% WR, 1:1 RR - Negative Edge):")
    print(f"   Lots: {result.lots}, Qty: {result.quantity}")
    print(f"   Kelly: {result.kelly_fraction:.2%}" if result.kelly_fraction else "")
    print(f"   Notes: {result.notes}")
    
    print("\n" + "="*60)

#!/usr/bin/env python3
"""
🎯 UNIFIED OPTION CHAIN GREEKS ENGINE
=====================================

Production-ready Greeks/IV calculation for the main trading backend.
Works with ANY instrument (MCX CRUDEOIL, NSE NIFTY/BANKNIFTY, etc.)

CORRECT PRICING MODELS:
- NSE/BSE (Index Options) → Black-Scholes (spot-based)
- MCX (Futures Options)   → Black Model (futures-based)

Integrates with:
- solid_symbol_manager.py (dynamic instrument selection)
- crude_atm_websocket.py (live tick processing)
- angel_greeks.py (API-based Greeks as fallback)

Author: Production System
"""

import math
import logging
from datetime import datetime
from typing import Dict, Optional, Tuple, List
from scipy.stats import norm
from scipy.optimize import brentq
import pandas as pd

logger = logging.getLogger(__name__)


# ============================================================================
# BLACK-SCHOLES MODEL (for Index Options - NIFTY, BANKNIFTY)
# ============================================================================

class BlackScholesModel:
    """
    Black-Scholes model for European options on spot/index.
    Use for: NSE NIFTY, BANKNIFTY, SENSEX, etc.
    """
    
    @staticmethod
    def price(S: float, K: float, T: float, r: float, sigma: float, opt_type: str) -> Optional[float]:
        """
        Black-Scholes European option price.
        
        Args:
            S: Spot/Index price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free rate (e.g., 0.065 for 6.5%)
            sigma: Implied volatility (e.g., 0.20 for 20%)
            opt_type: 'CE' or 'PE'
        
        Returns:
            Option price or None if invalid inputs
        """
        try:
            if sigma <= 0 or T <= 0 or S <= 0 or K <= 0:
                return None
            
            d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
            d2 = d1 - sigma * math.sqrt(T)
            
            if opt_type.upper() == 'CE':
                return S * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
            else:  # PE
                return K * math.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)
                
        except Exception as e:
            logger.debug(f"Black-Scholes price error: {e}")
            return None
    
    @staticmethod
    def greeks(S: float, K: float, T: float, r: float, sigma: float, opt_type: str) -> Optional[Dict]:
        """
        Calculate Greeks using Black-Scholes model.
        
        Returns:
            Dict with delta, gamma, theta, vega, rho (per-day/per-percent units)
        """
        try:
            if sigma <= 0 or T <= 0 or S <= 0 or K <= 0:
                return None
            
            sqrt_T = math.sqrt(T)
            d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
            d2 = d1 - sigma * sqrt_T
            
            # Standard normal PDF at d1
            nd1 = (1.0 / math.sqrt(2 * math.pi)) * math.exp(-0.5 * d1 ** 2)
            
            # Gamma is same for CE/PE
            gamma = nd1 / (S * sigma * sqrt_T)
            
            # Vega is same for CE/PE (per 1% change = / 100)
            vega = S * nd1 * sqrt_T / 100.0
            
            if opt_type.upper() == 'CE':
                delta = norm.cdf(d1)
                theta = (-S * nd1 * sigma / (2 * sqrt_T)
                         - r * K * math.exp(-r * T) * norm.cdf(d2))
                rho = K * T * math.exp(-r * T) * norm.cdf(d2)
            else:  # PE
                delta = -norm.cdf(-d1)
                theta = (-S * nd1 * sigma / (2 * sqrt_T)
                         + r * K * math.exp(-r * T) * norm.cdf(-d2))
                rho = -K * T * math.exp(-r * T) * norm.cdf(-d2)
            
            return {
                'delta': round(delta, 4),
                'gamma': round(gamma, 6),
                'theta': round(theta / 365.0, 4),  # Per-day
                'vega': round(vega, 4),             # Per 1% vol change
                'rho': round(rho / 100.0, 4),       # Per 1% rate change
            }
            
        except Exception as e:
            logger.debug(f"Black-Scholes Greeks error: {e}")
            return None
    
    @staticmethod
    def implied_volatility(S: float, K: float, T: float, r: float, 
                           opt_price: float, opt_type: str,
                           tol: float = 1e-5, max_iter: int = 100) -> Optional[float]:
        """
        Calculate IV using Brent's method (faster than bisection).
        
        Returns:
            IV as decimal (e.g., 0.20 for 20%) or None
        """
        try:
            if opt_price <= 0 or S <= 0 or K <= 0 or T <= 0:
                return None
            
            # Check for intrinsic value bounds
            intrinsic = max(0, S - K) if opt_type.upper() == 'CE' else max(0, K - S)
            if opt_price < intrinsic:
                return None  # Price below intrinsic value
            
            def objective(sigma):
                price = BlackScholesModel.price(S, K, T, r, sigma, opt_type)
                return (price or 0) - opt_price
            
            # Use Brent's method (faster than bisection)
            iv = brentq(objective, 0.001, 5.0, xtol=tol, maxiter=max_iter)
            
            if 0.001 <= iv <= 5.0:
                return iv
            return None
            
        except (ValueError, RuntimeError) as e:
            logger.debug(f"Black-Scholes IV calculation failed: {e}")
            return None


# ============================================================================
# BLACK MODEL (for Futures Options - MCX CRUDEOIL, GOLD, etc.)
# ============================================================================

class BlackModel:
    """
    Black model for European options on futures.
    Use for: MCX CRUDEOIL, NATURALGAS, GOLD, SILVER, etc.
    """
    
    @staticmethod
    def price(F: float, K: float, T: float, r: float, sigma: float, opt_type: str) -> Optional[float]:
        """
        Black model futures option price.
        
        Args:
            F: Futures price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free rate
            sigma: Implied volatility
            opt_type: 'CE'/'call' or 'PE'/'put'
        
        Returns:
            Option price or None
        """
        try:
            if T <= 0 or sigma <= 0:
                # At expiry, return intrinsic value
                if opt_type.upper() in ('CE', 'CALL'):
                    return max(0.0, F - K)
                else:
                    return max(0.0, K - F)
            
            if F <= 0 or K <= 0:
                return None
            
            sqrt_T = math.sqrt(T)
            d1 = (math.log(F / K) + 0.5 * sigma ** 2 * T) / (sigma * sqrt_T)
            d2 = d1 - sigma * sqrt_T
            
            discount = math.exp(-r * T)
            
            if opt_type.upper() in ('CE', 'CALL'):
                return discount * (F * norm.cdf(d1) - K * norm.cdf(d2))
            else:  # PE/PUT
                return discount * (K * norm.cdf(-d2) - F * norm.cdf(-d1))
                
        except Exception as e:
            logger.debug(f"Black model price error: {e}")
            return None
    
    @staticmethod
    def greeks(F: float, K: float, T: float, r: float, sigma: float, opt_type: str) -> Optional[Dict]:
        """
        Calculate Greeks using Black model for futures options.
        
        Returns:
            Dict with delta, gamma, theta, vega
        """
        try:
            if T <= 0 or sigma <= 0 or F <= 0 or K <= 0:
                return None
            
            sqrt_T = math.sqrt(T)
            d1 = (math.log(F / K) + 0.5 * sigma ** 2 * T) / (sigma * sqrt_T)
            d2 = d1 - sigma * sqrt_T
            
            discount = math.exp(-r * T)
            nd1 = norm.pdf(d1)  # Standard normal PDF
            
            # Black model Greeks
            if opt_type.upper() in ('CE', 'CALL'):
                delta = discount * norm.cdf(d1)
                theta = (-F * discount * nd1 * sigma / (2 * sqrt_T)
                         - r * F * discount * norm.cdf(d1))
            else:  # PE/PUT
                delta = -discount * norm.cdf(-d1)
                theta = (-F * discount * nd1 * sigma / (2 * sqrt_T)
                         + r * F * discount * norm.cdf(-d1))
            
            gamma = discount * nd1 / (F * sigma * sqrt_T)
            vega = F * discount * nd1 * sqrt_T / 100.0  # Per 1% vol change
            
            return {
                'delta': round(delta, 4),
                'gamma': round(gamma, 6),
                'theta': round(theta / 365.0, 4),  # Per-day
                'vega': round(vega, 4),
            }
            
        except Exception as e:
            logger.debug(f"Black model Greeks error: {e}")
            return None
    
    @staticmethod
    def implied_volatility(F: float, K: float, T: float, r: float,
                           opt_price: float, opt_type: str,
                           tol: float = 1e-5, max_iter: int = 100) -> Optional[float]:
        """
        Calculate IV for futures options using Brent's method.
        
        Returns:
            IV as decimal (e.g., 0.35 for 35%) or None
        """
        try:
            if opt_price <= 0 or F <= 0 or K <= 0 or T <= 0:
                return None
            
            # Check intrinsic value
            intrinsic = max(0, F - K) if opt_type.upper() in ('CE', 'CALL') else max(0, K - F)
            time_value = opt_price - intrinsic
            if time_value <= 0:
                return None  # No time value means IV undefined
            
            def objective(sigma):
                price = BlackModel.price(F, K, T, r, sigma, opt_type)
                return (price or 0) - opt_price
            
            iv = brentq(objective, 0.001, 5.0, xtol=tol, maxiter=max_iter)
            
            if 0.001 <= iv <= 5.0:
                return iv
            return None
            
        except (ValueError, RuntimeError) as e:
            logger.debug(f"Black model IV calculation failed: {e}")
            return None


# ============================================================================
# UNIFIED GREEKS ENGINE (Auto-selects correct model)
# ============================================================================

class GreeksEngine:
    """
    Unified Greeks Engine - Automatically selects correct pricing model.
    
    Usage:
        engine = GreeksEngine()
        
        # For NSE Index options (uses Black-Scholes)
        greeks = engine.calculate('NIFTY', 'NSE', 26000, 26100, 0.02, 40.5, 'CE')
        
        # For MCX Commodity options (uses Black Model)
        greeks = engine.calculate('CRUDEOIL', 'MCX', 5400, 5450, 0.05, 125.0, 'CE')
    """
    
    # Risk-free rate (RBI repo rate)
    RISK_FREE_RATE = 0.065  # 6.5%
    
    # Exchange types
    INDEX_EXCHANGES = {'NSE', 'BSE', 'NFO', 'BFO'}
    FUTURES_EXCHANGES = {'MCX', 'NCDEX', 'CDS'}
    
    def __init__(self, risk_free_rate: float = None):
        self.risk_free_rate = risk_free_rate or self.RISK_FREE_RATE
        
    def get_model(self, exchange: str):
        """Get appropriate pricing model based on exchange."""
        if exchange.upper() in self.FUTURES_EXCHANGES:
            return BlackModel
        else:
            return BlackScholesModel
    
    def calculate(
        self,
        instrument: str,
        exchange: str,
        underlying_price: float,
        strike: float,
        time_to_expiry: float,
        option_price: float,
        opt_type: str
    ) -> Optional[Dict]:
        """
        Calculate IV and Greeks with automatic model selection.
        
        Args:
            instrument: Symbol name (e.g., 'NIFTY', 'CRUDEOIL')
            exchange: Exchange code (e.g., 'NSE', 'MCX')
            underlying_price: Spot (for indices) or Futures price (for commodities)
            strike: Strike price
            time_to_expiry: T in years (e.g., 0.02 for ~1 week)
            option_price: Current option LTP
            opt_type: 'CE' or 'PE'
        
        Returns:
            Dict with iv, delta, gamma, theta, vega + metadata
        """
        try:
            # Select model
            Model = self.get_model(exchange)
            model_name = 'BLACK' if exchange.upper() in self.FUTURES_EXCHANGES else 'BLACK_SCHOLES'
            
            # Calculate IV first
            iv = Model.implied_volatility(
                underlying_price, strike, time_to_expiry,
                self.risk_free_rate, option_price, opt_type
            )
            
            if iv is None:
                logger.debug(f"IV calculation failed for {instrument} {strike}{opt_type}")
                return None
            
            # Calculate Greeks
            greeks = Model.greeks(
                underlying_price, strike, time_to_expiry,
                self.risk_free_rate, iv, opt_type
            )
            
            if greeks is None:
                logger.debug(f"Greeks calculation failed for {instrument} {strike}{opt_type}")
                return None
            
            # Build result
            result = {
                'instrument': instrument,
                'exchange': exchange,
                'strike': strike,
                'opt_type': opt_type,
                'underlying': underlying_price,
                'ltp': option_price,
                'iv': round(iv * 100, 2),  # As percentage
                'iv_decimal': iv,
                'model': model_name,
                **greeks
            }
            
            logger.debug(
                f"✅ {instrument} {strike}{opt_type}: "
                f"IV={result['iv']:.1f}% δ={greeks['delta']:.3f} "
                f"γ={greeks['gamma']:.5f} θ={greeks['theta']:.2f} ν={greeks['vega']:.2f}"
            )
            
            return result
            
        except Exception as e:
            logger.error(f"Greeks calculation error: {e}")
            return None
    
    def calculate_from_tick(
        self,
        tick_data: Dict,
        underlying_price: float,
        strike: float,
        expiry: datetime,
        opt_type: str,
        exchange: str = 'MCX'
    ) -> Optional[Dict]:
        """
        Calculate Greeks from a live tick.
        
        Args:
            tick_data: Dict with 'ltp' or 'last_traded_price'
            underlying_price: Current futures/spot price
            strike: Strike price
            expiry: Expiry datetime
            opt_type: 'CE' or 'PE'
            exchange: Exchange code
        
        Returns:
            Greeks dict or None
        """
        try:
            # Extract LTP from tick
            ltp = tick_data.get('ltp') or tick_data.get('last_traded_price', 0)
            if isinstance(ltp, (int, float)) and ltp > 1000:
                ltp = ltp / 100  # Angel API sends × 100
            
            if not ltp or ltp <= 0:
                return None
            
            # Calculate time to expiry
            now = datetime.now()
            if isinstance(expiry, str):
                expiry = datetime.strptime(expiry, '%Y-%m-%d')
            elif isinstance(expiry, datetime):
                pass
            else:
                expiry = datetime.combine(expiry, datetime.min.time())
            
            T = max((expiry - now).total_seconds() / (365.25 * 24 * 3600), 0.001)
            
            # Get instrument name from tick if available
            instrument = tick_data.get('symbol', tick_data.get('instrument_name', 'UNKNOWN'))
            
            return self.calculate(
                instrument=instrument,
                exchange=exchange,
                underlying_price=underlying_price,
                strike=strike,
                time_to_expiry=T,
                option_price=ltp,
                opt_type=opt_type
            )
            
        except Exception as e:
            logger.error(f"Calculate from tick error: {e}")
            return None


# ============================================================================
# OPTION CHAIN PROCESSOR (Batch processing for full chain)
# ============================================================================

class OptionChainProcessor:
    """
    Process entire option chain with Greeks.
    Used for batch analysis and dashboard display.
    """
    
    def __init__(self, exchange: str = 'MCX'):
        self.engine = GreeksEngine()
        self.exchange = exchange
    
    def process_chain(
        self,
        chain_data: pd.DataFrame,
        underlying_price: float,
        expiry: datetime
    ) -> pd.DataFrame:
        """
        Process entire option chain DataFrame.
        
        Args:
            chain_data: DataFrame with columns: strike, ltp, type (CE/PE), oi, volume
            underlying_price: Current underlying price
            expiry: Expiry datetime
        
        Returns:
            Enhanced DataFrame with IV and Greeks
        """
        if chain_data.empty:
            return chain_data
        
        # Calculate time to expiry
        now = datetime.now()
        if isinstance(expiry, str):
            expiry = datetime.strptime(expiry, '%Y-%m-%d')
        T = max((expiry - now).total_seconds() / (365.25 * 24 * 3600), 0.001)
        
        results = []
        
        for _, row in chain_data.iterrows():
            try:
                strike = row.get('strike', 0)
                ltp = row.get('ltp', 0)
                opt_type = row.get('type', 'CE')
                
                if ltp <= 0 or strike <= 0:
                    results.append({**row.to_dict(), 'iv': None, 'delta': None, 'gamma': None, 'theta': None, 'vega': None})
                    continue
                
                greeks_result = self.engine.calculate(
                    instrument=row.get('symbol', 'UNKNOWN'),
                    exchange=self.exchange,
                    underlying_price=underlying_price,
                    strike=strike,
                    time_to_expiry=T,
                    option_price=ltp,
                    opt_type=opt_type
                )
                
                if greeks_result:
                    results.append({
                        **row.to_dict(),
                        'iv': greeks_result['iv'],
                        'delta': greeks_result['delta'],
                        'gamma': greeks_result['gamma'],
                        'theta': greeks_result['theta'],
                        'vega': greeks_result['vega'],
                    })
                else:
                    results.append({**row.to_dict(), 'iv': None, 'delta': None, 'gamma': None, 'theta': None, 'vega': None})
                    
            except Exception as e:
                logger.debug(f"Chain processing error for strike {row.get('strike')}: {e}")
                results.append({**row.to_dict(), 'iv': None, 'delta': None, 'gamma': None, 'theta': None, 'vega': None})
        
        return pd.DataFrame(results)
    
    def get_atm_summary(
        self,
        underlying_price: float,
        ce_ltp: float,
        pe_ltp: float,
        atm_strike: float,
        expiry: datetime
    ) -> Dict:
        """
        Get quick ATM CE/PE Greeks summary for dashboard.
        """
        now = datetime.now()
        if isinstance(expiry, str):
            expiry = datetime.strptime(expiry, '%Y-%m-%d')
        T = max((expiry - now).total_seconds() / (365.25 * 24 * 3600), 0.001)
        
        ce_greeks = self.engine.calculate(
            instrument='ATM',
            exchange=self.exchange,
            underlying_price=underlying_price,
            strike=atm_strike,
            time_to_expiry=T,
            option_price=ce_ltp,
            opt_type='CE'
        )
        
        pe_greeks = self.engine.calculate(
            instrument='ATM',
            exchange=self.exchange,
            underlying_price=underlying_price,
            strike=atm_strike,
            time_to_expiry=T,
            option_price=pe_ltp,
            opt_type='PE'
        )
        
        return {
            'ce': ce_greeks or {},
            'pe': pe_greeks or {},
            'atm_strike': atm_strike,
            'underlying': underlying_price,
            'expiry': expiry.strftime('%Y-%m-%d') if isinstance(expiry, datetime) else str(expiry),
            'time_to_expiry_days': round(T * 365, 1)
        }


# ============================================================================
# SINGLETON FOR EASY IMPORT
# ============================================================================

_greeks_engine_instance = None

def get_greeks_engine() -> GreeksEngine:
    """Get singleton GreeksEngine instance."""
    global _greeks_engine_instance
    if _greeks_engine_instance is None:
        _greeks_engine_instance = GreeksEngine()
    return _greeks_engine_instance


# ============================================================================
# TEST
# ============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    print("🧪 TESTING OPTION CHAIN GREEKS ENGINE")
    print("=" * 60)
    
    engine = GreeksEngine()
    
    # Test MCX CRUDEOIL (Black Model)
    print("\n📊 MCX CRUDEOIL (Black Model):")
    result = engine.calculate(
        instrument='CRUDEOIL',
        exchange='MCX',
        underlying_price=5450,
        strike=5400,
        time_to_expiry=0.05,  # ~18 days
        option_price=125.0,
        opt_type='CE'
    )
    if result:
        print(f"   IV: {result['iv']:.1f}%")
        print(f"   Delta: {result['delta']:.4f}")
        print(f"   Gamma: {result['gamma']:.6f}")
        print(f"   Theta: {result['theta']:.4f}/day")
        print(f"   Vega: {result['vega']:.4f}")
    
    # Test NSE NIFTY (Black-Scholes)
    print("\n📊 NSE NIFTY (Black-Scholes):")
    result = engine.calculate(
        instrument='NIFTY',
        exchange='NSE',
        underlying_price=24500,
        strike=24500,
        time_to_expiry=0.02,  # ~1 week
        option_price=185.0,
        opt_type='CE'
    )
    if result:
        print(f"   IV: {result['iv']:.1f}%")
        print(f"   Delta: {result['delta']:.4f}")
        print(f"   Gamma: {result['gamma']:.6f}")
        print(f"   Theta: {result['theta']:.4f}/day")
        print(f"   Vega: {result['vega']:.4f}")
    
    print("\n✅ Tests complete!")

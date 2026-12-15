#!/usr/bin/env python3
"""
MCX Live Option Chain Viewer
============================

Generic utility for displaying real-time MCX option chain data
with Greeks, Implied Volatility, and support/resistance levels.

Supported Instruments:
- CRUDEOIL (Crude Oil)
- CRUDEOILM (Crude Oil Mini)
- NATURALGAS (Natural Gas)
- GOLD, GOLDM, SILVER, SILVERM, etc.

Features:
- Live option chain data via mcxlib
- Black Model for futures options pricing
- Greeks calculation (Delta, Gamma, Theta, Vega)
- Implied Volatility using Brent's method
- Put-Call Ratio (PCR) analysis
- Support/Resistance detection
- Trend indicators (Bullish/Bearish/Neutral)

Usage:
    python crudeoil_option_live_mcx.py [INSTRUMENT]
    python crudeoil_option_live_mcx.py CRUDEOILM

Note: This is separate from the main trading bot (mcx.py).
      It's a standalone monitoring tool using mcxlib C++ bindings.
"""

import sys
from pathlib import Path

# Ensure local mcxlib is used instead of pip-installed version
_src_dir = Path(__file__).resolve().parent.parent  # backend/src
if str(_src_dir) not in sys.path:
    sys.path.insert(0, str(_src_dir))

import asyncio
import math
from datetime import datetime
from typing import List, Dict, Tuple

import pandas as pd
from scipy.stats import norm
from scipy.optimize import brentq

from mcxlib.market_data import (
    get_recent_expires,
    get_option_chain,
    get_market_watch,
)

# ------------------------- Terminal styles ---------------------------
RESET = "\033[0m"

def _wrap(code: str, txt: str) -> str:
    return f"\033[{code}m{txt}{RESET}"

def bold(t): return _wrap("1", t)

def cyan(t): return _wrap("96", t)

def yellow(t): return _wrap("93", t)

def green(t): return _wrap("92", t)

def red(t): return _wrap("91", t)

def gray(t): return _wrap("90", t)

# ------------------------- Helpers -----------------------------------

def round_nearest(x: float, step: int = 50) -> int:
    return int(round(x / step) * step)

def black_model_option_price(F, K, T, r, sigma, option_type='call'):
    """🔥 CORRECT: Black model for pricing European options on futures"""
    try:
        if T <= 0 or sigma <= 0:
            return max(0.0, F - K) if option_type == 'call' else max(0.0, K - F)

        d1 = (math.log(F / K) + 0.5 * sigma**2 * T) / (sigma * math.sqrt(T))
        d2 = d1 - sigma * math.sqrt(T)

        if option_type == 'call':
            price = math.exp(-r * T) * (F * norm.cdf(d1) - K * norm.cdf(d2))
        else:
            price = math.exp(-r * T) * (K * norm.cdf(-d2) - F * norm.cdf(-d1))
        
        return price
    except Exception:
        return None

def calculate_implied_volatility(option_price, F, K, T, r, option_type='call'):
    """🔥 CORRECT: Calculate IV using Black Model and Brent's method for futures options"""
    try:
        # Input validation
        if option_price <= 0 or F <= 0 or K <= 0 or T <= 0:
            return None
        
        # Check if option has time value
        intrinsic = max(0, F - K) if option_type.lower() == 'call' else max(0, K - F)
        time_value = option_price - intrinsic
        if time_value <= 0:
            return None

        def objective(sigma):
            return black_model_option_price(F, K, T, r, sigma, option_type) - option_price

        # Brent's method with robust bounds: 0.1% to 500% volatility
        iv = brentq(objective, 1e-3, 5.0, maxiter=500)
        
        # Sanity check
        if 0.001 <= iv <= 5.0:  # 0.1% to 500%
            return iv
        else:
            return None
    except Exception:
        return None


def calculate_greeks(S, K, T, r, sigma, option_type="call"):
    """🔥 CORRECT: Calculate Greeks using Black Model for futures options"""
    if T <= 0 or sigma == 0:
        return 0, 0, 0, 0
    
    try:
        d1 = (math.log(S / K) + 0.5 * sigma**2 * T) / (sigma * math.sqrt(T))
        d2 = d1 - sigma * math.sqrt(T)
        
        # Greeks for Black Model (futures options)
        if option_type.lower() == "call":
            delta = math.exp(-r * T) * norm.cdf(d1)
            theta = (-S * math.exp(-r * T) * norm.pdf(d1) * sigma / (2 * math.sqrt(T)) 
                    - r * S * math.exp(-r * T) * norm.cdf(d1)) / 365
        else:
            delta = -math.exp(-r * T) * norm.cdf(-d1)
            theta = (-S * math.exp(-r * T) * norm.pdf(d1) * sigma / (2 * math.sqrt(T)) 
                    + r * S * math.exp(-r * T) * norm.cdf(-d1)) / 365
        
        gamma = math.exp(-r * T) * norm.pdf(d1) / (S * sigma * math.sqrt(T))
        vega = S * math.exp(-r * T) * norm.pdf(d1) * math.sqrt(T) / 100
        
        return delta, gamma, theta, vega
    except Exception:
        return 0, 0, 0, 0

# ------------------------- Core logic --------------------------------

# Default instrument (can be overridden)
DEFAULT_INSTRUMENT = "CRUDEOIL"

# Strike step sizes for different instruments
STRIKE_STEPS = {
    "CRUDEOIL": 50,
    "CRUDEOILM": 25,
    "NATURALGAS": 5,
    "GOLD": 100,
    "GOLDM": 50,
    "SILVER": 500,
    "SILVERM": 250,
}

def get_strike_step(instrument: str) -> int:
    """Get strike step size for instrument"""
    return STRIKE_STEPS.get(instrument.upper(), 50)


def nearest_expiry(instrument: str = DEFAULT_INSTRUMENT) -> str:
    df_exp = get_recent_expires(instrument)
    # ensure date ordering
    df_exp["_dt"] = pd.to_datetime(df_exp["Expiry"], format="%d%b%Y", errors="coerce")
    df_exp = df_exp.sort_values("_dt")
    for exp in df_exp["Expiry"]:
        try:
            oc = get_option_chain(instrument, exp)
            if not oc.empty and ((oc.get("CE_OpenInterest", 0) + oc.get("PE_OpenInterest", 0)).sum() > 0):
                return exp
        except Exception:
            continue
    # fallback to first
    return df_exp.iloc[0]["Expiry"]


def spot_price(instrument: str = DEFAULT_INSTRUMENT) -> float:
    mw = get_market_watch()
    instr_col = "Instrument" if "Instrument" in mw.columns else (
        "InstrumentType" if "InstrumentType" in mw.columns else None
    )
    if instr_col:
        mask = (mw["Symbol"] == instrument) & (mw[instr_col].str.contains("FUT", na=False))
    else:
        mask = mw["Symbol"] == instrument
    row = mw[mask]
    if row.empty:
        raise ValueError(f"{instrument} future not found in market watch response")
    for col in ["LastRate", "Last", "LTP", "Price", "Close", "Sell", row.columns[-1]]:
        if col in row.columns:
            try:
                return float(row.iloc[0][col])
            except (ValueError, TypeError):
                continue
    raise ValueError("Numeric price not found in market watch response")


def fetch_chain(expiry: str, instrument: str = DEFAULT_INSTRUMENT) -> pd.DataFrame:
    return get_option_chain(instrument, expiry)


def process_chain(df: pd.DataFrame, fut_ltp: float, expiry: str, instrument: str = DEFAULT_INSTRUMENT) -> Tuple[List[Dict], Dict]:
    step = get_strike_step(instrument)
    atm = round_nearest(fut_ltp, step)
    # Dynamic range based on instrument (10 strikes each side)
    strike_range = step * 10
    lower = atm - strike_range
    upper = atm + strike_range
    strike_col = "StrikePrice" if "StrikePrice" in df.columns else (
        "CE_StrikePrice" if "CE_StrikePrice" in df.columns else None
    )
    if strike_col is None:
        raise ValueError("Strike price column not found in option chain")
    subset = df[(df[strike_col].between(lower, upper))].copy()

    oi_data: List[Dict] = []
    ce_oi_tot = pe_oi_tot = 0
    atm_ce_oi = atm_pe_oi = 0

    high_ce = []
    high_pe = []
    ce_prem = {}
    pe_prem = {}

    T = max((datetime.strptime(expiry, "%d%b%Y") - datetime.now()).days, 1) / 365
    r = 0.06

    for _, row in subset.iterrows():
        strike = int(row[strike_col])
        ce_oi = int(row.get("CE_OpenInterest", 0))
        pe_oi = int(row.get("PE_OpenInterest", 0))
        ce_ltp = float(row.get("CE_LTP", 0))
        pe_ltp = float(row.get("PE_LTP", 0))
        ce_vol = int(row.get("CE_Volume", 0))
        pe_vol = int(row.get("PE_Volume", 0))
        
        # Calculate REAL IV using Black Model ONLY - NO FALLBACKS
        ce_iv_raw = None
        pe_iv_raw = None
        
        # ONLY use Black Model IV calculation from actual option prices
        if ce_ltp > 0:
            ce_iv_calculated = calculate_implied_volatility(
                option_price=ce_ltp,
                F=fut_ltp,
                K=strike,
                T=T,
                r=r,
                option_type='call'
            )
            if ce_iv_calculated:
                ce_iv_raw = ce_iv_calculated * 100  # Convert to percentage
                print(f"   ✅ CE {strike}: Calculated IV = {ce_iv_raw:.1f}% from LTP ₹{ce_ltp}")
        
        if pe_ltp > 0:
            pe_iv_calculated = calculate_implied_volatility(
                option_price=pe_ltp,
                F=fut_ltp,
                K=strike,
                T=T,
                r=r,
                option_type='put'
            )
            if pe_iv_calculated:
                pe_iv_raw = pe_iv_calculated * 100  # Convert to percentage
                print(f"   ✅ PE {strike}: Calculated IV = {pe_iv_raw:.1f}% from LTP ₹{pe_ltp}")
        
        # Check for MCX provided IV data as backup (but don't estimate if missing)
        if ce_iv_raw is None:
            for iv_col in ["CE_ImpliedVolatility", "CE_IV", "CE_ImpliedVol", "ImpliedVolatility_CE"]:
                if iv_col in row and pd.notna(row.get(iv_col)) and row.get(iv_col) != 0:
                    ce_iv_raw = float(row.get(iv_col))
                    print(f"   📊 CE {strike}: MCX provided IV = {ce_iv_raw:.1f}%")
                    break
                    
        if pe_iv_raw is None:
            for iv_col in ["PE_ImpliedVolatility", "PE_IV", "PE_ImpliedVol", "ImpliedVolatility_PE"]:
                if iv_col in row and pd.notna(row.get(iv_col)) and row.get(iv_col) != 0:
                    pe_iv_raw = float(row.get(iv_col))
                    print(f"   📊 PE {strike}: MCX provided IV = {pe_iv_raw:.1f}%")
                    break
        
        # If still no IV data, SKIP this strike (don't show fake data)
        if ce_iv_raw is None and pe_iv_raw is None:
            print(f"   ❌ Strike {strike}: No IV data available, skipping")
            continue
        
        # Convert to decimal for Greeks calculation
        iv_ce = (ce_iv_raw / 100) if ce_iv_raw is not None else None
        iv_pe = (pe_iv_raw / 100) if pe_iv_raw is not None else None

        # Calculate Greeks only if we have REAL IV data
        delta_ce = gamma_ce = theta_ce = vega_ce = 0
        delta_pe = gamma_pe = theta_pe = vega_pe = 0
        
        if iv_ce is not None:
            delta_ce, gamma_ce, theta_ce, vega_ce = calculate_greeks(fut_ltp, strike, T, r, iv_ce, "call")
        if iv_pe is not None:
            delta_pe, gamma_pe, theta_pe, vega_pe = calculate_greeks(fut_ltp, strike, T, r, iv_pe, "put")

        oi_data.append({
            "Symbol": instrument, "Strike": strike,
            "CE OI": ce_oi,
            "PE OI": pe_oi,
            "CE IV%": round(ce_iv_raw, 1) if ce_iv_raw is not None else "N/A",
            "PE IV%": round(pe_iv_raw, 1) if pe_iv_raw is not None else "N/A",
            "CE Δ": round(delta_ce, 3) if iv_ce is not None else "N/A",
            "PE Δ": round(delta_pe, 3) if iv_pe is not None else "N/A",
            "CE Γ": round(gamma_ce, 4) if iv_ce is not None else "N/A",
            "CE Θ": round(theta_ce, 2) if iv_ce is not None else "N/A",
            "CE Vega": round(vega_ce, 2) if iv_ce is not None else "N/A",
            "PE Γ": round(gamma_pe, 4) if iv_pe is not None else "N/A",
            "PE Θ": round(theta_pe, 2) if iv_pe is not None else "N/A",
            "PE Vega": round(vega_pe, 2) if iv_pe is not None else "N/A",
            "CE Vol": ce_vol,
            "PE Vol": pe_vol,
            "CE LTP": ce_ltp,
            "PE LTP": pe_ltp,
        })

        ce_prem[strike] = ce_ltp
        pe_prem[strike] = pe_ltp
        ce_oi_tot += ce_oi
        pe_oi_tot += pe_oi
        if ce_vol > 500:
            high_ce.append((strike, ce_vol))
        if pe_vol > 500:
            high_pe.append((strike, pe_vol))
        if strike == atm:
            atm_ce_oi = ce_oi
            atm_pe_oi = pe_oi

    stats = {
        "pcr": pe_oi_tot / ce_oi_tot if ce_oi_tot else 0,
        "atm_pcr": atm_pe_oi / atm_ce_oi if atm_ce_oi else 0,
        "high_ce": sorted(high_ce, key=lambda x: x[1], reverse=True),
        "high_pe": sorted(high_pe, key=lambda x: x[1], reverse=True),
        "ce_prem": ce_prem,
        "pe_prem": pe_prem,
        "atm": atm,
    }
    return oi_data, stats


def support_resistance(oi_data: List[Dict]) -> Tuple[int, int]:
    if not oi_data:
        return 0, 0
    highest_ce = max(oi_data, key=lambda x: x["CE OI"])
    highest_pe = max(oi_data, key=lambda x: x["PE OI"])
    return highest_pe["Strike"], highest_ce["Strike"]


def trend(pcr: float, atm_pcr: float) -> str:
    if pcr > 1.2 and atm_pcr > 1.1:
        return "BULLISH"
    if pcr < 0.7 and atm_pcr < 0.8:
        return "BEARISH"
    return "NEUTRAL"


def display(expiry: str, fut_ltp: float, oi_data: List[Dict], stats: Dict, sup: int, res: int, instrument: str = DEFAULT_INSTRUMENT):
    print(bold(cyan(f"\n🛢️  {instrument} OPTION CHAIN (MCX)")))
    print(f"LTP: {fut_ltp:.2f} | Expiry: {expiry} | PCR: {stats['pcr']:.2f} | ATM PCR: {stats['atm_pcr']:.2f}")
    t = trend(stats['pcr'], stats['atm_pcr'])
    color = green if t == "BULLISH" else red if t == "BEARISH" else lambda x: x
    print(f"Trend: {color(t)}")
    df = pd.DataFrame(oi_data)
    if not df.empty:
        print(bold("\nOption Snapshot:"))
        print(df.sort_values("Strike").to_string(index=False))
    else:
        print(yellow("No option data in selected range."))
    print(bold("\nSupport / Resistance:"))
    print(f"Support: {yellow(sup)}  |  Resistance: {yellow(res)}")

# ------------------------- Async loop --------------------------------
async def live_loop(instrument: str = DEFAULT_INSTRUMENT, interval_sec: int = 10):
    print(f"Starting live option chain for {instrument}...")
    while True:
        try:
            expiry = nearest_expiry(instrument)
            chain_df = fetch_chain(expiry, instrument)
            fut_ltp = float(chain_df["UnderlyingValue"].iloc[0]) if "UnderlyingValue" in chain_df.columns else spot_price(instrument)
            if fut_ltp < 100:
                fut_ltp *= 100
            oi_data, stats = process_chain(chain_df, fut_ltp, expiry, instrument)
            sup, res = support_resistance(oi_data)
            display(expiry, fut_ltp, oi_data, stats, sup, res, instrument)
        except Exception as e:
            print(red(f"Error: {e}"))
        for i in range(interval_sec, 0, -1):
            print(gray(f"\rRefreshing in {i}s"), end="")
            await asyncio.sleep(1)
        print()

if __name__ == "__main__":
    import sys
    instrument = sys.argv[1].upper() if len(sys.argv) > 1 else DEFAULT_INSTRUMENT
    asyncio.run(live_loop(instrument))

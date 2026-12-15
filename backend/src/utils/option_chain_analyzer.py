"""
🔥 PROFIT-FOCUSED OPTION CHAIN ANALYZER
Integrates your batch analytics for MAXIMUM MONEY-MAKING potential
"""
import pandas as pd
import numpy as np
import math
from scipy.stats import norm
from scipy.optimize import brentq
from datetime import datetime
import redis
import json
from sqlalchemy import create_engine
import logging
import os
from dotenv import load_dotenv

load_dotenv()

# Throttle missing-FUT noise (1s profit loop used to ERROR every tick).
_FUT_MISS_LOG_INTERVAL_SEC = 60
_last_fut_miss_log_ts = 0.0


def _resolve_pg_url() -> str:
    """Build PG URL preferring Docker DB_* over host-only DATABASE_URL=localhost."""
    user = os.getenv("DB_USER", "postgres")
    password = os.getenv("DB_PASSWORD", "postgres")
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "5432")
    name = os.getenv("DB_NAME", "quantalgo_db")
    built = f"postgresql://{user}:{password}@{host}:{port}/{name}"
    explicit = (os.getenv("DATABASE_URL") or "").strip()
    if not explicit:
        return built
    if host and host not in ("localhost", "127.0.0.1") and (
        "@localhost:" in explicit or "@127.0.0.1:" in explicit
    ):
        return built
    return explicit


class ProfitMaximizerAnalyzer:
    """
    🚀 MONEY-MAKING MACHINE: Batch option chain analysis
    Your code + Profit-focused enhancements
    """
    
    def __init__(self):
        # Redis for live futures price (support REDIS_URL)
        redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
        try:
            self.redis_client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=5)
            try:
                self.redis_client.ping()
            except Exception:
                pass
        except Exception:
            # Fallback to env host/port defaults
            self.redis_client = redis.StrictRedis(
                host=os.getenv('REDIS_HOST', 'localhost'),
                port=int(os.getenv('REDIS_PORT', '6379')),
                password=os.getenv('REDIS_PASSWORD') or None,
                decode_responses=True,
            )
        
        # Lazy PostgreSQL engine (created only if save_analytics is explicitly invoked)
        self._engine = None
        
        # Risk-free rate (current Indian market conditions)
        self.risk_free_rate = 0.065  # 6.5%
        
        # PROFIT THRESHOLDS
        self.min_profit_score = 0.3  # Lowered for NIFTY/index options (smaller base signals)
        self.pcr_bullish_threshold = 0.7  # Strong bullish sentiment
        self.pcr_bearish_threshold = 1.3  # Strong bearish sentiment
        
        logging.info("🚀 ProfitMaximizerAnalyzer initialized - READY TO MAKE MONEY!")

    @property
    def engine(self):
        """Lazy SQLAlchemy engine so 1s real-time option chain loops don't open idle DB pools."""
        if self._engine is None:
            self._engine = create_engine(_resolve_pg_url())
        return self._engine

    def _snapshot_fut_ltp(self, instrument=None):
        """Read fut_ltp from `{instrument}:option_chain` (same key LiveOptionChainBuilder writes)."""
        if not self.redis_client:
            return None
        names = []
        if instrument:
            names.append(str(instrument).strip().lower())
        # Always try common aliases last (NIFTY switch must not hardcode CRUDE only).
        for alias in ("crudeoil", "nifty", "banknifty", "sensex"):
            if alias not in names:
                names.append(alias)
        for name in names:
            try:
                snap_raw = self.redis_client.get(f"{name}:option_chain")
                if not snap_raw:
                    continue
                snap = json.loads(snap_raw)
                fut_ltp = float(snap.get("fut_ltp") or 0)
                if fut_ltp > 0:
                    logging.debug(f"💰 Futures LTP from '{name}:option_chain': ₹{fut_ltp}")
                    return fut_ltp
            except Exception as e:
                logging.debug(f"Snapshot fallback failed for {name}: {e}")
        return None

    def get_futures_price(self, fallback_price=None, instrument=None):
        """Get live futures/underlying price with multiple fallbacks.

        Order of precedence:
        1) Provided fallback_price (from live option-chain snapshot)
        2) `{instrument}:option_chain` Redis snapshot fut_ltp (same path as OC builder)
        3) SolidSymbolManager → Redis `latest_ticks` (live FUT/index)
        4) Legacy string keys (CRUDEOIL_FUT_LTP, …)
        5) Env FALLBACK_FUT_LTP
        """
        # 1) High priority: Explicit fallback from caller (e.g. from NIFTY snapshot)
        if fallback_price is not None:
            try:
                val = float(fallback_price)
                if val > 0:
                    logging.debug(f"💰 Using provided fallback futures price: ₹{val}")
                    return val
            except Exception:
                pass

        # 2) Live option-chain snapshot (instrument-aware; was hard-coded crudeoil only)
        snap_px = self._snapshot_fut_ltp(instrument)
        if snap_px:
            return snap_px

        # 3) SolidSymbolManager → latest_ticks (actual live path)
        # (Live WS fut is injected by mcx._profit_analytics_loop as fallback_futures_price)
        try:
            from src.data.solid_symbol_manager import SolidSymbolManager
            mgr = SolidSymbolManager()
            try:
                spot = mgr.get_current_underlying_price()
            finally:
                try:
                    mgr.close()
                except Exception:
                    pass
            if spot and float(spot) > 0:
                logging.debug(f"💰 Underlying price from SolidSymbolManager: ₹{spot}")
                return float(spot)
        except Exception as e:
            logging.debug(f"Solid manager fallback failed: {e}")

        # 4) Legacy string keys (rarely written; kept for old scripts)
        try:
            keys_legacy = [
                'CRUDEOIL_FUT_LTP',
                'CRUDEOIL_FUTURES_LTP',
                'MCX_CRUDEOIL_LTP',
                'CRUDE_FUTURES',
            ]
            for key in keys_legacy:
                try:
                    val = self.redis_client.get(key)
                    futures_ltp = float(val) if val is not None else 0.0
                    if futures_ltp > 0:
                        logging.debug(f"💰 Futures LTP from Redis '{key}': ₹{futures_ltp}")
                        return futures_ltp
                except Exception:
                    continue
        except Exception:
            pass

        # 5) Env override
        try:
            env_fb = os.getenv('FALLBACK_FUT_LTP')
            if env_fb:
                return float(env_fb)
        except Exception:
            pass

        global _last_fut_miss_log_ts
        import time as _time
        now = _time.time()
        if now - _last_fut_miss_log_ts >= _FUT_MISS_LOG_INTERVAL_SEC:
            _last_fut_miss_log_ts = now
            # WARNING once per interval — never ERROR (Error Log was flooding on OC lag)
            logging.warning(
                "⚠️ No futures price from snapshot/WS/ticks (Performance scout waiting; not a trade killer)"
            )
        else:
            logging.debug("No futures price available from Redis/snapshot/manager")
        return None

    def black_model_price(self, F, K, T, r, sigma, opt_type):
        """Your Black model implementation - PROFIT ENGINE"""
        if T <= 0 or sigma <= 0:
            return max(0, F - K) if opt_type == 'call' else max(0, K - F)
        
        d1 = (math.log(F/K) + 0.5*sigma**2*T) / (sigma * math.sqrt(T))
        d2 = d1 - sigma * math.sqrt(T)
        
        if opt_type == 'call':
            return math.exp(-r*T) * (F*norm.cdf(d1) - K*norm.cdf(d2))
        else:
            return math.exp(-r*T) * (K*norm.cdf(-d2) - F*norm.cdf(-d1))

    def implied_vol(self, option_price, F, K, T, r, opt_type):
        """Your IV calculation - ENHANCED for speed"""
        try:
            return brentq(lambda sigma: self.black_model_price(F, K, T, r, sigma, opt_type) - option_price, 1e-6, 5.0, maxiter=100)
        except (ValueError, RuntimeError):
            # brentq fails if IV is outside bounds or no root found - this is expected
            return None

    def calculate_greeks(self, F, K, T, r, sigma, opt_type):
        """Enhanced Greeks calculation with PROFIT SCORING"""
        try:
            d1 = (np.log(F/K) + 0.5*sigma**2*T) / (sigma*np.sqrt(T))
            d2 = d1 - sigma*np.sqrt(T)
            
            if opt_type == 'call':
                delta = np.exp(-r*T) * norm.cdf(d1)
            else:
                delta = -np.exp(-r*T) * norm.cdf(-d1)
            
            gamma = np.exp(-r*T) * norm.pdf(d1) / (F * sigma * np.sqrt(T))
            vega = F * np.exp(-r*T) * norm.pdf(d1) * np.sqrt(T) / 100
            theta = (-F * norm.pdf(d1) * sigma * np.exp(-r*T)) / (2*np.sqrt(T)) / 365
            
            return {
                'delta': delta,
                'gamma': gamma, 
                'vega': vega,
                'theta': theta
            }
        except (ValueError, ZeroDivisionError, FloatingPointError) as e:
            # Math errors for extreme values - this is expected
            return None

    def calculate_profit_score(self, row, F):
        """
        🎯 MONEY-MAKING ALGORITHM: Calculate profit potential
        Your signal_score enhanced with profit multipliers
        """
        try:
            delta = row.get('delta', 0)
            gamma = row.get('gamma', 0) 
            vega = row.get('vega', 0)
            theta = row.get('theta', 0)
            iv = row.get('iv', 0)
            ltp = row.get('ltp', 0)
            oi = row.get('oi', 0)
            strike = row.get('strike', 0)
            
            if not all([delta, gamma, vega, iv, ltp, strike]):
                return 0
            
            # Base signal: Your original formula
            base_signal = abs(delta) * abs(vega) * iv
            
            # PROFIT MULTIPLIERS
            
            # 1. GAMMA ACCELERATION (Higher gamma = more profit on moves)
            gamma_multiplier = 1 + min(gamma * 1000, 2.0)  # Cap at 3x
            
            # 2. TIME DECAY ADVANTAGE (Less theta decay = more profit retention)
            theta_multiplier = 1 + max(0, (1 + theta))  # Less negative theta is better
            
            # 3. MONEYNESS BONUS (ATM options have best profit potential)
            moneyness = abs(strike - F) / F
            if moneyness < 0.02:  # Within 2% of ATM
                moneyness_multiplier = 2.0
            elif moneyness < 0.05:  # Within 5% of ATM
                moneyness_multiplier = 1.5
            else:
                moneyness_multiplier = 1.0
            
            # 4. LIQUIDITY BONUS (Higher OI = easier to exit)
            if oi > 10000:
                liquidity_multiplier = 1.5
            elif oi > 5000:
                liquidity_multiplier = 1.2
            else:
                liquidity_multiplier = 1.0
            
            # 5. VOLATILITY EXPANSION POTENTIAL
            if 0.2 <= iv <= 0.4:  # Sweet spot for IV expansion
                iv_multiplier = 1.3
            elif iv < 0.2:  # Low IV = expansion potential
                iv_multiplier = 1.5
            else:
                iv_multiplier = 1.0
            
            # FINAL PROFIT SCORE
            profit_score = (base_signal * 
                          gamma_multiplier * 
                          theta_multiplier * 
                          moneyness_multiplier * 
                          liquidity_multiplier * 
                          iv_multiplier)
            
            return min(profit_score, 10.0)  # Cap at 10 for normalization
            
        except Exception as e:
            logging.debug(f"Profit score calculation error: {e}")
            return 0

    def analyze_option_chain(self, df, fallback_futures_price=None, instrument=None):
        """
        🔥 MAIN MONEY-MAKING FUNCTION
        Your analyze_options + Profit enhancements
        
        Now supports pre-calculated Greeks from option chain worker.
        Falls back to Black-Scholes calculation if Greeks not provided.
        """
        F = self.get_futures_price(fallback_futures_price, instrument=instrument)
        if not F:
            raise ValueError("⚠️ Cannot proceed without futures price")

        def process_option(row):
            K = row['strike']
            LTP = row['ltp']
            
            if LTP <= 0:
                return pd.Series([None]*8)

            # Check if Greeks are pre-calculated (from option chain worker)
            has_precomputed = (
                pd.notna(row.get('iv')) and row.get('iv') is not None and row.get('iv') > 0
            )
            
            if has_precomputed:
                # Use pre-calculated Greeks from snapshot
                iv = row['iv']
                delta = row.get('delta', 0) or 0
                gamma = row.get('gamma', 0) or 0
                vega = row.get('vega', 0) or 0
                theta = row.get('theta', 0) or 0
            else:
                # Fallback: Calculate Greeks using Black-Scholes
                T = (row['expiry'] - datetime.now().date()).days / 365
                if T <= 0:
                    return pd.Series([None]*8)
                
                opt_type = 'call' if row['type'].upper() == 'CE' else 'put'
                iv = self.implied_vol(LTP, F, K, T, self.risk_free_rate, opt_type)
                
                if iv is None:
                    return pd.Series([None]*8)

                greeks = self.calculate_greeks(F, K, T, self.risk_free_rate, iv, opt_type)
                if not greeks:
                    return pd.Series([None]*8)
                
                delta = greeks['delta']
                gamma = greeks['gamma']
                vega = greeks['vega']
                theta = greeks['theta']
            
            # Calculate profit score with current data
            temp_row = {
                **row.to_dict(),
                'delta': delta,
                'gamma': gamma,
                'vega': vega,
                'theta': theta,
                'iv': iv
            }
            profit_score = self.calculate_profit_score(temp_row, F)
            
            return pd.Series([
                iv, 
                delta, 
                gamma, 
                vega, 
                theta,
                profit_score,
                abs(K - F) / F,  # moneyness
                'HIGH' if profit_score > self.min_profit_score else 'LOW'  # signal strength
            ])

        # Apply analysis
        df[['iv', 'delta', 'gamma', 'vega', 'theta', 'profit_score', 'moneyness', 'signal_strength']] = df.apply(process_option, axis=1)
        
        # Filter for profitable opportunities
        df_profitable = df[df['profit_score'] > self.min_profit_score].copy()
        
        logging.info(f"💰 Found {len(df_profitable)} HIGH-PROFIT opportunities out of {len(df)} options")
        
        return df.sort_values('profit_score', ascending=False)

    def compute_market_sentiment(self, df):
        """Enhanced PCR with PROFIT BIAS"""
        pe_oi = df[df['type'] == 'PE']['oi'].sum()
        ce_oi = df[df['type'] == 'CE']['oi'].sum()
        pcr = round(pe_oi / ce_oi, 2) if ce_oi != 0 else None
        
        # PROFIT-FOCUSED SENTIMENT
        if pcr and pcr < self.pcr_bullish_threshold:
            sentiment = "STRONG_BULLISH"  # Focus on CE trades
            bias = "CALLS"
        elif pcr and pcr > self.pcr_bearish_threshold:
            sentiment = "STRONG_BEARISH"  # Focus on PE trades  
            bias = "PUTS"
        else:
            sentiment = "NEUTRAL"
            bias = "BOTH"
        
        return {
            'pcr': pcr,
            'sentiment': sentiment,
            'trade_bias': bias,
            'profit_potential': 'HIGH' if sentiment != 'NEUTRAL' else 'MEDIUM'
        }

    def get_top_profit_trades(self, df, top_n=5, instrument='UNKNOWN'):
        """Get the most profitable trade opportunities"""
        df_sorted = df.sort_values('profit_score', ascending=False)
        top_trades = df_sorted.head(top_n)
        
        trades = []
        for _, row in top_trades.iterrows():
            if pd.isna(row['profit_score']):
                continue
                
            trades.append({
                'symbol': f"{instrument.upper()}{row.get('expiry', 'UNKNOWN').strftime('%d%b%y').upper()}{int(row['strike'])}{row['type']}",
                'strike': row['strike'],
                'type': row['type'],
                'ltp': row['ltp'],
                'iv': f"{row['iv']:.1%}" if pd.notna(row['iv']) else 'N/A',
                'delta': f"{row['delta']:.3f}" if pd.notna(row['delta']) else 'N/A',
                'profit_score': f"{row['profit_score']:.2f}",
                'moneyness': f"{row['moneyness']:.1%}" if pd.notna(row['moneyness']) else 'N/A',
                'signal': row['signal_strength']
            })
        
        return trades

    def save_analytics(self, df):
        """Save to PostgreSQL for historical analysis"""
        try:
            df_clean = df.dropna(subset=['profit_score']).copy()
            df_clean['analysis_timestamp'] = datetime.now()
            df_clean.to_sql('profit_analytics', self.engine, if_exists='replace', index=False)
            logging.info(f"✅ Saved {len(df_clean)} records to PostgreSQL: profit_analytics")
        except Exception as e:
            logging.error(f"❌ Failed to save analytics: {e}")

    def run_profit_analysis(
        self,
        option_chain_df,
        fallback_futures_price=None,
        instrument='UNKNOWN',
        persist_to_db: bool = False,
    ):
        """
        🚀 MAIN EXECUTION: Complete profit analysis pipeline
        
        Args:
            option_chain_df: DataFrame with option chain data
            fallback_futures_price: Futures/spot price for calculations
            instrument: Instrument name (NIFTY, BANKNIFTY, CRUDEOIL, etc.) for symbol generation
            persist_to_db: Whether to persist rows to PostgreSQL (disabled by default in 1s live loop)
        """
        try:
            # 1. Analyze option chain
            df_analyzed = self.analyze_option_chain(
                option_chain_df,
                fallback_futures_price,
                instrument=instrument,
            )
            if df_analyzed is None or df_analyzed.empty:
                return None
            
            # 2. Calculate market sentiment
            market_data = self.compute_market_sentiment(df_analyzed)
            
            # 3. Get top profit opportunities (pass instrument for correct symbol)
            top_trades = self.get_top_profit_trades(df_analyzed, instrument=instrument)
            
            # 4. Save analytics only when explicitly requested (prevents 1s DROP/CREATE TABLE churn)
            should_persist = persist_to_db or (
                os.getenv("SAVE_PROFIT_ANALYTICS_DB", "false").lower() in {"1", "true", "yes", "on"}
            )
            if should_persist:
                self.save_analytics(df_analyzed)
            
            # 5. Return profit report
            return {
                'market_sentiment': market_data,
                'top_profit_trades': top_trades,
                'total_opportunities': int((df_analyzed['profit_score'] > self.min_profit_score).sum()),
                'analysis_summary': {
                    'avg_iv': f"{df_analyzed['iv'].mean():.1%}" if not df_analyzed['iv'].isna().all() else 'N/A',
                    'max_profit_score': f"{df_analyzed['profit_score'].max():.2f}" if not df_analyzed['profit_score'].isna().all() else 'N/A',
                    'futures_price': self.get_futures_price(
                        fallback_futures_price, instrument=instrument
                    ),
                }
            }
            
        except Exception as e:
            # Missing FUT during warming is expected; don't ERROR-flood Error Log.
            msg = str(e)
            if "Cannot proceed without futures" in msg:
                logging.debug(f"Profit analysis waiting on futures: {e}")
            else:
                logging.error(f"❌ Profit analysis failed: {e}")
            return None


# 🎯 INTEGRATION FUNCTION FOR STRATEGY.PY
def enhance_strategy_with_profit_analysis(strategy_instance, option_chain_df):
    """
    Integration function to enhance existing strategy with profit analytics
    """
    try:
        analyzer = ProfitMaximizerAnalyzer()
        profit_report = analyzer.run_profit_analysis(option_chain_df)
        
        if profit_report:
            # Update strategy thresholds based on market sentiment
            market_sentiment = profit_report['market_sentiment']
            
            if market_sentiment['sentiment'] == 'STRONG_BULLISH':
                strategy_instance.base_threshold *= 0.8  # Lower threshold for bullish market
                logging.info("🐂 BULLISH MARKET: Lowering signal thresholds for more opportunities")
            elif market_sentiment['sentiment'] == 'STRONG_BEARISH':
                strategy_instance.base_threshold *= 0.8  # Lower threshold for bearish market  
                logging.info("🐻 BEARISH MARKET: Lowering signal thresholds for more opportunities")
            else:
                strategy_instance.base_threshold *= 1.1  # Higher threshold for neutral market
                logging.info("😐 NEUTRAL MARKET: Raising signal thresholds for quality")
            
            return profit_report
        
    except Exception as e:
        logging.error(f"❌ Strategy enhancement failed: {e}")
        return None


if __name__ == '__main__':
    # 🧪 TEST WITH SAMPLE DATA
    sample_data = pd.DataFrame({
        'strike': [8800, 8900, 9000, 9100, 9200],
        'ltp': [102, 92, 85, 73, 64],
        'type': ['CE', 'CE', 'CE', 'PE', 'PE'],
        'expiry': [datetime(2025, 8, 5).date()]*5,
        'oi': [1500, 1200, 1000, 1800, 2000]
    })
    
    analyzer = ProfitMaximizerAnalyzer()
    result = analyzer.run_profit_analysis(sample_data)
    
    if result:
        print("🚀 PROFIT ANALYSIS RESULTS:")
        print(f"📊 Market Sentiment: {result['market_sentiment']}")
        print(f"🎯 Top Trades: {result['top_profit_trades']}")
        print(f"💰 Total Opportunities: {result['total_opportunities']}")

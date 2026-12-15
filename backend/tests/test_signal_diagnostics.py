"""
🔍 COMPREHENSIVE SIGNAL DIAGNOSTICS TEST
========================================
This test file diagnoses WHY signals are failing and no trades are being taken.

Run with: python -m pytest backend/tests/test_signal_diagnostics.py -v -s
Or directly: python backend/tests/test_signal_diagnostics.py

Author: Signal Debugging Suite
"""

import sys
import os
import json
import time
import logging
import requests
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
import pytz

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

IST = pytz.timezone('Asia/Kolkata')


class SignalDiagnostics:
    """Comprehensive signal diagnostics to understand why trades aren't happening."""
    
    def __init__(self):
        self.results = {}
        self.issues_found = []
        self.recommendations = []
        
    def print_header(self, title: str):
        print("\n" + "=" * 70)
        print(f"  {title}")
        print("=" * 70)
        
    def print_section(self, title: str):
        print(f"\n{'─' * 50}")
        print(f"  📊 {title}")
        print(f"{'─' * 50}")

    def print_result(self, name: str, status: str, details: str = ""):
        icon = "✅" if status == "PASS" else "❌" if status == "FAIL" else "⚠️"
        print(f"  {icon} {name}: {status} {details}")
        
    def add_issue(self, category: str, issue: str, severity: str = "HIGH"):
        self.issues_found.append({
            'category': category,
            'issue': issue,
            'severity': severity
        })
        
    def add_recommendation(self, rec: str):
        self.recommendations.append(rec)


class TestConfigDiagnostics(SignalDiagnostics):
    """Test 1: Configuration Analysis"""
    
    def run(self):
        self.print_header("TEST 1: CONFIGURATION ANALYSIS")
        
        try:
            config_path = os.path.join(os.path.dirname(__file__), '..', 'src', 'config', 'strategy_params.json')
            with open(config_path, 'r') as f:
                config = json.load(f)
            
            self.print_section("Signal Thresholds")
            thresholds = config.get('signal_thresholds', {})
            base_threshold = thresholds.get('base_threshold', 0.50)
            min_threshold = thresholds.get('min_threshold', 0.40)
            max_threshold = thresholds.get('max_threshold', 0.70)
            
            print(f"  Base Threshold: {base_threshold}")
            print(f"  Min Threshold: {min_threshold}")
            print(f"  Max Threshold: {max_threshold}")
            
            if base_threshold > 0.55:
                self.add_issue("CONFIG", f"Base threshold {base_threshold} is HIGH - may filter too many signals")
                self.print_result("Base Threshold", "WARN", f"({base_threshold} > 0.55)")
            else:
                self.print_result("Base Threshold", "PASS", f"({base_threshold})")

            self.print_section("Signal Weights (Must Sum to 1.0)")
            weights = config.get('signal_weights', {})
            weight_sum = sum([
                weights.get('price_momentum', 0),
                weights.get('greeks_edge', 0),
                weights.get('volatility_edge', 0),
                weights.get('volume_surge', 0),
                weights.get('oi_momentum', 0),
                weights.get('market_depth_bonus', 0),
                weights.get('rsi_confirmation', 0)
            ])
            
            print(f"  Price Momentum: {weights.get('price_momentum', 0):.2f}")
            print(f"  Greeks Edge: {weights.get('greeks_edge', 0):.2f}")
            print(f"  Volatility Edge: {weights.get('volatility_edge', 0):.2f}")
            print(f"  Volume Surge: {weights.get('volume_surge', 0):.2f}")
            print(f"  OI Momentum: {weights.get('oi_momentum', 0):.2f}")
            print(f"  Market Depth: {weights.get('market_depth_bonus', 0):.2f}")
            print(f"  RSI Confirmation: {weights.get('rsi_confirmation', 0):.2f}")
            print(f"  TOTAL: {weight_sum:.2f}")
            
            if abs(weight_sum - 1.0) > 0.01:
                self.add_issue("CONFIG", f"Weights sum to {weight_sum:.2f}, not 1.0!")
                self.print_result("Weight Sum", "FAIL", f"({weight_sum:.2f} != 1.0)")
            else:
                self.print_result("Weight Sum", "PASS", f"({weight_sum:.2f})")
            
            self.print_section("Adaptive Persistence")
            persist = config.get('adaptive_persistence', {})
            base_sec = persist.get('base_seconds', 15)
            min_sec = persist.get('min_seconds', 5)
            max_sec = persist.get('max_seconds', 60)
            
            print(f"  Base: {base_sec}s, Min: {min_sec}s, Max: {max_sec}s")
            
            if base_sec > 20:
                self.add_issue("CONFIG", f"Base persistence {base_sec}s is HIGH - signals may timeout")
                self.print_result("Persistence", "WARN", f"({base_sec}s > 20s)")
            else:
                self.print_result("Persistence", "PASS", f"({base_sec}s)")
                
            return config
            
        except Exception as e:
            self.add_issue("CONFIG", f"Failed to load config: {e}")
            self.print_result("Config Load", "FAIL", str(e))
            return None


class TestScoreCalculation(SignalDiagnostics):
    """Test 2: Score Calculation - Fetches LIVE data from backend"""
    
    def run(self, config: dict):
        self.print_header("TEST 2: LIVE SCORE ANALYSIS")
        
        weights = config.get('signal_weights', {})
        
        # Fetch LIVE data from backend API
        self.print_section("Fetching LIVE Data from Backend (port 8000)")
        
        try:
            import requests
            response = requests.get('http://127.0.0.1:8000/api/signals/monitor', timeout=10)
            
            if response.status_code != 200:
                print(f"  ❌ API returned status {response.status_code}")
                self.add_issue("API", f"signals/monitor returned {response.status_code}")
                return
            
            data = response.json()
            
            # Extract CE and PE snapshots from the response
            ce_data = None
            pe_data = None
            
            # The API returns a list of recent snapshots
            if isinstance(data, dict) and 'signals' in data:
                signals = data['signals']
            elif isinstance(data, list):
                signals = data
            else:
                signals = []
            
            # Find latest CE and PE snapshots
            for item in signals:
                if isinstance(item, dict):
                    snapshot = item.get('snapshot', item)
                    opt_type = snapshot.get('option_type') or item.get('type')
                    if opt_type == 'CE' and ce_data is None:
                        ce_data = snapshot
                    elif opt_type == 'PE' and pe_data is None:
                        pe_data = snapshot
                    if ce_data and pe_data:
                        break
            
            test_cases = []
            
            # Build CE test case from live data
            if ce_data:
                indicators = ce_data.get('indicators', {})
                greeks = ce_data.get('greeks', {})
                scores = ce_data.get('scores', {})
                vol_ma = indicators.get('volume_ma', 1)
                oi_ma = indicators.get('oi_ma', 1)
                
                test_cases.append({
                    'name': f"CE LIVE ({ce_data.get('symbol', 'Unknown')})",
                    'is_ce': True,
                    'fast_ema': indicators.get('fast_ema', 0),
                    'slow_ema': indicators.get('slow_ema', 0),
                    'prev_fast': indicators.get('fast_ema', 0) - 0.1,
                    'prev_slow': indicators.get('slow_ema', 0) + 0.1,
                    'rsi': indicators.get('rsi', 50),
                    'volume_ratio': indicators.get('volume', 0) / vol_ma if vol_ma > 0 else 1.0,
                    'oi_ratio': indicators.get('oi', 0) / oi_ma if oi_ma > 0 else 1.0,
                    'price': indicators.get('ltp', 0),
                    'vwap': indicators.get('vwap', 0),
                    'delta': greeks.get('delta', 0.5),
                    'theta': greeks.get('theta', -5),
                    'gamma': greeks.get('gamma', 0),
                    'iv': ce_data.get('iv', 0.3),
                    'live_score': scores.get('signal_score', 0),
                    'live_threshold': scores.get('threshold', 0.5),
                    'status': ce_data.get('status', 'unknown'),
                    'reason': ce_data.get('reason', '')
                })
                print(f"  ✅ CE data loaded: {ce_data.get('symbol')}")
            else:
                print(f"  ⚠️ No CE data found in API response")
            
            # Build PE test case from live data
            if pe_data:
                indicators = pe_data.get('indicators', {})
                greeks = pe_data.get('greeks', {})
                scores = pe_data.get('scores', {})
                vol_ma = indicators.get('volume_ma', 1)
                oi_ma = indicators.get('oi_ma', 1)
                
                test_cases.append({
                    'name': f"PE LIVE ({pe_data.get('symbol', 'Unknown')})",
                    'is_ce': False,
                    'fast_ema': indicators.get('fast_ema', 0),
                    'slow_ema': indicators.get('slow_ema', 0),
                    'prev_fast': indicators.get('fast_ema', 0) - 0.1,
                    'prev_slow': indicators.get('slow_ema', 0) + 0.1,
                    'rsi': indicators.get('rsi', 50),
                    'volume_ratio': indicators.get('volume', 0) / vol_ma if vol_ma > 0 else 1.0,
                    'oi_ratio': indicators.get('oi', 0) / oi_ma if oi_ma > 0 else 1.0,
                    'price': indicators.get('ltp', 0),
                    'vwap': indicators.get('vwap', 0),
                    'delta': greeks.get('delta', -0.5),
                    'theta': greeks.get('theta', -5),
                    'gamma': greeks.get('gamma', 0),
                    'iv': pe_data.get('iv', 0.3),
                    'live_score': scores.get('signal_score', 0),
                    'live_threshold': scores.get('threshold', 0.5),
                    'status': pe_data.get('status', 'unknown'),
                    'reason': pe_data.get('reason', '')
                })
                print(f"  ✅ PE data loaded: {pe_data.get('symbol')}")
            else:
                print(f"  ⚠️ No PE data found in API response")
            
            if not test_cases:
                print(f"  ❌ No signal data available")
                self.add_issue("DATA", "No CE/PE signal data from API")
                return
            
            for case in test_cases:
                self._calculate_score(case, weights)
                
        except requests.exceptions.ConnectionError:
            print(f"  ❌ Cannot connect to backend at http://127.0.0.1:8000")
            print(f"     Make sure the backend is running!")
            self.add_issue("CONNECTION", "Backend not reachable on port 8000")
        except Exception as e:
            print(f"  ❌ Error fetching live data: {e}")
            self.add_issue("API", f"Error: {e}")

    def _calculate_score(self, case: dict, weights: dict):
        print(f"\n  📈 {case['name']}")
        print(f"  {'─' * 40}")
        
        total_score = 0
        component_details = []
        
        # 1. PRICE MOMENTUM (weight: 0.28)
        momentum_score = 0
        fast, slow = case['fast_ema'], case['slow_ema']
        prev_fast, prev_slow = case['prev_fast'], case['prev_slow']
        
        if fast > slow and prev_fast <= prev_slow:
            momentum_score = 1.0
            component_details.append("EMA_CROSS")
        elif fast > slow:
            momentum_score = 0.6
            component_details.append("EMA_TREND")
        elif fast < slow and fast > prev_fast:
            momentum_score = 0.3
            component_details.append("EMA_RECOVER")
        else:
            momentum_score = 0.0
            component_details.append("EMA_AGAINST")
        
        # VWAP alignment
        vwap_aligned = False
        if case['is_ce'] and case['price'] > case['vwap']:
            vwap_aligned = True
        elif not case['is_ce'] and case['price'] < case['vwap']:
            vwap_aligned = True
        
        if vwap_aligned:
            momentum_score += 0.2
            component_details.append("VWAP+")
        
        momentum_score = min(1.0, momentum_score)
        momentum_contrib = weights.get('price_momentum', 0.28) * momentum_score
        total_score += momentum_contrib
        print(f"    Price Momentum: {momentum_score:.2f} × {weights.get('price_momentum', 0.28):.2f} = {momentum_contrib:.3f}")
        
        # 2. GREEKS QUALITY (weight: 0.22)
        greeks_score = 0
        delta = abs(case['delta'])
        theta = case['theta']
        gamma = case['gamma']
        
        if 0.30 <= delta <= 0.70:
            delta_quality = 1.0 - abs(delta - 0.50) * 2.5
            greeks_score += 0.5 * max(0, delta_quality)
        elif 0.15 <= delta <= 0.85:
            greeks_score += 0.25
        
        if theta > -5.0:
            theta_quality = min(1.0, (5.0 + theta) / 5.0)
            greeks_score += 0.3 * theta_quality
        
        if gamma > 0.001:
            gamma_quality = min(1.0, gamma / 0.005)
            greeks_score += 0.2 * gamma_quality
        
        greeks_score = min(1.0, greeks_score)
        greeks_contrib = weights.get('greeks_edge', 0.22) * greeks_score
        total_score += greeks_contrib
        print(f"    Greeks Edge: {greeks_score:.2f} × {weights.get('greeks_edge', 0.22):.2f} = {greeks_contrib:.3f} (δ={delta:.2f}, θ={theta:.1f})")

        # 3. VOLATILITY EDGE (weight: 0.15)
        iv = case['iv']
        iv_score = 0
        if 0.10 <= iv <= 0.60:
            if 0.20 <= iv <= 0.40:
                iv_score = 1.0
            else:
                iv_score = 0.6
        elif iv < 0.10:
            iv_score = 0.4
        
        iv_contrib = weights.get('volatility_edge', 0.15) * iv_score
        total_score += iv_contrib
        print(f"    Volatility Edge: {iv_score:.2f} × {weights.get('volatility_edge', 0.15):.2f} = {iv_contrib:.3f} (IV={iv:.0%})")
        
        # 4. VOLUME CONFIRMATION (weight: 0.12)
        vol_ratio = case['volume_ratio']
        volume_score = 0
        if vol_ratio >= 2.0:
            volume_score = 1.0
        elif vol_ratio >= 1.5:
            volume_score = 0.7
        elif vol_ratio >= 1.0:
            volume_score = 0.4
        
        vol_contrib = weights.get('volume_surge', 0.12) * volume_score
        total_score += vol_contrib
        print(f"    Volume Surge: {volume_score:.2f} × {weights.get('volume_surge', 0.12):.2f} = {vol_contrib:.3f} (ratio={vol_ratio:.1f}x)")
        
        # 5. OI MOMENTUM (weight: 0.08)
        oi_ratio = case['oi_ratio']
        oi_score = 0
        if oi_ratio >= 1.2:
            oi_score = 1.0
        elif oi_ratio >= 1.05:
            oi_score = 0.5
        elif oi_ratio >= 0.95:
            oi_score = 0.3
        
        oi_contrib = weights.get('oi_momentum', 0.08) * oi_score
        total_score += oi_contrib
        print(f"    OI Momentum: {oi_score:.2f} × {weights.get('oi_momentum', 0.08):.2f} = {oi_contrib:.3f} (ratio={oi_ratio:.1f}x)")
        
        # 6. MARKET DEPTH (weight: 0.05) - Assume 0 for now
        depth_score = 0
        depth_contrib = weights.get('market_depth_bonus', 0.05) * depth_score
        total_score += depth_contrib
        print(f"    Market Depth: {depth_score:.2f} × {weights.get('market_depth_bonus', 0.05):.2f} = {depth_contrib:.3f}")
        
        # 7. RSI CONFIRMATION (weight: 0.10)
        rsi = case['rsi']
        is_ce = case['is_ce']
        rsi_score = 0
        
        if rsi < 30:
            rsi_score = 1.0 if is_ce else 0.3
        elif rsi > 70:
            rsi_score = 0.3 if is_ce else 1.0
        elif 40 <= rsi <= 60:
            rsi_score = 0.5
        else:
            rsi_score = 0.4
        
        rsi_contrib = weights.get('rsi_confirmation', 0.10) * rsi_score
        total_score += rsi_contrib
        print(f"    RSI Confirmation: {rsi_score:.2f} × {weights.get('rsi_confirmation', 0.10):.2f} = {rsi_contrib:.3f} (RSI={rsi})")

        # TOTAL
        print(f"  {'─' * 40}")
        print(f"    TOTAL SCORE: {total_score:.3f}")
        
        # Show LIVE score comparison if available
        live_score = case.get('live_score')
        live_threshold = case.get('live_threshold', 0.55)
        status = case.get('status', '')
        reason = case.get('reason', '')
        
        if live_score is not None:
            print(f"    LIVE SCORE:  {live_score:.3f} (from backend)")
            print(f"    THRESHOLD:   {live_threshold:.3f}")
            print(f"    STATUS:      {status}")
            if reason:
                print(f"    REASON:      {reason}")
        
        # Compare to thresholds
        threshold = live_threshold if live_threshold else 0.55
        
        if (live_score or total_score) >= threshold:
            print(f"    ✅ Score {live_score or total_score:.3f} >= Threshold {threshold:.3f} → WOULD PASS")
        else:
            score_to_use = live_score if live_score else total_score
            print(f"    ❌ Score {score_to_use:.3f} < Threshold {threshold:.3f} → FILTERED")
            gap = threshold - score_to_use
            print(f"    📉 Gap to threshold: {gap:.3f} ({gap/threshold*100:.1f}% short)")
            
            # Identify biggest issues
            print(f"\n    🔍 WHY IT'S FAILING:")
            if momentum_score < 0.5:
                print(f"       - Price Momentum LOW ({momentum_score:.2f}) - EMA not aligned")
            if volume_score < 0.5:
                print(f"       - Volume LOW ({volume_score:.2f}) - No surge (ratio={vol_ratio:.1f}x, need 1.5x+)")
            if oi_score < 0.5:
                print(f"       - OI Momentum LOW ({oi_score:.2f}) - No OI buildup (ratio={oi_ratio:.1f}x, need 1.05x+)")
            if rsi_score < 0.5:
                print(f"       - RSI Neutral ({rsi_score:.2f}) - RSI={rsi} in neutral zone (40-60)")
            if greeks_score < 0.5:
                print(f"       - Greeks Weak ({greeks_score:.2f}) - Delta/Theta not optimal")


class TestLiveStrategy(SignalDiagnostics):
    """Test 3: Live Strategy Instance Check"""
    
    def run(self):
        self.print_header("TEST 3: LIVE STRATEGY INSTANCE CHECK")
        
        try:
            from src.strategies.strategy import HighWinRateStrategy
            
            strategy = HighWinRateStrategy(contract_hub=None)
            
            self.print_section("Strategy State")
            
            # Check trade state
            print(f"  Trade State: {strategy.trade_state}")
            print(f"  Trades Today: {strategy.trades_today}")
            print(f"  Max Trades/Day: {strategy.max_trades_per_day}")
            print(f"  Daily P&L: ₹{strategy.daily_pnl}")
            print(f"  Daily Loss Cap: ₹{strategy.daily_loss_cap}")
            
            if strategy.trades_today >= strategy.max_trades_per_day:
                self.add_issue("STRATEGY", f"Daily trade limit reached: {strategy.trades_today}/{strategy.max_trades_per_day}")
                self.print_result("Trade Limit", "FAIL", "Limit reached!")
            else:
                self.print_result("Trade Limit", "PASS", f"{strategy.trades_today}/{strategy.max_trades_per_day}")
            
            if strategy.daily_pnl <= -strategy.daily_loss_cap:
                self.add_issue("STRATEGY", f"Daily loss cap hit: ₹{strategy.daily_pnl}")
                self.print_result("Loss Cap", "FAIL", "Cap hit!")
            else:
                self.print_result("Loss Cap", "PASS", f"₹{strategy.daily_pnl}")

            self.print_section("Persistence Settings")
            print(f"  Base Persistence: {strategy._base_persistence_seconds}s")
            print(f"  Min Persistence: {strategy._min_persistence_seconds}s")
            print(f"  Max Persistence: {strategy._max_persistence_seconds}s")
            print(f"  Current Persistence: {strategy._current_persistence_seconds}s")
            
            self.print_section("Threshold Settings")
            print(f"  Last Signal Score: {strategy._last_signal_score:.3f}")
            print(f"  Last Threshold: {strategy._last_threshold:.3f}")
            print(f"  Percentile Min: {strategy._percentile_min}")
            print(f"  Percentile Max: {strategy._percentile_max}")
            
            self.print_section("Signal Persistence State")
            print(f"  Persistence Counter: {strategy._signal_persistence_counter}")
            print(f"  Last Signal Direction: {strategy._last_signal_direction}")
            
            # Check warmup
            warmup_elapsed = time.time() - strategy._startup_warmup_seconds
            print(f"  Warmup Elapsed: {warmup_elapsed:.0f}s (need {strategy._startup_warmup_seconds}s)")
            
            return strategy
            
        except Exception as e:
            self.add_issue("STRATEGY", f"Failed to load strategy: {e}")
            self.print_result("Strategy Load", "FAIL", str(e))
            import traceback
            traceback.print_exc()
            return None


class TestWebSocketConnection(SignalDiagnostics):
    """Test 4: WebSocket and Data Flow Check"""
    
    def run(self):
        self.print_header("TEST 4: WEBSOCKET & DATA FLOW CHECK")
        
        try:
            # Check if Redis is available
            self.print_section("Redis Connection")
            try:
                import redis
                r = redis.Redis(host='localhost', port=6379, db=0)
                r.ping()
                self.print_result("Redis", "PASS", "Connected")
                
                # Check for recent ticks
                tick_keys = r.keys("tick:*")
                print(f"  Tick keys in Redis: {len(tick_keys)}")
                
            except Exception as e:
                self.add_issue("DATA", f"Redis not available: {e}")
                self.print_result("Redis", "FAIL", str(e))

            # Check QuestDB
            self.print_section("QuestDB Connection")
            try:
                import psycopg2
                conn = psycopg2.connect(
                    host='localhost',
                    port=8812,
                    user='admin',
                    password='quest',
                    database='qdb'
                )
                cursor = conn.cursor()
                cursor.execute("SELECT count(*) FROM ohlc_1min WHERE timestamp > dateadd('h', -1, now())")
                count = cursor.fetchone()[0]
                print(f"  OHLC records (last hour): {count}")
                conn.close()
                
                if count == 0:
                    self.add_issue("DATA", "No OHLC data in last hour!")
                    self.print_result("QuestDB Data", "WARN", "No recent data")
                else:
                    self.print_result("QuestDB Data", "PASS", f"{count} records")
                    
            except Exception as e:
                self.add_issue("DATA", f"QuestDB not available: {e}")
                self.print_result("QuestDB", "FAIL", str(e))
                
        except Exception as e:
            self.print_result("Data Check", "FAIL", str(e))


class TestGateChecks(SignalDiagnostics):
    """Test 5: Gate/Filter Analysis"""
    
    def run(self):
        self.print_header("TEST 5: GATE/FILTER ANALYSIS")
        
        self.print_section("Signal Gates (from your screenshot)")
        
        # From screenshot: 1/6 checks passing (17%)
        gates = {
            'Trend Algo': False,
            'SuperTrend': False,
            'Momentum': True,  # Only this passes
            'Volume': False,
            'Greeks': False,  # CE=False, PE=True
            'RSI': False
        }
        
        print("  Gate Status (from your UI):")
        for gate, status in gates.items():
            icon = "✅" if status else "❌"
            print(f"    {icon} {gate}: {'PASS' if status else 'FAIL'}")
        
        passing = sum(gates.values())
        total = len(gates)
        print(f"\n  Total: {passing}/{total} ({passing/total*100:.0f}%)")
        
        if passing < 3:
            self.add_issue("GATES", f"Only {passing}/{total} gates passing - need at least 3")

        self.print_section("Why Each Gate is Failing")
        
        print("""
  ❌ Trend Algo: EMA 5/21 not showing clear trend
     - CE: Fast EMA (87.09) < Slow EMA (87.37) → BEARISH
     - PE: Fast EMA (154.34) > Slow EMA (153.84) → BULLISH but weak
     
  ❌ SuperTrend: Likely in neutral/choppy zone
     - High volatility but no clear direction
     
  ✅ Momentum: MACD showing some movement
     - CE: -0.21/-0.24 (slightly bearish)
     - PE: 0.28/0.28 (neutral)
     
  ❌ Volume: No surge detected
     - VOL RATIO: 1.0x (need 1.5x+ for signal)
     - Market is quiet, no institutional activity
     
  ❌ Greeks: Not optimal
     - CE Delta: 0.42 (acceptable but not strong)
     - PE Delta: -0.57 (good)
     - Theta decay is high (-5.5, -4.8)
     
  ❌ RSI: In neutral zone
     - CE RSI: 44 (neutral, need <30 for oversold)
     - PE RSI: 59 (neutral, need >70 for overbought)
""")


class TestMarketConditions(SignalDiagnostics):
    """Test 6: Market Conditions Analysis"""
    
    def run(self):
        self.print_header("TEST 6: MARKET CONDITIONS ANALYSIS")
        
        self.print_section("Current Market State (from your UI)")
        
        print("""
  Market Trend: VOLATILE
  Volatility: HIGH
  Trading Mode: PAPER
  
  This combination is PROBLEMATIC for signal generation:
  
  1. HIGH VOLATILITY + NO TREND = Choppy/Ranging Market
     - Price moves up and down rapidly
     - No sustained direction for EMA crossovers
     - False breakouts common
     
  2. VOLATILE markets increase thresholds:
     - Base threshold: 0.50
     - Volatile penalty: +0.08
     - Effective threshold: ~0.58
     
  3. VOLATILE markets increase persistence:
     - Base persistence: 15s
     - Volatile penalty: +15s
     - Effective persistence: ~30s
     
  This means signals need to:
     - Score > 0.58 (higher bar)
     - Persist for 30+ seconds (longer confirmation)
""")


class TestRecommendations(SignalDiagnostics):
    """Generate recommendations based on all tests"""
    
    def run(self, all_issues: list):
        self.print_header("RECOMMENDATIONS")
        
        print("""
  🎯 WHY NO TRADES FOR 6 HOURS:
  ════════════════════════════════════════════════════════════════════
  
  1. MARKET IS CHOPPY (Volatile but no trend)
     - Your strategy requires TREND + VOLUME + MOMENTUM alignment
     - Current market has HIGH volatility but SIDEWAYS movement
     - This is the WORST condition for trend-following strategies
  
  2. SIGNAL SCORE TOO LOW
     - Current scores: CE=0.356, PE=0.355-0.593
     - Threshold: 0.534-0.593
     - Gap: ~0.15-0.20 (30-40% short)
  
  3. VOLUME IS DEAD
     - VOL RATIO: 1.0x (exactly average)
     - Need 1.5x+ for volume confirmation
     - No institutional activity detected
  
  4. RSI IN NEUTRAL ZONE
     - CE RSI: 44, PE RSI: 59
     - Both in 40-60 "no man's land"
     - Need <30 (oversold) or >70 (overbought) for strong signals
  
  ════════════════════════════════════════════════════════════════════
  
  🔧 POSSIBLE FIXES (Choose based on risk tolerance):
  
  OPTION A: WAIT FOR BETTER MARKET (Recommended)
     - This is a ranging market, not ideal for trading
     - Wait for clear trend to develop
     - Volume surge will indicate institutional entry
  
  OPTION B: LOWER THRESHOLDS (More trades, more risk)
     - Reduce base_threshold from 0.50 to 0.40
     - Reduce persistence from 15s to 8s
     - ⚠️ WARNING: More false signals, more losses
  
  OPTION C: ADJUST WEIGHTS (Rebalance scoring)
     - Reduce volume_surge weight from 0.12 to 0.08
     - Increase price_momentum weight from 0.28 to 0.32
     - This makes volume less critical
  
  OPTION D: DISABLE SOME GATES (Not recommended)
     - Disable SuperTrend gate
     - Disable Volume gate
     - ⚠️ WARNING: Significantly increases risk
""")


def run_all_diagnostics():
    """Run all diagnostic tests"""
    print("\n" + "█" * 70)
    print("█  SIGNAL DIAGNOSTICS SUITE - WHY NO TRADES?")
    print("█" * 70)
    print(f"\n  Run Time: {datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S IST')}")
    
    all_issues = []
    
    # Test 1: Config
    test1 = TestConfigDiagnostics()
    config = test1.run()
    all_issues.extend(test1.issues_found)
    
    # Test 2: Score Calculation
    if config:
        test2 = TestScoreCalculation()
        test2.run(config)
        all_issues.extend(test2.issues_found)
    
    # Test 3: Live Strategy
    test3 = TestLiveStrategy()
    test3.run()
    all_issues.extend(test3.issues_found)
    
    # Test 4: WebSocket/Data
    test4 = TestWebSocketConnection()
    test4.run()
    all_issues.extend(test4.issues_found)
    
    # Test 5: Gates
    test5 = TestGateChecks()
    test5.run()
    all_issues.extend(test5.issues_found)
    
    # Test 6: Market Conditions
    test6 = TestMarketConditions()
    test6.run()
    all_issues.extend(test6.issues_found)
    
    # Recommendations
    test7 = TestRecommendations()
    test7.run(all_issues)
    
    # Summary
    print("\n" + "█" * 70)
    print("█  ISSUES SUMMARY")
    print("█" * 70)
    
    if all_issues:
        for issue in all_issues:
            severity_icon = "🔴" if issue['severity'] == "HIGH" else "🟡"
            print(f"  {severity_icon} [{issue['category']}] {issue['issue']}")
    else:
        print("  ✅ No critical issues found")
    
    print("\n" + "█" * 70)
    print("█  DIAGNOSTICS COMPLETE")
    print("█" * 70 + "\n")


if __name__ == "__main__":
    run_all_diagnostics()

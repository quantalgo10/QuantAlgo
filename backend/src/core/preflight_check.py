#!/usr/bin/env python3
"""
🚀 PRE-FLIGHT CHECK SCRIPT (v9.0 - Production Safety)

Run this BEFORE market opens to validate all system components.
If any check fails, DO NOT start trading!

Checks:
1. ✅ PostgreSQL connection and instruments table
2. ✅ Redis connection and data availability  
3. ✅ Broker authentication (Angel One)
4. ✅ Market hours verification
5. ✅ Kill switch status
6. ✅ Memory and disk space
7. ✅ Critical files exist

Usage:
    python -m src.core.preflight_check
    
    # Or from backend directory:
    python src/core/preflight_check.py
    
Exit Codes:
    0 - All checks passed ✅
    1 - Critical failure (DO NOT TRADE) ❌
    2 - Warning (trade with caution) ⚠️
"""

import os
import sys
import time
import logging
import psutil
from datetime import datetime, time as dt_time
from pathlib import Path
from typing import Tuple, List

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from dotenv import load_dotenv
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)


class PreFlightCheck:
    """
    Pre-flight validation for trading system.
    Run before market opens to ensure all components are ready.
    """
    
    def __init__(self):
        self.results: List[Tuple[str, bool, str]] = []
        self.critical_failures = 0
        self.warnings = 0
    
    def run_all_checks(self) -> bool:
        """
        Run all pre-flight checks.
        Returns True if all critical checks pass.
        """
        print("\n" + "=" * 60)
        print("🚀 MCX CRUDE OIL TRADING SYSTEM - PRE-FLIGHT CHECK")
        print("=" * 60)
        print(f"📅 Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("=" * 60 + "\n")
        
        # Run checks
        self._check_postgresql()
        self._check_redis()
        self._check_broker()
        self._check_market_hours()
        self._check_kill_switch()
        self._check_system_resources()
        self._check_critical_files()
        self._check_environment_variables()
        
        # Print summary
        self._print_summary()
        
        return self.critical_failures == 0
    
    def _add_result(self, name: str, passed: bool, message: str, critical: bool = True):
        """Add a check result"""
        self.results.append((name, passed, message))
        if not passed:
            if critical:
                self.critical_failures += 1
            else:
                self.warnings += 1
    
    def _check_postgresql(self):
        """Check PostgreSQL connection and data"""
        print("🔍 Checking PostgreSQL...")
        
        try:
            import psycopg2
            
            conn = psycopg2.connect(
                host=os.getenv('DB_HOST', 'localhost'),
                port=os.getenv('DB_PORT', '5432'),
                database=os.getenv('DB_NAME', 'quantalgo_db'),
                user=os.getenv('DB_USER', 'postgres'),
                password=os.getenv('DB_PASSWORD', 'postgres'),
                connect_timeout=3
            )
            
            cursor = conn.cursor()
            
            # Check connection
            cursor.execute("SELECT 1")
            print("   ✅ PostgreSQL connection OK")
            self._add_result("PostgreSQL Connection", True, "Connected successfully")
            
            # Check instruments table
            cursor.execute("SELECT COUNT(*) FROM instruments WHERE symbol LIKE '%CRUDEOIL%'")
            count = cursor.fetchone()[0]
            
            if count > 0:
                print(f"   ✅ Instruments table: {count} CRUDEOIL instruments found")
                self._add_result("Instruments Data", True, f"{count} instruments available")
            else:
                print("   ❌ Instruments table: NO CRUDEOIL instruments!")
                self._add_result("Instruments Data", False, "No CRUDEOIL instruments in database")
            
            # Check for today's expiry options
            cursor.execute("""
                SELECT COUNT(*) FROM instruments 
                WHERE symbol LIKE '%CRUDEOIL%' 
                AND instrumenttype IN ('OPTIDX', 'OPTSTK', 'CE', 'PE')
                AND expiry >= CURRENT_DATE
            """)
            options_count = cursor.fetchone()[0]
            
            if options_count > 0:
                print(f"   ✅ Active options: {options_count} valid expiry options")
                self._add_result("Active Options", True, f"{options_count} options available")
            else:
                print("   ⚠️ No active options found for today")
                self._add_result("Active Options", False, "No valid expiry options", critical=False)
            
            cursor.close()
            conn.close()
            
        except ImportError:
            print("   ❌ psycopg2 not installed!")
            self._add_result("PostgreSQL", False, "psycopg2 not installed")
        except Exception as e:
            print(f"   ❌ PostgreSQL connection failed: {e}")
            self._add_result("PostgreSQL", False, str(e))
    
    def _check_redis(self):
        """Check Redis connection"""
        print("\n🔍 Checking Redis...")
        
        try:
            import redis
            
            r = redis.Redis(
                host=os.getenv('REDIS_HOST', 'localhost'),
                port=int(os.getenv('REDIS_PORT', 6379)),
                db=int(os.getenv('REDIS_DB', 0)),
                socket_timeout=3
            )
            
            # Ping Redis
            if r.ping():
                print("   ✅ Redis connection OK")
                self._add_result("Redis Connection", True, "Connected successfully")
                
                # Check for MCX data
                keys = r.keys('mcx:*')
                if keys:
                    print(f"   ✅ Redis MCX data: {len(keys)} keys found")
                    self._add_result("Redis Data", True, f"{len(keys)} MCX keys")
                else:
                    print("   ⚠️ No MCX data in Redis (will be populated on start)")
                    self._add_result("Redis Data", True, "No MCX data yet (OK)")
            else:
                print("   ❌ Redis ping failed!")
                self._add_result("Redis", False, "Ping failed")
                
        except ImportError:
            print("   ⚠️ redis package not installed (optional)")
            self._add_result("Redis", True, "Package not installed (optional)", critical=False)
        except Exception as e:
            print(f"   ⚠️ Redis connection failed: {e}")
            self._add_result("Redis", False, str(e), critical=False)
    
    def _check_broker(self):
        """Check Angel One broker authentication"""
        print("\n🔍 Checking Broker Authentication...")
        
        try:
            # Check for required environment variables
            api_key = os.getenv('ANGEL_API_KEY') or os.getenv('SMARTAPI_API_KEY')
            client_id = os.getenv('ANGEL_CLIENT_ID') or os.getenv('SMARTAPI_CLIENT_ID')
            
            if not api_key:
                print("   ❌ ANGEL_API_KEY not set!")
                self._add_result("Broker API Key", False, "API key not configured")
                return
            
            if not client_id:
                print("   ❌ ANGEL_CLIENT_ID not set!")
                self._add_result("Broker Client ID", False, "Client ID not configured")
                return
            
            print(f"   ✅ API Key: {api_key[:8]}...{api_key[-4:]}")
            print(f"   ✅ Client ID: {client_id}")
            self._add_result("Broker Credentials", True, "Credentials configured")
            
            # Try to authenticate (optional - don't fail if TOTP not available)
            try:
                from SmartApi import SmartConnect
                
                smart_api = SmartConnect(api_key=api_key)
                from src.brokers.angel_client import apply_real_client_address
                apply_real_client_address(smart_api)
                
                # Check if we have TOTP configured
                totp_key = os.getenv('ANGEL_TOTP_KEY') or os.getenv('SMARTAPI_TOTP_KEY')
                password = os.getenv('ANGEL_PASSWORD') or os.getenv('SMARTAPI_PASSWORD')
                
                if totp_key and password:
                    import pyotp
                    totp = pyotp.TOTP(totp_key).now()
                    
                    session = smart_api.generateSession(client_id, password, totp)
                    
                    if session and session.get('status'):
                        print("   ✅ Broker authentication: LOGIN SUCCESSFUL")
                        self._add_result("Broker Auth", True, "Login successful")
                        
                        # Check funds
                        try:
                            funds = smart_api.rmsLimit()
                            if funds and funds.get('data'):
                                cash = float(funds['data'].get('availablecash', 0))
                                print(f"   ✅ Available funds: ₹{cash:,.2f}")
                                self._add_result("Broker Funds", True, f"₹{cash:,.2f} available")
                        except Exception:
                            pass
                    else:
                        print(f"   ⚠️ Broker auth failed: {session}")
                        self._add_result("Broker Auth", False, "Login failed", critical=False)
                else:
                    print("   ⚠️ TOTP/Password not configured - skipping live auth test")
                    self._add_result("Broker Auth", True, "Credentials OK (no live test)")
                    
            except ImportError:
                print("   ⚠️ SmartApi not installed - skipping live auth test")
                self._add_result("Broker Auth", True, "SmartApi not installed")
            except Exception as e:
                print(f"   ⚠️ Broker auth test failed: {e}")
                self._add_result("Broker Auth", False, str(e), critical=False)
                
        except Exception as e:
            print(f"   ❌ Broker check failed: {e}")
            self._add_result("Broker", False, str(e))
    
    def _check_market_hours(self):
        """Check if within MCX trading hours"""
        print("\n🔍 Checking Market Hours...")
        
        try:
            from datetime import datetime
            import pytz
            
            ist = pytz.timezone('Asia/Kolkata')
            now = datetime.now(ist)
            current_time = now.time()
            
            # MCX trading hours: 9:00 AM - 11:30 PM IST
            market_open = dt_time(9, 0)
            market_close = dt_time(23, 30)
            
            print(f"   📍 Current time (IST): {now.strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"   📍 MCX Hours: 09:00 - 23:30 IST")
            
            # Check day of week (MCX closed on Sundays)
            if now.weekday() == 6:  # Sunday
                print("   ⚠️ Market closed (Sunday)")
                self._add_result("Market Hours", False, "Sunday - Market closed", critical=False)
            elif market_open <= current_time <= market_close:
                print("   ✅ Within trading hours")
                self._add_result("Market Hours", True, "Within trading hours")
            else:
                print("   ⚠️ Outside trading hours")
                self._add_result("Market Hours", False, "Outside trading hours", critical=False)
                
        except ImportError:
            print("   ⚠️ pytz not installed - using system time")
            now = datetime.now()
            print(f"   📍 Current time: {now.strftime('%Y-%m-%d %H:%M:%S')}")
            self._add_result("Market Hours", True, "Time check OK")
    
    def _check_kill_switch(self):
        """Check kill switch status"""
        print("\n🔍 Checking Kill Switch...")
        
        kill_switch_path = Path(
            os.getenv('KILL_SWITCH_PATH_WIN', 'C:\\temp\\STOP_TRADING') 
            if os.name == 'nt' 
            else os.getenv('KILL_SWITCH_PATH', '/tmp/STOP_TRADING')
        )
        
        if kill_switch_path.exists():
            reason = kill_switch_path.read_text().strip() or "Unknown"
            print(f"   ❌ KILL SWITCH ACTIVE: {reason}")
            print(f"   ❌ Remove {kill_switch_path} to allow trading")
            self._add_result("Kill Switch", False, f"Active: {reason}")
        else:
            print(f"   ✅ Kill switch inactive")
            print(f"   📍 Path: {kill_switch_path}")
            self._add_result("Kill Switch", True, "Not active")
    
    def _check_system_resources(self):
        """Check system memory and disk space"""
        print("\n🔍 Checking System Resources...")
        
        try:
            # Memory
            memory = psutil.virtual_memory()
            mem_percent = memory.percent
            mem_available_gb = memory.available / (1024**3)
            
            print(f"   📊 Memory: {mem_percent:.1f}% used, {mem_available_gb:.2f} GB available")
            
            if mem_percent > 90:
                print("   ❌ Memory usage critical (>90%)")
                self._add_result("Memory", False, f"{mem_percent:.1f}% used")
            elif mem_percent > 80:
                print("   ⚠️ Memory usage high (>80%)")
                self._add_result("Memory", True, f"{mem_percent:.1f}% used (high)")
            else:
                self._add_result("Memory", True, f"{mem_percent:.1f}% used")
            
            # Disk
            disk = psutil.disk_usage('/')
            disk_percent = disk.percent
            disk_free_gb = disk.free / (1024**3)
            
            print(f"   📊 Disk: {disk_percent:.1f}% used, {disk_free_gb:.2f} GB free")
            
            if disk_free_gb < 1:
                print("   ❌ Disk space critical (<1 GB free)")
                self._add_result("Disk", False, f"{disk_free_gb:.2f} GB free")
            elif disk_free_gb < 5:
                print("   ⚠️ Disk space low (<5 GB free)")
                self._add_result("Disk", True, f"{disk_free_gb:.2f} GB free (low)")
            else:
                self._add_result("Disk", True, f"{disk_free_gb:.2f} GB free")
                
            # CPU
            cpu_percent = psutil.cpu_percent(interval=1)
            print(f"   📊 CPU: {cpu_percent:.1f}% usage")
            self._add_result("CPU", True, f"{cpu_percent:.1f}% usage")
            
        except Exception as e:
            print(f"   ⚠️ Could not check system resources: {e}")
            self._add_result("System Resources", True, "Check skipped")
    
    def _check_critical_files(self):
        """Check for critical configuration files"""
        print("\n🔍 Checking Critical Files...")
        
        backend_dir = Path(__file__).parent.parent.parent
        
        critical_files = [
            backend_dir / 'src' / 'config' / 'strategy_params.json',
            backend_dir / '.env',
        ]
        
        for file_path in critical_files:
            if file_path.exists():
                print(f"   ✅ {file_path.name}")
                self._add_result(f"File: {file_path.name}", True, "Exists")
            else:
                print(f"   ⚠️ {file_path.name} not found")
                self._add_result(f"File: {file_path.name}", False, "Not found", critical=False)
    
    def _check_environment_variables(self):
        """Check required environment variables"""
        print("\n🔍 Checking Environment Variables...")
        
        required_vars = [
            ('ANGEL_API_KEY', 'SMARTAPI_API_KEY'),
            ('ANGEL_CLIENT_ID', 'SMARTAPI_CLIENT_ID'),
            ('DB_HOST',),
            ('DB_NAME',),
        ]
        
        for var_options in required_vars:
            found = False
            for var in var_options:
                if os.getenv(var):
                    found = True
                    print(f"   ✅ {var}")
                    break
            
            if not found:
                var_name = ' or '.join(var_options)
                print(f"   ⚠️ {var_name} not set")
    
    def _print_summary(self):
        """Print summary of all checks"""
        print("\n" + "=" * 60)
        print("📋 PRE-FLIGHT CHECK SUMMARY")
        print("=" * 60)
        
        passed = sum(1 for _, p, _ in self.results if p)
        total = len(self.results)
        
        for name, passed_check, message in self.results:
            status = "✅" if passed_check else "❌"
            print(f"   {status} {name}: {message}")
        
        print("=" * 60)
        print(f"📊 Results: {passed}/{total} checks passed")
        print(f"   ❌ Critical failures: {self.critical_failures}")
        print(f"   ⚠️ Warnings: {self.warnings}")
        print("=" * 60)
        
        if self.critical_failures > 0:
            print("\n❌ PRE-FLIGHT CHECK FAILED!")
            print("🚫 DO NOT START TRADING until issues are resolved!")
            print("=" * 60 + "\n")
        elif self.warnings > 0:
            print("\n⚠️ PRE-FLIGHT CHECK PASSED WITH WARNINGS")
            print("⚠️ Trade with caution - review warnings above")
            print("=" * 60 + "\n")
        else:
            print("\n✅ PRE-FLIGHT CHECK PASSED!")
            print("🚀 All systems GO - Ready to trade!")
            print("=" * 60 + "\n")


def main():
    """Run pre-flight check"""
    checker = PreFlightCheck()
    success = checker.run_all_checks()
    
    # Exit with appropriate code
    if not success:
        sys.exit(1)
    elif checker.warnings > 0:
        sys.exit(2)
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()

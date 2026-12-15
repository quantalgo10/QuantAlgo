"""
Angel One Option Greeks API Integration
Fetches real-time Greeks (Delta, Gamma, Theta, Vega, IV) directly from Angel One API
For use in Signal Monitor to display live Greeks data

Rate Limits: 1 request/second
Caching: 3 seconds to prevent rate limit violations
"""

import os
import requests
import logging
from datetime import datetime
from typing import Dict, Optional
from dotenv import load_dotenv
import time

load_dotenv()

logger = logging.getLogger(__name__)

class AngelGreeksAPI:
    """
    Angel One Option Greeks API client
    Fetches Delta, Gamma, Theta, Vega, IV for options from Angel's pricing engine
    
    Rate Limits:
    - 1 request/second (enforced by Angel One API)
    - Implements 3-second cache to prevent rate limit violations
    """
    
    def __init__(self):
        self.base_url = "https://apiconnect.angelone.in"
        self.greeks_endpoint = "/rest/secure/angelbroking/marketData/v1/optionGreek"
        
        # Load credentials from environment
        self.api_key = os.getenv('ANGEL_ONE_API_KEY')
        self.client_code = os.getenv('ANGEL_ONE_CLIENT_CODE')
        
        # Cache to prevent rate limit violations
        # Format: {cache_key: {'data': greeks_dict, 'timestamp': time, 'expiry': time}}
        self._cache = {}
        self._cache_duration = 3  # Cache for 3 seconds (conservative for 1 req/sec limit)
        self._last_request_time = 0
        self._min_request_interval = 1.0  # Minimum 1 second between requests
        
        # Session token (should be set after login)
        self.jwt_token = None
        self.feed_token = None
        self.refresh_token = None
        self._token_refresh_callback = None
        
        self._session = requests.Session()

    def set_token_refresh_callback(self, callback):
        """Register callback() -> bool to renew SmartAPI session when Greeks API hits AG8001/Invalid Token."""
        self._token_refresh_callback = callback
        
    def set_session_tokens(self, jwt_token: str, feed_token: str = None, refresh_token: str = None):
        """
        Set session tokens after SmartAPI login
        
        Args:
            jwt_token: JWT token from login response
            feed_token: Feed token for WebSocket (optional)
            refresh_token: Refresh token for session renewal (optional)
        """
        clean_jwt = str(jwt_token).strip() if jwt_token else None
        if clean_jwt and clean_jwt.lower().startswith("bearer "):
            clean_jwt = clean_jwt[7:].strip()
        self.jwt_token = clean_jwt
        self.feed_token = feed_token
        self.refresh_token = refresh_token
        logger.info("✅ Angel Greeks API: Session tokens updated")
    
    def _get_headers(self) -> Dict[str, str]:
        """
        Build headers for Angel One API request
        """
        if not self.jwt_token:
            raise ValueError("❌ JWT token not set. Call set_session_tokens() first")
        
        headers = {
            "Authorization": f"Bearer {self.jwt_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-UserType": "USER",
            "X-SourceID": "WEB",
            "X-ClientLocalIP": "127.0.0.1",
            "X-ClientPublicIP": "127.0.0.1",
            "X-MACAddress": "00:00:00:00:00:00",
            "X-PrivateKey": self.api_key
        }
        return headers
    
    def get_option_greeks(
        self,
        symbol: str,
        expiry_date: str,
        strike_price: float,
        option_type: str,
        product_type: str = "INTRADAY"
    ) -> Optional[Dict]:
        """
        Fetch Option Greeks from Angel One API with caching
        
        Rate Limit Protection:
        - Implements 3-second cache (conservative for 1 req/sec limit)
        - Enforces minimum 1-second interval between API calls
        - Returns cached data if available and fresh
        
        Args:
            symbol: Symbol name (e.g., "CRUDEOIL", "BANKNIFTY")
            expiry_date: Expiry date in format "17Nov2025" or "17NOV2025"
            strike_price: Strike price as float (e.g., 5400.0)
            option_type: "CE" or "PE"
            product_type: "INTRADAY" or "DELIVERY" (default: INTRADAY)
        
        Returns:
            Dict with Greeks data or None if error:
            {
                'delta': 0.543,
                'gamma': 0.0011,
                'theta': -5.76,
                'vega': 4.05,
                'iv': 36.3  # Implied Volatility in percentage
            }
        """
        try:
            # Format expiry date to Angel's format: "17Nov2025"
            expiry_formatted = self._format_expiry_date(expiry_date)
            
            # Create cache key
            cache_key = f"{symbol}_{expiry_formatted}_{int(strike_price)}_{option_type.upper()}"
            
            # Check cache first
            current_time = time.time()
            if cache_key in self._cache:
                cache_entry = self._cache[cache_key]
                if current_time < cache_entry['expiry']:
                    logger.debug(f"📦 Using cached Greeks for {cache_key} (age: {current_time - cache_entry['timestamp']:.1f}s)")
                    return cache_entry['data']
                else:
                    # Remove expired cache entry
                    del self._cache[cache_key]
            
            # Rate limit protection: enforce minimum interval between requests
            time_since_last_request = current_time - self._last_request_time
            if time_since_last_request < self._min_request_interval:
                wait_time = self._min_request_interval - time_since_last_request
                logger.debug(f"⏱️ Rate limit: waiting {wait_time:.2f}s before API call")
                time.sleep(wait_time)
            
            # Build request payload
            payload = {
                "name": symbol,
                "expirydate": expiry_formatted,
                "strikeprice": str(int(strike_price)),  # Angel expects string of integer
                "optiontype": option_type.upper(),
                "producttype": product_type.upper()
            }
            
            logger.debug(f"🎯 Angel Greeks API Request: {payload}")
            
            # Update last request time
            self._last_request_time = time.time()
            
            # Make API call (auto-refresh & retry once on Invalid Token / AG8001 / HTTP 401)
            response = self._session.post(
                f"{self.base_url}{self.greeks_endpoint}",
                json=payload,
                headers=self._get_headers(),
                timeout=5
            )
            if response.status_code in (401, 403) and callable(self._token_refresh_callback):
                logger.warning("⚠️ Angel Greeks API HTTP %s – refreshing session token and retrying once", response.status_code)
                if self._token_refresh_callback():
                    response = self._session.post(
                        f"{self.base_url}{self.greeks_endpoint}",
                        json=payload,
                        headers=self._get_headers(),
                        timeout=5
                    )
            elif response.status_code == 200 and callable(self._token_refresh_callback):
                try:
                    probe = response.json()
                    msg = str(probe.get("message") or "").lower()
                    code = str(probe.get("errorcode") or "").upper()
                    if not probe.get("status") and (code in ("AG8001", "AB1010", "AB1004") or "invalid token" in msg or "token expired" in msg):
                        logger.warning("⚠️ Angel Greeks API token expired (%s) – refreshing session and retrying once", probe)
                        if self._token_refresh_callback():
                            response = self._session.post(
                                f"{self.base_url}{self.greeks_endpoint}",
                                json=payload,
                                headers=self._get_headers(),
                                timeout=5
                            )
                except Exception:
                    pass
            
            # Check response
            if response.status_code == 200:
                data = response.json()
                
                # Angel API response format:
                # {"status": true, "message": "SUCCESS", "data": {...}}
                if data.get("status") and data.get("data"):
                    greeks_data = data["data"]
                    
                    # Extract Greeks (exact field names from Angel API)
                    result = {
                        'delta': self._safe_float(greeks_data.get('delta')),
                        'gamma': self._safe_float(greeks_data.get('gamma')),
                        'theta': self._safe_float(greeks_data.get('theta')),
                        'vega': self._safe_float(greeks_data.get('vega')),
                        'iv': self._safe_float(greeks_data.get('iv'))  # IV in percentage
                    }
                    
                    # Cache the result
                    cache_expiry = time.time() + self._cache_duration
                    self._cache[cache_key] = {
                        'data': result,
                        'timestamp': time.time(),
                        'expiry': cache_expiry
                    }
                    
                    logger.info(f"✅ Greeks fetched: {symbol} {strike_price}{option_type} - δ={result['delta']:.3f} γ={result['gamma']:.4f} θ={result['theta']:.2f} v={result['vega']:.2f} IV={result['iv']:.1f}% [cached for {self._cache_duration}s]")
                    return result
                else:
                    logger.warning(f"⚠️ Angel Greeks API returned error: {data.get('message')}")
                    return None
            
            elif response.status_code == 429:
                logger.error(f"🚫 Rate limit exceeded! Angel API returned 429. Implement longer cache or reduce request frequency.")
                return None
            else:
                logger.error(f"❌ Angel Greeks API error: Status {response.status_code}, Response: {response.text}")
                return None
                
        except requests.exceptions.Timeout:
            logger.warning(f"⏱️ Angel Greeks API timeout for {symbol} {strike_price}{option_type}")
            return None
        except Exception as e:
            logger.error(f"❌ Error fetching Greeks from Angel API: {e}")
            return None
    
    def get_greeks_for_crudeoil(
        self,
        strike_price: float,
        option_type: str,
        expiry_date: str
    ) -> Optional[Dict]:
        """
        Convenience method for CRUDEOIL options
        
        Args:
            strike_price: Strike price (e.g., 5400)
            option_type: "CE" or "PE"
            expiry_date: Expiry in format "17NOV2025"
        
        Returns:
            Greeks dict or None
        """
        return self.get_option_greeks(
            symbol="CRUDEOIL",
            expiry_date=expiry_date,
            strike_price=strike_price,
            option_type=option_type,
            product_type="INTRADAY"
        )
    
    def _format_expiry_date(self, expiry: str) -> str:
        """
        Format expiry date to Angel's expected format: "17Nov2025"
        Handles input formats: "17NOV2025", "17Nov2025", "2025-11-17"
        
        Args:
            expiry: Expiry date string
        
        Returns:
            Formatted expiry like "17Nov2025"
        """
        try:
            # If already in correct format, return as-is
            if len(expiry) == 9 and expiry[2:5].isalpha():
                # Convert "17NOV2025" to "17Nov2025" (title case)
                day = expiry[:2]
                month = expiry[2:5].capitalize()
                year = expiry[5:]
                return f"{day}{month}{year}"
            
            # Parse date if in ISO format "2025-11-17"
            if "-" in expiry:
                dt = datetime.strptime(expiry, "%Y-%m-%d")
                return dt.strftime("%d%b%Y")  # "17Nov2025"
            
            # Return as-is if unknown format
            return expiry
            
        except Exception:
            # Return original if parsing fails
            return expiry
    
    def _safe_float(self, value) -> float:
        """
        Safely convert value to float, return 0.0 if None or invalid
        """
        try:
            if value is None:
                return 0.0
            return float(value)
        except (ValueError, TypeError):
            return 0.0
    
    def clear_cache(self):
        """
        Clear all cached Greeks data
        Useful for testing or when market conditions change significantly
        """
        self._cache.clear()
        logger.info("🗑️ Angel Greeks cache cleared")
    
    def get_cache_stats(self) -> Dict:
        """
        Get cache statistics
        Returns: Dict with cache size and oldest entry age
        """
        if not self._cache:
            return {'size': 0, 'oldest_age': 0}
        
        current_time = time.time()
        oldest_age = min((current_time - entry['timestamp']) for entry in self._cache.values())
        
        return {
            'size': len(self._cache),
            'oldest_age': oldest_age,
            'cache_duration': self._cache_duration
        }
    
    def close(self):
        """Close the session"""
        self._session.close()


# Singleton instance for easy import
_angel_greeks_instance = None

def get_angel_greeks_api() -> AngelGreeksAPI:
    """
    Get singleton instance of AngelGreeksAPI
    """
    global _angel_greeks_instance
    if _angel_greeks_instance is None:
        _angel_greeks_instance = AngelGreeksAPI()
    return _angel_greeks_instance


if __name__ == "__main__":
    # Example usage
    logging.basicConfig(level=logging.INFO)
    
    api = AngelGreeksAPI()
    
    # Set tokens (normally from SmartAPI login)
    # api.set_session_tokens(jwt_token="your_jwt_token_here")
    
    # Example: Fetch Greeks for CRUDEOIL 5400 CE expiring 17NOV2025
    # greeks = api.get_greeks_for_crudeoil(
    #     strike_price=5400,
    #     option_type="CE",
    #     expiry_date="17NOV2025"
    # )
    
    # if greeks:
    #     print(f"Delta: {greeks['delta']}")
    #     print(f"Gamma: {greeks['gamma']}")
    #     print(f"Theta: {greeks['theta']}")
    #     print(f"Vega: {greeks['vega']}")
    #     print(f"IV: {greeks['iv']}%")
    
    print("✅ angel_greeks.py module created")
    print("📝 Usage:")
    print("   from angel_greeks import get_angel_greeks_api")
    print("   api = get_angel_greeks_api()")
    print("   api.set_session_tokens(jwt_token)")
    print("   greeks = api.get_greeks_for_crudeoil(5400, 'CE', '17NOV2025')")

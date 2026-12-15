"""
Pydantic Models for API Input Validation
=========================================
Provides type-safe request/response models for all trading API endpoints.

Benefits:
- Automatic validation with clear error messages
- Type coercion (string "100" → int 100)
- OpenAPI/Swagger documentation auto-generated
- IDE autocomplete support

Usage in endpoints:
    @app.post('/api/trade')
    async def api_trade(request: TradeRequest):
        # request is guaranteed valid here
        order = broker.place_order(
            symbol_token=request.symbol_token,
            side=request.side,
            qty=request.qty
        )
"""

from datetime import datetime
from typing import Optional, Literal, List, Dict, Any, Union
from pydantic import BaseModel, Field, field_validator, model_validator
import re


# =============================================================================
# TRADING MODELS
# =============================================================================

class TradeRequest(BaseModel):
    """Request model for placing live orders."""
    symbol_token: str = Field(..., description="Symbol token from instrument master")
    trading_symbol: str = Field(..., description="Trading symbol (e.g., CRUDEOIL24NOVFUT)")
    side: Literal['BUY', 'SELL'] = Field(..., description="Order side")
    qty: int = Field(..., gt=0, le=5000, description="Order quantity (1-5000)")
    order_type: Literal['MARKET', 'LIMIT', 'SL', 'SL-M'] = Field(
        default='MARKET', 
        description="Order type"
    )
    price: Optional[float] = Field(
        default=None, 
        ge=0, 
        description="Limit price (required for LIMIT orders)"
    )
    trigger_price: Optional[float] = Field(
        default=None,
        ge=0,
        description="Trigger price (required for SL orders)"
    )

    @field_validator('side', mode='before')
    @classmethod
    def normalize_side(cls, v):
        if isinstance(v, str):
            return v.upper()
        return v

    @model_validator(mode='after')
    def validate_limit_order_price(self):
        if self.order_type == 'LIMIT' and self.price is None:
            raise ValueError('price is required for LIMIT orders')
        if self.order_type in ('SL', 'SL-M') and self.trigger_price is None:
            raise ValueError('trigger_price is required for stop-loss orders')
        return self


class PaperTradeRequest(BaseModel):
    """Request model for paper/simulated trades."""
    symbol_token: str = Field(..., description="Symbol token")
    trading_symbol: str = Field(..., description="Trading symbol or shorthand (CE/PE)")
    side: Literal['BUY', 'SELL'] = Field(..., description="Order side")
    qty: int = Field(default=100, gt=0, le=1000, description="Quantity (default: 100)")
    price: Optional[float] = Field(default=None, ge=0, description="Optional price override")

    @field_validator('side', mode='before')
    @classmethod
    def normalize_side(cls, v):
        if isinstance(v, str):
            return v.upper()
        return v


class PaperTradeToggle(BaseModel):
    """Toggle paper trading mode on/off."""
    enabled: bool = Field(..., description="Enable or disable paper trading")
    reset_on_enable: bool = Field(
        default=False, 
        description="Reset balance and positions when enabling"
    )


# =============================================================================
# STRATEGY PARAMETER MODELS
# =============================================================================

class TechnicalIndicatorParams(BaseModel):
    """Technical indicator configuration."""
    fast_ema_period: int = Field(default=5, ge=2, le=50, description="Fast EMA period")
    slow_ema_period: int = Field(default=21, ge=5, le=200, description="Slow EMA period")
    rsi_period: int = Field(default=9, ge=2, le=50, description="RSI period")
    rsi_overbought: float = Field(default=70.0, ge=50, le=95, description="RSI overbought level")
    rsi_oversold: float = Field(default=30.0, ge=5, le=50, description="RSI oversold level")
    atr_period: int = Field(default=14, ge=5, le=50, description="ATR period")


class RiskManagementParams(BaseModel):
    """Risk management configuration."""
    stop_loss_percentage: float = Field(
        default=0.20, ge=0.01, le=0.50, 
        description="Stop loss as decimal (0.20 = 20%)"
    )
    target_percentage: float = Field(
        default=0.40, ge=0.05, le=1.0, 
        description="Target profit as decimal (0.40 = 40%)"
    )
    trailing_stop_enabled: bool = Field(default=True, description="Enable trailing stop")
    trailing_stop_distance: float = Field(
        default=0.10, ge=0.02, le=0.30, 
        description="Trailing stop distance as decimal"
    )
    daily_loss_cap: float = Field(
        default=2000.0, ge=100, le=50000, 
        description="Maximum daily loss in INR"
    )
    max_trades_per_day: int = Field(
        default=6, ge=1, le=50, 
        description="Maximum trades per day"
    )
    partial_exit_enabled: bool = Field(default=True, description="Enable partial exit")
    partial_exit_percentage: float = Field(
        default=0.50, ge=0.10, le=0.90,
        description="Portion to exit at first target"
    )
    partial_exit_trigger: float = Field(
        default=0.20, ge=0.05, le=0.50,
        description="Profit level to trigger partial exit"
    )


class DirectionGateParams(BaseModel):
    """Direction gate (trend filter) configuration."""
    enabled: bool = Field(default=True, description="Enable direction gate filtering")
    ema_fast_1m: int = Field(default=5, ge=2, le=50, description="1-min fast EMA")
    ema_slow_1m: int = Field(default=21, ge=5, le=100, description="1-min slow EMA")


class StrategyParamsUpdate(BaseModel):
    """
    Flexible strategy parameter update model.
    Accepts partial updates - only specified fields are updated.
    """
    # Technical Indicators (optional)
    fast_ema_period: Optional[int] = Field(default=None, ge=2, le=50)
    slow_ema_period: Optional[int] = Field(default=None, ge=5, le=200)
    rsi_period: Optional[int] = Field(default=None, ge=2, le=50)
    rsi_overbought: Optional[float] = Field(default=None, ge=50, le=95)
    rsi_oversold: Optional[float] = Field(default=None, ge=5, le=50)
    atr_period: Optional[int] = Field(default=None, ge=5, le=50)
    
    # Risk Management (optional)
    stop_loss_percentage: Optional[float] = Field(default=None, ge=0.01, le=0.50)
    target_percentage: Optional[float] = Field(default=None, ge=0.05, le=1.0)
    trailing_stop_enabled: Optional[bool] = None
    trailing_stop_distance: Optional[float] = Field(default=None, ge=0.02, le=0.30)
    daily_loss_cap: Optional[float] = Field(default=None, ge=100, le=50000)
    max_trades_per_day: Optional[int] = Field(default=None, ge=1, le=50)
    
    # Direction Gate (optional)
    direction_gate_enabled: Optional[bool] = None
    
    # Greeks Thresholds (optional)
    min_delta: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    max_delta: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    min_gamma: Optional[float] = Field(default=None, ge=0.0)
    max_iv: Optional[float] = Field(default=None, ge=0.0, le=200.0)
    
    def get_non_null_params(self) -> Dict[str, Any]:
        """Return only the parameters that were explicitly set."""
        return {k: v for k, v in self.model_dump().items() if v is not None}


# =============================================================================
# STREAM/INTERVAL MODELS
# =============================================================================

class StreamIntervalRequest(BaseModel):
    """Change streaming interval for tick data."""
    interval: Literal['1s', '5s', '15s', '30s', '1m'] = Field(
        ..., 
        description="Streaming interval"
    )


class OHLCRequest(BaseModel):
    """Request OHLC data with specific parameters."""
    symbol: str = Field(default='CE', description="Symbol type (CE/PE/FUTURE)")
    interval: Literal['1s', '5s', '15s', '1m', '5m', '15m', '1h'] = Field(
        default='1m',
        description="Candle interval"
    )
    limit: int = Field(default=100, ge=1, le=1000, description="Number of candles")


# =============================================================================
# LIVE TRADING CONTROL MODELS
# =============================================================================

class LiveTradingStartRequest(BaseModel):
    """Start live trading with optional configuration."""
    confirm: bool = Field(
        default=False,
        description="Safety confirmation (must be True)"
    )
    max_trades_per_day: Optional[int] = Field(
        default=None, ge=1, le=20,
        description="Override max trades per day"
    )
    daily_loss_limit: Optional[float] = Field(
        default=None, ge=100, le=50000,
        description="Override daily loss limit"
    )

    @model_validator(mode='after')
    def require_confirmation(self):
        if not self.confirm:
            raise ValueError('confirm must be True to start live trading')
        return self


class LiveTradingStopRequest(BaseModel):
    """Stop live trading with options."""
    exit_all_positions: bool = Field(
        default=False,
        description="Exit all open positions when stopping"
    )
    reason: Optional[str] = Field(
        default=None, 
        max_length=200,
        description="Reason for stopping (logged)"
    )


# =============================================================================
# RESPONSE MODELS (for documentation)
# =============================================================================

class TradeResponse(BaseModel):
    """Standard trade response."""
    order_id: Optional[str] = None
    status: str
    message: Optional[str] = None
    error: Optional[str] = None
    
    class Config:
        json_schema_extra = {
            "example": {
                "order_id": "230101000000001",
                "status": "OPEN",
                "message": "Order placed successfully"
            }
        }


class PaperTradeResponse(BaseModel):
    """Paper trade execution response."""
    order_id: str
    simulated: bool = True
    status: Literal['FILLED', 'REJECTED'] = 'FILLED'
    price: float
    new_balance: float
    message: str


class PositionResponse(BaseModel):
    """Position information."""
    symbol: str
    side: Literal['BUY', 'SELL']
    qty: int
    entry_price: float
    current_price: float
    pnl: float
    pnl_percentage: float
    entry_time: str


class ErrorResponse(BaseModel):
    """Standard error response."""
    error: str
    details: Optional[Dict[str, Any]] = None
    
    class Config:
        json_schema_extra = {
            "example": {
                "error": "Invalid order parameters",
                "details": {"field": "qty", "issue": "must be greater than 0"}
            }
        }


class HealthResponse(BaseModel):
    """Health check response."""
    status: Literal['healthy', 'degraded', 'unhealthy']
    timestamp: str
    components: Dict[str, bool]
    
    class Config:
        json_schema_extra = {
            "example": {
                "status": "healthy",
                "timestamp": "2025-11-27T10:30:00Z",
                "components": {
                    "database": True,
                    "redis": True,
                    "broker": True,
                    "websocket": True
                }
            }
        }


# =============================================================================
# BACKTEST MODELS
# =============================================================================

class BacktestRequest(BaseModel):
    """Request to run a backtest."""
    start_date: str = Field(..., description="Start date (YYYY-MM-DD)")
    end_date: str = Field(..., description="End date (YYYY-MM-DD)")
    initial_capital: float = Field(
        default=500000.0, ge=10000, le=10000000,
        description="Initial capital in INR"
    )
    strategy_params: Optional[StrategyParamsUpdate] = Field(
        default=None,
        description="Custom strategy parameters for backtest"
    )

    @field_validator('start_date', 'end_date')
    @classmethod
    def validate_date_format(cls, v):
        try:
            datetime.strptime(v, '%Y-%m-%d')
        except ValueError:
            raise ValueError('Date must be in YYYY-MM-DD format')
        return v


# =============================================================================
# FUNDS/MARGIN MODELS
# =============================================================================

class FundsCheckRequest(BaseModel):
    """Check available funds/margin."""
    required_margin: Optional[float] = Field(
        default=None, ge=0,
        description="Check if this margin amount is available"
    )


class FundsResponse(BaseModel):
    """Funds/margin response."""
    available_cash: float
    used_margin: float
    available_margin: float
    total_collateral: float
    sufficient: Optional[bool] = None  # If required_margin was specified


# =============================================================================
# UTILITY FUNCTION
# =============================================================================

def validate_request_body(model_class: type[BaseModel], data: dict) -> tuple[bool, Any]:
    """
    Validate raw dict against a Pydantic model.
    Returns (is_valid, model_instance_or_error_dict)
    
    Usage:
        is_valid, result = validate_request_body(TradeRequest, await request.json())
        if not is_valid:
            return JSONResponse(content=result, status_code=400)
        # result is now a validated TradeRequest instance
    """
    try:
        validated = model_class.model_validate(data)
        return True, validated
    except Exception as e:
        errors = []
        if hasattr(e, 'errors'):
            for err in e.errors():
                field = '.'.join(str(x) for x in err['loc'])
                errors.append({
                    'field': field,
                    'message': err['msg'],
                    'type': err['type']
                })
        return False, {'error': 'Validation failed', 'details': errors or str(e)}


# =============================================================================
# ADMIN MODELS
# =============================================================================

class AdminLoginRequest(BaseModel):
    """Admin login request."""
    password: str = Field(..., min_length=6, max_length=100, description="Admin password")
    
    @field_validator('password')
    @classmethod
    def validate_password(cls, v):
        if not v or len(v.strip()) < 6:
            raise ValueError('Password must be at least 6 characters')
        return v.strip()


class AdminOTPVerifyRequest(BaseModel):
    """OTP verification request."""
    session_id: str = Field(..., min_length=10, description="Session ID from login")
    otp: str = Field(..., pattern=r'^\d{6}$', description="6-digit OTP code")


class AdminActionRequest(BaseModel):
    """Admin action request with audit logging."""
    action: Literal['kill_switch', 'force_exit', 'reset_daily', 'clear_cache'] = Field(
        ..., description="Action to perform"
    )
    reason: Optional[str] = Field(default=None, max_length=255, description="Reason for action")
    params: Optional[Dict[str, Any]] = Field(default=None, description="Action parameters")


# =============================================================================
# BROKER MODELS
# =============================================================================

class BrokerLoginRequest(BaseModel):
    """Broker login credentials."""
    client_id: str = Field(..., min_length=1, max_length=20, description="Broker client ID")
    password: str = Field(..., min_length=4, max_length=50, description="Broker password")
    totp: str = Field(..., pattern=r'^\d{6}$', description="6-digit TOTP code")
    
    @field_validator('client_id')
    @classmethod
    def normalize_client_id(cls, v):
        return v.strip().upper()


class BrokerTokenRefreshRequest(BaseModel):
    """Request to refresh broker token."""
    refresh_token: Optional[str] = Field(default=None, description="Refresh token if available")


# =============================================================================
# NOTIFICATION MODELS
# =============================================================================

class NotificationSettingsUpdate(BaseModel):
    """Update notification preferences."""
    telegram_enabled: Optional[bool] = None
    telegram_chat_id: Optional[str] = Field(default=None, pattern=r'^-?\d+$')
    notify_on_trade: Optional[bool] = None
    notify_on_signal: Optional[bool] = None
    notify_on_error: Optional[bool] = None
    notify_daily_summary: Optional[bool] = None
    quiet_hours_start: Optional[str] = Field(default=None, pattern=r'^\d{2}:\d{2}$')
    quiet_hours_end: Optional[str] = Field(default=None, pattern=r'^\d{2}:\d{2}$')


class TestNotificationRequest(BaseModel):
    """Test notification delivery."""
    channel: Literal['telegram', 'email', 'all'] = Field(default='telegram')
    message: str = Field(default="Test notification from QuantAlgo", max_length=500)


# =============================================================================
# INSTRUMENT MODELS
# =============================================================================

class InstrumentFilterRequest(BaseModel):
    """Filter instruments."""
    exchange: Optional[Literal['MCX', 'NFO', 'BFO', 'NSE', 'BSE']] = None
    instrument_type: Optional[Literal['FUTCOM', 'OPTFUT', 'FUTSTK', 'OPTSTK', 'INDEX']] = None
    symbol: Optional[str] = Field(default=None, max_length=50)
    expiry_from: Optional[str] = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    expiry_to: Optional[str] = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')


class InstrumentSubscribeRequest(BaseModel):
    """Subscribe to instrument updates."""
    tokens: List[str] = Field(..., min_length=1, max_length=50, description="Symbol tokens")
    mode: Literal['LTP', 'QUOTE', 'FULL'] = Field(default='LTP', description="Subscription mode")


# =============================================================================
# SESSION MODELS
# =============================================================================

class SessionCreateRequest(BaseModel):
    """Create user session."""
    user_id: str = Field(..., description="User identifier")
    device_info: Optional[str] = Field(default=None, max_length=200)
    ip_address: Optional[str] = Field(default=None, pattern=r'^[\d.]+$')


class SessionValidateRequest(BaseModel):
    """Validate session token."""
    token: str = Field(..., min_length=20, description="Session token")


# =============================================================================
# EXPORT/REPORT MODELS
# =============================================================================

class ExportTradesRequest(BaseModel):
    """Export trades to file."""
    start_date: str = Field(..., pattern=r'^\d{4}-\d{2}-\d{2}$', description="Start date YYYY-MM-DD")
    end_date: str = Field(..., pattern=r'^\d{4}-\d{2}-\d{2}$', description="End date YYYY-MM-DD")
    format: Literal['csv', 'json', 'excel'] = Field(default='csv')
    include_paper: bool = Field(default=True, description="Include paper trades")
    include_live: bool = Field(default=True, description="Include live trades")


class DailyReportRequest(BaseModel):
    """Generate daily report."""
    date: Optional[str] = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$', 
                                 description="Date (default: today)")
    send_telegram: bool = Field(default=False, description="Send via Telegram")


# =============================================================================
# WEBSOCKET MODELS
# =============================================================================

class WebSocketSubscribeRequest(BaseModel):
    """WebSocket subscription request."""
    channel: Literal['ohlc', 'ticks', 'signals', 'trades', 'positions'] = Field(...)
    symbols: Optional[List[str]] = Field(default=None, max_length=20)
    interval: Optional[str] = Field(default='1s', pattern=r'^(1s|5s|15s|30s|1m|5m)$')


class WebSocketUnsubscribeRequest(BaseModel):
    """WebSocket unsubscription request."""
    channel: str = Field(...)
    symbols: Optional[List[str]] = None

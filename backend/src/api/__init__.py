"""API module - Pydantic schemas and route handlers."""

from src.api.schemas import (
    # Trading
    TradeRequest,
    TradeResponse,
    PaperTradeRequest,
    PaperTradeToggle,
    
    # Strategy
    StrategyParamsUpdate,
    TechnicalIndicatorParams,
    RiskManagementParams,
    DirectionGateParams,
    
    # Controls
    StreamIntervalRequest,
    LiveTradingStartRequest,
    LiveTradingStopRequest,
    
    # Responses
    ErrorResponse,
    HealthResponse,
    PositionResponse,
    
    # Utility
    validate_request_body,
)

__all__ = [
    'TradeRequest',
    'TradeResponse', 
    'PaperTradeRequest',
    'PaperTradeToggle',
    'StrategyParamsUpdate',
    'TechnicalIndicatorParams',
    'RiskManagementParams',
    'DirectionGateParams',
    'StreamIntervalRequest',
    'LiveTradingStartRequest',
    'LiveTradingStopRequest',
    'ErrorResponse',
    'HealthResponse',
    'PositionResponse',
    'validate_request_body',
]

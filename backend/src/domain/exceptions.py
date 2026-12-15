"""
Trading Domain Exceptions

Custom exception hierarchy for the trading platform:
- TradingError: Base exception for all trading-related errors
- PositionError: Position state errors (e.g., opening when position exists)
- BrokerError: Broker API errors (e.g., order rejection, connection failure)
- ConfigError: Configuration errors (e.g., missing required fields, invalid types)
- DataError: Data access errors (e.g., database connection, query failures)

All exceptions include context information for debugging and logging.
"""

from typing import Any


class TradingError(Exception):
    """
    Base exception for all trading-related errors.
    
    Provides structured context for logging and debugging.
    All trading exceptions should inherit from this class.
    """
    
    def __init__(
        self,
        message: str,
        *,
        symbol: str | None = None,
        price: float | None = None,
        context: dict[str, Any] | None = None
    ) -> None:
        """
        Initialize TradingError with optional context.
        
        Args:
            message: Human-readable error description
            symbol: Trading symbol involved (if applicable)
            price: Price involved (if applicable)
            context: Additional context dictionary for debugging
        """
        super().__init__(message)
        self.message = message
        self.symbol = symbol
        self.price = price
        self.context = context or {}
    
    def __str__(self) -> str:
        parts = [self.message]
        if self.symbol:
            parts.append(f"symbol={self.symbol}")
        if self.price is not None:
            parts.append(f"price={self.price}")
        if self.context:
            context_str = ", ".join(f"{k}={v}" for k, v in self.context.items())
            parts.append(f"context=[{context_str}]")
        return " | ".join(parts)
    
    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"message={self.message!r}, "
            f"symbol={self.symbol!r}, "
            f"price={self.price!r}, "
            f"context={self.context!r})"
        )


class PositionError(TradingError):
    """
    Exception for position state errors.
    
    Raised when:
    - Attempting to open a position when one already exists
    - Attempting to close a position when none exists
    - Position state is inconsistent
    - Position validation fails
    """
    
    def __init__(
        self,
        message: str,
        *,
        symbol: str | None = None,
        price: float | None = None,
        position_id: str | None = None,
        context: dict[str, Any] | None = None
    ) -> None:
        """
        Initialize PositionError with optional position context.
        
        Args:
            message: Human-readable error description
            symbol: Trading symbol involved
            price: Price involved
            position_id: Position identifier (if applicable)
            context: Additional context dictionary
        """
        super().__init__(message, symbol=symbol, price=price, context=context)
        self.position_id = position_id
        if position_id:
            self.context["position_id"] = position_id


class BrokerError(TradingError):
    """
    Exception for broker API errors.
    
    Raised when:
    - Order placement fails
    - Order modification fails
    - Connection to broker fails
    - Authentication fails
    - Rate limit exceeded
    - Broker returns unexpected response
    """
    
    def __init__(
        self,
        message: str,
        *,
        symbol: str | None = None,
        price: float | None = None,
        order_id: str | None = None,
        broker_code: str | None = None,
        context: dict[str, Any] | None = None
    ) -> None:
        """
        Initialize BrokerError with optional broker context.
        
        Args:
            message: Human-readable error description
            symbol: Trading symbol involved
            price: Price involved
            order_id: Order identifier (if applicable)
            broker_code: Broker-specific error code
            context: Additional context dictionary
        """
        super().__init__(message, symbol=symbol, price=price, context=context)
        self.order_id = order_id
        self.broker_code = broker_code
        if order_id:
            self.context["order_id"] = order_id
        if broker_code:
            self.context["broker_code"] = broker_code


class ConfigError(TradingError):
    """
    Exception for configuration errors.
    
    Raised when:
    - Required configuration field is missing
    - Configuration value has invalid type
    - Configuration value fails validation
    - Configuration file cannot be loaded
    """
    
    def __init__(
        self,
        message: str,
        *,
        config_key: str | None = None,
        expected_type: str | None = None,
        actual_value: Any = None,
        context: dict[str, Any] | None = None
    ) -> None:
        """
        Initialize ConfigError with optional config context.
        
        Args:
            message: Human-readable error description
            config_key: Configuration key that caused the error
            expected_type: Expected type for the config value
            actual_value: Actual value that caused the error
            context: Additional context dictionary
        """
        super().__init__(message, context=context)
        self.config_key = config_key
        self.expected_type = expected_type
        self.actual_value = actual_value
        if config_key:
            self.context["config_key"] = config_key
        if expected_type:
            self.context["expected_type"] = expected_type
        if actual_value is not None:
            self.context["actual_value"] = repr(actual_value)


class DataError(TradingError):
    """
    Exception for data access errors.
    
    Raised when:
    - Database connection fails
    - Query execution fails
    - Data validation fails
    - Repository operation fails
    """
    
    def __init__(
        self,
        message: str,
        *,
        symbol: str | None = None,
        repository: str | None = None,
        operation: str | None = None,
        context: dict[str, Any] | None = None
    ) -> None:
        """
        Initialize DataError with optional data context.
        
        Args:
            message: Human-readable error description
            symbol: Trading symbol involved (if applicable)
            repository: Repository name where error occurred
            operation: Operation that failed (e.g., 'insert', 'query')
            context: Additional context dictionary
        """
        super().__init__(message, symbol=symbol, context=context)
        self.repository = repository
        self.operation = operation
        if repository:
            self.context["repository"] = repository
        if operation:
            self.context["operation"] = operation

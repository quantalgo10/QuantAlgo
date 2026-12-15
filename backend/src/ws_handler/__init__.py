"""
WebSocket handler module for real-time market data handling
Note: Renamed from 'websocket' to 'ws_handler' to avoid shadowing the websocket-client package
"""
from .crude_atm_websocket import CrudeATMWebSocket

__all__ = ['CrudeATMWebSocket']

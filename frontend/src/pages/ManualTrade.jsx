import { useState, useEffect, useCallback } from 'react'
import { Link } from 'react-router-dom'
import { 
  TrendingUp, 
  TrendingDown, 
  DollarSign, 
  AlertTriangle,
  RefreshCw,
  Zap,
  Shield,
  Target,
  Activity,
  CheckCircle,
  XCircle,
  Clock,
  Info,
  Settings
} from 'lucide-react'
import { buildApiUrl } from '../utils/env'
import toast from 'react-hot-toast'
import { useTradingModeStore } from '../stores/tradingModeStore'
import { useManualTradingStore } from '../stores/manualTradingStore'

const API_KEY = import.meta.env?.VITE_BACKEND_API_KEY || import.meta.env?.VITE_API_KEY || ''

const ManualTrade = () => {
  const tradingMode = useTradingModeStore(state => state.mode)
  const manualTradingEnabled = useManualTradingStore(state => state.enabled)

  // Option data
  const [ceOption, setCeOption] = useState(null)
  const [peOption, setPeOption] = useState(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  
  // Order state
  const [selectedOption, setSelectedOption] = useState(null) // 'CE' or 'PE'
  const [orderType, setOrderType] = useState('BUY')
  const [lots, setLots] = useState(1)
  const [placingOrder, setPlacingOrder] = useState(false)
  
  // Trading state
  const [tradingState, setTradingState] = useState(null)
  
  // Order history - now fetched from backend
  const [recentOrders, setRecentOrders] = useState([])

  // Fetch order history from backend
  const fetchOrderHistory = useCallback(async () => {
    try {
      const res = await fetch(buildApiUrl('/api/order_history'))
      const data = await res.json()
      
      // 🔧 v10.3: Handle the actual API response structure
      const liveOrders = data.data?.live_orders || data.orders || []
      
      if (Array.isArray(liveOrders) && liveOrders.length > 0) {
        // Transform backend orders to match our display format
        const formattedOrders = liveOrders.slice(0, 10).map((order, idx) => ({
          id: order.orderid || order.order_id || idx,
          time: order.updatetime || order.exchtime || new Date().toLocaleTimeString('en-IN'),
          option: order.optiontype || (order.tradingsymbol?.includes('CE') ? 'CE' : 'PE'),
          action: order.transactiontype || order.side || 'BUY',
          price: parseFloat(order.averageprice || order.price || 0),
          symbol: order.tradingsymbol || order.symbol || '',
          order_id: order.orderid || order.order_id,
          status: order.orderstatus === 'complete' || order.status === 'complete' ? 'SUCCESS' : 
                  order.orderstatus === 'rejected' ? 'FAILED' : 'PENDING',
          qty: parseInt(order.filledshares || order.quantity || 0)
        }))
        setRecentOrders(formattedOrders)
      }
    } catch (e) {
      console.error('Failed to fetch order history:', e)
    }
  }, [])

  // Fetch ATM option data
  const fetchOptionData = useCallback(async () => {
    try {
      const res = await fetch(buildApiUrl('/api/signals_monitor?limit=1'))
      const data = await res.json()
      
      if (data.ce?.latest?.snapshot) {
        const snap = data.ce.latest.snapshot
        setCeOption({
          symbol: snap.symbol,
          ltp: snap.indicators?.ltp || 0,
          strike: snap.market?.strike || 0,
          iv: snap.iv ? (snap.iv * 100).toFixed(1) : '--',
          delta: snap.greeks?.delta?.toFixed(3) || '--',
          theta: snap.greeks?.theta?.toFixed(2) || '--',
          token: snap.token || '',
        })
      }
      
      if (data.pe?.latest?.snapshot) {
        const snap = data.pe.latest.snapshot
        setPeOption({
          symbol: snap.symbol,
          ltp: snap.indicators?.ltp || 0,
          strike: snap.market?.strike || 0,
          iv: snap.iv ? (snap.iv * 100).toFixed(1) : '--',
          delta: snap.greeks?.delta?.toFixed(3) || '--',
          theta: snap.greeks?.theta?.toFixed(2) || '--',
          token: snap.token || '',
        })
      }
    } catch (e) {
      console.error('Failed to fetch options:', e)
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  // Fetch trading state
  const fetchTradingState = useCallback(async () => {
    try {
      const res = await fetch(buildApiUrl('/api/debug/trading_state'))
      const data = await res.json()
      setTradingState(data)
    } catch (e) {
      console.error('Failed to fetch trading state:', e)
    }
  }, [])

  // Place manual order
  const placeOrder = async () => {
    if (!selectedOption) {
      toast.error('Please select CE or PE option')
      return
    }
    
    // Check if manual trading is enabled in Settings
    if (!manualTradingEnabled) {
      toast.error('Manual trading is disabled. Enable it in Settings first.')
      return
    }
    
    // Debug: Log current trading mode
    console.log('🎯 Manual Trade - Current mode:', tradingMode, 'Manual enabled:', manualTradingEnabled)
    
    if (tradingMode !== 'live') {
      toast.error(`Manual trading only available in LIVE mode (current: ${tradingMode})`)
      return
    }

    setPlacingOrder(true)
    
    try {
      const headers = {
        'Content-Type': 'application/json',
      }
      if (API_KEY) {
        headers['X-API-Key'] = API_KEY
      }
      
      console.log('🚀 Placing order:', { option: selectedOption, action: orderType, headers: Object.keys(headers) })
      
      const res = await fetch(
        buildApiUrl(`/api/test_live_trade?option_type=${selectedOption}&action=${orderType}`),
        { 
          method: 'POST',
          headers
        }
      )
      
      // 🔧 v10.2: Handle response more carefully
      let data = {}
      try {
        data = await res.json()
      } catch (parseErr) {
        console.error('Failed to parse response:', parseErr)
      }
      
      console.log('📡 Order response:', data, 'HTTP Status:', res.status, 'res.ok:', res.ok)
      
      // 🔧 v10.2: Check data.success first (API returns success:true even with 200 status)
      // Some proxies/servers may return 200 but with error in body
      if (data.success === true) {
        const priceDisplay = data.price || selectedOption === 'CE' ? ceOption?.ltp : peOption?.ltp
        toast.success(`${orderType} ${selectedOption} order placed!`)
        
        // Add to recent orders
        setRecentOrders(prev => [{
          id: Date.now(),
          time: new Date().toLocaleTimeString('en-IN'),
          option: selectedOption,
          action: orderType,
          price: data.price || priceDisplay || 0,
          symbol: data.symbol || `NIFTY_${selectedOption}`,
          order_id: data.order_id || 'PENDING',
          status: 'SUCCESS'
        }, ...prev.slice(0, 9)])
        
        // Refresh data
        fetchTradingState()
        fetchOrderHistory()
      } else {
        // Show specific error message
        const errorMsg = data.error || data.message || `Order failed (HTTP ${res.status})`
        console.error('❌ Order failed:', errorMsg, 'Full response:', data)
        toast.error(errorMsg)
        
        setRecentOrders(prev => [{
          id: Date.now(),
          time: new Date().toLocaleTimeString('en-IN'),
          option: selectedOption,
          action: orderType,
          price: data.price || 0,
          symbol: data.symbol || '',
          status: 'FAILED',
          error: errorMsg
        }, ...prev.slice(0, 9)])
      }
    } catch (e) {
      console.error('Order exception:', e)
      toast.error(`Order error: ${e.message}`)
    } finally {
      setPlacingOrder(false)
    }
  }

  // 🔌 Live updates from the app-level socket (a second connection here would duplicate every event)
  useEffect(() => {
    const socket = window.__quantalgo_socket
    if (!socket) return

    const onOrderOrPosition = () => {
      fetchOrderHistory()
      fetchTradingState()
    }
    const onStrategyUpdate = (data) => {
      const type = data?.type || data?.option_type
      const ltp = data?.indicators?.ltp ?? data?.ltp
      if (!ltp) return
      if (type === 'CE') {
        setCeOption(prev => prev ? { ...prev, ltp } : prev)
      } else if (type === 'PE') {
        setPeOption(prev => prev ? { ...prev, ltp } : prev)
      }
    }

    socket.on('order_update', onOrderOrPosition)
    socket.on('position_update', onOrderOrPosition)
    socket.on('strategy_update', onStrategyUpdate)
    return () => {
      socket.off('order_update', onOrderOrPosition)
      socket.off('position_update', onOrderOrPosition)
      socket.off('strategy_update', onStrategyUpdate)
    }
  }, [fetchOrderHistory, fetchTradingState])

  // Auto-refresh (reduced interval since we have WebSocket)
  useEffect(() => {
    // Sync trading mode from backend first
    syncTradingMode()
    
    fetchOptionData()
    fetchTradingState()
    fetchOrderHistory()
    
    // Reduced polling since WebSocket handles live updates
    const interval = setInterval(() => {
      fetchOptionData()
      fetchTradingState()
    }, 10000)  // 10 seconds instead of 5
    
    return () => clearInterval(interval)
  }, [fetchOptionData, fetchTradingState, fetchOrderHistory, syncTradingMode])

  const handleRefresh = () => {
    setRefreshing(true)
    fetchOptionData()
    fetchTradingState()
    fetchOrderHistory()
  }

  // Get current position info
  const currentTrade = tradingState?.global_trader_state?.current_trade
  const canTrade = tradingState?.can_trade_flags?.can_trade
  const tradesToday = tradingState?.global_trader_state?.trades_today || 0
  const isLiveMode = tradingMode === 'live'

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-dark-text flex items-center gap-3">
            <Zap className="text-warning" />
            Manual Trading
          </h1>
          <p className="text-dark-muted mt-1">
            Place manual orders on ATM options
          </p>
        </div>
        
        <div className="flex items-center gap-3">
          {/* Mode Badge */}
          <span className={`px-3 py-1.5 rounded-full text-xs font-bold ${
            isLiveMode 
              ? 'bg-profit/20 text-profit border border-profit/30' 
              : 'bg-info/20 text-info border border-info/30'
          }`}>
            {isLiveMode ? '🔴 LIVE MODE' : '📝 PAPER MODE'}
          </span>
          
          <button
            onClick={handleRefresh}
            disabled={refreshing}
            className="p-2 rounded-lg bg-dark-card border border-dark-border hover:bg-dark-bg transition-colors"
          >
            <RefreshCw className={`w-5 h-5 text-dark-muted ${refreshing ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Warning Banner - Manual Trading Disabled */}
      {!manualTradingEnabled && (
        <div className="p-4 rounded-xl bg-loss/10 border border-loss/30 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <AlertTriangle className="w-5 h-5 text-loss flex-shrink-0" />
            <div>
              <p className="font-semibold text-loss">Manual Trading Disabled</p>
              <p className="text-sm text-dark-muted">
                Enable Manual Trading in Settings to place orders
              </p>
            </div>
          </div>
          <Link 
            to="/settings" 
            className="px-4 py-2 bg-loss/20 hover:bg-loss/30 text-loss rounded-lg text-sm font-medium flex items-center gap-2 transition-colors"
          >
            <Settings className="w-4 h-4" />
            Go to Settings
          </Link>
        </div>
      )}

      {/* Warning Banner - Not Live Mode */}
      {manualTradingEnabled && !isLiveMode && (
        <div className="p-4 rounded-xl bg-warning/10 border border-warning/30 flex items-center gap-3">
          <AlertTriangle className="w-5 h-5 text-warning flex-shrink-0" />
          <div>
            <p className="font-semibold text-warning">Paper Mode Active</p>
            <p className="text-sm text-dark-muted">
              Switch to Live Mode in Settings to place real orders
            </p>
          </div>
        </div>
      )}

      {/* Trading Status Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="p-4 rounded-xl bg-dark-card border border-dark-border">
          <div className="flex items-center gap-2 text-dark-muted text-sm mb-1">
            <Shield className="w-4 h-4" />
            Broker
          </div>
          <p className={`text-lg font-bold ${tradingState?.broker_exists ? 'text-profit' : 'text-loss'}`}>
            {tradingState?.broker_exists ? 'Connected' : 'Disconnected'}
          </p>
        </div>
        
        <div className="p-4 rounded-xl bg-dark-card border border-dark-border">
          <div className="flex items-center gap-2 text-dark-muted text-sm mb-1">
            <Target className="w-4 h-4" />
            Can Trade
          </div>
          <p className={`text-lg font-bold ${canTrade ? 'text-profit' : 'text-loss'}`}>
            {canTrade ? 'Yes' : 'No'}
          </p>
        </div>
        
        <div className="p-4 rounded-xl bg-dark-card border border-dark-border">
          <div className="flex items-center gap-2 text-dark-muted text-sm mb-1">
            <Activity className="w-4 h-4" />
            Current Position
          </div>
          <p className={`text-lg font-bold ${currentTrade ? 'text-warning' : 'text-dark-muted'}`}>
            {currentTrade || 'None'}
          </p>
        </div>
        
        <div className="p-4 rounded-xl bg-dark-card border border-dark-border">
          <div className="flex items-center gap-2 text-dark-muted text-sm mb-1">
            <DollarSign className="w-4 h-4" />
            Trades Today
          </div>
          <p className="text-lg font-bold text-dark-text">
            {tradesToday}
          </p>
        </div>
      </div>

      {/* Option Cards */}
      <div className="grid md:grid-cols-2 gap-6">
        {/* CE Option Card */}
        <div 
          className={`p-6 rounded-2xl border-2 transition-all cursor-pointer ${
            selectedOption === 'CE' 
              ? 'bg-profit/10 border-profit shadow-lg shadow-profit/20' 
              : 'bg-dark-card border-dark-border hover:border-profit/50'
          }`}
          onClick={() => setSelectedOption('CE')}
        >
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-3">
              <div className="p-2 bg-profit/20 rounded-lg">
                <TrendingUp className="w-6 h-6 text-profit" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-profit">CALL (CE)</h3>
                <p className="text-xs text-dark-muted font-mono">{ceOption?.symbol || 'Loading...'}</p>
              </div>
            </div>
            {selectedOption === 'CE' && (
              <div className="w-6 h-6 rounded-full bg-profit flex items-center justify-center">
                <CheckCircle className="w-4 h-4 text-dark-bg" />
              </div>
            )}
          </div>
          
          {loading ? (
            <div className="animate-pulse space-y-2">
              <div className="h-8 bg-dark-bg rounded" />
              <div className="h-4 bg-dark-bg rounded w-2/3" />
            </div>
          ) : (
            <>
              <div className="text-3xl font-bold text-profit mb-4">
                ₹{ceOption?.ltp?.toFixed(2) || '--'}
              </div>
              <div className="grid grid-cols-3 gap-2 text-sm">
                <div className="p-2 bg-dark-bg/50 rounded-lg text-center">
                  <p className="text-dark-muted text-xs">Strike</p>
                  <p className="font-semibold text-dark-text">{ceOption?.strike || '--'}</p>
                </div>
                <div className="p-2 bg-dark-bg/50 rounded-lg text-center">
                  <p className="text-dark-muted text-xs">IV</p>
                  <p className="font-semibold text-dark-text">{ceOption?.iv}%</p>
                </div>
                <div className="p-2 bg-dark-bg/50 rounded-lg text-center">
                  <p className="text-dark-muted text-xs">Delta</p>
                  <p className="font-semibold text-dark-text">{ceOption?.delta}</p>
                </div>
              </div>
            </>
          )}
        </div>

        {/* PE Option Card */}
        <div 
          className={`p-6 rounded-2xl border-2 transition-all cursor-pointer ${
            selectedOption === 'PE' 
              ? 'bg-loss/10 border-loss shadow-lg shadow-loss/20' 
              : 'bg-dark-card border-dark-border hover:border-loss/50'
          }`}
          onClick={() => setSelectedOption('PE')}
        >
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-3">
              <div className="p-2 bg-loss/20 rounded-lg">
                <TrendingDown className="w-6 h-6 text-loss" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-loss">PUT (PE)</h3>
                <p className="text-xs text-dark-muted font-mono">{peOption?.symbol || 'Loading...'}</p>
              </div>
            </div>
            {selectedOption === 'PE' && (
              <div className="w-6 h-6 rounded-full bg-loss flex items-center justify-center">
                <CheckCircle className="w-4 h-4 text-dark-bg" />
              </div>
            )}
          </div>
          
          {loading ? (
            <div className="animate-pulse space-y-2">
              <div className="h-8 bg-dark-bg rounded" />
              <div className="h-4 bg-dark-bg rounded w-2/3" />
            </div>
          ) : (
            <>
              <div className="text-3xl font-bold text-loss mb-4">
                ₹{peOption?.ltp?.toFixed(2) || '--'}
              </div>
              <div className="grid grid-cols-3 gap-2 text-sm">
                <div className="p-2 bg-dark-bg/50 rounded-lg text-center">
                  <p className="text-dark-muted text-xs">Strike</p>
                  <p className="font-semibold text-dark-text">{peOption?.strike || '--'}</p>
                </div>
                <div className="p-2 bg-dark-bg/50 rounded-lg text-center">
                  <p className="text-dark-muted text-xs">IV</p>
                  <p className="font-semibold text-dark-text">{peOption?.iv}%</p>
                </div>
                <div className="p-2 bg-dark-bg/50 rounded-lg text-center">
                  <p className="text-dark-muted text-xs">Delta</p>
                  <p className="font-semibold text-dark-text">{peOption?.delta}</p>
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      {/* Order Panel */}
      <div className="p-6 rounded-2xl bg-dark-card border border-dark-border">
        <h3 className="text-lg font-bold text-dark-text mb-4 flex items-center gap-2">
          <Zap className="w-5 h-5 text-warning" />
          Place Order
        </h3>
        
        <div className="grid md:grid-cols-4 gap-4 items-end">
          {/* Order Type */}
          <div>
            <label className="text-sm text-dark-muted block mb-2">Action</label>
            <div className="flex gap-2">
              <button
                onClick={() => setOrderType('BUY')}
                className={`flex-1 py-3 rounded-lg font-bold transition-all ${
                  orderType === 'BUY'
                    ? 'bg-profit text-dark-bg'
                    : 'bg-dark-bg text-dark-muted hover:bg-profit/20 hover:text-profit'
                }`}
              >
                BUY
              </button>
              <button
                onClick={() => setOrderType('EXIT')}
                className={`flex-1 py-3 rounded-lg font-bold transition-all ${
                  orderType === 'EXIT'
                    ? 'bg-loss text-dark-bg'
                    : 'bg-dark-bg text-dark-muted hover:bg-loss/20 hover:text-loss'
                }`}
              >
                EXIT
              </button>
            </div>
          </div>
          
          {/* Lots */}
          <div>
            <label className="text-sm text-dark-muted block mb-2">Lots</label>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setLots(Math.max(1, lots - 1))}
                className="p-3 rounded-lg bg-dark-bg text-dark-text hover:bg-dark-border transition-colors"
              >
                -
              </button>
              <input
                type="number"
                value={lots}
                onChange={(e) => setLots(Math.max(1, parseInt(e.target.value) || 1))}
                className="w-full py-3 px-4 rounded-lg bg-dark-bg border border-dark-border text-dark-text text-center font-bold"
                min={1}
              />
              <button
                onClick={() => setLots(lots + 1)}
                className="p-3 rounded-lg bg-dark-bg text-dark-text hover:bg-dark-border transition-colors"
              >
                +
              </button>
            </div>
          </div>
          
          {/* Selected Option */}
          <div>
            <label className="text-sm text-dark-muted block mb-2">Selected</label>
            <div className={`py-3 px-4 rounded-lg border font-bold text-center ${
              selectedOption === 'CE' 
                ? 'bg-profit/10 border-profit/30 text-profit' 
                : selectedOption === 'PE'
                  ? 'bg-loss/10 border-loss/30 text-loss'
                  : 'bg-dark-bg border-dark-border text-dark-muted'
            }`}>
              {selectedOption || 'Select Option'}
            </div>
          </div>
          
          {/* Place Order Button */}
          <div>
            <button
              onClick={placeOrder}
              disabled={!selectedOption || placingOrder || !isLiveMode || !canTrade || !manualTradingEnabled}
              className={`w-full py-3.5 rounded-lg font-bold transition-all flex items-center justify-center gap-2 ${
                orderType === 'BUY'
                  ? 'bg-gradient-to-r from-profit to-emerald-500 text-dark-bg hover:shadow-lg hover:shadow-profit/30'
                  : 'bg-gradient-to-r from-loss to-red-500 text-dark-bg hover:shadow-lg hover:shadow-loss/30'
              } disabled:opacity-50 disabled:cursor-not-allowed disabled:shadow-none`}
            >
              {placingOrder ? (
                <>
                  <RefreshCw className="w-5 h-5 animate-spin" />
                  Placing...
                </>
              ) : (
                <>
                  <Zap className="w-5 h-5" />
                  {orderType} {selectedOption || 'Option'}
                </>
              )}
            </button>
          </div>
        </div>
        
        {/* Quick Lots Buttons */}
        <div className="flex gap-2 mt-4">
          <span className="text-sm text-dark-muted">Quick:</span>
          {[1, 2, 3, 5, 10].map(n => (
            <button
              key={n}
              onClick={() => setLots(n)}
              className={`px-3 py-1 rounded-lg text-sm font-semibold transition-colors ${
                lots === n 
                  ? 'bg-primary text-white' 
                  : 'bg-dark-bg text-dark-muted hover:bg-dark-border'
              }`}
            >
              {n}L
            </button>
          ))}
        </div>
      </div>

      {/* Recent Orders */}
      <div className="p-6 rounded-2xl bg-dark-card border border-dark-border">
        <h3 className="text-lg font-bold text-dark-text mb-4 flex items-center gap-2">
          <Clock className="w-5 h-5 text-info" />
          Recent Orders
        </h3>
        
        {recentOrders.length === 0 ? (
          <div className="text-center py-8 text-dark-muted">
            <Info className="w-8 h-8 mx-auto mb-2 opacity-50" />
            <p>No orders placed today</p>
          </div>
        ) : (
          <div className="space-y-2">
            {recentOrders.map(order => {
              // Convert SELL to EXIT for display (we only do long trades)
              const displayAction = order.action === 'SELL' ? 'EXIT' : order.action
              const isEntry = order.action === 'BUY'
              
              return (
                <div 
                  key={order.id}
                  className={`p-3 rounded-lg flex items-center justify-between ${
                    order.status === 'SUCCESS' 
                      ? isEntry ? 'bg-profit/10 border border-profit/20' : 'bg-warning/10 border border-warning/20'
                      : 'bg-loss/10 border border-loss/20'
                  }`}
                >
                  <div className="flex items-center gap-3">
                    {order.status === 'SUCCESS' ? (
                      <CheckCircle className={`w-5 h-5 ${isEntry ? 'text-profit' : 'text-warning'}`} />
                    ) : (
                      <XCircle className="w-5 h-5 text-loss" />
                    )}
                    <div>
                      <p className="font-semibold text-dark-text flex items-center gap-2">
                        <span className={`px-2 py-0.5 rounded text-xs font-bold ${
                          isEntry ? 'bg-profit/20 text-profit' : 'bg-warning/20 text-warning'
                        }`}>
                          {displayAction}
                        </span>
                        {order.option}
                        {order.qty > 0 && (
                          <span className="text-dark-muted text-xs">
                            × {order.qty}
                          </span>
                        )}
                      </p>
                      <p className="text-xs text-dark-muted font-mono truncate max-w-[200px]">{order.symbol}</p>
                    </div>
                  </div>
                  <div className="text-right">
                    <p className={`font-bold ${isEntry ? 'text-profit' : 'text-warning'}`}>
                      ₹{order.price?.toFixed(2) || '0.00'}
                    </p>
                    <p className="text-xs text-dark-muted">{order.time}</p>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}

export default ManualTrade

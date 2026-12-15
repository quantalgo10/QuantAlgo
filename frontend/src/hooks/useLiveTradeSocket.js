import { useLiveTradeStore } from '../stores/liveTradeStore'

/**
 * 🚀 Live Trade Socket Hook (Simplified)
 * 
 * This hook provides access to live trade data from the global store.
 * All WebSocket events (order_update, position_update, signal_snapshot) are now
 * handled by the main useSocketIO.js hook, so this is just a convenience wrapper.
 * 
 * Returns:
 * - socketConnected: boolean - whether the main socket is connected
 * - latestSignal: object|null - the most recent executed signal for display
 */
export const useLiveTradeSocket = (enabled = true) => {
  const socketConnected = useLiveTradeStore((state) => state.socketConnected)
  const latestSignal = useLiveTradeStore((state) => state.signals[0] || null)

  return {
    socketConnected,
    latestSignal
  }
}

export default useLiveTradeSocket

import { Navigate } from 'react-router-dom'
import { useTradingModeStore } from '../../stores/tradingModeStore'

/**
 * 🛡️ Trading Mode Guard
 * Ensures the user can only access the page that matches the current Trading Mode.
 * 
 * If active mode is 'paper' and user visits '/live-trade', they are redirected to '/paper-trade'.
 * If active mode is 'live' and user visits '/paper-trade', they are redirected to '/live-trade'.
 * 
 * @param {object} props
 * @param {string} props.requiredMode - 'live' or 'paper'
 * @param {React.ReactNode} props.children
 */
const TradingModeGuard = ({ requiredMode, children }) => {
    const mode = useTradingModeStore(state => state.mode)
    const loading = useTradingModeStore(state => state.loading)

    if (loading) {
        // Show nothing or a skeleton while mode is confirming
        return null
    }

    // 1. If we require LIVE but mode is PAPER -> Redirect to Paper Trade
    if (requiredMode === 'live' && mode !== 'live') {
        return <Navigate to="/paper-trade" replace />
    }

    // 2. If we require PAPER but mode is LIVE -> Redirect to Live Trade
    if (requiredMode === 'paper' && mode !== 'paper') {
        return <Navigate to="/live-trade" replace />
    }

    return children
}

export default TradingModeGuard

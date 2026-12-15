import React from 'react'
import { formatCurrency } from '../../utils/formatters'

const StatBox = ({ label, children, className = '' }) => (
  <div className={`flex flex-col justify-center ${className}`}>
    <span className="text-xs text-dark-muted uppercase tracking-wider mb-1 font-medium">{label}</span>
    {children}
  </div>
)

const SessionSummary = ({
  pnl = 0,
  activity = { orders: 0, open: 0 },
  slot2, // Custom component/node for 2nd column
  slot3, // Custom component/node for 3rd column
}) => {
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-4 bg-dark-card/40 border border-dark-border/50 rounded-xl p-5 backdrop-blur-md shadow-sm">
      {/* Col 1: P&L (Standard) */}
      <StatBox label="Today's P&L">
        <div className={`text-3xl font-mono font-bold tracking-tight ${pnl >= 0 ? 'text-profit' : 'text-loss'}`}>
          {pnl >= 0 ? '+' : ''}{formatCurrency(Math.abs(pnl))}
        </div>
      </StatBox>

      {/* Col 2: Custom (Funds or Win/Loss) */}
      <div className="border-l border-dark-border/50 pl-6 flex flex-col justify-center">
        {slot2}
      </div>

      {/* Col 3: Custom (Risk or Balance) */}
      <div className="border-l border-dark-border/50 pl-6 flex flex-col justify-center">
        {slot3}
      </div>

      {/* Col 4: Activity (Standard) */}
      <StatBox label="Activity" className="border-l border-dark-border/50 pl-6">
        <div className="flex items-center gap-6">
          <div className="flex flex-col">
            <span className="text-xl font-bold text-white">{activity.orders}</span>
            <span className="text-[10px] text-dark-muted uppercase">Orders</span>
          </div>
          <div className="flex flex-col">
            <span className="text-xl font-bold text-warning">{activity.open}</span>
            <span className="text-[10px] text-dark-muted uppercase">Open</span>
          </div>
        </div>
      </StatBox>
    </div>
  )
}

export default SessionSummary

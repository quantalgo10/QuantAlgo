import React from 'react'

const VARIANTS = {
  success: 'bg-profit/10 text-profit border-profit/20 shadow-glow-profit',
  error: 'bg-loss/10 text-loss border-loss/20 shadow-glow-loss',
  warning: 'bg-warning/10 text-warning border-warning/20',
  info: 'bg-info/10 text-info border-info/20',
  default: 'bg-dark-surface text-dark-muted border-dark-border'
}

export const Badge = ({ children, variant = 'default', className = '' }) => {
  const variantClass = VARIANTS[variant] || VARIANTS.default
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${variantClass} ${className}`}>
      {children}
    </span>
  )
}

export default Badge

import React from 'react'

export const Card = ({ children, className = '' }) => {
  return (
    <div className={`bg-dark-card backdrop-blur-xl border border-dark-border shadow-glass rounded-2xl ${className}`}>
      {children}
    </div>
  )
}

export default Card

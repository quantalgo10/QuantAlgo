import React, { forwardRef } from 'react'
import { MoreVertical, Maximize2, X } from 'lucide-react'

const WidgetCard = forwardRef(({
    style,
    className,
    onMouseDown,
    onMouseUp,
    onTouchEnd,
    children,
    title,
    icon: Icon,
    onRemove,
    ...props
}, ref) => {
    return (
        <div
            ref={ref}
            style={style}
            className={`glass-panel border border-dark-border/50 bg-dark-card/50 backdrop-blur-md flex flex-col overflow-hidden shadow-xl ${className}`}
            onMouseDown={onMouseDown}
            onMouseUp={onMouseUp}
            onTouchEnd={onTouchEnd}
            {...props}
        >
            {/* Widget Header */}
            <div className="flex items-center justify-between p-2 border-b border-dark-border/30 bg-dark-surface/20 drag-handle cursor-move group select-none">
                <div className="flex items-center gap-2 text-dark-text group-hover:text-white transition-colors">
                    {Icon && <Icon size={16} className="text-primary" />}
                    <span className="text-xs font-bold uppercase tracking-wider">{title}</span>
                </div>

                <div className="flex items-center gap-2 opacity-0 group-hover:opacity-100 transition-opacity">
                    {onRemove && (
                        <button
                            onClick={(e) => {
                                e.preventDefault()
                                e.stopPropagation() // Prevent drag start
                                onRemove()
                            }}
                            className="p-1 hover:bg-loss/20 hover:text-loss rounded text-dark-muted transition-colors"
                        >
                            <X size={14} />
                        </button>
                    )}
                    <MoreVertical size={14} className="text-dark-muted" />
                </div>
            </div>

            {/* Widget Content */}
            <div className="flex-1 overflow-auto min-h-0 relative">
                {children}
            </div>
        </div>
    )
})

export default WidgetCard

import { useEffect } from 'react'
import { toast } from 'react-hot-toast'

export const useHotkeys = (handlers = {}) => {
    useEffect(() => {
        const handleKeyDown = (event) => {
            // Ignore if user is typing in an input
            if (['INPUT', 'TEXTAREA'].includes(event.target.tagName)) {
                return
            }

            // Shift + B = Buy
            if (event.shiftKey && event.key.toLowerCase() === 'b') {
                event.preventDefault()
                if (handlers.onBuy) {
                    handlers.onBuy()
                } else {
                    toast('Buy Shortcut Triggered', { icon: '🔵' })
                }
            }

            // Shift + S = Sell
            if (event.shiftKey && event.key.toLowerCase() === 's') {
                event.preventDefault()
                if (handlers.onSell) {
                    handlers.onSell()
                } else {
                    toast('Sell Shortcut Triggered', { icon: '🔴' })
                }
            }

            // Shift + Space = Panic / Cancel All
            if (event.shiftKey && event.code === 'Space') {
                event.preventDefault()
                if (handlers.onPanic) {
                    handlers.onPanic()
                } else {
                    toast.error('PANIC MODE: Shortcuts active')
                }
            }
        }

        window.addEventListener('keydown', handleKeyDown)
        return () => window.removeEventListener('keydown', handleKeyDown)
    }, [handlers])
}

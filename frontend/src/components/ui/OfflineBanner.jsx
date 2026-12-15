import { AlertTriangle } from 'lucide-react'

const OfflineBanner = () => {
    return (
        <div className="fixed top-0 left-0 right-0 bg-loss/90 backdrop-blur-sm text-white text-center py-3 px-4 z-50 border-b border-loss shadow-lg">
            <div className="flex items-center justify-center gap-2">
                <AlertTriangle className="w-5 h-5" />
                <span className="font-semibold">No Internet Connection</span>
                <span className="hidden sm:inline text-sm opacity-90">
                    - Market data may be stale
                </span>
            </div>
        </div>
    )
}

export default OfflineBanner

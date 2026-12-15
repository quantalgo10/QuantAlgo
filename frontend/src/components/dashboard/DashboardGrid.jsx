import React, { useState, useEffect, useCallback, useRef } from 'react'
import MarketOverviewWidget from './widgets/MarketOverviewWidget'
import ChartWidget from './widgets/ChartWidget'

const MIN_SIDEBAR_WIDTH = 250
const MAX_SIDEBAR_WIDTH = 600
const DEFAULT_SIDEBAR_WIDTH = 320

const DashboardGrid = ({
    activeTab, setActiveTab,
    chartInterval, setChartInterval,
    isConnected, current,
    tradingStats,
    audioEnabled, toggleAudio,
    activeData, activeSymbol,
    ohlcSource,
    contractInfo, strategyStatus, systemLogs
}) => {
    // Persistent sidebar width
    const [sidebarWidth, setSidebarWidth] = useState(() => {
        const saved = localStorage.getItem('dashboard_sidebar_width')
        return saved ? parseInt(saved) : DEFAULT_SIDEBAR_WIDTH
    })

    const [isResizing, setIsResizing] = useState(false)
    const [isMobile, setIsMobile] = useState(window.innerWidth < 768)
    const sidebarRef = useRef(null)

    // Handle Window Resize for Mobile detection
    useEffect(() => {
        const handleResize = () => {
            setIsMobile(window.innerWidth < 768)
        }
        window.addEventListener('resize', handleResize)
        return () => window.removeEventListener('resize', handleResize)
    }, [])

    // Start Resizing
    const startResizing = useCallback((mouseDownEvent) => {
        setIsResizing(true)
    }, [])

    // Stop Resizing
    const stopResizing = useCallback(() => {
        setIsResizing(false)
        localStorage.setItem('dashboard_sidebar_width', sidebarWidth)
    }, [sidebarWidth])

    // Resize Logic
    const resize = useCallback((mouseMoveEvent) => {
        if (isResizing && !isMobile) {
            const newWidth = mouseMoveEvent.clientX
            if (newWidth >= MIN_SIDEBAR_WIDTH && newWidth <= MAX_SIDEBAR_WIDTH) {
                setSidebarWidth(newWidth)
            }
        }
    }, [isResizing, isMobile])

    useEffect(() => {
        if (isResizing) {
            window.addEventListener('mousemove', resize)
            window.addEventListener('mouseup', stopResizing)
        } else {
            window.removeEventListener('mousemove', resize)
            window.removeEventListener('mouseup', stopResizing)
        }
        return () => {
            window.removeEventListener('mousemove', resize)
            window.removeEventListener('mouseup', stopResizing)
        }
    }, [isResizing, resize, stopResizing])


    // Mobile View: Stacked
    if (isMobile) {
        return (
            <div className="flex flex-col h-full w-full max-w-full overflow-x-hidden overflow-y-auto bg-dark-bg p-2 gap-2">
                <div className="w-full max-w-full">
                    <ChartWidget
                        activeTab={activeTab}
                        setActiveTab={setActiveTab}
                        chartInterval={chartInterval}
                        setChartInterval={setChartInterval}
                        isConnected={isConnected}
                        current={current}
                        tradingStats={tradingStats}
                        audioEnabled={audioEnabled}
                        toggleAudio={toggleAudio}
                        activeData={activeData}
                        activeSymbol={activeSymbol}
                        ohlcSource={ohlcSource}
                        className="h-[500px]" // Fixed height for chart on mobile
                    />
                </div>
                <div className="w-full max-w-full pb-4">
                    <MarketOverviewWidget
                        contractInfo={contractInfo}
                        strategyStatus={strategyStatus}
                        systemLogs={systemLogs}
                        className="h-auto"
                    />
                </div>
            </div>
        )
    }

    // Desktop View: Resizable Split Pane
    return (
        <div className="flex h-full w-full bg-dark-bg p-2 overflow-hidden select-none">
            {/* Sidebar */}
            <div
                ref={sidebarRef}
                style={{ width: sidebarWidth }}
                className="flex-shrink-0 h-full flex flex-col"
            >
                <MarketOverviewWidget
                    contractInfo={contractInfo}
                    strategyStatus={strategyStatus}
                    systemLogs={systemLogs}
                    className="h-full w-full"
                />
            </div>

            {/* Resizer Handle */}
            <div
                className="w-1 cursor-col-resize hover:bg-primary/50 flex flex-col justify-center items-center group transition-colors mx-1"
                onMouseDown={startResizing}
            >
                {/* Visual Grip Indicator */}
                <div className="h-8 w-1 bg-dark-border group-hover:bg-primary rounded-full transition-colors" />
            </div>

            {/* Main Content (Chart) */}
            <div className="flex-1 min-w-0 h-full">
                <ChartWidget
                    activeTab={activeTab}
                    setActiveTab={setActiveTab}
                    chartInterval={chartInterval}
                    setChartInterval={setChartInterval}
                    isConnected={isConnected}
                    current={current}
                    tradingStats={tradingStats}
                    audioEnabled={audioEnabled}
                    toggleAudio={toggleAudio}
                    activeData={activeData}
                    activeSymbol={activeSymbol}
                    ohlcSource={ohlcSource}
                    className="h-full w-full"
                />
            </div>
        </div>
    )
}

export default DashboardGrid

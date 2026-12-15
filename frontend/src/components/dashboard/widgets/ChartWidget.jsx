import React, { useRef, useEffect, useState } from 'react'
import { Wifi, WifiOff, Volume2, VolumeX, Flame, Snowflake, BarChart2, Layers, Check } from 'lucide-react'
import CandlestickChart from '../../charts/CandlestickChart'
import WidgetCard from '../WidgetCard'
import { useSignalStore } from '../../../stores/signalStore'

const asPrice = (value) => {
    if (typeof value === 'number' && Number.isFinite(value)) return value
    if (value && typeof value === 'object') {
        const n = Number(value.price ?? value.ltp ?? value.underlying)
        if (Number.isFinite(n)) return n
    }
    return null
}

const ChartWidget = ({
    activeTab,
    setActiveTab,
    chartInterval,
    setChartInterval,
    isConnected,
    current,
    tradingStats,
    audioEnabled,
    toggleAudio,
    activeData,
    activeSymbol,
    chartHeight,
    ohlcSource,
    ...props
}) => {
    const containerRef = useRef(null)
    const [dimensions, setDimensions] = useState({ width: 0, height: 500 })
    const underlying = useSignalStore((s) => s.underlying)
    const ceLtp = useSignalStore((s) => s.ce?.ltp)
    const peLtp = useSignalStore((s) => s.pe?.ltp)
    const livePrice = activeTab === 'ce' ? asPrice(ceLtp) : activeTab === 'pe' ? asPrice(peLtp) : asPrice(underlying)
    const candleClose = Number(current?.close)
    const displayLtp = livePrice ?? (Number.isFinite(candleClose) ? candleClose : null)
    const [showIndicatorMenu, setShowIndicatorMenu] = useState(false)
    const [visibleIndicators, setVisibleIndicators] = useState({
        fastEma: true,
        slowEma: true,
        macd: true,
        vwap: true
    })

    const toggleIndicator = (key) => {
        setVisibleIndicators(prev => ({ ...prev, [key]: !prev[key] }))
    }

    useEffect(() => {
        if (!containerRef.current) return

        const resizeObserver = new ResizeObserver((entries) => {
            if (!entries || entries.length === 0) return
            const { width, height } = entries[0].contentRect
            setDimensions({ width, height })
        })

        resizeObserver.observe(containerRef.current)
        return () => resizeObserver.disconnect()
    }, [])

    return (
        <WidgetCard title="Live Chart" icon={BarChart2} {...props}>
            <div className="flex flex-col h-full bg-dark-bg relative">
                {/* Header with controls */}
                <div className="border-b border-dark-border p-2 z-20 bg-dark-card/30">
                    <div className="flex flex-col md:flex-row items-center justify-between gap-4">
                        {/* Left: Market Data */}
                        <div className="flex items-center justify-between w-full md:w-auto gap-4">
                            <div className="flex items-center gap-2 px-2 py-1 bg-dark-surface/50 rounded border border-dark-border/50">
                                <div className={`w-1.5 h-1.5 rounded-full ${isConnected ? 'bg-profit animate-pulse' : 'bg-loss'}`}></div>
                                <span className="text-[10px] font-bold uppercase tracking-wider text-dark-muted">{isConnected ? 'LIVE' : 'OFF'}</span>
                            </div>
                            <div className="flex items-center gap-4 border-l border-dark-border/50 pl-4">
                                <div>
                                    <span className="text-[10px] text-dark-muted uppercase block leading-none mb-0.5">LTP</span>
                                    <span className="text-lg font-mono font-extrabold text-white tracking-tight">{displayLtp != null ? displayLtp.toFixed(2) : '--'}</span>
                                </div>
                                <div>
                                    <span className="text-[10px] text-dark-muted uppercase block leading-none mb-0.5">Vol</span>
                                    <span className="text-sm font-mono text-dark-text font-semibold">{current.volume?.toLocaleString() ?? '--'}</span>
                                </div>
                            </div>
                        </div>

                        {/* Center: Session Stats */}
                        <div className="flex items-center gap-6 px-4 py-1.5 bg-dark-surface/30 rounded-lg border border-dark-border/30">
                            <span className={`text-base font-mono font-extrabold tracking-tight ${tradingStats.total_pnl >= 0 ? 'text-profit' : 'text-loss'}`}>
                                {tradingStats.total_pnl >= 0 ? '+' : ''}₹{Math.abs(tradingStats.total_pnl).toFixed(0)}
                            </span>
                            <div className="w-px h-4 bg-dark-border/30"></div>
                            <div className="flex items-center gap-1 text-sm font-bold">
                                <span className="text-profit">{tradingStats.win_count}W</span>
                                <span className="text-dark-muted">/</span>
                                <span className="text-loss">{tradingStats.loss_count}L</span>
                            </div>
                        </div>

                        <div className="flex items-center justify-between w-full md:w-auto gap-3">
                            {/* Indicators Menu */}
                            <div className="relative">
                                <button
                                    onClick={() => setShowIndicatorMenu(!showIndicatorMenu)}
                                    className={`p-1.5 rounded-lg transition-all ${showIndicatorMenu ? 'bg-profit/10 text-profit' : 'bg-dark-surface text-dark-muted hover:text-white'}`}
                                    title="Indicators"
                                >
                                    <Layers size={16} />
                                </button>

                                {showIndicatorMenu && (
                                    <>
                                        <div className="fixed inset-0 z-40" onClick={() => setShowIndicatorMenu(false)}></div>
                                        <div className="absolute top-full right-0 mt-2 w-48 bg-[#1e222d] border border-dark-border rounded-lg shadow-xl z-50 py-1">
                                            <div className="px-3 py-2 text-[10px] font-bold text-dark-muted tracking-wider uppercase border-b border-dark-border/50 mb-1">
                                                Indicators
                                            </div>

                                            <div
                                                className="flex items-center gap-3 px-3 py-2 hover:bg-white/5 cursor-pointer transition-colors"
                                                onClick={() => toggleIndicator('fastEma')}
                                            >
                                                <div className={`w-4 h-4 rounded border flex items-center justify-center transition-colors ${visibleIndicators.fastEma ? 'bg-profit border-profit' : 'border-dark-muted'}`}>
                                                    {visibleIndicators.fastEma && <Check size={10} className="text-black stroke-[4]" />}
                                                </div>
                                                <span className="text-sm font-medium text-gray-200">Fast EMA (5)</span>
                                            </div>

                                            <div
                                                className="flex items-center gap-3 px-3 py-2 hover:bg-white/5 cursor-pointer transition-colors"
                                                onClick={() => toggleIndicator('slowEma')}
                                            >
                                                <div className={`w-4 h-4 rounded border flex items-center justify-center transition-colors ${visibleIndicators.slowEma ? 'bg-profit border-profit' : 'border-dark-muted'}`}>
                                                    {visibleIndicators.slowEma && <Check size={10} className="text-black stroke-[4]" />}
                                                </div>
                                                <span className="text-sm font-medium text-gray-200">Slow EMA (21)</span>
                                            </div>

                                            <div
                                                className="flex items-center gap-3 px-3 py-2 hover:bg-white/5 cursor-pointer transition-colors"
                                                onClick={() => toggleIndicator('macd')}
                                            >
                                                <div className={`w-4 h-4 rounded border flex items-center justify-center transition-colors ${visibleIndicators.macd ? 'bg-profit border-profit' : 'border-dark-muted'}`}>
                                                    {visibleIndicators.macd && <Check size={10} className="text-black stroke-[4]" />}
                                                </div>
                                                <span className="text-sm font-medium text-gray-200">MACD</span>
                                            </div>

                                            <div
                                                className="flex items-center gap-3 px-3 py-2 hover:bg-white/5 cursor-pointer transition-colors"
                                                onClick={() => toggleIndicator('vwap')}
                                            >
                                                <div className={`w-4 h-4 rounded border flex items-center justify-center transition-colors ${visibleIndicators.vwap ? 'bg-profit border-profit' : 'border-dark-muted'}`}>
                                                    {visibleIndicators.vwap && <Check size={10} className="text-black stroke-[4]" />}
                                                </div>
                                                <span className="text-sm font-medium text-gray-200">VWAP</span>
                                            </div>
                                        </div>
                                    </>
                                )}
                            </div>
                            <button
                                onClick={toggleAudio}
                                className={`p-1.5 rounded-lg transition-all ${audioEnabled ? 'bg-profit/10 text-profit' : 'bg-dark-surface text-dark-muted hover:text-white'}`}
                            >
                                {audioEnabled ? <Volume2 size={16} /> : <VolumeX size={16} />}
                            </button>

                            <div className="flex items-center gap-2 bg-dark-surface/50 rounded-lg p-1 border border-dark-border/50">
                                <select
                                    value={chartInterval}
                                    onChange={(e) => setChartInterval(e.target.value)}
                                    className="bg-transparent text-xs text-white focus:outline-none cursor-pointer font-medium px-1 [&>option]:bg-dark-surface"
                                >
                                    <option value="1s">1s</option>
                                    <option value="5s">5s</option>
                                    <option value="10s">10s</option>
                                    <option value="30s">30s</option>
                                    <option value="1min">1m</option>
                                    <option value="3min">3m</option>
                                    <option value="5min">5m</option>
                                    <option value="15min">15m</option>
                                    <option value="30min">30m</option>
                                    <option value="1hour">1h</option>
                                </select>
                            </div>
                        </div>
                    </div>
                </div>

                {/* Tabs */}
                <div className="flex border-b border-dark-border bg-dark-surface/30">
                    <button onClick={() => setActiveTab('fut')} className={`flex-1 py-2 text-xs font-bold ${activeTab === 'fut' ? 'text-warning border-b-2 border-warning' : 'text-dark-muted'}`}>FUTURES</button>
                    <button onClick={() => setActiveTab('ce')} className={`flex-1 py-2 text-xs font-bold ${activeTab === 'ce' ? 'text-profit border-b-2 border-profit' : 'text-dark-muted'}`}>CALL</button>
                    <button onClick={() => setActiveTab('pe')} className={`flex-1 py-2 text-xs font-bold ${activeTab === 'pe' ? 'text-loss border-b-2 border-loss' : 'text-dark-muted'}`}>PUT</button>
                </div>

                {/* Chart Container */}
                <div className="flex-1 min-h-0 overflow-hidden relative" ref={containerRef}>
                    <CandlestickChart
                        key={activeTab}
                        data={activeData}
                        height={Math.max(Math.floor(dimensions.height), 320)}
                        symbol={activeSymbol}
                        activeTab={activeTab}
                        interval={chartInterval}
                        autoSize={true}
                        visibleIndicators={visibleIndicators}
                    />
                </div>
            </div>
        </WidgetCard>
    )
}

export default ChartWidget

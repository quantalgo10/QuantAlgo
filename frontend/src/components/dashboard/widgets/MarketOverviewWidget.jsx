import React from 'react'
import { LayoutDashboard, TrendingUp, Activity, BarChart3, AlertTriangle, CheckCircle, Info } from 'lucide-react'
import WidgetCard from '../WidgetCard'

const MarketOverviewWidget = ({ contractInfo = {}, strategyStatus = {}, systemLogs = [], ...props }) => {
    const ceIndicators = strategyStatus.ce?.indicators || strategyStatus.ce_indicators || {}
    const peIndicators = strategyStatus.pe?.indicators || strategyStatus.pe_indicators || {}

    return (
        <WidgetCard title="Market Overview" icon={LayoutDashboard} {...props}>
            <div className="flex flex-col h-full bg-dark-bg/50">
                {/* Futures Contract */}
                <div className="p-3 border-b border-dark-border/30 hover:bg-white/5 transition-colors">
                    <div className="flex items-center gap-2 mb-2">
                        <div className="p-1 rounded bg-warning/10 border border-warning/20">
                            <TrendingUp size={12} className="text-warning" />
                        </div>
                        <span className="text-[10px] font-bold text-white tracking-wide">FUTURES</span>
                    </div>
                    <div className="space-y-1 text-[10px] pl-1">
                        <div className="flex justify-between items-center"><span className="text-dark-muted">Symbol</span> <span className="text-white font-mono bg-dark-surface/50 px-1 py-0.5 rounded border border-dark-border/30 font-semibold">{contractInfo.fut?.symbol || '--'}</span></div>
                        <div className="flex justify-between items-center"><span className="text-dark-muted">Expiry</span> <span className="text-dark-text font-medium">{contractInfo.fut?.expiry || '--'}</span></div>
                    </div>
                </div>

                {/* CE Contract */}
                <div className="p-3 border-b border-dark-border/30 hover:bg-white/5 transition-colors">
                    <div className="flex items-center gap-2 mb-2">
                        <div className="p-1 rounded bg-profit/10 border border-profit/20">
                            <Activity size={12} className="text-profit" />
                        </div>
                        <span className="text-[10px] font-bold text-white tracking-wide">CALL (CE)</span>
                    </div>
                    <div className="space-y-1 text-[10px] pl-1">
                        <div className="flex justify-between"><span className="text-dark-muted">Symbol</span> <span className="text-white font-mono bg-dark-surface/50 px-1 py-0.5 rounded border border-dark-border/30 text-[9px]">{contractInfo.ce?.symbol || '--'}</span></div>
                        <div className="flex justify-between"><span className="text-dark-muted">Strike</span> <span className="text-profit font-bold">{contractInfo.ce?.strike || '--'}</span></div>
                        <div className="flex justify-between"><span className="text-dark-muted">Expiry</span> <span className="text-dark-text">{contractInfo.ce?.expiry || '--'}</span></div>
                    </div>
                </div>

                {/* CE Strategy Indicators - Full Table */}
                <div className="p-3 border-b border-dark-border/30 bg-dark-surface/10">
                    <div className="flex items-center gap-2 mb-2">
                        <BarChart3 size={12} className="text-profit" />
                        <span className="text-[10px] font-semibold text-profit">CE Strategy</span>
                    </div>
                    <div className="space-y-1 text-[10px]">
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">Fast EMA</span>
                            <span className="font-mono text-cyan-400">{ceIndicators.fast_ema?.toFixed(2) || '--'}</span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">Slow EMA</span>
                            <span className="font-mono text-yellow-400">{ceIndicators.slow_ema?.toFixed(2) || '--'}</span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">RSI</span>
                            <span className={`font-mono font-bold ${ceIndicators.rsi > 70 ? 'text-loss' : ceIndicators.rsi < 30 ? 'text-profit' : 'text-white'}`}>
                                {ceIndicators.rsi?.toFixed(1) || '--'}
                            </span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">MACD</span>
                            <span className={`font-mono ${ceIndicators.macd > 0 ? 'text-profit' : 'text-loss'}`}>
                                {ceIndicators.macd?.toFixed(4) || '--'}
                            </span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">VWAP</span>
                            <span className="font-mono text-purple-400">{ceIndicators.vwap?.toFixed(2) || '--'}</span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">ATR</span>
                            <span className="font-mono text-orange-400">{ceIndicators.atr?.toFixed(2) || '--'}</span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">Regime</span>
                            <span className={`font-mono text-[9px] px-1.5 py-0.5 rounded ${
                                ceIndicators.market_regime === 'VOLATILE' ? 'bg-loss/20 text-loss' :
                                ceIndicators.market_regime === 'TRENDING' ? 'bg-profit/20 text-profit' :
                                'bg-warning/20 text-warning'
                            }`}>
                                {ceIndicators.market_regime || 'UNKNOWN'}
                            </span>
                        </div>
                    </div>
                </div>

                {/* PE Contract */}
                <div className="p-3 border-b border-dark-border/30 hover:bg-white/5 transition-colors">
                    <div className="flex items-center gap-2 mb-2">
                        <div className="p-1 rounded bg-loss/10 border border-loss/20">
                            <Activity size={12} className="text-loss" />
                        </div>
                        <span className="text-[10px] font-bold text-white tracking-wide">PUT (PE)</span>
                    </div>
                    <div className="space-y-1 text-[10px] pl-1">
                        <div className="flex justify-between"><span className="text-dark-muted">Symbol</span> <span className="text-white font-mono bg-dark-surface/50 px-1 py-0.5 rounded border border-dark-border/30 text-[9px]">{contractInfo.pe?.symbol || '--'}</span></div>
                        <div className="flex justify-between"><span className="text-dark-muted">Strike</span> <span className="text-loss font-bold">{contractInfo.pe?.strike || '--'}</span></div>
                        <div className="flex justify-between"><span className="text-dark-muted">Expiry</span> <span className="text-dark-text">{contractInfo.pe?.expiry || '--'}</span></div>
                    </div>
                </div>

                {/* PE Strategy Indicators - Full Table */}
                <div className="p-3 border-b border-dark-border/30 bg-dark-surface/10">
                    <div className="flex items-center gap-2 mb-2">
                        <BarChart3 size={12} className="text-loss" />
                        <span className="text-[10px] font-semibold text-loss">PE Strategy</span>
                    </div>
                    <div className="space-y-1 text-[10px]">
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">Fast EMA</span>
                            <span className="font-mono text-cyan-400">{peIndicators.fast_ema?.toFixed(2) || '--'}</span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">Slow EMA</span>
                            <span className="font-mono text-yellow-400">{peIndicators.slow_ema?.toFixed(2) || '--'}</span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">RSI</span>
                            <span className={`font-mono font-bold ${peIndicators.rsi > 70 ? 'text-loss' : peIndicators.rsi < 30 ? 'text-profit' : 'text-white'}`}>
                                {peIndicators.rsi?.toFixed(1) || '--'}
                            </span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">MACD</span>
                            <span className={`font-mono ${peIndicators.macd > 0 ? 'text-profit' : 'text-loss'}`}>
                                {peIndicators.macd?.toFixed(4) || '--'}
                            </span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">VWAP</span>
                            <span className="font-mono text-purple-400">{peIndicators.vwap?.toFixed(2) || '--'}</span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">ATR</span>
                            <span className="font-mono text-orange-400">{peIndicators.atr?.toFixed(2) || '--'}</span>
                        </div>
                        <div className="flex justify-between items-center">
                            <span className="text-dark-muted">Regime</span>
                            <span className={`font-mono text-[9px] px-1.5 py-0.5 rounded ${
                                peIndicators.market_regime === 'VOLATILE' ? 'bg-loss/20 text-loss' :
                                peIndicators.market_regime === 'TRENDING' ? 'bg-profit/20 text-profit' :
                                'bg-warning/20 text-warning'
                            }`}>
                                {peIndicators.market_regime || 'UNKNOWN'}
                            </span>
                        </div>
                    </div>
                </div>

                {/* System Logs */}
                <div className="p-3 flex-1 overflow-y-auto min-h-[100px]">
                    <div className="flex items-center gap-2 mb-2">
                        <AlertTriangle size={12} className="text-warning" />
                        <span className="text-[10px] font-semibold text-warning">Logs</span>
                    </div>
                    <div className="space-y-1.5">
                        {systemLogs.length === 0 ? (
                            <div className="text-[10px] text-dark-muted italic text-center py-2">No anomalies</div>
                        ) : (
                            systemLogs.map((log) => (
                                <div key={log.id} className="bg-dark-surface/40 p-1.5 rounded border border-dark-border/30 flex gap-1.5 items-start">
                                    {log.type === 'error' ? <AlertTriangle size={10} className="text-loss mt-0.5 shrink-0" /> :
                                        log.type === 'warning' ? <AlertTriangle size={10} className="text-warning mt-0.5 shrink-0" /> :
                                            <Info size={10} className="text-info mt-0.5 shrink-0" />}
                                    <div className="overflow-hidden min-w-0">
                                        <div className="text-[9px] font-medium text-white truncate">{log.message}</div>
                                        <div className="text-[8px] text-dark-muted/50">{log.timestamp.toLocaleTimeString()}</div>
                                    </div>
                                </div>
                            ))
                        )}
                    </div>
                </div>
            </div>
        </WidgetCard>
    )
}

export default MarketOverviewWidget

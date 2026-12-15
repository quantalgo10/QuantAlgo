import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { buildApiUrl } from '../utils/env'
import CandlestickChart from '../components/charts/CandlestickChart'

const ChartPopout = () => {
  const [searchParams] = useSearchParams()
  const [ohlcData, setOhlcData] = useState([])
  const [contractInfo, setContractInfo] = useState({})
  
  const tab = searchParams.get('tab') || 'fut'
  const interval = searchParams.get('interval') || '1s'

  // Fetch contract info
  useEffect(() => {
    const fetchInfo = async () => {
      try {
        const response = await fetch(buildApiUrl('/api/info'))
        const data = await response.json()
        setContractInfo({
          fut: data.fut || data.futures || {},
          ce: data.ce || {},
          pe: data.pe || {},
        })
      } catch (error) {
        console.error('Failed to fetch info:', error)
      }
    }
    fetchInfo()
  }, [])

  // Fetch OHLC data
  useEffect(() => {
    const fetchOHLC = async () => {
      try {
        const response = await fetch(buildApiUrl(`/api/ohlc?interval=${interval}&limit=500&t=${Date.now()}`))
        const data = await response.json()
        if (data.error) {
          console.error('OHLC API error:', data.error)
          return
        }
        setOhlcData(data[tab] || [])
      } catch (error) {
        console.error('Failed to fetch OHLC:', error)
      }
    }
    
    fetchOHLC()
    const updateInterval = interval === '1s' ? 1000 : interval === '5s' ? 5000 : 5000
    const timer = setInterval(fetchOHLC, updateInterval)
    return () => clearInterval(timer)
  }, [tab, interval])

  const symbol = tab === 'fut'
    ? contractInfo.fut?.symbol || 'CRUDEOIL-FUT'
    : tab === 'ce'
      ? contractInfo.ce?.symbol || 'CRUDEOIL-CE'
      : contractInfo.pe?.symbol || 'CRUDEOIL-PE'

  const tabLabel = tab === 'fut' ? 'Futures' : tab === 'ce' ? 'CE' : 'PE'

  return (
    <div className="min-h-screen bg-dark-bg p-4">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <h1 className="text-xl font-bold text-dark-text">{symbol}</h1>
          <span className={`px-2 py-1 rounded text-xs font-semibold ${
            tab === 'fut' ? 'bg-warning/20 text-warning' :
            tab === 'ce' ? 'bg-profit/20 text-profit' :
            'bg-loss/20 text-loss'
          }`}>
            {tabLabel}
          </span>
          <span className="text-xs text-dark-muted">Interval: {interval}</span>
          <span className="text-xs text-dark-muted">{ohlcData.length} candles</span>
        </div>
        <div className="flex items-center gap-2">
          <div className="w-2 h-2 bg-profit rounded-full animate-pulse" />
          <span className="text-xs text-dark-muted">Live</span>
        </div>
      </div>
      
      <CandlestickChart
        data={ohlcData}
        height={window.innerHeight - 100}
        symbol={symbol}
        isPopout={true}
      />
    </div>
  )
}

export default ChartPopout

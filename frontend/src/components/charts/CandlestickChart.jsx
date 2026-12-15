import { useEffect, useMemo, useRef, useState } from 'react'
import { createChart } from 'lightweight-charts'
import { computeSessionVWAP, istDayKey } from '../../utils/indicators'

const IST_TZ = 'Asia/Kolkata'

const istFormatter = Intl.DateTimeFormat('en-IN', {
  timeZone: IST_TZ,
  hour12: false,
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
})

const PANEL_GAP = 8
const PRICE_SCALE_WIDTH = 72

const istFormatterNoSeconds = Intl.DateTimeFormat('en-IN', {
  timeZone: IST_TZ,
  hour12: false,
  hour: '2-digit',
  minute: '2-digit',
})

// Crosshair label (library default is UTC — must force IST or axis≠cursor)
const istCrosshairFormatter = Intl.DateTimeFormat('en-GB', {
  timeZone: IST_TZ,
  day: '2-digit',
  month: 'short',
  year: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})

const istCrosshairFormatterWithSeconds = Intl.DateTimeFormat('en-GB', {
  timeZone: IST_TZ,
  day: '2-digit',
  month: 'short',
  year: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})

const toUnixSeconds = (time) => {
  if (!time && time !== 0) {
    return Math.floor(Date.now() / 1000)
  }

  if (typeof time === 'string') {
    // Naive ISO (no Z/offset) from UTC containers was parsed as browser-local — treat as UTC
    const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(time.trim())
    const normalized = hasZone ? time : `${time.trim().replace(' ', 'T')}Z`
    const parsed = new Date(normalized).getTime()
    return Math.floor(parsed / 1000)
  }

  if (typeof time === 'number') {
    // If already in milliseconds, convert to seconds
    // If already in seconds (< year 2100 in seconds), use as-is
    if (time > 10000000000) {
      return Math.floor(time / 1000)
    }
    return Math.floor(time)
  }

  return Math.floor(Date.now() / 1000)
}

const isFiniteNumber = (value) => typeof value === 'number' && Number.isFinite(value)

const calculateEMA = (values, period) => {
  if (!Array.isArray(values) || !values.length || !period) {
    return []
  }

  const ema = new Array(values.length).fill(null)
  const multiplier = 2 / (period + 1)
  let prevEma = null

  for (let i = 0; i < values.length; i += 1) {
    const price = values[i]
    if (!isFiniteNumber(price)) continue

    if (i < period - 1) {
      continue
    }

    if (prevEma === null) {
      let sum = 0
      let valid = true
      for (let j = i - period + 1; j <= i; j += 1) {
        const val = values[j]
        if (!isFiniteNumber(val)) {
          valid = false
          break
        }
        sum += val
      }
      if (!valid) continue
      prevEma = sum / period
      ema[i] = prevEma
      continue
    }

    prevEma = (price - prevEma) * multiplier + prevEma
    ema[i] = prevEma
  }

  return ema
}

const calculateMACD = (values, fast = 12, slow = 26, signal = 9) => {
  const fastEma = calculateEMA(values, fast)
  const slowEma = calculateEMA(values, slow)
  const macdLine = values.map((_, idx) => {
    if (fastEma[idx] == null || slowEma[idx] == null) return null
    return fastEma[idx] - slowEma[idx]
  })
  const signalLine = calculateEMA(macdLine, signal)
  const histogram = macdLine.map((value, idx) => {
    if (value == null || signalLine[idx] == null) return null
    return value - signalLine[idx]
  })

  return { fastEma, slowEma, macdLine, signalLine, histogram }
}

const CandlestickChart = ({
  data = [],
  height = 400,
  symbol = '',
  isPopout = false,
  activeTab = 'fut',
  interval = '1s',
  visibleIndicators = { fastEma: true, slowEma: true, macd: true, vwap: true }
}) => {
  const chartContainerRef = useRef(null)
  const macdContainerRef = useRef(null)
  const chartRef = useRef(null)
  const macdChartRef = useRef(null)
  const toolTipRef = useRef(null)
  const candleSeriesRef = useRef(null)
  const volumeSeriesRef = useRef(null)
  const fastEmaSeriesRef = useRef(null)
  const slowEmaSeriesRef = useRef(null)
  const vwapSeriesRef = useRef(null)
  const macdLineSeriesRef = useRef(null)
  const macdSignalSeriesRef = useRef(null)
  const macdHistogramSeriesRef = useRef(null)
  const closeByTimeRef = useRef(new Map())
  const macdValueByTimeRef = useRef(new Map())
  const [isReady, setIsReady] = useState(false)
  const [macdReady, setMacdReady] = useState(false)
  const hasInitialFit = useRef(false) // Track if initial fit was done
  const attachMacdChartRef = useRef(null)

  // 🚀 MEMOIZED: Pre-process candle and volume data - only recalculates when data changes
  const { candleData, volumeData, closePrices } = useMemo(() => {
    if (!Array.isArray(data) || !data.length) {
      return { candleData: [], volumeData: [], closePrices: [] }
    }

    // lightweight-charts throws on unsorted or duplicate times, which freezes the chart
    const byTime = new Map()
    for (const d of data) {
      byTime.set(toUnixSeconds(d.ts ?? d.time ?? d.timestamp), d)
    }
    const rows = [...byTime.entries()]
      .sort((a, b) => a[0] - b[0])
      .filter(([, d]) => {
        const open = parseFloat(d.open)
        const high = parseFloat(d.high)
        const low = parseFloat(d.low)
        const close = parseFloat(d.close)
        // Drop zero/negative prices — instrument-switch leftovers paint a spike to ~0
        return (
          [open, high, low, close].every(isFiniteNumber) &&
          open > 0 &&
          high > 0 &&
          low > 0 &&
          close > 0
        )
      })

    // Options: drop yesterday IST bars — overnight premium gaps look like a vertical cliff.
    // Index/FUT keep multi-day history (prices are continuous).
    const isOptionChart = /CE$|PE$/i.test(String(symbol || ''))
    if (isOptionChart && rows.length > 2) {
      const lastDay = istDayKey(rows[rows.length - 1][0])
      const sameDay = rows.filter(([t]) => istDayKey(t) === lastDay)
      if (sameDay.length >= 5) {
        rows.length = 0
        rows.push(...sameDay)
      }
    }

    // Drop ATM-roll contamination: option premiums from a prior strike (e.g. ₹80 → ₹38)
    // leave a vertical spike. Keep bars within 55% of the median of the last 30 closes.
    {
      const closes = rows.map(([, d]) => parseFloat(d.close)).filter((c) => c > 0)
      if (closes.length >= 12) {
        const tail = closes.slice(-30).slice().sort((a, b) => a - b)
        const mid = tail[Math.floor(tail.length / 2)]
        if (mid > 0) {
          const lo = mid * 0.45
          const hi = mid * 2.2
          const filtered = rows.filter(([, d]) => {
            const c = parseFloat(d.close)
            return c >= lo && c <= hi
          })
          // Only apply if we keep most of the series (avoid wiping real crashes)
          if (filtered.length >= Math.floor(rows.length * 0.6)) {
            rows.length = 0
            rows.push(...filtered)
          }
        }
      }
    }

    const optFloat = (v) => {
      const n = parseFloat(v)
      return isFiniteNumber(n) ? n : null
    }
    const candles = rows.map(([time, d]) => ({
      time,
      open: parseFloat(d.open),
      high: parseFloat(d.high),
      low: parseFloat(d.low),
      close: parseFloat(d.close),
      // Prefer server-side indicators when present (needed before client warm-up: EMA21/MACD)
      fast_ema: optFloat(d.fast_ema ?? d.fastEma),
      slow_ema: optFloat(d.slow_ema ?? d.slowEma),
      vwap: optFloat(d.vwap),
      macd: optFloat(d.macd),
      macd_signal: optFloat(d.macd_signal ?? d.macdSignal),
    }))

    // Volume from backend is cumulative. Convert to per-candle volume so bars
    // rise and fall like TradingView (current minus previous cumulative).
    const rawVolumes = []
    let lastCumVolume = null

    for (const [time, d] of rows) {
      const cum = Number(d.volume ?? 0)

      // Skip 0 or invalid cumulative volume to prevent destroying the delta chain
      // If we see 0 mid-day, it's likely a data glitch, not a session reset.
      if (cum <= 0) {
        rawVolumes.push({
          time,
          value: 0,
          color: parseFloat(d.close) >= parseFloat(d.open) ? 'rgba(38, 166, 154, 0.5)' : 'rgba(239, 83, 80, 0.5)',
        })
        continue
      }

      let barVolume = 0 // Default to 0 for the first valid data point to avoid "skyscraper" bars

      if (lastCumVolume !== null) {
        if (cum >= lastCumVolume) {
          barVolume = cum - lastCumVolume
        } else {
          // Genuine reset (new session) or data jump
          barVolume = cum
        }
      }

      lastCumVolume = cum

      rawVolumes.push({
        time,
        value: barVolume,
        // TradingView-style volume colors: green for up candles, red for down (70% opacity)
        color:
          parseFloat(d.close) >= parseFloat(d.open)
            ? 'rgba(38, 166, 154, 0.7)'
            : 'rgba(239, 83, 80, 0.7)',
      })
    }

    // Use raw volumes directly. Do NOT re-base volume (subtracting min) because 
    // volume charts are histograms that must start from 0 to show true scale.
    const volumes = rawVolumes

    const closes = candles.map((bar) => bar.close)

    return { candleData: candles, volumeData: volumes, closePrices: closes }
  }, [data])

  // 🚀 MEMOIZED: Session VWAP (resets at each IST day boundary) - recalculates only when candle/volume data changes
  const vwapValues = useMemo(
    () => computeSessionVWAP(candleData, volumeData),
    [candleData, volumeData]
  )

  // 🚀 MEMOIZED: Calculate EMAs - only recalculates when closePrices changes
  const { fastEmaValues, slowEmaValues } = useMemo(() => {
    if (!closePrices.length) {
      return { fastEmaValues: [], slowEmaValues: [] }
    }
    return {
      fastEmaValues: calculateEMA(closePrices, 5),
      slowEmaValues: calculateEMA(closePrices, 21),
    }
  }, [closePrices])

  // 🚀 MEMOIZED: Calculate MACD - only recalculates when closePrices changes
  const { macdLine, signalLine, histogram } = useMemo(() => {
    if (!closePrices.length) {
      return { macdLine: [], signalLine: [], histogram: [] }
    }
    return calculateMACD(closePrices)
  }, [closePrices])

  // 🚀 MEMOIZED: Pre-format series data for chart rendering
  const { fastEmaSeries, slowEmaSeries, vwapSeries, macdSeries, macdSignalSeries, histogramSeries } = useMemo(() => {
    if (!candleData.length) {
      return { fastEmaSeries: [], slowEmaSeries: [], vwapSeries: [], macdSeries: [], macdSignalSeries: [], histogramSeries: [] }
    }

    // Server fields win when present — except MACD: backend often emits 0.0 as a
    // warm-up placeholder (insufficient bars), which must not override client MACD.
    const pick = (serverVal, clientVal) => (isFiniteNumber(serverVal) ? serverVal : clientVal)
    const pickMacd = (serverVal, clientVal) => {
      if (isFiniteNumber(clientVal)) {
        if (!isFiniteNumber(serverVal) || serverVal === 0) return clientVal
      }
      return isFiniteNumber(serverVal) ? serverVal : clientVal
    }

    const fastSeries = candleData.map((bar, idx) => {
      const value = pick(bar.fast_ema, fastEmaValues[idx])
      if (!isFiniteNumber(value)) return null
      return { time: bar.time, value: Number(value.toFixed(4)) }
    }).filter(Boolean)

    const slowSeries = candleData.map((bar, idx) => {
      const value = pick(bar.slow_ema, slowEmaValues[idx])
      if (!isFiniteNumber(value)) return null
      return { time: bar.time, value: Number(value.toFixed(4)) }
    }).filter(Boolean)

    const vSeries = candleData.map((bar, idx) => {
      // Index/FUT often has volume=0 so session VWAP stays null — use server VWAP / close
      const value = pick(bar.vwap, vwapValues[idx] ?? bar.close)
      if (!isFiniteNumber(value)) return null
      return { time: bar.time, value: Number(value.toFixed(2)) }
    }).filter(Boolean)

    // MACD warm-up bars are emitted as whitespace ({ time } only) so the MACD
    // time scale has exactly the same bars as the price chart; the two panels
    // are synced by logical index, which drifts if MACD has fewer points.
    const macdLineSeries = candleData.map((bar, idx) => {
      const value = pickMacd(bar.macd, macdLine[idx])
      if (!isFiniteNumber(value)) return { time: bar.time }
      return { time: bar.time, value: Number(value.toFixed(4)) }
    })

    const signalSeries = candleData.map((bar, idx) => {
      const value = pickMacd(bar.macd_signal, signalLine[idx])
      if (!isFiniteNumber(value)) return { time: bar.time }
      return { time: bar.time, value: Number(value.toFixed(4)) }
    })

    const histSeries = candleData.map((bar, idx) => {
      const macdVal = pickMacd(bar.macd, macdLine[idx])
      const sigVal = pickMacd(bar.macd_signal, signalLine[idx])
      const value = isFiniteNumber(macdVal) && isFiniteNumber(sigVal)
        ? macdVal - sigVal
        : histogram[idx]
      if (!isFiniteNumber(value)) return { time: bar.time }
      const val = Number(value.toFixed(4))
      return {
        time: bar.time,
        value: val,
        color: val >= 0 ? 'rgba(16,185,129,0.55)' : 'rgba(239,68,68,0.55)',
      }
    })

    return {
      fastEmaSeries: fastSeries,
      slowEmaSeries: slowSeries,
      vwapSeries: vSeries,
      macdSeries: macdLineSeries,
      macdSignalSeries: signalSeries,
      histogramSeries: histSeries,
    }
  }, [candleData, fastEmaValues, slowEmaValues, vwapValues, macdLine, signalLine, histogram])

  // Open chart in new tab
  const openPopout = () => {
    const url = `/chart-popout?tab=${activeTab}&interval=${interval}`
    window.open(url, '_blank', 'noopener,noreferrer')
  }

  // Calculate heights based on MACD visibility
  const showMacd = visibleIndicators.macd
  const macdHeight = showMacd ? Math.min(Math.max(Math.round(height * 0.25), 100), 180) : 0
  const priceHeight = Math.max(height - (showMacd ? macdHeight + PANEL_GAP : 0), 200)
  const heightsRef = useRef({ priceHeight, macdHeight })
  heightsRef.current = { priceHeight, macdHeight }

  // Initialize main and MACD charts
  useEffect(() => {
    if (!chartContainerRef.current) return

    const { priceHeight: initialPriceHeight, macdHeight: initialMacdHeight } = heightsRef.current
    const showSeconds = /\ds$/.test(interval)
    const tickFormatter = showSeconds ? istFormatter : istFormatterNoSeconds
    const crosshairTimeFormatter = showSeconds ? istCrosshairFormatterWithSeconds : istCrosshairFormatter
    const formatChartTime = (time) => {
      const sec = typeof time === 'number' ? time : toUnixSeconds(time)
      return crosshairTimeFormatter.format(new Date(sec * 1000))
    }

    const priceChart = createChart(chartContainerRef.current, {
      width: chartContainerRef.current.clientWidth,
      height: initialPriceHeight,
      layout: {
        background: { color: '#0a0a0a' },
        textColor: '#a1a1aa',
      },
      localization: {
        locale: 'en-IN',
        timeFormatter: formatChartTime,
      },
      grid: {
        vertLines: { color: '#1a1a1a' },
        horzLines: { color: '#1a1a1a' },
      },
      crosshair: {
        mode: 1,
        vertLine: {
          color: '#3b82f6',
          width: 1,
          style: 3,
          labelBackgroundColor: '#3b82f6',
        },
        horzLine: {
          color: '#3b82f6',
          width: 1,
          style: 3,
          labelBackgroundColor: '#3b82f6',
        },
      },
      rightPriceScale: {
        borderColor: '#2a2a2a',
        minimumWidth: PRICE_SCALE_WIDTH,
        scaleMargins: {
          top: 0.05,
          bottom: 0.2,
        },
      },
      timeScale: {
        borderColor: '#2a2a2a',
        timeVisible: true,
        secondsVisible: showSeconds,
        tickMarkFormatter: (time) => tickFormatter.format(new Date(time * 1000)),
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: true,
      },
      handleScale: {
        axisPressedMouseMove: {
          time: true,
          price: true,
        },
        mouseWheel: true,
        pinch: true,
      },
    })

    const candleSeries = priceChart.addCandlestickSeries({
      upColor: '#10b981',
      downColor: '#ef4444',
      borderVisible: false,
      wickUpColor: '#10b981',
      wickDownColor: '#ef4444',
      priceFormat: {
        type: 'price',
        precision: 2,
        minMove: 0.01,
      },
    })

    const volumeSeries = priceChart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: 'volume',
    })

    // Configure volume price scale - TradingView style with proper auto-scaling
    priceChart.priceScale('volume').applyOptions({
      scaleMargins: {
        top: 0.85,  // Volume in bottom 15% of chart
        bottom: 0,
      },
      autoScale: true,  // CRITICAL: Auto-scale to show volume variation
      alignLabels: false,
      borderVisible: false,
      visible: false,  // Hide volume axis labels
    })

    const fastEmaSeries = priceChart.addLineSeries({
      color: '#38bdf8',
      lineWidth: 2,
      priceLineVisible: false,
      title: 'Fast EMA (5)',
      crosshairMarkerVisible: false,
      lastValueVisible: true,
      visible: visibleIndicators.fastEma !== false,
    })

    const slowEmaSeries = priceChart.addLineSeries({
      color: '#facc15',
      lineWidth: 2,
      priceLineVisible: false,
      title: 'Slow EMA (21)',
      crosshairMarkerVisible: false,
      lastValueVisible: true,
      visible: visibleIndicators.slowEma !== false,
    })

    const vwapSeries = priceChart.addLineSeries({
      color: '#9c27b0', // Purple
      lineWidth: 2,
      priceLineVisible: false,
      title: 'VWAP',
      crosshairMarkerVisible: false,
      lastValueVisible: true,
      visible: visibleIndicators.vwap !== false,
    })

    candleSeriesRef.current = candleSeries
    volumeSeriesRef.current = volumeSeries
    fastEmaSeriesRef.current = fastEmaSeries
    slowEmaSeriesRef.current = slowEmaSeries
    vwapSeriesRef.current = vwapSeries

    // ─── TOOLTIP LOGIC ───
    if (toolTipRef.current) {
      toolTipRef.current.style.display = 'none';
    }

    priceChart.subscribeCrosshairMove((param) => {
      const toolTip = toolTipRef.current;
      if (!toolTip) return;

      if (
        param.point === undefined ||
        !param.time ||
        param.point.x < 0 ||
        param.point.x > chartContainerRef.current.clientWidth ||
        param.point.y < 0 ||
        param.point.y > heightsRef.current.priceHeight
      ) {
        toolTip.style.display = 'none';
        return;
      }

      toolTip.style.display = 'block';

      // Get price data
      const data = param.seriesData.get(candleSeries);
      const vol = param.seriesData.get(volumeSeries);
      const fastVal = param.seriesData.get(fastEmaSeries);
      const slowVal = param.seriesData.get(slowEmaSeries);
      const vwapVal = param.seriesData.get(vwapSeries);

      if (!data) return;

      const open = data.open !== undefined ? data.open : data.value;
      const high = data.high;
      const low = data.low;
      const close = data.close;
      const volume = vol ? vol.value : 0;

      // Color logic
      const isUp = close >= open;
      const colorClass = isUp ? 'text-profit' : 'text-loss';

      // Format time
      const dateStr = istFormatter.format(new Date(param.time * 1000));

      // 🔒 SECURITY: Use textContent instead of innerHTML to prevent XSS
      toolTip.textContent = ''; // Clear existing content

      const dateDiv = document.createElement('div');
      dateDiv.className = 'text-[10px] uppercase tracking-wide text-dark-muted mb-1';
      dateDiv.textContent = dateStr;
      toolTip.appendChild(dateDiv);

      const gridDiv = document.createElement('div');
      gridDiv.className = 'grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs';

      const addRow = (label, value, extraClass = '') => {
        const labelSpan = document.createElement('span');
        labelSpan.className = 'text-dark-muted';
        labelSpan.textContent = label;
        gridDiv.appendChild(labelSpan);

        const valueSpan = document.createElement('span');
        valueSpan.className = `font-mono text-white text-right ${extraClass}`.trim();
        valueSpan.textContent = value;
        gridDiv.appendChild(valueSpan);
      };

      addRow('Open', open.toFixed(2));
      addRow('High', high?.toFixed(2) || '--');
      addRow('Low', low?.toFixed(2) || '--');
      addRow('Close', close.toFixed(2), `font-bold ${colorClass}`);
      addRow('Vol', Math.round(volume).toLocaleString());

      toolTip.appendChild(gridDiv);

      // Indicator Values
      if (fastVal || slowVal || vwapVal) {
        const indDiv = document.createElement('div');
        indDiv.className = 'mt-2 pt-2 border-t border-dark-border/50 grid grid-cols-2 gap-x-4 gap-y-0.5 text-[10px]';

        const addInd = (label, value, color) => {
          const labelSpan = document.createElement('span');
          labelSpan.style.color = color;
          labelSpan.textContent = label;
          indDiv.appendChild(labelSpan);

          const valueSpan = document.createElement('span');
          valueSpan.className = 'font-mono text-white text-right';
          valueSpan.textContent = value.toFixed(2);
          indDiv.appendChild(valueSpan);
        };

        if (fastVal) addInd('Fast EMA', fastVal.value, '#38bdf8');
        if (slowVal) addInd('Slow EMA', slowVal.value, '#facc15');
        if (vwapVal) addInd('VWAP', vwapVal.value, '#9c27b0');

        toolTip.appendChild(indDiv);
      }

      // Positioning with boundary checks
      const coordinate = candleSeries.priceToCoordinate(high ?? close);
      const shiftedX = param.point.x + 15;
      const shiftedY = (coordinate ?? param.point.y) - 60;

      // Keep tooltip inside chart
      const x = Math.min(Math.max(0, shiftedX), chartContainerRef.current.clientWidth - 120);
      const y = Math.max(10, shiftedY);

      toolTip.style.left = x + 'px';
      toolTip.style.top = y + 'px';
    });

    chartRef.current = priceChart
    candleSeriesRef.current = candleSeries
    volumeSeriesRef.current = volumeSeries
    fastEmaSeriesRef.current = fastEmaSeries
    slowEmaSeriesRef.current = slowEmaSeries

    // Apply initial visibility
    fastEmaSeries.applyOptions({ visible: visibleIndicators.fastEma })
    slowEmaSeries.applyOptions({ visible: visibleIndicators.slowEma })

    const sameRange = (a, b) =>
      a && b && Math.abs(a.from - b.from) < 1e-6 && Math.abs(a.to - b.to) < 1e-6

    const syncRange = (fromChart, toChart) => (range) => {
      if (!range || !fromChart || !toChart) return
      const target = toChart.timeScale()
      if (sameRange(target.getVisibleLogicalRange(), range)) return
      target.setVisibleLogicalRange(range)
    }

    // Mirror the crosshair across panels; only real mouse moves (sourceEvent)
    // propagate, otherwise the two charts would keep setting each other.
    const syncCrosshair = (toChart, getSeries, valueMap) => (param) => {
      if (!toChart || !param.sourceEvent) return
      const series = getSeries()
      if (!param.time || !series) {
        toChart.clearCrosshairPosition()
        return
      }
      const value = valueMap.current.get(param.time)
      if (value == null) {
        toChart.clearCrosshairPosition()
        return
      }
      toChart.setCrosshairPosition(value, param.time, series)
    }

    const syncHandlersRef = {
      fromMain: null,
      fromMacd: null,
      crosshairFromMain: null,
      crosshairFromMacd: null,
    }

    const attachMacdChart = (width) => {
      if (!macdContainerRef.current || macdChartRef.current) return macdChartRef.current
      const macdChart = createChart(macdContainerRef.current, {
        width: Math.max(width || chartContainerRef.current?.clientWidth || 0, 1),
        height: Math.max(heightsRef.current.macdHeight || initialMacdHeight, 80),
        layout: {
          background: { color: '#0a0a0a' },
          textColor: '#a1a1aa',
        },
        localization: {
          locale: 'en-IN',
          timeFormatter: formatChartTime,
        },
        grid: {
          vertLines: { color: '#1a1a1a' },
          horzLines: { color: '#1a1a1a' },
        },
        rightPriceScale: {
          visible: true,
          borderColor: '#2a2a2a',
          minimumWidth: PRICE_SCALE_WIDTH,
          scaleMargins: { top: 0.1, bottom: 0.1 },
        },
        leftPriceScale: {
          visible: false,
        },
        timeScale: {
          borderColor: '#2a2a2a',
          timeVisible: true,
          secondsVisible: showSeconds,
          tickMarkFormatter: (time) => tickFormatter.format(new Date(time * 1000)),
        },
        crosshair: {
          mode: 1,
          vertLine: {
            color: '#3b82f6',
            width: 1,
            style: 3,
            labelBackgroundColor: '#3b82f6',
          },
          horzLine: {
            color: '#3b82f6',
            width: 1,
            style: 3,
            labelBackgroundColor: '#3b82f6',
          },
        },
        handleScroll: {
          mouseWheel: true,
          pressedMouseMove: true,
          horzTouchDrag: true,
          vertTouchDrag: true,
        },
        handleScale: {
          axisPressedMouseMove: {
            time: true,
            price: true,
          },
          mouseWheel: true,
          pinch: true,
        },
      })

      const histogramSeries = macdChart.addHistogramSeries({
        base: 0,
        priceFormat: { type: 'price', precision: 4, minMove: 0.0001 },
        priceLineVisible: false,
        lastValueVisible: true,
      })

      const macdLineSeries = macdChart.addLineSeries({
        color: '#fb923c',
        lineWidth: 2,
        priceLineVisible: false,
        crosshairMarkerVisible: false,
        lastValueVisible: true,
      })

      const macdSignalSeries = macdChart.addLineSeries({
        color: '#facc15',
        lineWidth: 1,
        lineStyle: 2,
        priceLineVisible: false,
        crosshairMarkerVisible: false,
        lastValueVisible: true,
      })

      macdChartRef.current = macdChart
      macdHistogramSeriesRef.current = histogramSeries
      macdLineSeriesRef.current = macdLineSeries
      macdSignalSeriesRef.current = macdSignalSeries

      syncHandlersRef.fromMain = syncRange(priceChart, macdChart)
      syncHandlersRef.fromMacd = syncRange(macdChart, priceChart)
      priceChart.timeScale().subscribeVisibleLogicalRangeChange(syncHandlersRef.fromMain)
      macdChart.timeScale().subscribeVisibleLogicalRangeChange(syncHandlersRef.fromMacd)

      syncHandlersRef.crosshairFromMain = syncCrosshair(macdChart, () => macdLineSeriesRef.current, macdValueByTimeRef)
      syncHandlersRef.crosshairFromMacd = syncCrosshair(priceChart, () => candleSeriesRef.current, closeByTimeRef)
      priceChart.subscribeCrosshairMove(syncHandlersRef.crosshairFromMain)
      macdChart.subscribeCrosshairMove(syncHandlersRef.crosshairFromMacd)

      setMacdReady(true)
      return macdChart
    }

    attachMacdChartRef.current = attachMacdChart

    // Prefer creating MACD once the price container has a real width (avoids blank pane)
    const initialWidth = chartContainerRef.current.clientWidth || 0
    if (initialMacdHeight > 0 && initialWidth > 0) {
      attachMacdChart(initialWidth)
    }

    setIsReady(true)

    // Width follows the container; heights are applied by the effect below
    const resizeObserver = new ResizeObserver((entries) => {
      const newWidth = entries[0]?.contentRect.width
      if (!newWidth) return
      chartRef.current?.applyOptions({ width: newWidth })
      if (!macdChartRef.current && heightsRef.current.macdHeight > 0) {
        attachMacdChart(newWidth)
      } else {
        macdChartRef.current?.applyOptions({ width: newWidth })
      }
    })

    resizeObserver.observe(chartContainerRef.current)

    return () => {
      resizeObserver.disconnect()
      if (chartRef.current) {
        if (syncHandlersRef.fromMain) {
          chartRef.current.timeScale().unsubscribeVisibleLogicalRangeChange(syncHandlersRef.fromMain)
        }
        if (syncHandlersRef.crosshairFromMain) {
          chartRef.current.unsubscribeCrosshairMove(syncHandlersRef.crosshairFromMain)
        }
        chartRef.current.remove()
      }
      if (macdChartRef.current) {
        if (syncHandlersRef.fromMacd) {
          macdChartRef.current.timeScale().unsubscribeVisibleLogicalRangeChange(syncHandlersRef.fromMacd)
        }
        if (syncHandlersRef.crosshairFromMacd) {
          macdChartRef.current.unsubscribeCrosshairMove(syncHandlersRef.crosshairFromMacd)
        }
        macdChartRef.current.remove()
      }
      chartRef.current = null
      macdChartRef.current = null
      candleSeriesRef.current = null
      volumeSeriesRef.current = null
      fastEmaSeriesRef.current = null
      slowEmaSeriesRef.current = null
      vwapSeriesRef.current = null
      macdLineSeriesRef.current = null
      macdSignalSeriesRef.current = null
      macdHistogramSeriesRef.current = null
      hasInitialFit.current = false
      attachMacdChartRef.current = null
      setIsReady(false)
      setMacdReady(false)
    }
  }, [interval])

  useEffect(() => {
    if (isPopout) return
    chartRef.current?.applyOptions({ height: priceHeight })
    if (macdHeight > 0) {
      if (!macdChartRef.current && isReady && chartContainerRef.current?.clientWidth > 0) {
        attachMacdChartRef.current?.(chartContainerRef.current.clientWidth)
      }
      macdChartRef.current?.applyOptions({ height: macdHeight })
    }
  }, [priceHeight, macdHeight, isPopout, isReady])

  // Update effect for EMA visibility toggling without chart recreation
  useEffect(() => {
    if (fastEmaSeriesRef.current) {
      fastEmaSeriesRef.current.applyOptions({ visible: visibleIndicators.fastEma })
    }
    if (slowEmaSeriesRef.current) {
      slowEmaSeriesRef.current.applyOptions({ visible: visibleIndicators.slowEma })
    }
    if (vwapSeriesRef.current) {
      vwapSeriesRef.current.applyOptions({ visible: visibleIndicators.vwap })
    }
  }, [visibleIndicators.fastEma, visibleIndicators.slowEma, visibleIndicators.vwap])

  // Reset: Full reset - fit all data + enable auto-scale (price axis follows data)
  const resetView = () => {
    if (chartRef.current) {
      chartRef.current.timeScale().fitContent()
      chartRef.current.priceScale('right').applyOptions({ autoScale: true })
    }
    if (macdChartRef.current) {
      macdChartRef.current.timeScale().fitContent()
    }
    hasInitialFit.current = false // Allow auto-fit on next data update
  }

  // Auto Fit: Just fit visible data to screen (keeps current zoom level intent)
  const autoFit = () => {
    if (chartRef.current) {
      chartRef.current.timeScale().scrollToRealTime() // Scroll to latest candle
      chartRef.current.priceScale('right').applyOptions({ autoScale: true })
    }
    if (macdChartRef.current) {
      macdChartRef.current.timeScale().scrollToRealTime()
    }
  }

  // Option symbol / ATM change: wipe series and re-fit (prevents ₹80→₹38 spike paint)
  const prevSymbolRef = useRef(symbol)
  useEffect(() => {
    if (!symbol || prevSymbolRef.current === symbol) {
      prevSymbolRef.current = symbol
      return
    }
    prevSymbolRef.current = symbol
    hasInitialFit.current = false
    candleSeriesRef.current?.setData([])
    volumeSeriesRef.current?.setData([])
    fastEmaSeriesRef.current?.setData([])
    slowEmaSeriesRef.current?.setData([])
    vwapSeriesRef.current?.setData([])
  }, [symbol])

  // Update series when OHLC data changes - uses memoized values for performance
  useEffect(() => {
    if (!isReady) {
      return
    }

    if (!candleData.length) {
      candleSeriesRef.current?.setData([])
      volumeSeriesRef.current?.setData([])
      fastEmaSeriesRef.current?.setData([])
      slowEmaSeriesRef.current?.setData([])
      vwapSeriesRef.current?.setData([])
      macdLineSeriesRef.current?.setData([])
      macdSignalSeriesRef.current?.setData([])
      macdHistogramSeriesRef.current?.setData([])
      // Allow fitContent again after instrument switch clears the series
      hasInitialFit.current = false
      return
    }

    try {
      // 🚀 OPTIMIZED: Use pre-computed memoized data instead of recalculating
      candleSeriesRef.current?.setData(candleData)
      volumeSeriesRef.current?.setData(volumeData)
      fastEmaSeriesRef.current?.setData(fastEmaSeries)
      slowEmaSeriesRef.current?.setData(slowEmaSeries)
      vwapSeriesRef.current?.setData(vwapSeries)

      closeByTimeRef.current = new Map(candleData.map((bar) => [bar.time, bar.close]))
      macdValueByTimeRef.current = new Map(
        macdSeries.filter((p) => p.value != null).map((p) => [p.time, p.value])
      )

      // Auto-fit content only on INITIAL data load (not on every update)
      if (!hasInitialFit.current && candleData.length > 0) {
        hasInitialFit.current = true
        setTimeout(() => {
          chartRef.current?.timeScale().fitContent()
          chartRef.current?.priceScale('right').applyOptions({ autoScale: true })
          macdChartRef.current?.timeScale().fitContent()
          macdChartRef.current?.priceScale('right').applyOptions({ autoScale: true })
        }, 50)
      }
    } catch (error) {
      console.error('Error updating chart data:', error)
    }
  }, [isReady, candleData, volumeData, fastEmaSeries, slowEmaSeries, vwapSeries, macdSeries])

  // MACD pane data — gated on macdReady so late-created charts still get series
  useEffect(() => {
    if (!macdReady || !macdLineSeriesRef.current) return
    try {
      macdHistogramSeriesRef.current?.setData(histogramSeries)
      macdLineSeriesRef.current?.setData(macdSeries)
      macdSignalSeriesRef.current?.setData(macdSignalSeries)
      macdValueByTimeRef.current = new Map(
        macdSeries.filter((p) => p.value != null).map((p) => [p.time, p.value])
      )
      macdChartRef.current?.priceScale('right').applyOptions({ autoScale: true })
      const priceRange = chartRef.current?.timeScale().getVisibleLogicalRange()
      if (priceRange) {
        macdChartRef.current?.timeScale().setVisibleLogicalRange(priceRange)
      }
    } catch (error) {
      console.error('Error updating MACD chart data:', error)
    }
  }, [macdReady, macdSeries, macdSignalSeries, histogramSeries])

  // Handle popout mode resize (full window height)
  useEffect(() => {
    if (!isPopout) return

    const resizeForPopout = () => {
      if (!chartContainerRef.current || !chartRef.current) return
      const newHeight = Math.max(window.innerHeight - 280, 300)
      chartRef.current.applyOptions({
        width: chartContainerRef.current.clientWidth,
        height: newHeight,
      })
      if (macdContainerRef.current && macdChartRef.current) {
        macdChartRef.current.applyOptions({
          width: macdContainerRef.current.clientWidth,
          height: 180,
        })
      }
      setTimeout(autoFit, 50)
    }

    resizeForPopout()
    window.addEventListener('resize', resizeForPopout)
    return () => window.removeEventListener('resize', resizeForPopout)
  }, [isPopout])

  return (
    <div className="flex flex-col" style={{ gap: `${PANEL_GAP}px` }}>
      <div className="relative">
        <div className="absolute top-2 left-2 z-10 bg-dark-card/90 backdrop-blur-sm px-3 py-1.5 rounded-lg border border-dark-border">
          <span className="text-sm font-semibold text-dark-text">
            {symbol || 'CRUDEOIL'}
          </span>
          {data.length > 0 && (
            <span className="ml-3 text-xs text-dark-muted">
              {data.length} candles
            </span>
          )}
        </div>

        {/* Floating Tooltip Element */}
        <div
          ref={toolTipRef}
          className="absolute z-20 pointer-events-none p-2 rounded-lg bg-dark-card/95 backdrop-blur-md border border-dark-border shadow-xl min-w-[140px]"
          style={{ display: 'none', top: 0, left: 0 }}
        />

        <div className="absolute top-2 right-2 z-10 flex gap-2">
          <button
            type="button"
            onClick={autoFit}
            className="px-2 py-1 text-xs rounded bg-dark-card/90 border border-dark-border text-dark-text hover:bg-dark-bg"
            title="Auto-fit chart to visible data"
          >
            Auto Fit
          </button>
          <button
            type="button"
            onClick={resetView}
            className="px-2 py-1 text-xs rounded bg-dark-card/90 border border-dark-border text-dark-text hover:bg-dark-bg"
            title="Reset view and enable auto-scale"
          >
            Reset
          </button>
          {!isPopout && (
            <button
              type="button"
              onClick={openPopout}
              className="px-2 py-1 text-xs rounded bg-dark-card/90 border border-dark-border text-dark-text hover:bg-dark-bg"
              title="Open chart in new tab"
            >
              Pop out
            </button>
          )}
        </div>

        <div
          ref={chartContainerRef}
          className="w-full rounded-lg overflow-hidden border border-dark-border"
          style={{ height: `${priceHeight}px` }}
        />

        {!isReady && (
          <div className="absolute inset-0 flex items-center justify-center bg-dark-bg/80">
            <div className="text-center">
              <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-500 mx-auto mb-2" />
              <p className="text-sm text-dark-muted">Loading chart...</p>
            </div>
          </div>
        )}

        {isReady && data.length === 0 && (
          <div className="absolute inset-0 flex items-center justify-center bg-dark-card/95 backdrop-blur-sm rounded-lg">
            <div className="text-center space-y-4 p-8">
              <div className="text-6xl mb-4">📊</div>
              <p className="text-xl font-semibold text-white">No Chart Data Available</p>
              <p className="text-sm text-gray-400 max-w-md leading-relaxed">
                Waiting for market data feed. The system is connected and ready.
                <br />
                Chart will populate automatically once OHLC data is available.
              </p>
              <div className="flex items-center justify-center gap-3 mt-6 px-4 py-2 bg-dark-bg/50 rounded-lg">
                <div className="w-2 h-2 bg-green-500 rounded-full animate-pulse" />
                <span className="text-xs text-gray-400">Listening for market data...</span>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Kept mounted while hidden so the MACD chart and its sync survive toggling */}
      <div className="relative" style={{ display: macdHeight > 0 ? 'block' : 'none' }}>
        <div className="absolute top-2 left-2 z-10 pointer-events-none bg-dark-card/90 backdrop-blur-sm px-3 py-1.5 rounded-lg border border-dark-border text-xs font-semibold text-dark-text">
          MACD (12/26/9)
        </div>
        <div
          ref={macdContainerRef}
          className="w-full rounded-lg overflow-hidden border border-dark-border"
          style={{ height: `${macdHeight}px` }}
        />
        {!macdReady && (
          <div className="absolute inset-0 flex items-center justify-center bg-dark-bg/80 rounded-lg">
            <div className="text-center">
              <div className="animate-spin rounded-full h-6 w-6 border-b-2 border-yellow-400 mx-auto mb-2" />
              <p className="text-xs text-dark-muted">Preparing MACD panel...</p>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default CandlestickChart

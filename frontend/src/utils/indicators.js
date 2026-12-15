/**
 * Chart indicator helpers (pure, unit-testable).
 */

const IST_OFFSET_SECONDS = 5.5 * 3600

/** Calendar-day key (YYYY-MM-DD) of a unix-seconds timestamp in IST (UTC+5:30, no DST). */
export const istDayKey = (unixSeconds) => {
  const shifted = new Date((Number(unixSeconds) + IST_OFFSET_SECONDS) * 1000)
  return shifted.toISOString().slice(0, 10)
}

/**
 * Session VWAP = cumulative(typicalPrice * volume) / cumulative(volume),
 * RESET at every IST trading-day boundary so yesterday's volume never leaks into today's VWAP.
 *
 * @param {Array<{time:number,high:number,low:number,close:number}>} candles  time = unix seconds
 * @param {Array<{value:number}>} volumes  per-candle volume aligned by index with `candles`
 * @returns {Array<number|null>} VWAP per candle (null until the session has traded volume)
 */
export const computeSessionVWAP = (candles, volumes) => {
  if (!Array.isArray(candles) || !candles.length || !Array.isArray(volumes) || !volumes.length) {
    return []
  }

  let cumPV = 0
  let cumVol = 0
  let currentDay = null
  const values = []

  for (let i = 0; i < candles.length; i += 1) {
    const candle = candles[i]
    const day = istDayKey(candle.time)
    if (day !== currentDay) {
      currentDay = day
      cumPV = 0
      cumVol = 0
    }

    const vol = Number(volumes[i]?.value) || 0
    const typicalPrice = (candle.high + candle.low + candle.close) / 3
    if (Number.isFinite(typicalPrice) && vol > 0) {
      cumPV += typicalPrice * vol
      cumVol += vol
    }

    values.push(cumVol > 0 ? cumPV / cumVol : null)
  }

  return values
}

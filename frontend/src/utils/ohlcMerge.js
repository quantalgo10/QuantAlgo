/**
 * Pure helpers for merging live OHLC candle updates into a candle array.
 * Extracted from useLivePrice so the logic is unit-testable.
 */

export const MAX_CANDLES = 500

export const INTERVAL_SECONDS = {
  '1s': 1,
  '5s': 5,
  '10s': 10,
  '30s': 30,
  '1min': 60,
  '3min': 180,
  '5min': 300,
  '15min': 900,
  '30min': 1800,
  '1hour': 3600,
  '1h': 3600,
}

export const getCandleTime = (candle) => candle?.ts ?? candle?.time ?? candle?.timestamp

const toComparable = (t) => {
  if (typeof t === 'number') return t
  const n = Number(t)
  if (!Number.isNaN(n)) return n
  const parsed = Date.parse(t)
  return Number.isNaN(parsed) ? null : parsed
}

const toEpochSeconds = (t) => {
  if (t == null) return null
  if (typeof t === 'number') return t > 1e10 ? Math.floor(t / 1000) : Math.floor(t)
  const n = Number(t)
  if (!Number.isNaN(n)) return n > 1e10 ? Math.floor(n / 1000) : Math.floor(n)
  const parsed = Date.parse(t)
  return Number.isNaN(parsed) ? null : Math.floor(parsed / 1000)
}

const bucketOf = (candle, intervalSec) => {
  const sec = toEpochSeconds(getCandleTime(candle))
  if (sec == null) return null
  return Math.floor(sec / intervalSec) * intervalSec
}

/**
 * Merge one candle update into `existing`.
 *
 * - Same bar timestamp  -> replace that bar in place (works for in-progress and closed updates).
 * - Newer bar timestamp -> APPEND (previous bar is left untouched, never overwritten).
 * - Older bar timestamp -> replace if present, otherwise ignore for in-progress updates
 *   and append for closed ones (keeps legacy behaviour).
 *
 * When `intervalSec` is given, bars are matched by interval bucket instead of the raw
 * timestamp, and the merged bar is re-stamped with its bucket start (epoch seconds).
 *
 * Never mutates `existing`.
 */
export const mergeOhlcCandle = (existing = [], candle, closed, intervalSec = 0) => {
  if (!candle) return existing
  const inProgress = closed === false

  if (intervalSec > 0) {
    const bucket = bucketOf(candle, intervalSec)
    if (bucket != null) {
      return mergeByBucket(existing, candle, inProgress, intervalSec, bucket)
    }
  }

  const candleTime = getCandleTime(candle)
  const next = { ...candle, inProgress }

  if (existing.length === 0) return [next]

  const sameIdx = existing.findIndex((c) => getCandleTime(c) === candleTime)
  if (sameIdx >= 0) {
    const updated = [...existing]
    updated[sameIdx] = next
    return updated
  }

  const lastTime = toComparable(getCandleTime(existing[existing.length - 1]))
  const newTime = toComparable(candleTime)
  const isOlder = lastTime !== null && newTime !== null && newTime < lastTime

  if (isOlder && inProgress) return existing // stale in-progress tick for an old bar

  return [...existing.slice(-(MAX_CANDLES - 1)), next]
}

const mergeByBucket = (existing, candle, inProgress, intervalSec, bucket) => {
  const findBucket = (target) => {
    for (let i = existing.length - 1; i >= 0; i -= 1) {
      const b = bucketOf(existing[i], intervalSec)
      if (b === target) return i
      if (b != null && b < target) return -1
    }
    return -1
  }

  let targetBucket = bucket
  let idx = findBucket(bucket)

  // The backend may stamp closed candles with the bucket END; fold such a candle
  // back onto the in-progress bar it finalizes.
  if (idx < 0 && !inProgress && existing.length) {
    const last = existing[existing.length - 1]
    if (last.inProgress && bucketOf(last, intervalSec) === bucket - intervalSec) {
      targetBucket = bucket - intervalSec
      idx = existing.length - 1
    }
  }

  const next = { ...candle, ts: targetBucket, inProgress }

  if (idx >= 0) {
    const updated = [...existing]
    updated[idx] = next
    return updated
  }

  const lastBucket = existing.length ? bucketOf(existing[existing.length - 1], intervalSec) : null
  if (lastBucket != null && targetBucket < lastBucket) {
    if (inProgress) return existing
    const insertAt = existing.findIndex((c) => {
      const b = bucketOf(c, intervalSec)
      return b != null && b > targetBucket
    })
    const updated = [...existing]
    updated.splice(insertAt < 0 ? updated.length : insertAt, 0, next)
    return updated.slice(-MAX_CANDLES)
  }

  return [...existing.slice(-(MAX_CANDLES - 1)), next]
}

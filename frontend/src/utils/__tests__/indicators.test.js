import { computeSessionVWAP, istDayKey } from '../indicators'

// 2026-11-29 10:00 IST = 04:30 UTC
const IST_10AM = Date.UTC(2026, 10, 29, 4, 30) / 1000
const bar = (time, p) => ({ time, high: p, low: p, close: p })
const vol = (v) => ({ value: v })

describe('istDayKey', () => {
  test('uses IST calendar day, not UTC', () => {
    // 2026-11-29 23:45 IST = 18:15 UTC (same UTC day)
    expect(istDayKey(Date.UTC(2026, 10, 29, 18, 15) / 1000)).toBe('2026-11-29')
    // 2026-11-30 00:10 IST = 2026-11-29 18:40 UTC (UTC says 29th, IST says 30th)
    expect(istDayKey(Date.UTC(2026, 10, 29, 18, 40) / 1000)).toBe('2026-11-30')
  })
})

describe('computeSessionVWAP', () => {
  test('returns [] for empty input', () => {
    expect(computeSessionVWAP([], [])).toEqual([])
    expect(computeSessionVWAP([bar(IST_10AM, 100)], [])).toEqual([])
  })

  test('computes cumulative volume-weighted price within a session', () => {
    const out = computeSessionVWAP(
      [bar(IST_10AM, 100), bar(IST_10AM + 60, 110)],
      [vol(100), vol(300)]
    )
    expect(out[0]).toBeCloseTo(100)
    expect(out[1]).toBeCloseTo((100 * 100 + 110 * 300) / 400)
  })

  test('null until the session has traded volume (no divide by zero)', () => {
    const out = computeSessionVWAP(
      [bar(IST_10AM, 100), bar(IST_10AM + 60, 110)],
      [vol(0), vol(50)]
    )
    expect(out[0]).toBeNull()
    expect(out[1]).toBeCloseTo(110)
  })

  test('resets at the IST day boundary', () => {
    const day1 = IST_10AM
    const day2 = IST_10AM + 24 * 3600
    const out = computeSessionVWAP(
      [bar(day1, 100), bar(day2, 200)],
      [vol(1000), vol(10)]
    )
    expect(out[0]).toBeCloseTo(100)
    // Without reset this would be ~100.99; with reset it is exactly day-2 price
    expect(out[1]).toBeCloseTo(200)
  })

  test('ignores NaN prices and negative/invalid volume', () => {
    const out = computeSessionVWAP(
      [bar(IST_10AM, 100), { time: IST_10AM + 60, high: NaN, low: NaN, close: NaN }],
      [vol(100), vol(100)]
    )
    expect(out[1]).toBeCloseTo(100)
  })
})

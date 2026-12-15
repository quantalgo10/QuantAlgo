import { mergeOhlcCandle, MAX_CANDLES } from '../ohlcMerge'

const c = (ts, close, extra = {}) => ({ ts, open: close, high: close, low: close, close, ...extra })

describe('mergeOhlcCandle', () => {
  test('first candle becomes the array', () => {
    expect(mergeOhlcCandle([], c(60, 100), false)).toEqual([{ ...c(60, 100), inProgress: true }])
  })

  test('in-progress update of same bar replaces it in place', () => {
    const existing = [c(0, 90, { inProgress: false }), c(60, 100, { inProgress: true })]
    const out = mergeOhlcCandle(existing, c(60, 105), false)
    expect(out).toHaveLength(2)
    expect(out[1].close).toBe(105)
    expect(out[0].close).toBe(90)
  })

  test('first tick of a NEW bar appends and does not overwrite the previous closed candle', () => {
    const closedPrev = c(60, 100, { inProgress: false })
    const existing = [c(0, 90, { inProgress: false }), closedPrev]
    const out = mergeOhlcCandle(existing, c(120, 101), false)
    expect(out).toHaveLength(3)
    expect(out[1]).toEqual(closedPrev)
    expect(out[2]).toMatchObject({ ts: 120, close: 101, inProgress: true })
  })

  test('closed update finalizes the in-progress bar (same ts)', () => {
    const existing = [c(60, 100, { inProgress: true })]
    const out = mergeOhlcCandle(existing, c(60, 103), true)
    expect(out).toHaveLength(1)
    expect(out[0]).toMatchObject({ close: 103, inProgress: false })
  })

  test('stale in-progress tick for an older bar is ignored', () => {
    const existing = [c(60, 100, { inProgress: false }), c(120, 101, { inProgress: true })]
    expect(mergeOhlcCandle(existing, c(30, 50), false)).toBe(existing)
  })

  test('does not mutate input and caps at MAX_CANDLES', () => {
    const existing = Array.from({ length: MAX_CANDLES }, (_, i) => c(i, i))
    const frozen = Object.freeze([...existing])
    const out = mergeOhlcCandle(frozen, c(MAX_CANDLES, 1), true)
    expect(out).toHaveLength(MAX_CANDLES)
    expect(out[out.length - 1].ts).toBe(MAX_CANDLES)
    expect(out[0].ts).toBe(1)
  })

  test('in-progress updates inside one interval bucket stay one bar', () => {
    let out = mergeOhlcCandle([], c('2026-12-01T11:34:05+05:30', 100), false, 60)
    out = mergeOhlcCandle(out, c('2026-12-01T11:34:24+05:30', 101), false, 60)
    out = mergeOhlcCandle(out, c('2026-12-01T11:34:42+05:30', 99), false, 60)
    expect(out).toHaveLength(1)
    expect(out[0]).toMatchObject({ close: 99, inProgress: true })
    expect(out[0].ts % 60).toBe(0)
  })

  test('matches bars across ISO timezone formats by bucket', () => {
    const existing = [{ timestamp: '2026-12-01T06:04:00+00:00', close: 1 }]
    const out = mergeOhlcCandle(existing, c('2026-12-01T11:34:30+05:30', 2), false, 60)
    expect(out).toHaveLength(1)
    expect(out[0].close).toBe(2)
  })

  test('closed candle stamped with bucket end finalizes the in-progress bar', () => {
    let out = mergeOhlcCandle([], c('2026-12-01T11:34:30+05:30', 100), false, 60)
    out = mergeOhlcCandle(out, c('2026-12-01T11:35:00+05:30', 102), true, 60)
    expect(out).toHaveLength(1)
    expect(out[0]).toMatchObject({ close: 102, inProgress: false })
  })

  test('closed candle stamped with bucket start finalizes the in-progress bar', () => {
    let out = mergeOhlcCandle([], c('2026-12-01T11:34:30+05:30', 100), false, 60)
    out = mergeOhlcCandle(out, c('2026-12-01T11:34:00+05:30', 102), true, 60)
    expect(out).toHaveLength(1)
    expect(out[0]).toMatchObject({ close: 102, inProgress: false })
  })

  test('next bucket appends a new bar', () => {
    let out = mergeOhlcCandle([], c('2026-12-01T11:34:30+05:30', 100), true, 60)
    out = mergeOhlcCandle(out, c('2026-12-01T11:35:10+05:30', 101), false, 60)
    expect(out).toHaveLength(2)
  })

  test('supports time / timestamp keys', () => {
    const existing = [{ time: 'a', close: 1 }]
    const out = mergeOhlcCandle(existing, { time: 'a', close: 2 }, false)
    expect(out).toHaveLength(1)
    expect(out[0].close).toBe(2)
  })
})

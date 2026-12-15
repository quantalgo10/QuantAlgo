import { priceForPosition } from '../positionPricing'

describe('priceForPosition', () => {
  const pos = {
    symbol: 'NIFTY01DEC2625950CE',
    avg_price: 122.33,
    current_price: 126.05,
  }

  test('uses signal-store LTP when the leg is the same contract', () => {
    const ceLeg = { symbol: 'NIFTY01DEC2625950CE', ltp: 128.45 }
    expect(priceForPosition(pos, ceLeg, null)).toBe(128.45)
  })

  test('does NOT use the ATM leg LTP when ATM has moved to another strike', () => {
    // ATM moved to 26000; the signal store now tracks a different CE contract.
    const ceLeg = { symbol: 'NIFTY01DEC2626000CE', ltp: 90.0 }
    expect(priceForPosition(pos, ceLeg, null)).toBe(126.05)
  })

  test('matches the PE leg by its own symbol', () => {
    const pePos = { symbol: 'NIFTY01DEC2625950PE', avg_price: 99.21, current_price: 88 }
    const peLeg = { symbol: 'NIFTY01DEC2625950PE', ltp: 86.65 }
    expect(priceForPosition(pePos, null, peLeg)).toBe(86.65)
  })

  test('falls back to backend current_price when no signal leg is available', () => {
    expect(priceForPosition(pos, null, null)).toBe(126.05)
  })

  test('falls back to avg_price (zero P&L) when no price is known at all', () => {
    expect(priceForPosition({ symbol: 'X', avg_price: 50 }, null, null)).toBe(50)
  })

  test('ignores a signal leg with no LTP', () => {
    const ceLeg = { symbol: 'NIFTY01DEC2625950CE', ltp: undefined }
    expect(priceForPosition(pos, ceLeg, null)).toBe(126.05)
  })
})

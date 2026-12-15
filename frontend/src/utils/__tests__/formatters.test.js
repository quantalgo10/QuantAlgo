import { safeFixed } from '../formatters'

describe('safeFixed', () => {
  it('formats finite numbers', () => {
    expect(safeFixed(1.2345, 2)).toBe('1.23')
    expect(safeFixed(0, 0)).toBe('0')
  })

  it('coerces numeric strings', () => {
    expect(safeFixed('12.56', 1)).toBe('12.6')
  })

  it('never throws on nullish or garbage', () => {
    expect(safeFixed(null)).toBe('—')
    expect(safeFixed(undefined, 2, '--')).toBe('--')
    expect(safeFixed('', 2, '--')).toBe('--')
    expect(safeFixed(NaN, 2, '--')).toBe('--')
    expect(safeFixed('abc', 2, '--')).toBe('--')
    expect(safeFixed({ x: 1 }, 2, '--')).toBe('--')
  })
})

import { renderHook, act } from '@testing-library/react'
import create from 'zustand'
import { useOhlcData } from '../useOhlcData'
import { useMarketStore } from '../../stores/marketStore'

// Helper to update Zustand store inside tests
afterEach(() => {
  const { reset } = useMarketStore.getState()
  if (typeof reset === 'function') reset()
})

const advanceTime = (ms) => {
  jest.spyOn(Date, 'now').mockImplementation(() => 1_700_000_000_000 + ms)
}

describe('useOhlcData', () => {
  test('falls back to polling when no WebSocket data', () => {
    const { result } = renderHook(() => useOhlcData('fut', '1s'))
    expect(result.current.source).toBe('polling')
  })

  test('returns websocket when fresh ws data exists', () => {
    // Seed store with fresh ws data (timestamp = now - 100ms)
    advanceTime(0)
    act(() => {
      useMarketStore.getState().updateOHLC('1s', {
        fut: [{ ts: Date.now() - 100, open: 1, high: 1, low: 1, close: 1 }]
      })
    })

    const { result } = renderHook(() => useOhlcData('fut', '1s'))
    expect(result.current.source).toBe('websocket')
  })
})

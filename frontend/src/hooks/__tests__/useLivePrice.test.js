import { renderHook, act } from '@testing-library/react'

let capturedHandlers = {}
jest.mock('../useSocketIO', () => ({
  __esModule: true,
  default: (_url, handlers) => {
    capturedHandlers = handlers
    return { isConnected: true, connectionQuality: 'good', socket: null }
  },
}))
jest.mock('../../utils/env', () => ({ getSocketIOUrl: () => 'http://localhost:8000' }))

import { useLivePrice } from '../useLivePrice'
import { useSessionStore } from '../../stores/sessionStore'

const candle = (ts, close) => ({ ts, open: close, high: close, low: close, close })

beforeEach(() => {
  jest.useFakeTimers()
  capturedHandlers = {}
  useSessionStore.setState({ instrument: 'NIFTY' })
})
afterEach(() => jest.useRealTimers())

describe('useLivePrice', () => {
  test('new bar appends instead of overwriting previous candle', () => {
    const { result } = renderHook(() => useLivePrice([]))

    act(() => capturedHandlers.onOhlcUpdate({ type: 'CE', interval: '1m', candle: candle(60, 100), closed: false }))
    act(() => capturedHandlers.onOhlcUpdate({ type: 'CE', interval: '1m', candle: candle(60, 102), closed: true }))
    act(() => capturedHandlers.onOhlcUpdate({ type: 'CE', interval: '1m', candle: candle(120, 103), closed: false }))

    const ce = result.current.getOhlcData('ce')
    expect(ce).toHaveLength(2)
    expect(ce[0]).toMatchObject({ ts: 60, close: 102, inProgress: false })
    expect(ce[1]).toMatchObject({ ts: 120, close: 103, inProgress: true })
  })

  test('uses active instrument prefix instead of hardcoded CRUDEOIL', () => {
    const { result } = renderHook(() => useLivePrice([]))
    act(() => capturedHandlers.onMarketUpdate({ futures: 24000, ce: 150, pe: 140 }))
    expect(result.current.getPrice('NIFTY_FUT').ltp).toBe(24000)
    expect(result.current.getPrice('NIFTY_CE').ltp).toBe(150)
    expect(result.current.getPrice('CRUDEOIL_FUT')).toBeNull()
  })

  test('direction flashes then resets, with no state updates after unmount', () => {
    const { result, unmount } = renderHook(() => useLivePrice([]))
    act(() => capturedHandlers.onTick({ symbol: 'X', ltp: 100 }))
    act(() => capturedHandlers.onTick({ symbol: 'X', ltp: 101 }))
    expect(result.current.getPriceDirection('X')).toBe('up')
    act(() => jest.advanceTimersByTime(1100))
    expect(result.current.getPriceDirection('X')).toBe('neutral')

    act(() => capturedHandlers.onTick({ symbol: 'X', ltp: 99 }))
    unmount()
    expect(jest.getTimerCount()).toBe(0) // pending flash timer cleared on unmount
  })
})

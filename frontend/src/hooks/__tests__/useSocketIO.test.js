import { renderHook, act } from '@testing-library/react'
import { io } from 'socket.io-client'
import useSocketIO from '../useSocketIO'

jest.mock('socket.io-client', () => ({ io: jest.fn() }))

function createMockSocket () {
  const listeners = {}
  return {
    on: jest.fn((event, cb) => { listeners[event] = cb }),
    onAny: jest.fn(),
    emit: jest.fn(),
    connect: jest.fn(),
    disconnect: jest.fn(),
    trigger (event, data) { listeners[event]?.(data) }
  }
}

describe('useSocketIO', () => {
  beforeEach(() => {
    io.mockImplementation(() => createMockSocket())
  })

  test('connects and sets isConnected', () => {
    const { result } = renderHook(() => useSocketIO({ autoConnect: true }))
    const socket = io.mock.results[0].value

    // Simulate connect
    act(() => { socket.trigger('connect') })
    expect(result.current.isConnected).toBe(true)
  })

  test('handles ohlc_update event', () => {
    const { result } = renderHook(() => useSocketIO({ autoConnect: true }))
    const socket = io.mock.results[0].value

    const payload = { type: 'ohlc_update', data: { type: 'FUT', interval: '1s', candle: { ts: 1, open: 1, high: 1, low: 1, close: 1 } } }

    act(() => {
      socket.trigger('ohlc_update', payload)
    })

    // No assertion: just ensure no crash & handler called; extend as needed
    expect(socket.on).toHaveBeenCalledWith('ohlc_update', expect.any(Function))
  })
})

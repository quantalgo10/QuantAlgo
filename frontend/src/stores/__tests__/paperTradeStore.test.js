import { usePaperTradeStore, computeWinLoss } from '../paperTradeStore'

const buy = (id, extra = {}) => ({
  order_id: id, side: 'BUY', status: 'FILLED', pnl: 0, symbol: 'CRUDEOIL26DEC6000CE',
  timestamp: '2026-11-29 10:00:00', qty: 100, price: 100, ...extra,
})
const sell = (id, pnl, extra = {}) => ({
  order_id: id, side: 'SELL', status: 'FILLED', pnl, symbol: 'CRUDEOIL26DEC6000CE',
  timestamp: '2026-11-29 10:05:00', qty: 100, price: 110, ...extra,
})

beforeEach(() => usePaperTradeStore.getState().reset())

describe('computeWinLoss', () => {
  test('BUY orders (pnl 0) are never counted as losses', () => {
    const r = computeWinLoss([buy('b1'), sell('s1', 500), buy('b2'), sell('s2', -200)])
    expect(r.wins).toBe(1)
    expect(r.losses).toBe(1)
    expect(r.winRate).toBe(50)
  })

  test('no closed trades gives 0% and no losses', () => {
    const r = computeWinLoss([buy('b1'), buy('b2')])
    expect(r).toMatchObject({ wins: 0, losses: 0, winRate: 0 })
  })

  test('prefers net_pnl (after charges) over gross pnl', () => {
    const r = computeWinLoss([sell('s1', 50, { net_pnl: -30 })])
    expect(r.wins).toBe(0)
    expect(r.losses).toBe(1)
  })
})

describe('paperTradeStore', () => {
  test('setSnapshot surfaces balance of 0 and gross/net/charges', () => {
    usePaperTradeStore.getState().setSnapshot({
      orders: [buy('b1'), sell('s1', 500)],
      balance: 0,
      stats: { total_pnl: 480, gross_pnl: 500, net_pnl: 480, total_charges: 20 },
    })
    const s = usePaperTradeStore.getState()
    expect(s.balance).toBe(0)
    expect(s.stats).toMatchObject({
      totalPnl: 480, grossPnl: 500, netPnl: 480, totalCharges: 20, wins: 1, losses: 0,
    })
  })

  test('addOrder keeps two different order_ids in the same second', () => {
    const { addOrder } = usePaperTradeStore.getState()
    addOrder(sell('s1', 100, { reason: 'PARTIAL_TARGET' }))
    addOrder(sell('s2', 200, { reason: 'EXIT_AND_FLIP' }))
    expect(usePaperTradeStore.getState().orders).toHaveLength(2)
  })

  test('addOrder still dedupes a replayed order_id', () => {
    const { addOrder } = usePaperTradeStore.getState()
    addOrder(sell('s1', 100))
    addOrder(sell('s1', 100))
    expect(usePaperTradeStore.getState().orders).toHaveLength(1)
  })

  test('addOrder does not count BUY as loss', () => {
    const { addOrder } = usePaperTradeStore.getState()
    addOrder(buy('b1'))
    addOrder(sell('s1', 300))
    const { stats } = usePaperTradeStore.getState()
    expect(stats.wins).toBe(1)
    expect(stats.losses).toBe(0)
    expect(stats.winRate).toBe(100)
  })
})

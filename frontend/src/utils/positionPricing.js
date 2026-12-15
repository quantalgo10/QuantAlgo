/**
 * Pick the live price for an open paper/live position.
 *
 * Rules:
 *  - Prefer the live LTP of the signal-store leg ONLY when that leg is the same
 *    contract as the position (exact symbol match). The signal store tracks the
 *    current ATM CE/PE, so after ATM moves its LTP belongs to a different strike.
 *  - Otherwise use the backend-provided current_price for that position.
 *  - Last resort: the entry average price (P&L becomes 0 rather than wrong).
 *
 * @param {{symbol?: string, current_price?: number, avg_price?: number}} position
 * @param {{symbol?: string, ltp?: number}|null} ceLeg  signal-store CE leg
 * @param {{symbol?: string, ltp?: number}|null} peLeg  signal-store PE leg
 * @returns {number}
 */
export function priceForPosition(position, ceLeg, peLeg) {
  const sym = position?.symbol
  if (sym && ceLeg?.ltp && ceLeg?.symbol === sym) return ceLeg.ltp
  if (sym && peLeg?.ltp && peLeg?.symbol === sym) return peLeg.ltp
  return position?.current_price || position?.avg_price || 0
}

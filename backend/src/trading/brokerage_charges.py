"""Angel One India Brokerage & Statutory Charges Calculator for Options Trading.

Models real Indian exchange & regulatory charges for F&O / Commodity Options
on Angel One (MCX, NFO/NSE, BFO/BSE) so Paper Trading reflects net P&L rather
than idealized zero-cost fills:

- Brokerage: Flat ₹20 per executed order (BUY or SELL)
- STT / CTT: 0.10% on SELL option premium turnover (MCX CTT & NSE/BSE STT)
- Exchange Transaction Charge (on option premium turnover):
    * MCX Options: 0.0418% (₹41.80 / lakh)
    * NFO (NSE Options): 0.03503% (₹35.03 / lakh)
    * BFO (BSE Options): 0.0325% (₹32.50 / lakh)
- SEBI Turnover Fee: ₹10 / crore (0.0001%) on turnover
- Stamp Duty: 0.003% (₹300 / crore) on BUY premium turnover only
- GST: 18% on (Brokerage + Exchange Transaction Charge + SEBI Fee)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


EXCHANGE_TXN_RATES: Dict[str, float] = {
    "MCX": 0.000418,   # 0.0418% on MCX option premium
    "NFO": 0.0003503,  # 0.03503% on NSE option premium
    "NSE": 0.0003503,
    "BFO": 0.000325,   # 0.0325% on BSE option premium
    "BSE": 0.000325,
}

STT_CTT_SELL_RATE = 0.001     # 0.10% on SELL option premium (CTT on MCX, STT on NFO/BFO)
SEBI_TURNOVER_RATE = 0.000001  # ₹10 per crore
STAMP_DUTY_BUY_RATE = 0.00003  # 0.003% on BUY option premium
GST_RATE = 0.18                # 18% GST on brokerage + exchange_txn + sebi


@dataclass(frozen=True)
class OrderCharges:
    """Itemized brokerage and statutory charges for a single executed option order."""

    brokerage: float
    stt_ctt: float
    exchange_txn_charge: float
    sebi_fee: float
    stamp_duty: float
    gst: float
    total: float

    def to_dict(self) -> Dict[str, float]:
        return {
            "brokerage": self.brokerage,
            "stt_ctt": self.stt_ctt,
            "exchange_txn_charge": self.exchange_txn_charge,
            "sebi_fee": self.sebi_fee,
            "stamp_duty": self.stamp_duty,
            "gst": self.gst,
            "total": self.total,
        }


ZERO_CHARGES = OrderCharges(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


def calculate_angel_one_option_charges(
    side: str,
    price: float,
    quantity: int,
    exchange: str = "MCX",
    brokerage_per_order: float = 20.0,
) -> OrderCharges:
    """Compute itemized Angel One brokerage + statutory charges for one executed option order."""
    qty = int(quantity)
    px = float(price)
    if qty <= 0 or px <= 0:
        return ZERO_CHARGES

    side_norm = str(side or "").strip().upper()
    exch_norm = str(exchange or "MCX").strip().upper()
    turnover = px * qty

    brokerage = round(max(0.0, float(brokerage_per_order)), 2)
    stt_ctt = round(turnover * STT_CTT_SELL_RATE, 2) if side_norm in ("SELL", "EXIT", "CLOSE") else 0.0
    txn_rate = EXCHANGE_TXN_RATES.get(exch_norm, EXCHANGE_TXN_RATES["MCX"])
    exchange_txn = round(turnover * txn_rate, 2)
    sebi_fee = round(turnover * SEBI_TURNOVER_RATE, 2)
    stamp_duty = round(turnover * STAMP_DUTY_BUY_RATE, 2) if side_norm == "BUY" else 0.0
    gst = round((brokerage + exchange_txn + sebi_fee) * GST_RATE, 2)
    total = round(brokerage + stt_ctt + exchange_txn + sebi_fee + stamp_duty + gst, 2)

    return OrderCharges(
        brokerage=brokerage,
        stt_ctt=stt_ctt,
        exchange_txn_charge=exchange_txn,
        sebi_fee=sebi_fee,
        stamp_duty=stamp_duty,
        gst=gst,
        total=total,
    )

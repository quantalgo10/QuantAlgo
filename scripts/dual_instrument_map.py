#!/usr/bin/env python3
"""
QuantAlgo: Angel One + Upstox instrument mapping (Phase 1 ONLY).

- Angel `instruments` (DB or CSV export) is the Angel source of truth.
- Upstox IDs land in sibling table `broker_instrument_map` only with --apply.
- No Redis / WS / merger / orders.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import logging
import os
import re
import sys
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

LOG = logging.getLogger("quantalgo.instrument_map")

DDL = """
CREATE TABLE IF NOT EXISTS broker_instrument_map (
    logical_id              TEXT PRIMARY KEY,
    exchange                TEXT NOT NULL,
    underlying              TEXT NOT NULL,
    instrument_kind         TEXT NOT NULL CHECK (instrument_kind IN ('SPOT','FUT','OPT')),
    expiry                  DATE,
    strike                  NUMERIC(18,4) NOT NULL DEFAULT 0,
    option_type             TEXT NOT NULL DEFAULT '',
    angel_token             TEXT,
    angel_symbol            TEXT,
    upstox_instrument_key   TEXT,
    upstox_symbol           TEXT,
    angel_source_updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    upstox_source_updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    map_updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (option_type IN ('','CE','PE')),
    CHECK (instrument_kind <> 'OPT' OR option_type IN ('CE','PE'))
);
CREATE INDEX IF NOT EXISTS idx_broker_map_contract
ON broker_instrument_map(exchange, underlying, instrument_kind, expiry, strike, option_type);
CREATE UNIQUE INDEX IF NOT EXISTS uq_broker_map_angel_token
ON broker_instrument_map(angel_token) WHERE angel_token IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_broker_map_upstox_key
ON broker_instrument_map(upstox_instrument_key) WHERE upstox_instrument_key IS NOT NULL;
"""

UPSERT = """
INSERT INTO broker_instrument_map (
 logical_id, exchange, underlying, instrument_kind, expiry, strike, option_type,
 angel_token, angel_symbol, upstox_instrument_key, upstox_symbol, map_updated_at
) VALUES (
 %(logical_id)s, %(exchange)s, %(underlying)s, %(instrument_kind)s,
 %(expiry)s, %(strike)s, %(option_type)s, %(angel_token)s, %(angel_symbol)s,
 %(upstox_instrument_key)s, %(upstox_symbol)s, NOW()
)
ON CONFLICT (logical_id) DO UPDATE SET
 angel_token = COALESCE(EXCLUDED.angel_token, broker_instrument_map.angel_token),
 angel_symbol = COALESCE(EXCLUDED.angel_symbol, broker_instrument_map.angel_symbol),
 upstox_instrument_key = COALESCE(EXCLUDED.upstox_instrument_key, broker_instrument_map.upstox_instrument_key),
 upstox_symbol = COALESCE(EXCLUDED.upstox_symbol, broker_instrument_map.upstox_symbol),
 map_updated_at = NOW()
"""


def norm_key(v: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").strip().lower())


def get(row: dict, *names: str, default: Any = None) -> Any:
    indexed = {norm_key(k): v for k, v in row.items()}
    for name in names:
        value = indexed.get(norm_key(name))
        if value is not None and str(value).strip().lower() not in ("", "none", "nan", "null"):
            return value
    return default


def normalize_exchange(value: Any) -> str:
    s = str(value or "").strip().upper()
    aliases = {
        "NSECM": "NSE",
        "NSE_EQ": "NSE",
        "NSE": "NSE",
        "NFO": "NFO",
        "NSE_FO": "NFO",
        "NSEFO": "NFO",
        "BSECM": "BSE",
        "BSE_EQ": "BSE",
        "BSE": "BSE",
        "BFO": "BFO",
        "BSE_FO": "BFO",
        "BSEFO": "BFO",
        # Keep NCO distinct from MCX (Angel NCO ≠ MCX FUTCOM).
        "NCO": "NCO",
        "NSE_COM": "NCO",
        "MCX": "MCX",
        "MCX_FO": "MCX",
        "NSE_INDEX": "NSE_INDEX",
        "NSEINDEX": "NSE_INDEX",
        "BSE_INDEX": "BSE_INDEX",
    }
    return aliases.get(s, s)


def parse_expiry(value: Any):
    if value is None or str(value).strip().lower() in ("", "none", "nan", "0"):
        return None
    if isinstance(value, (date, datetime)):
        return value.date() if isinstance(value, datetime) else value
    if isinstance(value, (int, float)):
        n = int(value)
        if n > 10**12:
            n //= 1000
        if n > 10**9:
            return datetime.fromtimestamp(n, tz=timezone.utc).date()
        raise ValueError(f"Unrecognized numeric expiry: {value!r}")
    s = str(value).strip()
    if re.fullmatch(r"\d{10,13}", s):
        n = int(s)
        if n > 10**12:
            n //= 1000
        return datetime.fromtimestamp(n, tz=timezone.utc).date()
    for fmt in (
        "%Y-%m-%d",
        "%d-%b-%Y",
        "%d%b%Y",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%d-%b-%y",
    ):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"Unrecognized expiry format: {s!r}")


def parse_strike(value: Any, scale: Decimal = Decimal("1")) -> Decimal:
    if value is None or str(value).strip().lower() in ("", "none", "nan"):
        return Decimal("0")
    try:
        raw = Decimal(str(value).replace(",", "").strip())
        # Angel masters sometimes store -1 for non-option contracts.
        if raw < 0:
            return Decimal("0")
        return (raw / scale).quantize(Decimal("0.0001"))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid strike: {value!r}") from exc


def classify(kind_raw: Any, option_raw: Any = ""):
    k = str(kind_raw or "").strip().upper().replace(" ", "")
    o = str(option_raw or "").strip().upper()
    if o in ("CALL", "C"):
        o = "CE"
    elif o in ("PUT", "P"):
        o = "PE"

    # Upstox BOD JSON uses instrument_type = CE / PE / FUT / INDEX / EQ.
    # Angel uses OPTFUT/OPTIDX/FUTCOM/... — check OPT before substring "FUT"
    # so OPTFUT is never misclassified as FUT.
    if k in ("CE", "PE"):
        return "OPT", k
    if o in ("CE", "PE") or "OPT" in k or k in ("OPTION",):
        if o not in ("CE", "PE"):
            o = "CE" if k.endswith("CE") else ("PE" if k.endswith("PE") else "")
        if o not in ("CE", "PE"):
            raise ValueError("Option row has no unambiguous CE/PE right")
        return "OPT", o
    # Do NOT treat bare "F" as future — Upstox BSE_EQ uses "F" for non-futures
    # (NCDs/funds), which otherwise collapse into colliding FUT|NA|0 logical IDs.
    if k in ("FUT", "FUTURE") or k.startswith("FUT"):
        return "FUT", ""
    if k in ("INDEX", "INDICES", "SPOT", "EQ", "EQUITY", "CASH"):
        return "SPOT", ""
    raise ValueError(f"Unknown instrument type {kind_raw!r}")


def normalize_underlying(value: Any) -> str:
    s = re.sub(r"\s+", " ", str(value or "").strip().upper())
    compact = s.replace(" ", "")
    aliases = {
        "CRUDEOIL": "CRUDEOIL",
        "CRUDE OIL": "CRUDEOIL",
        "CRUDEOILM": "CRUDEOILM",
        "NIFTY50": "NIFTY",
        "NIFTY 50": "NIFTY",
        "NIFTY": "NIFTY",
        "BANKNIFTY": "BANKNIFTY",
        "BANK NIFTY": "BANKNIFTY",
        "NIFTY BANK": "BANKNIFTY",
    }
    return aliases.get(s, aliases.get(compact, compact))


def make_logical_id(exchange, underlying, kind, expiry, strike, option_type):
    exp = expiry.isoformat() if expiry else "NA"
    strike_s = format(Decimal(str(strike)).normalize(), "f")
    return f"{exchange}|{underlying}|{kind}|{exp}|{strike_s}|{option_type or '-'}"


def load_rows_file(path: str) -> list[dict]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(p)
    lower = p.name.lower()
    if lower.endswith(".json") or lower.endswith(".json.gz"):
        opener = gzip.open if lower.endswith(".gz") else open
        with opener(p, "rt", encoding="utf-8-sig") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            for k in ("data", "records", "instruments"):
                if isinstance(raw.get(k), list):
                    raw = raw[k]
                    break
        if not isinstance(raw, list):
            raise ValueError("JSON must be a list or contain data/records/instruments list")
        return [dict(x) for x in raw]
    opener = gzip.open if lower.endswith(".gz") else open
    with opener(p, "rt", encoding="utf-8-sig", newline="") as f:
        return [dict(r) for r in csv.DictReader(f)]


def sanitize_database_url(url: str) -> str:
    return (
        url.replace("postgresql+psycopg2://", "postgresql://")
        .replace("postgres+psycopg2://", "postgresql://")
        .replace("postgresql+psycopg://", "postgresql://")
    )


def _db_connect_kwargs() -> dict:
    """Build psycopg/psycopg2 kwargs — never embed passwords in a URL string."""
    from urllib.parse import unquote, urlparse

    # Prefer discrete DB_* vars (QuantAlgo .env). Special chars in passwords stay literal.
    if any(os.getenv(k) for k in ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")):
        return {
            "host": os.getenv("DB_HOST", "localhost"),
            "port": int(os.getenv("DB_PORT", "5432")),
            "dbname": os.getenv("DB_NAME", "quantalgo_db"),
            "user": os.getenv("DB_USER", "postgres"),
            "password": os.getenv("DB_PASSWORD", ""),
        }

    url = os.environ.get("DATABASE_URL")
    if url:
        u = urlparse(sanitize_database_url(url))
        return {
            "host": u.hostname or "localhost",
            "port": u.port or 5432,
            "dbname": (u.path or "/quantalgo_db").lstrip("/") or "quantalgo_db",
            "user": unquote(u.username) if u.username else "postgres",
            "password": unquote(u.password) if u.password else "",
        }

    return {
        "host": "localhost",
        "port": 5432,
        "dbname": "quantalgo_db",
        "user": "postgres",
        "password": "postgres",
    }


def connect_db():
    params = _db_connect_kwargs()
    try:
        import psycopg

        return psycopg.connect(**params)
    except ImportError:
        try:
            import psycopg2

            return psycopg2.connect(**params)
        except ImportError as exc:
            raise RuntimeError('Install PostgreSQL driver: pip install "psycopg[binary]"') from exc


def table_columns(cur, table: str) -> set[str]:
    cur.execute(
        """
        SELECT column_name FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = %s
    """,
        (table,),
    )
    return {r[0] for r in cur.fetchall()}


def _angel_row_from_fields(token, symbol, name, expiry, strike, itype, exch, strike_scale: Decimal):
    exchange = normalize_exchange(exch)
    raw_kind = str(itype or "").upper()
    symbol_u = str(symbol or "").upper()
    under = normalize_underlying(name)

    # Angel index rows often have blank instrumenttype (e.g. NIFTY token 26000).
    if not raw_kind.strip():
        if under in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX") and exchange in (
            "NSE",
            "BSE",
        ):
            raw_kind = "INDEX"
            exchange = "NSE_INDEX" if exchange == "NSE" else "BSE_INDEX"
        else:
            raise ValueError("Blank instrumenttype")

    opt = ""
    if raw_kind.startswith("OPT"):
        m = re.search(r"(CE|PE)$", symbol_u)
        opt = m.group(1) if m else ""
    kind, opt = classify(raw_kind, opt)
    exp = parse_expiry(expiry)
    st = parse_strike(strike, strike_scale)
    if kind == "SPOT":
        exp, st, opt = None, Decimal("0"), ""
        if exchange == "NSE":
            exchange = "NSE_INDEX"
    elif kind == "FUT":
        st, opt = Decimal("0"), ""
    elif kind == "OPT":
        if not exp or not opt:
            raise ValueError("Option row requires expiry and CE/PE")
        if st <= 0:
            raise ValueError(f"Option row has missing/zero strike: {strike!r}")
    if not under or not exchange:
        raise ValueError("Missing underlying/exchange")
    lid = make_logical_id(exchange, under, kind, exp, st, opt)
    return {
        "logical_id": lid,
        "exchange": exchange,
        "underlying": under,
        "instrument_kind": kind,
        "expiry": exp,
        "strike": st,
        "option_type": opt,
        "angel_token": str(token),
        "angel_symbol": str(symbol),
        "upstox_instrument_key": None,
        "upstox_symbol": None,
    }


def read_angel_from_csv(path: str, strike_scale: Decimal) -> tuple[list[dict], dict]:
    rows_raw = load_rows_file(path)
    output, skipped = [], 0
    for row in rows_raw:
        try:
            output.append(
                _angel_row_from_fields(
                    get(row, "token"),
                    get(row, "symbol"),
                    get(row, "name"),
                    get(row, "expiry"),
                    get(row, "strike"),
                    get(row, "instrumenttype", "instrument_type"),
                    get(row, "exch_seg", "exchange"),
                    strike_scale,
                )
            )
        except Exception as e:
            skipped += 1
            LOG.debug("Skip Angel CSV row %s: %s", get(row, "token"), e)
    return output, {"angel_skipped": skipped, "angel_loaded": len(output)}


def read_angel_instruments(cur, strike_scale: Decimal) -> tuple[list[dict], dict]:
    cols = table_columns(cur, "instruments")
    required = {"token", "symbol", "name", "expiry", "strike", "instrumenttype", "exch_seg"}
    missing = required - cols
    if missing:
        raise RuntimeError(
            "Existing public.instruments schema does not match the known QuantAlgo schema. "
            f"Missing columns: {sorted(missing)}; actual columns: {sorted(cols)}. "
            "Stop here and adapt the SELECT explicitly; no guessed schema is used."
        )
    cur.execute(
        """
        SELECT token, symbol, name, expiry, strike, instrumenttype, exch_seg
        FROM instruments
        WHERE token IS NOT NULL AND symbol IS NOT NULL
    """
    )
    output, skipped = [], 0
    for token, symbol, name, expiry, strike, itype, exch in cur.fetchall():
        try:
            output.append(
                _angel_row_from_fields(token, symbol, name, expiry, strike, itype, exch, strike_scale)
            )
        except Exception as e:
            skipped += 1
            LOG.debug("Skip Angel row token=%s symbol=%s: %s", token, symbol, e)
    return output, {"angel_skipped": skipped, "angel_loaded": len(output)}


def normalize_upstox_row(row: dict, strike_scale: Decimal) -> dict:
    key = get(row, "instrument_key", "instrumentKey", "exchange_token_key")
    if not key:
        raise ValueError("Missing Upstox instrument_key")
    symbol = str(get(row, "trading_symbol", "tradingsymbol", "symbol", default="") or "")
    # Prefer segment (NSE_FO / MCX_FO / NSE_INDEX) over coarse exchange (NSE/MCX).
    exchange_raw = get(row, "segment", "exchange_segment", "exchange")
    exchange = normalize_exchange(exchange_raw)
    kind_raw = get(row, "instrument_type", "instrumenttype", "type")
    opt_raw = get(row, "option_type", "right", "cp_type", default="")
    kind, opt = classify(kind_raw, opt_raw)
    underlying_raw = get(
        row, "underlying_symbol", "asset_symbol", "underlying", "name", "root"
    )
    if not underlying_raw:
        raise ValueError("Missing explicit underlying_symbol/underlying/name/root")
    under = normalize_underlying(underlying_raw)
    exp = parse_expiry(get(row, "expiry", "expiry_date", "expiration", "last_trading_date"))
    strike = parse_strike(
        get(row, "strike_price", "strike", "strikeprice", default="0"), strike_scale
    )
    if kind == "SPOT":
        exp, strike, opt = None, Decimal("0"), ""
        # Only index rows belong on NSE_INDEX/BSE_INDEX. Equity EQ stays NSE/BSE.
        kind_raw_u = str(kind_raw or "").strip().upper()
        if kind_raw_u in ("INDEX", "INDICES") or str(exchange_raw or "").upper() in (
            "NSE_INDEX",
            "BSE_INDEX",
        ):
            if exchange in ("NSE", "NSE_INDEX"):
                exchange = "NSE_INDEX"
            elif exchange in ("BSE", "BSE_INDEX"):
                exchange = "BSE_INDEX"
        elif kind_raw_u in ("EQ", "EQUITY", "CASH"):
            # Equity identity is trading_symbol (series-unique), not company name —
            # same issuer can have multiple ISINs/series.
            if exchange in ("NSE_INDEX", "BSE_INDEX"):
                exchange = "NSE" if exchange == "NSE_INDEX" else "BSE"
            ts = re.sub(r"\s+", "", symbol.upper()) if symbol else ""
            if not ts:
                raise ValueError("Equity row missing trading_symbol")
            under = ts
    elif kind == "FUT":
        strike, opt = Decimal("0"), ""
    elif kind == "OPT":
        if not exp or not opt:
            raise ValueError("Option row requires expiry and CE/PE")
        if strike <= 0:
            raise ValueError(
                f"Option row has missing/zero strike: {get(row, 'strike_price', 'strike')!r}"
            )
    lid = make_logical_id(exchange, under, kind, exp, strike, opt)
    return {
        "logical_id": lid,
        "exchange": exchange,
        "underlying": under,
        "instrument_kind": kind,
        "expiry": exp,
        "strike": strike,
        "option_type": opt,
        "upstox_instrument_key": str(key),
        "upstox_symbol": symbol,
    }


def _focus_report(both: list[dict]) -> dict:
    def pick(pred, limit=5):
        out = []
        for r in both:
            if pred(r):
                out.append(
                    {
                        "logical_id": r["logical_id"],
                        "angel_token": r["angel_token"],
                        "upstox_instrument_key": r["upstox_instrument_key"],
                        "angel_symbol": r.get("angel_symbol"),
                        "upstox_symbol": r.get("upstox_symbol"),
                    }
                )
            if len(out) >= limit:
                break
        return out

    return {
        "CRUDEOIL_MCX_FUT": pick(
            lambda r: r["underlying"] == "CRUDEOIL"
            and r["exchange"] == "MCX"
            and r["instrument_kind"] == "FUT"
        ),
        "CRUDEOIL_MCX_OPT": pick(
            lambda r: r["underlying"] == "CRUDEOIL"
            and r["exchange"] == "MCX"
            and r["instrument_kind"] == "OPT"
        ),
        "NIFTY_SPOT": pick(
            lambda r: r["underlying"] == "NIFTY" and r["instrument_kind"] == "SPOT"
        ),
        "NIFTY_OPT": pick(
            lambda r: r["underlying"] == "NIFTY"
            and r["exchange"] == "NFO"
            and r["instrument_kind"] == "OPT"
        ),
        "NIFTY_FUT": pick(
            lambda r: r["underlying"] == "NIFTY"
            and r["exchange"] == "NFO"
            and r["instrument_kind"] == "FUT"
        ),
    }


def join_maps(angel_rows: list[dict], up_rows: list[dict]):
    angel_by_id = {}
    angel_dupes = []
    for r in angel_rows:
        if r["logical_id"] in angel_by_id:
            angel_dupes.append(r["logical_id"])
        else:
            angel_by_id[r["logical_id"]] = r
    collisions = sorted(set(angel_dupes))
    if collisions:
        raise RuntimeError(
            f"{len(collisions)} duplicate Angel logical contracts found. "
            f"Examples: {collisions[:10]}. Refusing ambiguous mapping."
        )

    up_by_id = {r["logical_id"]: r for r in up_rows}
    joined, angel_only, up_only = [], [], []
    for lid, a in angel_by_id.items():
        u = up_by_id.get(lid)
        row = dict(a)
        if u:
            row["upstox_instrument_key"] = u["upstox_instrument_key"]
            row["upstox_symbol"] = u["upstox_symbol"]
        else:
            angel_only.append(lid)
        joined.append(row)
    for lid, u in up_by_id.items():
        if lid not in angel_by_id:
            up_only.append(lid)
            joined.append({**u, "angel_token": None, "angel_symbol": None})
    both = [r for r in joined if r.get("angel_token") and r.get("upstox_instrument_key")]
    return joined, both, angel_only, up_only, collisions


def build(args):
    strike_scale = Decimal(str(args.angel_strike_scale))
    up_scale = Decimal(str(args.upstox_strike_scale))

    conn = None
    if args.angel_csv:
        angel_rows, counts = read_angel_from_csv(args.angel_csv, strike_scale)
    else:
        conn = connect_db()
        with conn.cursor() as cur:
            angel_rows, counts = read_angel_instruments(cur, strike_scale)

    up_rows, up_skipped, up_idempotent = [], 0, 0
    seen_up: dict[str, str] = {}  # logical_id -> upstox_instrument_key
    up_conflicts: list[dict] = []
    for raw in load_rows_file(args.upstox):
        try:
            item = normalize_upstox_row(raw, up_scale)
            lid = item["logical_id"]
            key = item["upstox_instrument_key"]
            if lid in seen_up:
                if seen_up[lid] == key:
                    up_idempotent += 1
                    continue
                up_conflicts.append(
                    {
                        "logical_id": lid,
                        "first_upstox_instrument_key": seen_up[lid],
                        "conflict_upstox_instrument_key": key,
                    }
                )
                continue
            seen_up[lid] = key
            up_rows.append(item)
        except Exception as e:
            up_skipped += 1
            LOG.debug("Skip Upstox row %s: %s", get(raw, "instrument_key"), e)

    if up_conflicts:
        raise RuntimeError(
            f"{len(up_conflicts)} conflicting Upstox logical contracts found "
            f"(same logical_id, different instrument_key). "
            f"Examples: {up_conflicts[:10]}. Refusing ambiguous mapping."
        )

    joined, both, angel_only, up_only, collisions = join_maps(angel_rows, up_rows)
    report = {
        **counts,
        "upstox_loaded": len(up_rows),
        "upstox_skipped": up_skipped,
        "upstox_idempotent_duplicates": up_idempotent,
        "upstox_conflicting_duplicates": 0,
        "angel_duplicate_logical_ids": len(collisions),
        "matched_dual_id": len(both),
        "angel_only": len(angel_only),
        "upstox_only": len(up_only),
        "total_union": len(joined),
        "focus": _focus_report(both),
        "dual_examples": [
            {
                "logical_id": r["logical_id"],
                "angel_token": r["angel_token"],
                "upstox_instrument_key": r["upstox_instrument_key"],
            }
            for r in both[:12]
        ],
    }
    # Compact review payload (requested inspection fields).
    review = {
        "matched_dual_id": report["matched_dual_id"],
        "angel_only": report["angel_only"],
        "upstox_only": report["upstox_only"],
        "upstox_skipped": report["upstox_skipped"],
        "focus": report["focus"],
    }
    print(json.dumps(report, indent=2, default=str))
    print("\n=== REVIEW FIELDS ===")
    print(json.dumps(review, indent=2, default=str))

    if not args.apply:
        print("\nDRY RUN ONLY — database not modified. Re-run with --apply to upsert.")
        if conn is not None:
            conn.close()
        return

    if args.angel_csv and conn is None:
        conn = connect_db()
    assert conn is not None
    try:
        with conn.cursor() as cur:
            cur.execute(DDL)
            for row in joined:
                cur.execute(UPSERT, row)
        conn.commit()
        print("\nApplied broker mappings to PostgreSQL table broker_instrument_map.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def resolve(args):
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT logical_id, angel_token, upstox_instrument_key,
                       angel_symbol, upstox_symbol
                FROM broker_instrument_map WHERE logical_id = %s
            """,
                (args.logical_id,),
            )
            row = cur.fetchone()
            if not row:
                raise LookupError(f"No mapping for logical_id={args.logical_id}")
            print(
                json.dumps(
                    {
                        "logical_id": row[0],
                        "angel_token": row[1],
                        "upstox_instrument_key": row[2],
                        "angel_symbol": row[3],
                        "upstox_symbol": row[4],
                    },
                    indent=2,
                )
            )
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="QuantAlgo dual-broker instrument map Phase 1")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="Build mapping from Angel instruments + Upstox dump")
    b.add_argument("--upstox", required=True, help="Upstox CSV/CSV.GZ/JSON/JSON.GZ instruments file")
    b.add_argument(
        "--angel-csv",
        help="Optional Angel instruments CSV export (token,symbol,name,expiry,strike,instrumenttype,exch_seg)",
    )
    b.add_argument(
        "--angel-strike-scale",
        type=Decimal,
        required=True,
        help="Angel strike divisor: use 1 if DB already human-scale (QuantAlgo loader)",
    )
    b.add_argument(
        "--upstox-strike-scale",
        type=Decimal,
        default=Decimal("1"),
        help="Upstox strike divisor; normally 1",
    )
    b.add_argument("--apply", action="store_true", help="Create/upsert broker_instrument_map")
    r = sub.add_parser("resolve", help="Resolve a canonical logical_id")
    r.add_argument("--logical-id", required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "build":
        if args.angel_strike_scale <= 0 or args.upstox_strike_scale <= 0:
            parser.error("Strike scales must be positive")
        if args.apply and not args.angel_csv and not os.environ.get("DATABASE_URL") and not os.getenv("DB_HOST"):
            # still allow DB_* defaults
            pass
        build(args)
    else:
        resolve(args)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        LOG.exception("FAILED: %s", exc)
        sys.exit(1)

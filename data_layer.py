"""
data_layer.py — unified data ingestion.

Standard output schema (all other modules expect exactly these columns):
  timestamp, price, bid_vol, ask_vol, traded_vol,
  book_bid_size, book_ask_size, session, is_news_window

Priority order in load_data():
  0. dxFeed       (direct WebSocket via dxLink — pip install websockets)
  1. Bookmap API  (live addon feed or .bmf historical replay via bookmap package)
  2. Bookmap BMF  (binary file — requires Bookmap desktop + addon enabled)
  3. Bookmap CSV  (legacy — Bookmap no longer exports raw CSV natively)
  4. Futu DB      (recorded via monitor.py collect)
  5. Synthetic    (demo / testing)
"""

from __future__ import annotations
import sqlite3
from datetime import time as dtime
from pathlib import Path
import pandas as pd
import numpy as np

from config import FUTU_DB, SESSIONS, DATA_DIR

REQUIRED_COLS = [
    "timestamp", "price", "bid_vol", "ask_vol",
    "traded_vol", "book_bid_size", "book_ask_size",
    "session", "is_news_window",
]


# ── Session tagging ───────────────────────────────────────────────────────────

def tag_sessions(df: pd.DataFrame, market: str = "HK") -> pd.DataFrame:
    rules = SESSIONS.get(market, SESSIONS["HK"])
    h     = df["timestamp"].dt.hour + df["timestamp"].dt.minute / 60
    df    = df.copy()
    df["session"] = "overnight"
    for name, (lo, hi) in rules.items():
        df.loc[(h >= lo) & (h < hi), "session"] = name
    return df


# ── Validation ────────────────────────────────────────────────────────────────

def validate(df: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    for c in ["bid_vol", "ask_vol", "traded_vol", "book_bid_size", "book_ask_size"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)
    df["price"]          = pd.to_numeric(df["price"], errors="coerce")
    df["is_news_window"] = df["is_news_window"].astype(bool)
    return df.sort_values("timestamp").reset_index(drop=True)


# ── Source 0: dxFeed (direct WebSocket via dxLink) ───────────────────────────

def load_dxfeed(
    symbols: list[str],
    ws_url: str,
    token: str,
    market: str = "US",
    timeout: float | None = None,
) -> pd.DataFrame:
    """
    Stream TimeAndSale + Quote events from dxFeed via the dxLink WebSocket API.

    Prerequisites
    ─────────────
    • pip install websockets
    • dxFeed token from Bookmap → Connections → dxFeed Realtime → gear icon
      OR set DXFEED_TOKEN = "demo" for the delayed public feed

    Parameters
    ──────────
    symbols   dxFeed symbols, e.g. ["/NQ:XCME", "/ES:XCME"]
    ws_url    dxLink WebSocket URL (see DXFEED_WS_URL in config.py)
    token     dxFeed API token   (see DXFEED_TOKEN in config.py)
    market    "US" or "HK" — for session tagging
    timeout   seconds to collect before returning (None = Ctrl-C to stop)
    """
    from dxfeed_adapter import DxFeedAdapter

    adapter = DxFeedAdapter(
        symbols=symbols,
        ws_url=ws_url,
        token=token,
        market=market,
    )
    return adapter.collect_historical(timeout=timeout)


# ── Source 1: Bookmap Python API (live feed or .bmf historical replay) ───────

def load_bookmap_api(
    alias: str,
    market: str = "US",
    recording_date: str | None = None,
    timeout: float | None = None,
) -> pd.DataFrame:
    """
    Collect historical data from a Bookmap .bmf replay via the Python addon API.

    Prerequisites
    ─────────────
    • pip install bookmap
    • Bookmap desktop must be running
    • Register this project as a Python Add-On in Bookmap → Strategies → Add-Ons

    Parameters
    ──────────
    alias           Bookmap instrument alias, e.g. "NQ@CME"
    market          "US" or "HK" — for session tagging
    recording_date  "YYYY-MM-DD" of the recording (required — used to build
                    synthetic timestamps so session tagging is correct)
    timeout         seconds to wait before giving up (None = wait for Ctrl-C)
    """
    from bookmap_adapter import BookmapAdapter

    adapter = BookmapAdapter(
        alias=alias,
        market=market,
        recording_date=recording_date,
    )
    return adapter.collect_historical(timeout=timeout)


# ── Source 1: Bookmap BMF (binary) ───────────────────────────────────────────

def load_bookmap_bmf(path: str, market: str = "US") -> pd.DataFrame:
    """
    Load a Bookmap .bmf recording file.

    BMF is Bookmap's proprietary binary format — there is no official public
    Python parser. This function converts it to CSV first using one of two paths
    (tried in order):

    PATH A — Bookmap's built-in CSV export (recommended, always works):
      1. Open Bookmap and load the .bmf file (File → Open Recording)
      2. Let it replay to the end (or skip to end)
      3. Go to Tools → Export → Export to CSV
      4. Save next to the .bmf file with the same name but .csv extension
      5. Call this function again — it will find the .csv automatically

    PATH B — Bookmap's command-line exporter (if you have it installed):
      java -jar bookmap-exporter.jar --input file.bmf --output file.csv

    If neither CSV exists yet, this function raises FileNotFoundError with
    instructions printed to the console.
    """
    bmf_path = Path(path)
    # Look for a CSV sitting next to the BMF with the same stem
    csv_candidates = [
        bmf_path.with_suffix(".csv"),
        bmf_path.parent / (bmf_path.stem + "_export.csv"),
        bmf_path.parent / (bmf_path.stem + "_trades.csv"),
    ]
    csv_path = next((p for p in csv_candidates if p.exists()), None)

    if csv_path is None:
        print("\n" + "="*60)
        print("BMF → CSV CONVERSION NEEDED")
        print("="*60)
        print(f"File: {bmf_path}")
        print("""
Bookmap's .bmf format is proprietary binary. Export to CSV first:

  IN BOOKMAP (easiest):
    1. File → Open Recording → select your .bmf file
    2. Let replay run to the end  (or press the >> skip-to-end button)
    3. Tools → Export → Export Trades to CSV
       (save as the same filename with .csv extension next to the .bmf)
    4. Re-run your script

  COMMAND LINE (if Bookmap CLI exporter is installed):
    java -jar /path/to/bookmap-exporter.jar \\
         --input "{bmf}" \\
         --output "{csv}"

  WHAT TO EXPORT:
    ✅ "Trades" export  — has timestamp, price, size, direction
    ✅ "Level 1" export — adds best bid/ask sizes
    ❌ "Full L2" export — very large, not needed for this system
""".format(bmf=bmf_path, csv=bmf_path.with_suffix(".csv")))
        print("="*60 + "\n")
        raise FileNotFoundError(
            f"No CSV found for {bmf_path.name}. "
            "Export from Bookmap first (see instructions above)."
        )

    print(f"BMF: loading exported CSV from {csv_path.name}")
    return load_bookmap_csv(str(csv_path), market=market)


# ── Source 2: Bookmap CSV ─────────────────────────────────────────────────────

def load_bookmap_csv(path: str, market: str = "US") -> pd.DataFrame:
    """
    Load a Bookmap CSV export.
    Adapt the rename map to match your actual Bookmap export column names.
    """
    df = pd.read_csv(path)
    df.columns = df.columns.str.strip().str.lower().str.replace(" ", "_")

    remap = {}
    for candidates, target in [
        (["time", "datetime", "date_time"], "timestamp"),
        (["bidvolume", "bid_volume"],        "bid_vol"),
        (["askvolume", "ask_volume"],         "ask_vol"),
        (["volume", "tradedvol"],             "traded_vol"),
        (["bidsize", "bid_size"],             "book_bid_size"),
        (["asksize", "ask_size"],             "book_ask_size"),
    ]:
        for c in candidates:
            if c in df.columns and target not in df.columns:
                remap[c] = target

    df = df.rename(columns=remap)

    if "bid_vol" not in df.columns and "trade_side" in df.columns:
        df["bid_vol"] = df.apply(
            lambda r: r["traded_vol"] if str(r["trade_side"]).upper() in ("BUY","B") else 0, axis=1
        )
        df["ask_vol"] = df["traded_vol"] - df["bid_vol"]

    if "is_news_window" not in df.columns:
        df["is_news_window"] = False

    df = tag_sessions(df, market)
    print(f"Bookmap CSV: {len(df):,} ticks")
    return validate(df)


# ── Source 3: Futu recorded DB ────────────────────────────────────────────────

def load_futu_db(
    symbol: str,
    start_date: str | None = None,
    end_date:   str | None = None,
    market: str = "HK",
    db_path: Path = FUTU_DB,
) -> pd.DataFrame:
    if not db_path.exists():
        raise FileNotFoundError(
            f"Futu DB not found at {db_path}\n"
            "Run:  python3 monitor.py collect --symbol HK.00700"
        )
    conn = sqlite3.connect(str(db_path))
    sql  = "SELECT * FROM ticks WHERE symbol=?"
    args: list = [symbol]
    if start_date:
        sql += " AND timestamp>=?"; args.append(start_date)
    if end_date:
        sql += " AND timestamp<=?"; args.append(end_date)
    df = pd.read_sql_query(sql + " ORDER BY timestamp", conn, params=args)
    conn.close()
    if df.empty:
        raise ValueError(f"No data for {symbol} in Futu DB")
    if "is_news_window" not in df.columns:
        df["is_news_window"] = False
    if "session" not in df.columns:
        df = tag_sessions(df, market)
    print(f"Futu DB: {len(df):,} ticks for {symbol}")
    return validate(df)


# ── Source 4: Synthetic (demo / tests) ───────────────────────────────────────

def generate_synthetic(days: int = 30, seed: int = 42) -> pd.DataFrame:
    from data_generator import generate_bookmap_data
    return generate_bookmap_data(days=days, seed=seed)


# ── Auto-loader ───────────────────────────────────────────────────────────────

def load_data(
    dxfeed_symbols: list[str] | None = None,
    dxfeed_ws_url:  str | None = None,
    dxfeed_token:   str | None = None,
    dxfeed_timeout: float | None = None,
    bookmap_alias:  str | None = None,
    bookmap_date:   str | None = None,
    bookmap_csv:    str | None = None,
    bookmap_bmf:    str | None = None,
    futu_symbol:    str | None = None,
    futu_start:     str | None = None,
    futu_end:       str | None = None,
    synthetic_days: int = 30,
    market: str = "US",
) -> pd.DataFrame:
    """Priority: dxFeed > Bookmap API > Bookmap BMF > Bookmap CSV > Futu DB > Synthetic."""
    if dxfeed_symbols:
        return load_dxfeed(dxfeed_symbols, dxfeed_ws_url, dxfeed_token,
                           market=market, timeout=dxfeed_timeout)
    if bookmap_alias:
        return load_bookmap_api(bookmap_alias, market, recording_date=bookmap_date)
    if bookmap_bmf:
        return load_bookmap_bmf(bookmap_bmf, market)
    if bookmap_csv:
        return load_bookmap_csv(bookmap_csv, market)
    if futu_symbol:
        return load_futu_db(futu_symbol, futu_start, futu_end, market)
    print("No data source — using synthetic demo data")
    return generate_synthetic(days=synthetic_days)

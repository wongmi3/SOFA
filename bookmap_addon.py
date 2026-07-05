"""
bookmap_addon.py — standalone Bookmap Python Add-On entry point.

TWO WAYS TO USE THIS
────────────────────

WAY 1 — Bookmap launches this file (Strategies → Add-Ons → + → Python Add-On)
  • In Bookmap: Strategies → Add-Ons → + → Python Add-On
  • When Bookmap asks for a file, browse to THIS file (bookmap_addon.py)
  • Bookmap will run this script in its own process
  • Ticks are written to:  data/bookmap_ticks.csv  (appended, not overwritten)
  • Press Ctrl-C or disable the addon in Bookmap to stop

WAY 2 — You run this script; it connects to running Bookmap automatically
  python3 bookmap_addon.py
  (No UI registration needed — Bookmap will prompt "Allow Python addon?")

Either way, Bookmap must be open with the target instrument loaded.
"""

from __future__ import annotations

import csv
import os
import sys
import threading
from collections import defaultdict
from pathlib import Path

# ── Make the project importable even when Bookmap runs this file ──────────────
_HERE = Path(__file__).parent.resolve()
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import bookmap as bm

# ── Config (read from config.py if available, else use defaults) ──────────────
try:
    from config import BOOKMAP_ALIAS, BOOKMAP_LIVE_ALIASES, DATA_DIR
    _ALIASES = [item["alias"] for item in BOOKMAP_LIVE_ALIASES] if BOOKMAP_LIVE_ALIASES else [BOOKMAP_ALIAS]
    _OUT_DIR = DATA_DIR
except Exception:
    _ALIASES = ["NQ@CME"]
    _OUT_DIR = _HERE / "data"

_OUT_DIR.mkdir(exist_ok=True)
_OUT_FILE = _OUT_DIR / "bookmap_ticks.csv"

# ── Global state ──────────────────────────────────────────────────────────────
_pips:      dict[str, float] = {}
_size_mult: dict[str, float] = {}
_book:      dict[str, dict]  = defaultdict(dict)
_book_lock = threading.Lock()
_csv_lock  = threading.Lock()
_writer    = None
_file_handle = None


def _open_csv():
    global _writer, _file_handle
    new_file = not _OUT_FILE.exists()
    _file_handle = open(_OUT_FILE, "a", newline="", buffering=1)
    _writer = csv.writer(_file_handle)
    if new_file:
        _writer.writerow([
            "alias", "timestamp", "price",
            "bid_vol", "ask_vol", "traded_vol",
            "book_bid_size", "book_ask_size",
        ])
    print(f"[bookmap_addon] Writing ticks → {_OUT_FILE}", flush=True)


def _bbo_totals(alias: str) -> tuple[int, int]:
    sm = _size_mult.get(alias, 1.0)
    book = _book[alias]
    bid = int(sum(v for (b, _), v in book.items() if b)     / sm)
    ask = int(sum(v for (b, _), v in book.items() if not b) / sm)
    return bid, ask


# ── Bookmap callbacks ─────────────────────────────────────────────────────────

def on_subscribe(addon, alias, full_name, is_crypto,
                 pips, size_multiplier, instrument_multiplier, supported_features):
    _pips[alias]      = pips
    _size_mult[alias] = size_multiplier
    bm.add_depth_handler(addon, alias, on_depth)
    bm.add_trades_handler(addon, alias, on_trade)
    print(f"[bookmap_addon] Subscribed: {alias}  pips={pips}  size_mult={size_multiplier}", flush=True)


def on_unsubscribe(addon, alias):
    print(f"[bookmap_addon] Unsubscribed: {alias}", flush=True)


def on_depth(addon, alias, is_bid, price_level, size_level):
    with _book_lock:
        key = (is_bid, price_level)
        if size_level == 0:
            _book[alias].pop(key, None)
        else:
            _book[alias][key] = size_level


def on_trade(addon, alias, price_level, size_level, is_otc,
             is_bid, is_execution_start, is_execution_end,
             aggressor_order_id, passive_order_id):
    if is_otc:
        return

    import pandas as pd  # local import — pandas may not be installed in all envs
    pips = _pips.get(alias, 1.0)
    sm   = _size_mult.get(alias, 1.0)

    price = price_level * pips
    size  = max(1, int(round(size_level / sm)))
    ts    = pd.Timestamp.now()

    with _book_lock:
        bid_book, ask_book = _bbo_totals(alias)

    row = [
        alias,
        ts.isoformat(),
        f"{price:.6f}",
        size if is_bid else 0,
        0 if is_bid else size,
        size,
        bid_book,
        ask_book,
    ]

    with _csv_lock:
        if _writer is not None:
            _writer.writerow(row)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("[bookmap_addon] Starting — connecting to Bookmap desktop...", flush=True)
    print(f"[bookmap_addon] Watching aliases: {_ALIASES}", flush=True)
    print(f"[bookmap_addon] Output file: {_OUT_FILE}", flush=True)
    print("[bookmap_addon] Press Ctrl-C to stop\n", flush=True)

    _open_csv()

    addon = bm.create_addon()
    bm.start_addon(addon, on_subscribe, on_unsubscribe)

    try:
        bm.wait_until_addon_is_turned_off(addon)
    except KeyboardInterrupt:
        print("\n[bookmap_addon] Stopped by user", flush=True)
    finally:
        if _file_handle:
            _file_handle.close()
        print(f"[bookmap_addon] Ticks saved to {_OUT_FILE}", flush=True)

"""
bookmap_adapter.py — Bookmap Python API adapter.

Prerequisites
─────────────
1. pip install bookmap
2. Bookmap desktop must be running with the target instrument open.
3. Register this project as a Python Add-On inside Bookmap:
      Strategies → Add-Ons → + → Python Add-On → point at this directory

Two operating modes
───────────────────
BATCH (historical) — collect every trade from a .bmf replay into a DataFrame:

    adapter = BookmapAdapter("NQ@CME", market="US", recording_date="2024-01-15")
    df = adapter.collect_historical()   # blocks until addon disabled or Ctrl-C

LIVE — push incoming ticks into the LiveMonitor's TickBuffer:

    adapter = BookmapAdapter("NQ@CME", market="US", tick_buffer=buf)
    adapter.start_live()                # non-blocking background thread

Timestamp handling
──────────────────
The Bookmap Python API does not pass wall-clock timestamps to trade/depth
callbacks.  Strategy:
  • LIVE mode  → pd.Timestamp.now() at the moment each trade event fires.
                 Accurate to within one event loop cycle (~ms).
  • BATCH mode → synthetic: recording_date 00:00:00 + N×100 ms per trade.
                 Preserves ordering and allows correct session tagging when the
                 caller supplies the right recording_date.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Optional

import pandas as pd

from data_layer import tag_sessions, validate


class BookmapAdapter:
    """
    Thin wrapper around the Bookmap Python API.

    Parameters
    ----------
    alias           Bookmap instrument alias, e.g. "NQ@CME", "ES@CME"
    market          "US" or "HK" — used for session tagging
    recording_date  "YYYY-MM-DD" — required for batch/historical mode
    tick_buffer     TickBuffer instance — required for live mode
    """

    def __init__(
        self,
        alias: str,
        market: str = "US",
        recording_date: Optional[str] = None,
        tick_buffer=None,
    ):
        self.alias = alias
        self.market = market
        self._tick_buffer = tick_buffer

        self._base_ts: Optional[pd.Timestamp] = (
            pd.Timestamp(recording_date) if recording_date else None
        )

        # Instrument metadata populated in the subscribe callback
        self._pips: dict[str, float] = {}
        self._size_mult: dict[str, float] = {}

        # Order book state: (is_bid, price_level) -> size_level
        self._book: dict[str, dict] = defaultdict(dict)
        self._book_lock = threading.Lock()

        # Batch-mode accumulator
        self._ticks: list[dict] = []
        self._tick_count = 0          # drives synthetic timestamp offset
        self._ticks_lock = threading.Lock()

        self._done = threading.Event()
        self._addon = None

    # ── Bookmap callbacks ─────────────────────────────────────────────────────

    def _on_subscribe(
        self,
        addon,
        alias: str,
        full_name: str,
        is_crypto: bool,
        pips: float,
        size_multiplier: float,
        instrument_multiplier: float,
        supported_features: dict,
    ) -> None:
        import bookmap as bm

        self._pips[alias] = pips
        self._size_mult[alias] = size_multiplier

        bm.add_depth_handler(addon, alias, self._on_depth)
        bm.add_trades_handler(addon, alias, self._on_trade)

        print(
            f"[Bookmap] Subscribed: {alias}  pips={pips}  size_mult={size_multiplier}",
            flush=True,
        )

    def _on_unsubscribe(self, addon, alias: str) -> None:
        print(f"[Bookmap] Unsubscribed: {alias}", flush=True)
        self._done.set()

    def _on_depth(
        self,
        addon,
        alias: str,
        is_bid: bool,
        price_level: int,
        size_level: int,
    ) -> None:
        """Maintain a full order-book snapshot so trades carry book totals."""
        with self._book_lock:
            book = self._book[alias]
            key = (is_bid, price_level)
            if size_level == 0:
                book.pop(key, None)
            else:
                book[key] = size_level

        if self._tick_buffer is not None:
            size_mult = self._size_mult.get(alias, 1.0)
            with self._book_lock:
                bid_total, ask_total = self._bbo_totals(alias, size_mult)
            self._tick_buffer.update_book(alias, bid_total, ask_total)

    def _on_trade(
        self,
        addon,
        alias: str,
        price_level: float,
        size_level: int,
        is_otc: bool,
        is_bid: bool,
        is_execution_start: bool,
        is_execution_end: bool,
        aggressor_order_id: Optional[str],
        passive_order_id: Optional[str],
    ) -> None:
        if is_otc:
            return

        pips      = self._pips.get(alias, 1.0)
        size_mult = self._size_mult.get(alias, 1.0)

        price = price_level * pips
        size  = max(1, int(round(size_level / size_mult)))

        ts = self._make_timestamp()

        with self._book_lock:
            bid_total, ask_total = self._bbo_totals(alias, size_mult)

        tick = {
            "timestamp":     ts,
            "price":         price,
            "bid_vol":       size if is_bid else 0,
            "ask_vol":       0 if is_bid else size,
            "traded_vol":    size,
            "book_bid_size": bid_total,
            "book_ask_size": ask_total,
            "session":       "RTH_mid",
            "is_news_window": False,
        }

        if self._tick_buffer is not None:
            self._tick_buffer.push_tick(alias, tick)
        else:
            with self._ticks_lock:
                self._ticks.append(tick)
                self._tick_count += 1

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _bbo_totals(self, alias: str, size_mult: float) -> tuple[int, int]:
        """Sum bid and ask sizes from the current book snapshot."""
        book = self._book[alias]
        bid = int(sum(v for (b, _), v in book.items() if b)     / size_mult)
        ask = int(sum(v for (b, _), v in book.items() if not b) / size_mult)
        return bid, ask

    def _make_timestamp(self) -> pd.Timestamp:
        if self._base_ts is not None:
            # Batch mode: synthetic timestamps preserve ordering
            with self._ticks_lock:
                offset = self._tick_count
            return self._base_ts + pd.Timedelta(milliseconds=offset * 100)
        return pd.Timestamp.now()

    def _build_dataframe(self) -> pd.DataFrame:
        with self._ticks_lock:
            ticks = list(self._ticks)
        if not ticks:
            raise ValueError(
                "No trades received from Bookmap.\n"
                "Make sure the addon is enabled in Bookmap → Strategies → Add-Ons "
                "and that the instrument is open and replaying."
            )
        df = pd.DataFrame(ticks)
        df = tag_sessions(df, self.market)
        print(f"[Bookmap] Built DataFrame: {len(df):,} ticks", flush=True)
        return validate(df)

    # ── Public interface ──────────────────────────────────────────────────────

    def collect_historical(self, timeout: Optional[float] = None) -> pd.DataFrame:
        """
        BATCH mode — block until Bookmap disables the addon or Ctrl-C is pressed.

        Workflow:
          1. Open the .bmf recording in Bookmap (File → Open Recording)
          2. Run:  python3 run.py discover --bookmap-alias "NQ@CME" --bookmap-date 2024-01-15
          3. Enable this addon in Bookmap → Strategies → Add-Ons
          4. Start playback in Bookmap
          5. Press Ctrl-C here (or disable the addon in Bookmap) when done
        """
        if self._base_ts is None:
            raise ValueError(
                "recording_date is required for batch/historical mode.\n"
                "Pass --bookmap-date YYYY-MM-DD to specify the recording date."
            )

        try:
            import bookmap as bm
        except ImportError:
            raise ImportError(
                "Bookmap Python package not installed.\n"
                "Run:  pip install bookmap"
            )

        self._addon = bm.create_addon()
        bm.start_addon(self._addon, self._on_subscribe, self._on_unsubscribe)

        print(
            f"\n[Bookmap] Batch collection started for {self.alias} ({self._base_ts.date()})\n"
            "  1. Open the .bmf recording in Bookmap (File → Open Recording)\n"
            "  2. Enable this addon: Bookmap → Strategies → Add-Ons\n"
            "  3. Start replay in Bookmap\n"
            "  4. Press Ctrl-C here when playback finishes\n",
            flush=True,
        )

        try:
            self._done.wait(timeout=timeout)
        except KeyboardInterrupt:
            pass

        return self._build_dataframe()

    def start_live(self) -> None:
        """
        LIVE mode — start a background thread that pushes ticks into tick_buffer.

        Workflow (called automatically by LiveMonitor._connect_bookmap):
          1. Open Bookmap with a live broker connection
          2. Enable this addon: Bookmap → Strategies → Add-Ons
          3. Run:  python3 monitor.py --bookmap
        """
        if self._tick_buffer is None:
            raise ValueError("tick_buffer is required for live mode")

        try:
            import bookmap as bm
        except ImportError:
            raise ImportError(
                "Bookmap Python package not installed.\n"
                "Run:  pip install bookmap"
            )

        self._addon = bm.create_addon()

        def _run() -> None:
            bm.start_addon(self._addon, self._on_subscribe, self._on_unsubscribe)
            bm.wait_until_addon_is_turned_off(self._addon)

        t = threading.Thread(target=_run, daemon=True)
        t.start()
        print(f"[Bookmap] Live feed thread started for {self.alias}", flush=True)

    def stop(self) -> None:
        self._done.set()

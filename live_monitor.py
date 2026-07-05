"""
live_monitor.py — continuous market monitoring engine.

Architecture:
  Futu OpenD ──tick/book──▶ TickBuffer ──every 3s──▶ FeatureEngine
                                                         │
                                                         ▼
                                                   SignalDetector
                                                         │
                                                    (new signal?)
                                                         │
                                                   PreTradeChecker
                                                         │
                                                   AlertManager ──▶ Console
                                                                ──▶ Telegram
                                                                ──▶ LogFile

Without futu-api installed it runs in REPLAY mode, feeding
recorded ticks from the Futu DB as if they were live.
"""

from __future__ import annotations
from dataclasses import replace
import threading
import time
import queue
import sqlite3
from collections import deque, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd
import numpy as np

from config import (
    FUTU_HOST, FUTU_PORT, FUTU_DB, ALERT_COOLDOWN_MIN,
    WATCH_LIST, LOGS_DIR, tick_size_for,
    BOOKMAP_LIVE_ALIASES,
    DXFEED_WS_URL, DXFEED_TOKEN, DXFEED_SYMBOLS,
)
from data_layer import tag_sessions, validate
from features import compute_bar_features
from detector import Signal, SignalParams, detect_signals
from pre_trade_checker import score_signal
from alert_manager import send_alert, send_info, send_daily_summary


# ── Tick buffer ───────────────────────────────────────────────────────────────

class TickBuffer:
    """
    Thread-safe rolling buffer of recent ticks per symbol.
    Holds the last MAX_TICKS ticks — enough for feature computation.
    """
    MAX_TICKS = 1_000

    def __init__(self):
        self._buffers: dict[str, deque] = defaultdict(
            lambda: deque(maxlen=self.MAX_TICKS)
        )
        self._book: dict[str, dict]     = defaultdict(lambda: {"bid": 0, "ask": 0})
        self._lock = threading.Lock()

    def push_tick(self, symbol: str, tick: dict) -> None:
        with self._lock:
            self._buffers[symbol].append(tick)

    def update_book(self, symbol: str, bid_size: int, ask_size: int) -> None:
        with self._lock:
            self._book[symbol] = {"bid": bid_size, "ask": ask_size}

    def get_book(self, symbol: str) -> dict:
        with self._lock:
            return dict(self._book[symbol])

    def to_dataframe(self, symbol: str) -> Optional[pd.DataFrame]:
        with self._lock:
            ticks = list(self._buffers[symbol])
        if len(ticks) < 60:
            return None
        return pd.DataFrame(ticks)

    def size(self, symbol: str) -> int:
        with self._lock:
            return len(self._buffers[symbol])


# ── Cooldown tracker ──────────────────────────────────────────────────────────

class CooldownTracker:
    """Prevents duplicate alerts for the same symbol+setup within cooldown window."""

    def __init__(self, cooldown_minutes: int = ALERT_COOLDOWN_MIN):
        self._last: dict[str, datetime] = {}
        self._cd   = timedelta(minutes=cooldown_minutes)

    def can_alert(self, symbol: str, setup_type: str) -> bool:
        key = f"{symbol}:{setup_type}"
        now = datetime.now()
        last = self._last.get(key)
        if last and (now - last) < self._cd:
            return False
        return True

    def record(self, symbol: str, setup_type: str) -> None:
        self._last[f"{symbol}:{setup_type}"] = datetime.now()


# ── Daily stats ───────────────────────────────────────────────────────────────

class DailyStats:
    def __init__(self):
        self.reset()

    def reset(self):
        self.signals_detected = 0
        self.alerts_sent      = 0
        self.suppressed       = 0
        self.date             = datetime.now().strftime("%Y-%m-%d")

    def to_dict(self) -> dict:
        return {
            "date":       self.date,
            "signals":    self.signals_detected,
            "alerts":     self.alerts_sent,
            "suppressed": self.suppressed,
        }


# ── Live monitor ──────────────────────────────────────────────────────────────

class LiveMonitor:
    """
    Monitors one or more symbols via Futu OpenAPI.
    Processes incoming ticks, detects signals, fires alerts.
    """

    def __init__(
        self,
        symbols:     list[dict] | None = None,
        params:      SignalParams | None = None,
        scan_interval_sec: int = 3,
        use_dxfeed:  bool = False,
        use_bookmap: bool = False,
    ):
        self.watch   = symbols or WATCH_LIST
        self.params  = params or SignalParams()
        self._tick_sizes = {
            w["symbol"]: w.get("tick_size", tick_size_for(w["symbol"]))
            for w in self.watch
        }
        self.interval     = scan_interval_sec
        self.use_dxfeed   = use_dxfeed
        self.use_bookmap  = use_bookmap
        self.buffer       = TickBuffer()
        self.cooldown     = CooldownTracker()
        self.stats        = DailyStats()
        self._running     = False
        self._seen_signals: set[tuple] = set()
        self._dx_adapters: list = []
        self._bm_adapters: list = []

        # Per-symbol last-seen signal idx for deduplication
        self._last_signal_ts: dict[str, datetime] = {}

    # ── dxFeed connection ─────────────────────────────────────────────────────

    def _connect_dxfeed(self) -> bool:
        """
        Start one DxFeedAdapter per symbol in DXFEED_SYMBOLS.
        Each adapter pushes ticks directly into self.buffer.

        Prerequisites:
          1. pip install websockets
          2. Set DXFEED_TOKEN in config.py
             (Bookmap → Connections → dxFeed Realtime → gear icon → copy token)
        """
        try:
            from dxfeed_adapter import DxFeedAdapter
        except ImportError:
            send_info("dxfeed_adapter not found")
            return False

        items = DXFEED_SYMBOLS or [
            {"symbol": w["symbol"], "market": w.get("market", "US"),
             "tick_size": w.get("tick_size", 0.25), "name": w.get("name", w["symbol"])}
            for w in self.watch
        ]

        if not items:
            send_info("DXFEED_SYMBOLS is empty — set it in config.py")
            return False

        # In dxFeed mode, the symbol keys in TickBuffer are dxFeed symbols
        # e.g. /NQ:XCME — update watch list so the scan loop knows about them
        self.watch = [
            {"symbol": item["symbol"], "market": item.get("market", "US"),
             "name": item.get("name", item["symbol"]),
             "tick_size": item.get("tick_size", 0.25)}
            for item in items
        ]
        for item in self.watch:
            self._tick_sizes[item["symbol"]] = item["tick_size"]

        all_symbols = [item["symbol"] for item in items]
        market      = items[0].get("market", "US") if items else "US"

        try:
            adapter = DxFeedAdapter(
                symbols=all_symbols,
                ws_url=DXFEED_WS_URL,
                token=DXFEED_TOKEN,
                market=market,
                tick_buffer=self.buffer,
            )
            adapter.start_live()
            self._dx_adapters.append(adapter)
            send_info(
                f"dxFeed live feed started | symbols: {all_symbols} | "
                f"endpoint: {DXFEED_WS_URL}"
            )
            return True
        except Exception as exc:
            send_info(f"dxFeed connection failed: {exc}")
            return False

    # ── Futu connection ───────────────────────────────────────────────────────

    def _connect_futu(self):
        try:
            import futu as ft
            self._ft = ft
            self._quote_ctx = ft.OpenQuoteContext(host=FUTU_HOST, port=FUTU_PORT)

            monitor = self

            class TickHandler(ft.TickerHandlerBase):
                def on_recv_rsp(self, rsp_pb):
                    ret, data = super().on_recv_rsp(rsp_pb)
                    if ret == ft.RET_OK:
                        monitor._on_ticker(data)
                    return ret, data

            class BookHandler(ft.OrderBookHandlerBase):
                def on_recv_rsp(self, rsp_pb):
                    ret, data = super().on_recv_rsp(rsp_pb)
                    if ret == ft.RET_OK:
                        monitor._on_order_book(data)
                    return ret, data

            self._quote_ctx.set_handler(TickHandler())
            self._quote_ctx.set_handler(BookHandler())
            self._quote_ctx.start()

            for item in self.watch:
                sym  = item["symbol"]
                ret, msg = self._quote_ctx.subscribe(
                    [sym],
                    [ft.SubType.TICKER, ft.SubType.ORDER_BOOK],
                    subscribe_push=True
                )
                if ret == ft.RET_OK:
                    send_info(f"Subscribed: {sym} ({item['name']})")
                else:
                    send_info(f"Subscription failed for {sym}: {msg}")

            return True

        except ImportError:
            send_info("futu-api not installed — running in REPLAY mode from DB")
            return False
        except Exception as e:
            send_info(f"Futu connection failed: {e} — running in REPLAY mode")
            return False

    # ── Bookmap connection ────────────────────────────────────────────────────

    def _connect_bookmap(self) -> bool:
        """
        Start one BookmapAdapter per alias in BOOKMAP_LIVE_ALIASES.
        Each adapter pushes ticks directly into self.buffer.

        Prerequisites:
          1. pip install bookmap
          2. Bookmap desktop running with live broker data
          3. Enable Python Add-On in Bookmap → Strategies → Add-Ons
        """
        try:
            from bookmap_adapter import BookmapAdapter
        except ImportError:
            send_info("bookmap_adapter not found — skipping Bookmap live feed")
            return False

        aliases = BOOKMAP_LIVE_ALIASES or [
            {"alias": w["symbol"], "market": w.get("market", "US"),
             "tick_size": w.get("tick_size", 0.25), "name": w.get("name", w["symbol"])}
            for w in self.watch
        ]

        any_started = False
        for item in aliases:
            alias  = item["alias"]
            market = item.get("market", "US")
            try:
                adapter = BookmapAdapter(
                    alias=alias,
                    market=market,
                    tick_buffer=self.buffer,
                )
                adapter.start_live()
                self._bm_adapters.append(adapter)
                self._tick_sizes[alias] = item.get("tick_size", 0.25)
                send_info(f"Bookmap live feed: {alias} ({item.get('name', alias)})")
                any_started = True
            except Exception as exc:
                send_info(f"Bookmap adapter failed for {alias}: {exc}")

        return any_started

    # ── Futu callbacks ────────────────────────────────────────────────────────

    def _on_ticker(self, data: pd.DataFrame) -> None:
        """Called by Futu for every new trade tick."""
        for _, row in data.iterrows():
            try:
                code   = row.get("code", "")
                market = next(
                    (w["market"] for w in self.watch if w["symbol"] == code), "HK"
                )
                ts     = pd.Timestamp(row["time"])
                vol    = int(row.get("volume", 0))
                side   = str(row.get("ticker_direction", "")).upper()
                bid_v  = vol if "BUY"  in side else 0
                ask_v  = vol if "SELL" in side else 0
                book   = self.buffer.get_book(code)

                tick = {
                    "timestamp":    ts,
                    "price":        float(row["price"]),
                    "bid_vol":      bid_v,
                    "ask_vol":      ask_v,
                    "traded_vol":   vol,
                    "book_bid_size":book["bid"],
                    "book_ask_size":book["ask"],
                    "session":      "RTH_mid",   # tagged properly in compute_bar_features
                    "is_news_window": False,
                }
                self.buffer.push_tick(code, tick)

                # Save to DB for historical accumulation
                self._save_tick_to_db(code, tick)

            except Exception:
                pass

    def _on_order_book(self, data: pd.DataFrame) -> None:
        """Called by Futu on order book updates."""
        try:
            code     = data.iloc[0]["code"] if not data.empty else ""
            bid_rows = data[data["order_book_type"] == "BID"] if "order_book_type" in data.columns else pd.DataFrame()
            ask_rows = data[data["order_book_type"] == "ASK"] if "order_book_type" in data.columns else pd.DataFrame()
            bid_size = int(bid_rows["volume"].sum()) if not bid_rows.empty else 0
            ask_size = int(ask_rows["volume"].sum()) if not ask_rows.empty else 0
            self.buffer.update_book(code, bid_size, ask_size)
        except Exception:
            pass

    # ── DB persistence ────────────────────────────────────────────────────────

    def _init_db(self) -> None:
        FUTU_DB.parent.mkdir(parents=True, exist_ok=True)
        self._db_conn = sqlite3.connect(str(FUTU_DB), check_same_thread=False)
        self._db_lock = threading.Lock()
        self._db_conn.execute("""
            CREATE TABLE IF NOT EXISTS ticks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, timestamp TEXT, price REAL,
                bid_vol INTEGER, ask_vol INTEGER, traded_vol INTEGER,
                book_bid_size INTEGER, book_ask_size INTEGER,
                session TEXT, is_news_window INTEGER DEFAULT 0
            )""")
        self._db_conn.execute("CREATE INDEX IF NOT EXISTS idx_sym_ts ON ticks(symbol,timestamp)")
        self._db_conn.commit()

    def _save_tick_to_db(self, symbol: str, tick: dict) -> None:
        try:
            with self._db_lock:
                self._db_conn.execute(
                    "INSERT INTO ticks (symbol,timestamp,price,bid_vol,ask_vol,"
                    "traded_vol,book_bid_size,book_ask_size,session,is_news_window)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (symbol, str(tick["timestamp"]), tick["price"],
                     tick["bid_vol"], tick["ask_vol"], tick["traded_vol"],
                     tick["book_bid_size"], tick["book_ask_size"],
                     tick["session"], int(tick["is_news_window"]))
                )
                self._db_conn.commit()
        except Exception:
            pass

    # ── Signal processing loop ────────────────────────────────────────────────

    def _scan_loop(self) -> None:
        """Runs every N seconds — computes features and detects signals."""
        while self._running:
            time.sleep(self.interval)
            for item in self.watch:
                symbol = item["symbol"]
                market = item["market"]
                try:
                    self._scan_symbol(symbol, market)
                except Exception as e:
                    pass   # never crash the scan loop

            # Reset daily stats at midnight
            if datetime.now().strftime("%Y-%m-%d") != self.stats.date:
                send_daily_summary(self.stats.to_dict())
                self.stats.reset()

    def _params_for(self, symbol: str) -> SignalParams:
        tick = self._tick_sizes.get(symbol, self.params.tick_size)
        return replace(self.params, tick_size=tick)

    def _scan_symbol(self, symbol: str, market: str) -> None:
        df_raw = self.buffer.to_dataframe(symbol)
        if df_raw is None:
            return

        # Tag sessions
        df_raw = tag_sessions(df_raw, market)

        # Compute features
        df = compute_bar_features(df_raw)

        params = self._params_for(symbol)

        # Detect signals
        signals = detect_signals(df, params)
        if not signals:
            return

        # Only look at the most recent signal
        latest = signals[-1]
        latest.symbol = symbol
        self.stats.signals_detected += 1

        # Deduplication by timestamp (cap set size to avoid unbounded growth)
        sig_key = (symbol, latest.setup_type, latest.timestamp)
        if sig_key in self._seen_signals:
            return
        self._seen_signals.add(sig_key)
        if len(self._seen_signals) > 2000:
            self._seen_signals = set(list(self._seen_signals)[-1000:])

        # Cooldown check
        if not self.cooldown.can_alert(symbol, latest.setup_type):
            self.stats.suppressed += 1
            return

        # Pre-trade checker
        out = score_signal(latest, df, params)

        if not out.approved:
            self.stats.suppressed += 1
            return

        # Fire alert
        send_alert(out)
        self.cooldown.record(symbol, latest.setup_type)
        self.stats.alerts_sent += 1

    # ── Replay mode (no futu-api) ─────────────────────────────────────────────

    def _replay_from_db(self) -> None:
        """Feed ticks from the recorded DB as if they were arriving live."""
        from data_layer import load_futu_db

        send_info("Replay mode — feeding recorded ticks from Futu DB")

        for item in self.watch:
            symbol = item["symbol"]
            try:
                df = load_futu_db(symbol, market=item["market"])
                send_info(f"Replaying {len(df):,} ticks for {symbol}")

                for _, row in df.iterrows():
                    if not self._running:
                        break
                    tick = row.to_dict()
                    tick["is_news_window"] = bool(tick.get("is_news_window", False))
                    self.buffer.push_tick(symbol, tick)
                    time.sleep(0.001)   # fast replay

            except FileNotFoundError:
                send_info(
                    f"No DB data for {symbol}. "
                    "Run:  python3 monitor.py collect --symbol " + symbol
                )

    # ── Public interface ──────────────────────────────────────────────────────

    def start(self, replay: bool = False) -> None:
        """Start monitoring. Blocks until Ctrl+C."""
        self._init_db()
        self._running = True

        if replay:
            connected = False
        elif self.use_dxfeed:
            connected = self._connect_dxfeed()
        elif self.use_bookmap:
            connected = self._connect_bookmap()
        else:
            connected = self._connect_futu()

        # Start scan loop in background thread
        scan_thread = threading.Thread(target=self._scan_loop, daemon=True)
        scan_thread.start()

        send_info(
            f"Monitor started — watching {len(self.watch)} symbol(s) | "
            f"scan every {self.interval}s | "
            f"alerts via {'Telegram+Console' if True else 'Console'}"
        )

        for item in self.watch:
            tick = self._tick_sizes.get(item["symbol"], self.params.tick_size)
            send_info(
                f"  {item['symbol']} ({item['name']}) | "
                f"tick={tick} stop={self.params.stop_ticks}t target={self.params.target_ticks}t"
            )

        if not connected:
            # Replay mode: feed from DB
            replay_thread = threading.Thread(target=self._replay_from_db, daemon=True)
            replay_thread.start()

        try:
            while self._running:
                time.sleep(1)
        except KeyboardInterrupt:
            self.stop()

    def stop(self) -> None:
        self._running = False
        send_daily_summary(self.stats.to_dict())
        if hasattr(self, "_quote_ctx"):
            try:
                self._quote_ctx.close()
            except Exception:
                pass
        for adapter in self._dx_adapters + self._bm_adapters:
            try:
                adapter.stop()
            except Exception:
                pass
        if hasattr(self, "_db_conn"):
            try:
                self._db_conn.close()
            except Exception:
                pass
        send_info("Monitor stopped.")


# ── Quick test (run without futu-api) ────────────────────────────────────────

if __name__ == "__main__":
    import sys
    monitor = LiveMonitor(scan_interval_sec=3)

    if "--replay" in sys.argv:
        monitor.start(replay=True)
    else:
        monitor.start()

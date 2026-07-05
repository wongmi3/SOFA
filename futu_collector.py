"""
futu_collector.py — records live Futu tick + order book data to SQLite.

Run daily during market hours to build up historical tick data.
After 2-4 weeks you have enough for the pattern discovery pipeline.

Setup:
  1. Download Futu OpenD: https://openapi.futunn.com/
  2. pip install futu-api
  3. python3 monitor.py collect --symbol HK.HSImain
"""

from __future__ import annotations
import sqlite3
import time
import signal
import sys
from datetime import datetime
from pathlib import Path

from config import FUTU_HOST, FUTU_PORT, FUTU_DB, SESSIONS

SCHEMA = """
CREATE TABLE IF NOT EXISTS ticks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    price REAL,
    bid_vol INTEGER DEFAULT 0,
    ask_vol INTEGER DEFAULT 0,
    traded_vol INTEGER DEFAULT 0,
    book_bid_size INTEGER DEFAULT 0,
    book_ask_size INTEGER DEFAULT 0,
    session TEXT,
    is_news_window INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sym_ts ON ticks(symbol, timestamp);
"""


def _tag_session(ts: datetime, market: str = "HK") -> str:
    h = ts.hour + ts.minute / 60
    for name, (lo, hi) in SESSIONS.get(market, SESSIONS["HK"]).items():
        if lo <= h < hi:
            return name
    return "overnight"


class FutuCollector:
    def __init__(self, symbol: str, market: str = "HK", verbose: bool = True):
        self.symbol  = symbol
        self.market  = market
        self.verbose = verbose
        self._count  = 0
        self._book   = {"bid": 0, "ask": 0}
        self._running = False

        FUTU_DB.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(FUTU_DB), check_same_thread=False)
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        print(f"Collector DB: {FUTU_DB}")

        try:
            import futu as ft
            self._ft = ft
            self._setup_futu()
        except ImportError:
            print("\n[!] futu-api not installed — pip install futu-api")
            print("    Running in SIMULATION MODE\n")
            self._ft = None

    def _setup_futu(self):
        ft = self._ft
        self._ctx = ft.OpenQuoteContext(host=FUTU_HOST, port=FUTU_PORT)
        col = self

        class TH(ft.TickerHandlerBase):
            def on_recv_rsp(self, rsp_pb):
                ret, data = super().on_recv_rsp(rsp_pb)
                if ret == ft.RET_OK:
                    col._on_tick(data)
                return ret, data

        class BH(ft.OrderBookHandlerBase):
            def on_recv_rsp(self, rsp_pb):
                ret, data = super().on_recv_rsp(rsp_pb)
                if ret == ft.RET_OK:
                    col._on_book(data)
                return ret, data

        self._ctx.set_handler(TH())
        self._ctx.set_handler(BH())
        self._ctx.start()

    def _on_tick(self, data):
        for _, row in data.iterrows():
            try:
                ts  = datetime.strptime(str(row["time"]).split(".")[0], "%Y-%m-%d %H:%M:%S")
                vol = int(row.get("volume", 0))
                sid = str(row.get("ticker_direction", "")).upper()
                bv  = vol if "BUY" in sid else 0
                av  = vol if "SELL" in sid else 0
                self._write(ts, float(row["price"]), bv, av, vol)
            except Exception:
                pass

    def _on_book(self, data):
        try:
            bid = data[data.get("order_book_type","")=="BID"]["volume"].sum() if not data.empty else 0
            ask = data[data.get("order_book_type","")=="ASK"]["volume"].sum() if not data.empty else 0
            self._book = {"bid": int(bid), "ask": int(ask)}
        except Exception:
            pass

    def _write(self, ts, price, bid_vol, ask_vol, traded_vol):
        sess = _tag_session(ts, self.market)
        self.conn.execute(
            "INSERT INTO ticks (symbol,timestamp,price,bid_vol,ask_vol,"
            "traded_vol,book_bid_size,book_ask_size,session) VALUES (?,?,?,?,?,?,?,?,?)",
            (self.symbol, ts.isoformat(), price, bid_vol, ask_vol,
             traded_vol, self._book["bid"], self._book["ask"], sess)
        )
        self.conn.commit()
        self._count += 1
        if self.verbose and self._count % 100 == 0:
            print(f"  [{ts.strftime('%H:%M:%S')}] {self._count} ticks | {price}")

    def start(self):
        if self._ft is None:
            self._run_simulation()
            return
        ft = self._ft
        ret, msg = self._ctx.subscribe(
            [self.symbol],
            [ft.SubType.TICKER, ft.SubType.ORDER_BOOK],
            subscribe_push=True,
        )
        if ret != ft.RET_OK:
            print(f"Subscribe failed: {msg}"); return
        self._running = True
        print(f"Collecting {self.symbol} — Ctrl+C to stop | DB: {FUTU_DB}")
        try:
            while self._running:
                time.sleep(1)
        except KeyboardInterrupt:
            self.stop()

    def stop(self):
        self._running = False
        if hasattr(self, "_ctx"):
            try: self._ctx.close()
            except: pass
        self.conn.close()
        print(f"\nStopped — {self._count} ticks recorded to {FUTU_DB}")

    def _run_simulation(self):
        import random
        print("Simulation: writing 200 fake ticks...")
        p = 100.0
        for i in range(200):
            p += random.normalvariate(0, 0.1)
            v  = random.randint(10, 500)
            bv = random.randint(0, v)
            self._book = {"bid": random.randint(100,2000), "ask": random.randint(100,2000)}
            self._write(datetime.now(), round(p,2), bv, v-bv, v)
            if i % 50 == 0:
                print(f"  {i+1}/200 written")
            time.sleep(0.005)
        self.conn.close()
        print(f"Done — {FUTU_DB}")

    def show_stats(self):
        cur = self.conn.execute(
            "SELECT symbol,COUNT(*) n,MIN(timestamp) first,MAX(timestamp) last "
            "FROM ticks GROUP BY symbol"
        )
        print("\nCollected data:")
        for r in cur.fetchall():
            print(f"  {r[0]}: {r[1]:,} ticks  ({r[2]} → {r[3]})")

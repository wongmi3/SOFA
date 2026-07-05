"""
dxfeed_adapter.py — dxFeed data adapter using the dxLink WebSocket API.

Pure Python — no C/Cython compilation.  Requires: pip install websockets

Getting your credentials
────────────────────────
Your dxFeed subscription comes through Bookmap. Retrieve the token:
  1. Open Bookmap → Connections → dxFeed Realtime → gear icon → copy the token
     OR log in at  https://accounts.devexperts.com/  (dxFeed's portal)
  2. Edit config.py → DXFEED_TOKEN  and  DXFEED_WS_URL

Demo feed (delayed data, no account needed):
  DXFEED_WS_URL = "wss://demo.dxfeed.com/dxlink-ws"
  DXFEED_TOKEN  = "demo"

Paid realtime (Bookmap subscription):
  DXFEED_WS_URL = <endpoint from your Bookmap/dxFeed account>
  DXFEED_TOKEN  = <token from Bookmap → Connections → dxFeed Realtime>

dxFeed symbol format (NOT Bookmap's internal alias):
  Continuous front-month : /NQ:XCME   /ES:XCME   /MNQ:XCME   /MES:XCME
  Specific contract      : /NQM26:XCME  /ESM26:XCME
"""

from __future__ import annotations

import json
import time
import threading
from typing import Optional

import pandas as pd

from data_layer import tag_sessions, validate


class DxFeedAdapter:
    """
    Subscribe to dxFeed TimeAndSale + Quote via the dxLink WebSocket API.

    Parameters
    ----------
    symbols     dxFeed symbols, e.g. ["/NQM26:XCME"]  (NOT Bookmap aliases)
    ws_url      dxLink WebSocket endpoint URL
    token       dxFeed API token ("demo" for the public delayed feed)
    market      "US" or "HK" — for session tagging
    tick_buffer TickBuffer — required for live mode; omit for batch mode
    """

    def __init__(
        self,
        symbols: list[str],
        ws_url: str,
        token: str,
        market: str = "US",
        tick_buffer=None,
    ):
        self.symbols      = symbols
        self.ws_url       = ws_url
        self.token        = token
        self.market       = market
        self._tick_buffer = tick_buffer

        # Latest best bid/ask quote state per symbol, updated by Quote events
        self._quotes: dict[str, dict] = {}
        self._quote_lock = threading.Lock()

        # Batch-mode accumulator
        self._ticks: list[dict] = []
        self._ticks_lock = threading.Lock()

        # dxLink compact schema cache: event_type → [field_name, ...]
        self._schema: dict[str, list[str]] = {}

        self._stop = threading.Event()

    # ── dxLink handshake + receive loop ──────────────────────────────────────

    def _connect_and_stream(self) -> None:
        """Open one WebSocket session and stream until stop is set or connection drops."""
        try:
            from websockets.sync.client import connect as ws_connect
        except ImportError:
            raise ImportError("Run:  pip install websockets")

        with ws_connect(self.ws_url, open_timeout=15, close_timeout=5) as ws:
            # 1 — Handshake
            ws.send(json.dumps({
                "type": "SETUP", "channel": 0,
                "version": "0.1-python/1.0.0",
                "keepaliveTimeout": 60,
                "acceptKeepaliveTimeout": 60,
            }))
            ws.send(json.dumps({
                "type": "AUTH", "channel": 0,
                "token": self.token,
            }))
            ws.send(json.dumps({
                "type": "CHANNEL_REQUEST", "channel": 1,
                "service": "FEED",
                "parameters": {"contract": "AUTO"},
            }))
            ws.send(json.dumps({
                "type": "FEED_SETUP", "channel": 1,
                "acceptAggregationPeriod": 0,
                "acceptDataFormat": "COMPACT",
                "acceptEventFields": {
                    "TimeAndSale": [
                        "eventType", "eventSymbol", "time",
                        "price", "size",
                        "bidPrice", "askPrice",
                        "aggressorSide", "type",
                    ],
                    "Quote": [
                        "eventSymbol",
                        "bidPrice", "bidSize",
                        "askPrice", "askSize",
                    ],
                },
            }))

            sub = []
            for sym in self.symbols:
                sub.append({"type": "TimeAndSale", "symbol": sym})
                sub.append({"type": "Quote",       "symbol": sym})
            ws.send(json.dumps({
                "type": "FEED_SUBSCRIPTION", "channel": 1,
                "add": sub,
            }))
            print(f"[dxFeed] Subscribed: {self.symbols}", flush=True)

            # 2 — Receive loop
            while not self._stop.is_set():
                try:
                    raw = ws.recv(timeout=90)
                except TimeoutError:
                    continue
                try:
                    self._dispatch(json.loads(raw))
                except json.JSONDecodeError:
                    pass

    # ── Message dispatch ──────────────────────────────────────────────────────

    def _dispatch(self, msg: dict) -> None:
        t = msg.get("type")

        if t == "FEED_CONFIG":
            for evt_type, fields in msg.get("eventFields", {}).items():
                self._schema[evt_type] = fields

        elif t == "FEED_DATA":
            schema = self._schema
            for row in msg.get("data", []):
                if not isinstance(row, list) or len(row) < 2:
                    continue
                evt_type = row[0]
                if not isinstance(evt_type, str):
                    continue
                fields = schema.get(evt_type)
                if fields is None:
                    continue
                vals = row[1:]
                if len(vals) == len(fields):
                    # Single event per row
                    self._process_event(evt_type, dict(zip(fields, vals)))
                elif vals and isinstance(vals[0], list):
                    # Multiple events in one row
                    for v in vals:
                        if len(v) == len(fields):
                            self._process_event(evt_type, dict(zip(fields, v)))

        elif t == "AUTH_STATE":
            state = msg.get("state", "")
            if state == "AUTHORIZED":
                print("[dxFeed] Authorized ✓", flush=True)
            else:
                print(f"[dxFeed] Auth failed — state={state!r}. "
                      "Check DXFEED_TOKEN in config.py", flush=True)

        elif t == "ERROR":
            print(f"[dxFeed] Server error: {msg}", flush=True)

        # SETUP, CHANNEL_OPENED, KEEPALIVE — no action needed

    def _process_event(self, evt_type: str, event: dict) -> None:
        if evt_type == "Quote":
            self._on_quote(event)
        elif evt_type == "TimeAndSale":
            self._on_trade(event)

    # ── Event handlers ────────────────────────────────────────────────────────

    def _on_quote(self, event: dict) -> None:
        sym = event.get("eventSymbol")
        if not sym:
            return
        with self._quote_lock:
            self._quotes[sym] = {
                "bid_size": int(event.get("bidSize") or 0),
                "ask_size": int(event.get("askSize") or 0),
            }

    def _on_trade(self, event: dict) -> None:
        # type: 0=Regular, 1=Correction, 2=Cancel (skip corrections/cancels)
        evt_type_val = event.get("type")
        if evt_type_val is not None and evt_type_val not in (0, 1):
            return

        price = event.get("price")
        size  = event.get("size")
        sym   = event.get("eventSymbol", "")

        if not price or not size or price <= 0 or size <= 0:
            return

        size = int(size)

        # Timestamp: dxFeed provides milliseconds-since-epoch (UTC)
        raw_ms = event.get("time")
        if raw_ms and isinstance(raw_ms, (int, float)) and raw_ms > 0:
            try:
                ts = (pd.Timestamp(int(raw_ms), unit="ms", tz="UTC")
                        .tz_convert("America/New_York")
                        .tz_localize(None))
            except Exception:
                ts = pd.Timestamp.now()
        else:
            ts = pd.Timestamp.now()

        # aggressorSide: "BUY" = buyer lifted the ask, "SELL" = seller hit the bid
        side    = (event.get("aggressorSide") or "").upper()
        bid_vol = size if side == "SELL" else 0   # seller aggressor → bid side
        ask_vol = size if side == "BUY"  else 0   # buyer aggressor  → ask side

        with self._quote_lock:
            q = self._quotes.get(sym, {})
            bid_book = q.get("bid_size", 0)
            ask_book = q.get("ask_size", 0)

        tick = {
            "timestamp":      ts,
            "price":          price,
            "bid_vol":        bid_vol,
            "ask_vol":        ask_vol,
            "traded_vol":     size,
            "book_bid_size":  bid_book,
            "book_ask_size":  ask_book,
            "session":        "RTH_mid",
            "is_news_window": False,
        }

        if self._tick_buffer is not None:
            self._tick_buffer.push_tick(sym, tick)
        else:
            with self._ticks_lock:
                self._ticks.append(tick)

    # ── Public interface ──────────────────────────────────────────────────────

    def collect_historical(self, timeout: Optional[float] = None) -> pd.DataFrame:
        """
        BATCH mode — stream events for `timeout` seconds then return a DataFrame.
        If timeout is None, runs until Ctrl-C.
        """
        print(
            f"\n[dxFeed] Batch collection started\n"
            f"  Symbols : {self.symbols}\n"
            f"  Endpoint: {self.ws_url}\n"
            f"  Timeout : {timeout}s\n"
            "  Press Ctrl-C to stop early\n",
            flush=True,
        )

        if timeout:
            deadline = time.monotonic() + timeout

            def _stop_after():
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(remaining)
                self._stop.set()

            threading.Thread(target=_stop_after, daemon=True).start()

        try:
            self._connect_and_stream()
        except KeyboardInterrupt:
            pass

        return self._build_dataframe()

    def start_live(self) -> None:
        """
        LIVE mode — start a background daemon thread; reconnects on drop.
        """
        if self._tick_buffer is None:
            raise ValueError("tick_buffer is required for live mode")

        def _thread():
            while not self._stop.is_set():
                try:
                    print(f"[dxFeed] Connecting (live) → {self.ws_url}", flush=True)
                    self._connect_and_stream()
                except Exception as e:
                    if not self._stop.is_set():
                        print(f"[dxFeed] Connection dropped: {e} — retry in 5s", flush=True)
                        time.sleep(5)

        threading.Thread(target=_thread, daemon=True, name="dxfeed-live").start()
        print(f"[dxFeed] Live thread started for {self.symbols}", flush=True)

    def stop(self) -> None:
        self._stop.set()

    def _build_dataframe(self) -> pd.DataFrame:
        with self._ticks_lock:
            ticks = list(self._ticks)
        if not ticks:
            raise ValueError(
                "No trades received from dxFeed.\n"
                "• Check DXFEED_TOKEN and DXFEED_WS_URL in config.py\n"
                "• Use the demo feed to test: "
                "DXFEED_WS_URL='wss://demo.dxfeed.com/dxlink-ws', TOKEN='demo'\n"
                "• Verify symbol format: /NQM26:XCME  /ESM26:XCME"
            )
        df = pd.DataFrame(ticks)
        df = tag_sessions(df, self.market)
        print(f"[dxFeed] DataFrame: {len(df):,} ticks from {df['timestamp'].min()} to {df['timestamp'].max()}", flush=True)
        return validate(df)

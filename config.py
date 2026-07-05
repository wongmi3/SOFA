"""
config.py — all settings in one place.

Edit this file to configure your symbols, alert channels,
signal thresholds, and risk parameters.
"""

from __future__ import annotations

import os
from pathlib import Path

# ── Project paths ─────────────────────────────────────────────────────────────
ROOT        = Path(__file__).parent
DATA_DIR    = ROOT / "data"
RESULTS_DIR = ROOT / "results"
CHARTS_DIR  = ROOT / "charts"
LOGS_DIR    = ROOT / "logs"

for d in [DATA_DIR, RESULTS_DIR, CHARTS_DIR, LOGS_DIR]:
    d.mkdir(exist_ok=True)

FUTU_DB   = DATA_DIR / "futu_ticks.db"
JOURNAL_DB = DATA_DIR / "trade_journal.db"

# ── dxFeed (via dxLink WebSocket) ────────────────────────────────────────────
# Requires: pip install websockets
# No Bookmap desktop needed — connects directly to dxFeed's servers.
#
# How to get your token (you bought dxFeed through Bookmap):
#   1. Open Bookmap → Connections → dxFeed Realtime → gear icon → copy token
#      OR log in at  https://accounts.devexperts.com/
#   2. Paste the token below.
#
# Demo (delayed data, no account needed — use this to test first):
#   DXFEED_WS_URL = "wss://demo.dxfeed.com/dxlink-ws"
#   DXFEED_TOKEN  = "demo"
#
# Paid realtime (your Bookmap subscription):
#   DXFEED_WS_URL = "<endpoint from Bookmap/dxFeed account>"
#   DXFEED_TOKEN  = "<token from Bookmap → Connections → dxFeed Realtime>"
#
# Symbol format — dxFeed notation (NOT Bookmap's internal alias):
#   Continuous : /NQ:XCME  /ES:XCME  /MNQ:XCME  /MES:XCME
#   Contract   : /NQM26:XCME  /ESM26:XCME  (M=June, H=March, U=Sep, Z=Dec)
DXFEED_WS_URL = "wss://demo.dxfeed.com/dxlink-ws"   # replace with paid endpoint
DXFEED_TOKEN  = "demo"                                # replace with your token
DXFEED_SYMBOLS = [
    {"symbol": "/NQ:XCME",  "market": "US", "tick_size": 0.25, "name": "E-mini NQ"},
    # {"symbol": "/ES:XCME",  "market": "US", "tick_size": 0.25, "name": "E-mini S&P"},
    # {"symbol": "/MNQ:XCME", "market": "US", "tick_size": 0.25, "name": "Micro NQ"},
    # {"symbol": "/MES:XCME", "market": "US", "tick_size": 0.25, "name": "Micro S&P"},
]

# ── Bookmap Python API ────────────────────────────────────────────────────────
# Requires: pip install bookmap  +  Bookmap desktop running
# Enable the Python Add-On in Bookmap → Strategies → Add-Ons → + → Python Add-On
#
# BOOKMAP_ALIAS  — instrument alias shown in Bookmap's title bar, e.g. "NQ@CME"
#                  Used by monitor.py --bookmap and run.py --bookmap-alias
# BOOKMAP_LIVE_ALIASES — list of aliases to subscribe in live monitor mode
BOOKMAP_ALIAS        = "NQ@CME"
BOOKMAP_LIVE_ALIASES = [
    {"alias": "NQ@CME",  "market": "US", "tick_size": 0.25, "name": "E-mini NQ"},
    # {"alias": "ES@CME",  "market": "US", "tick_size": 0.25, "name": "E-mini S&P"},
    # {"alias": "MNQ@CME", "market": "US", "tick_size": 0.25, "name": "Micro NQ"},
]

# ── Futu connection ───────────────────────────────────────────────────────────
FUTU_HOST = "127.0.0.1"
FUTU_PORT = 11111

# ── Instruments to monitor (edit these to match your account) ─────────────────
# US futures — tick sizes: MES=0.25, ES=0.25, MNQ=0.25, NQ=0.25, SPY=0.01
WATCH_LIST = [
    {"symbol": "US.MES1!",  "market": "US", "tick_size": 0.25,  "name": "Micro E-mini S&P"},
    # {"symbol": "US.MNQ1!",  "market": "US", "tick_size": 0.25,  "name": "Micro E-mini NQ"},
    # {"symbol": "US.ES1!",   "market": "US", "tick_size": 0.25,  "name": "E-mini S&P"},
    # {"symbol": "US.NQ1!",   "market": "US", "tick_size": 0.25,  "name": "E-mini NQ"},
    # {"symbol": "US.SPY",    "market": "US", "tick_size": 0.01,  "name": "SPY ETF"},
    # {"symbol": "HK.HSImain","market": "HK", "tick_size": 1.0,   "name": "HSI Futures"},
]

# ── Session times (24h, all times in LOCAL EXCHANGE time) ────────────────────
# US = Eastern Time (ET). Timestamps from Futu/Bookmap must be in ET.
# Globex equity futures RTH: 09:30–16:15 ET (we call 15:30–16:15 "close")
SESSIONS = {
    "HK": {
        "RTH_open":  (9.25,  10.00),   # HSI opens 09:15, main rush 09:15–10:00
        "RTH_mid":   (10.00, 15.50),
        "RTH_close": (15.50, 16.30),   # HSI futures close 16:30 HKT
    },
    "US": {
        "RTH_open":  (9.50,  10.00),   # 09:30–10:00 ET — highest volume open
        "RTH_mid":   (10.00, 15.50),   # 10:00–15:30 ET
        "RTH_close": (15.50, 16.25),   # 15:30–16:15 ET (futures close 16:15)
    },
}

# ── Signal detection thresholds ───────────────────────────────────────────────
SIGNAL_PARAMS = {
    "absorption_avr_threshold":   3.5,
    "absorption_min_vol":         300,
    "absorption_price_stability": 2.0,
    "iceberg_ratio_threshold":    3.0,
    "iceberg_refresh_threshold":  0.6,
    "divergence_threshold":       0.45,
    "min_vol_ratio":              0.85,
    "stop_ticks":                 6,
    "target_ticks":               12,
    "min_bars_between_signals":   20,
    "allowed_sessions":           ("RTH_open", "RTH_mid", "RTH_close"),
    "exclude_news":               True,
}

# ── Pre-trade checker ─────────────────────────────────────────────────────────
MIN_SCORE_TO_ALERT = 6          # out of 10 — below this, signal is suppressed
ALERT_COOLDOWN_MIN = 15         # minutes between alerts for same symbol+setup

# ── Risk parameters ───────────────────────────────────────────────────────────
ACCOUNT_SIZE    = 100_000       # USD/HKD — for position sizing display
RISK_PCT        = 0.01          # 1% risk per trade
DAILY_LOSS_LIMIT_PCT = 0.02     # 2% max daily loss
COMMISSION      = 5.0           # per round-trip

DEFAULT_TICK_SIZE = WATCH_LIST[0]["tick_size"] if WATCH_LIST else 0.25
SIGNAL_PARAMS["tick_size"] = DEFAULT_TICK_SIZE
SIGNAL_PARAMS["commission_per_side"] = COMMISSION / 2


def tick_size_for(symbol: str | None, default: float | None = None) -> float:
    """Look up tick size from WATCH_LIST; fall back to DEFAULT_TICK_SIZE."""
    if symbol:
        for item in WATCH_LIST:
            if item["symbol"] == symbol:
                return item["tick_size"]
    if default is not None:
        return default
    return DEFAULT_TICK_SIZE

# ── Telegram alerts ───────────────────────────────────────────────────────────
# 1. Create a bot: message @BotFather on Telegram → /newbot
# 2. Get your chat ID: message @userinfobot
TELEGRAM_ENABLED = False        # set True after filling in token + chat_id
TELEGRAM_TOKEN   = ""           # e.g. "7123456789:AAF..."
TELEGRAM_CHAT_ID = ""           # e.g. "123456789"

# ── Web app (run_web.py) ──────────────────────────────────────────────────────
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
SCREENSHOTS_DIR.mkdir(exist_ok=True)

WEB_HOST = "127.0.0.1"
WEB_PORT = 8000

# Fixed lists shared by API validation and web form dropdowns
EMOTIONS = ["Calm", "Focused", "Confident", "Anxious", "FOMO", "Revenge",
            "Bored", "Tired", "Frustrated", "Euphoric"]
MISTAKE_CATEGORIES = ["No Mistake", "Chased entry", "Moved stop", "Early exit",
                      "Late exit", "Oversized", "No plan", "Ignored checklist",
                      "Traded news", "Overtraded"]
GRADE_SCALE = ["A+", "A", "B", "C", "D", "F"]
LESSON_CATEGORIES = ["execution", "psychology", "setup", "risk", "market"]

# Root cause taxonomy (from TradingCopilot): WHY the trade went wrong —
# `mistake` is what you did, `root_cause` is why you did it.
ROOT_CAUSES = ["correct", "patience", "FOMO", "misread", "plan-violation",
               "size-error", "no-read"]

# ── Daily discipline guardrails (Today page) ─────────────────────────────────
DAILY_LOSS_LIMIT_R = 3.0      # hard stop for the day (soft review at 2R)
CONSECUTIVE_LOSS_BREAK = 2    # after this many losses in a row → 30 min break

# Playbook lifecycle thresholds (auto-suggested status from live stats)
PLAYBOOK_LIFECYCLE = {
    "observing_max_n": 9,     # < 10 trades → Observing
    "testing_max_n": 19,      # 10–19 trades → Testing
    "active_min_wr": 0.55,    # ≥ 20 trades and WR > 55% → Active Edge
    "retire_wr": 0.40,        # ≥ 20 trades and WR < 40% → suggest Retire
}

# Session timeline checklist shown on the Today page (edit to your routine).
# Times are labels only — the page shows live HKT + ET clocks alongside.
TODAY_CHECKLIST = [
    {"time": "21:15 HKT", "text": "Game plan generated — bias, levels, invalidations confirmed"},
    {"time": "21:30–21:45 HKT", "text": "Opening noise window — observe only, no entries"},
    {"time": "21:45 HKT", "text": "Golden window opens — deploy only planned setups"},
    {"time": "22:45 HKT", "text": "Time-exit freeloaders — close positions held on hope"},
    {"time": "23:00 HKT", "text": "Hard cut — flat into the close, no overnight exposure"},
]

# $ per full point per contract/share, for the position size calculator
POINT_VALUES = {"NQ": 20.0, "MNQ": 2.0, "ES": 50.0, "MES": 5.0, "HSI": 50.0, "MHI": 10.0}

# $ value of one tick for one contract — used to compute dollar PnL
TICK_VALUES = {
    "US.MES1!": 1.25, "US.ES1!": 12.50,
    "US.MNQ1!": 0.50, "US.NQ1!": 5.00,
    "MES": 1.25, "ES": 12.50, "MNQ": 0.50, "NQ": 5.00,
}
TICK_VALUE_DEFAULT = 1.25

# ── Claude AI review (guru engine) ────────────────────────────────────────────
ANTHROPIC_API_KEY     = os.environ.get("ANTHROPIC_API_KEY", "")
# Deep model: weekly review, game plan, EOD debrief — quality over speed
CLAUDE_MODEL          = os.environ.get("SOFA_CLAUDE_MODEL", "claude-fable-5")
# Fast model: in-session calls (idea grading, per-trade review) — speed matters
CLAUDE_FAST_MODEL     = os.environ.get("SOFA_CLAUDE_FAST_MODEL", "claude-sonnet-4-6")
CLAUDE_FALLBACK_MODEL = "claude-opus-4-8"
AI_REVIEW_TRADE_COUNT = 30
AI_MAX_TOKENS         = 8000

# ── Clustering (discovery mode) ───────────────────────────────────────────────
CLUSTER_K      = 10
CLUSTER_ALGO   = "kmeans"       # kmeans | gmm | dbscan
CLUSTER_STRIDE = 8

# ── Backtesting ───────────────────────────────────────────────────────────────
IN_SAMPLE_PCT       = 0.70
SLIPPAGE_TICKS      = 1
MIN_OOS_TRADES      = 30
MIN_OOS_EXPECTANCY  = 0.25
MIN_OOS_WIN_RATE    = 0.45

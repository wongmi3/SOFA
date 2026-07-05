"""webapp/db.py — shared TradeJournal connection, additive migrations, write lock.

The web app reuses the existing SQLite journal (data/trade_journal.db) through
one shared connection. WAL mode + a process-wide write lock make this safe for
FastAPI's threadpool running alongside the CLI tools (monitor.py, run.py).

Migrations are additive and idempotent: new columns are only added when missing
(PRAGMA table_info guard), new tables use CREATE TABLE IF NOT EXISTS, and the
original DB file is backed up once before the first ALTER ever runs.
"""
from __future__ import annotations

import shutil
import sqlite3
import threading

import config
from journal import TradeJournal

BACKUP_PATH = config.DATA_DIR / "trade_journal.pre_webapp_backup.db"

# Additive columns for the existing trades table. Never rename or drop columns —
# the CLI (journal.py) must keep working against the same DB.
TRADE_COLUMNS = {
    "account":           "TEXT DEFAULT ''",
    "fees":              "REAL DEFAULT 0",      # other fees; `commission` stays broker RT
    "pnl_dollars":       "REAL",
    "take_profit_price": "REAL",                # planned TP; `target_price` stays scanner target
    "setup_rating":      "TEXT",                # A+ .. F
    "execution_rating":  "TEXT",                # A+ .. F
    "star_rating":       "INTEGER",             # 1 .. 5
    "mistake":           "TEXT DEFAULT 'No Mistake'",
    "entry_reason":      "TEXT",
    "exit_reason":       "TEXT",
    "review_notes":      "TEXT",
    "root_cause":        "TEXT",                # WHY it went wrong (config.ROOT_CAUSES)
}

NEW_TABLES = """
CREATE TABLE IF NOT EXISTS playbook (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    setup_type TEXT NOT NULL,
    thesis TEXT DEFAULT '',
    market_context TEXT DEFAULT '',
    entry_rules TEXT DEFAULT '[]',
    exit_rules TEXT DEFAULT '',
    invalidation TEXT DEFAULT '',
    risk_guidance TEXT DEFAULT '',
    status TEXT DEFAULT 'testing',
    rule_version TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    category TEXT NOT NULL,
    source TEXT DEFAULT 'manual',
    status TEXT DEFAULT 'hypothesis',
    linked_setup TEXT,
    linked_trade_ids TEXT DEFAULT '[]',
    rule_version TEXT,
    ai_metadata_json TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    filename TEXT NOT NULL,
    caption TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS ai_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    review_type TEXT NOT NULL,
    trade_id INTEGER,
    model TEXT,
    prompt_snapshot TEXT,
    response_json TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS game_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_date TEXT NOT NULL,
    instrument TEXT DEFAULT '',
    key_levels TEXT DEFAULT '[]',
    vix TEXT DEFAULT '',
    premarket_range TEXT DEFAULT '',
    overnight TEXT DEFAULT '',
    events TEXT DEFAULT '',
    yesterday TEXT DEFAULT '',
    mental_state INTEGER,
    mindset TEXT DEFAULT '',
    response_json TEXT,
    verdict TEXT,
    model TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS trade_ideas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument TEXT DEFAULT '',
    direction TEXT DEFAULT 'long',
    entry_price REAL,
    stop_price REAL,
    target_price REAL,
    setup_type TEXT DEFAULT '',
    conviction TEXT DEFAULT 'medium',
    tape_read TEXT DEFAULT '',
    atr REAL,
    grade TEXT,
    verdict TEXT,
    response_json TEXT,
    status TEXT DEFAULT 'graded',
    trade_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_lessons_status ON lessons(status);
CREATE INDEX IF NOT EXISTS idx_attach ON attachments(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_trades_mistake ON trades(mistake);
CREATE INDEX IF NOT EXISTS idx_gameplan_date ON game_plans(plan_date);
"""

_journal: TradeJournal | None = None
_init_lock = threading.Lock()

# Serializes all web-app writes to the shared connection.
write_lock = threading.Lock()


def get_journal() -> TradeJournal:
    global _journal
    with _init_lock:
        if _journal is None:
            _backup_once()
            _rotate_daily_backup()
            _journal = TradeJournal()
            _migrate(_journal.conn)
        return _journal


def _rotate_daily_backup(keep: int = 7) -> None:
    """One backup per day under data/backups/, pruned to the last `keep` days."""
    from datetime import datetime

    if not config.JOURNAL_DB.exists():
        return
    backups = config.DATA_DIR / "backups"
    backups.mkdir(exist_ok=True)
    today = backups / f"trade_journal-{datetime.now():%Y-%m-%d}.db"
    if not today.exists():
        shutil.copy2(config.JOURNAL_DB, today)
    old = sorted(backups.glob("trade_journal-*.db"))
    for path in old[:-keep]:
        path.unlink()


def get_conn() -> sqlite3.Connection:
    return get_journal().conn


def rows_to_dicts(cur: sqlite3.Cursor) -> list[dict]:
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _backup_once() -> None:
    if config.JOURNAL_DB.exists() and not BACKUP_PATH.exists():
        shutil.copy2(config.JOURNAL_DB, BACKUP_PATH)


def _migrate(conn: sqlite3.Connection) -> None:
    existing = {row[1] for row in conn.execute("PRAGMA table_info(trades)")}
    for col, decl in TRADE_COLUMNS.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE trades ADD COLUMN {col} {decl}")
    conn.executescript(NEW_TABLES)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    _seed_playbook(conn)
    _seed_imported_setups(conn)
    conn.commit()


def _seed_imported_setups(conn: sqlite3.Connection) -> None:
    """Setups imported from TradingCopilot (OF/Patterns) and the Gamma-Magnet
    terminal. Inserted by unique name, so re-running is a no-op and user edits
    are never overwritten."""
    import json

    seeds = [
        {
            "name": "Stop Hunt Reversal",
            "setup_type": "stop_hunt_reversal",
            "thesis": "Price spikes beyond a key level (prior day high/low, round number, "
                      "swing point) to trigger clustered stops, then immediately reverses. "
                      "Smart money uses the stop liquidity to fill large positions at good prices.",
            "market_context": "Needs an obvious level everyone can see. Distinguish from a real "
                              "breakout: stop hunt = spike then immediate reversal, volume spike "
                              "then dries up, CVD diverges, absorption on the reversal side. Real "
                              "breakout = holds beyond the level 2+ bars with sustained volume and "
                              "confirming CVD.",
            "entry_rules": [
                "Price sweeps beyond a clearly visible level",
                "Aggressive tape volume spikes AT the sweep extreme",
                "Large bid/offer stacking appears immediately on the reversal side",
                "CVD diverges sharply (price up but delta negative, or vice versa)",
                "Sweep bar has a long wick and closes back inside the range within 1–2 bars",
                "Do NOT chase the sweep — enter on the first bar closing back inside the prior range",
            ],
            "exit_rules": "Target the other side of the range or the prior key level. "
                          "Partial at 1R minimum.",
            "invalidation": "Price returns to the sweep extreme and holds there — the 'hunt' was "
                            "real initiative flow. Stop goes beyond the sweep extreme.",
            "risk_guidance": "Standard 1% risk. One attempt per level.",
        },
        {
            "name": "Stacked Imbalance",
            "setup_type": "stacked_imbalance",
            "thesis": "3+ consecutive bars of heavily one-sided aggressive flow (one side >70% of "
                      "volume) signal sustained institutional commitment — a momentum/continuation "
                      "signal, not a random spike.",
            "market_context": "Strongest mid-trend. Do NOT trade a stack into a major HVN/resistance "
                              "— that is absorption, not imbalance. Watch the heatmap: liquidity on "
                              "the opposing side being pulled confirms dealers won't stand in front.",
            "entry_rules": [
                "3+ consecutive bars with one side ≥ ~70% of traded volume",
                "Opposing liquidity thin or being pulled on the heatmap",
                "Volume increasing with each successive bar",
                "Bars close near their extreme (no wicks against the direction)",
                "Enter on the 3rd or 4th bar of the stack — never the 1st",
                "Not at a major opposing level (that's absorption)",
            ],
            "exit_rules": "Target next significant level or a measured move equal to the stack "
                          "height. Trail behind each new bar's low/high.",
            "invalidation": "Any bar in the stack closes against the direction — stop just beyond "
                            "the first bar of the stack.",
            "risk_guidance": "Standard 1% risk; tight stop makes R:R favourable.",
        },
        {
            "name": "Gamma Volume Void Magnet",
            "setup_type": "gamma_void_magnet",
            "thesis": "Short-gamma market makers are forced to hedge in the direction of price as "
                      "it drifts toward max-gamma walls. Volume voids (near-zero historical volume) "
                      "offer no support/resistance, so price accelerates magnetically through them "
                      "toward the wall in a hedging feedback loop.",
            "market_context": "Golden window only: 21:45–22:45 HKT when institutional algos are "
                              "fully engaged. Discard all signals during 21:30–21:45 opening noise. "
                              "Needs an options-flow map (gamma walls) + footprint volume profile.",
            "entry_rules": [
                "Volume void visible between current price and a max-gamma wall",
                "Inside the golden window (21:45–22:45 HKT) — never in opening noise",
                "Skip the 1st breakout wave — it is a liquidity trap",
                "Enter on the 2nd-wave retest when CVD inflects at ~45° confirming re-ignition",
                "Stop: French stop at 0.5× ATR just beyond the retest structure",
            ],
            "exit_rules": "Trim 67% at 1.5R and reset stop to breakeven on the rest. If no "
                          "expansion within 3–5 minutes of entry, time-exit the whole position "
                          "regardless of PnL.",
            "invalidation": "Retest structure breaks (0.5× ATR stop) or momentum fails to re-ignite "
                            "within 3–5 minutes.",
            "risk_guidance": "2% risk capital ÷ ATR sizing (conservative shares). Respect the "
                             "time-exit rule absolutely.",
        },
        {
            "name": "Gamma Flip Balanced Breakout",
            "setup_type": "gamma_flip_breakout",
            "thesis": "At major psychological strikes (round hundreds/thousands) heavy two-sided "
                      "open interest makes MMs long gamma (dampening). Once price breaks and holds, "
                      "they flip short gamma and become accelerants — the compression release is "
                      "explosive and directional.",
            "market_context": "Only at levels with visible OI concentration. Requires the index "
                              "(NQ) itself breaking intraday HoD/LoD to confirm macro bias.",
            "entry_rules": [
                "Price breaking AND holding a major psychological level with OI concentration",
                "Confluence 1: NQ breaking its intraday high/low of day (macro bias)",
                "Confluence 2: CVD explodes at ≥70° sweeping the intermediate DOM line",
                "Enter with momentum as the level clears and holds",
            ],
            "exit_rules": "Fast out: scale 91% at 1.1R immediately — defensive, high-probability "
                          "exit. Preserve capital over greed.",
            "invalidation": "Price re-accepts back through the flip line — exit immediately, no "
                            "hesitation, NO re-entry on the same level. Stop 2 ticks behind the line.",
            "risk_guidance": "Standard sizing; the tight 2-tick stop caps risk. One shot per level.",
        },
        {
            "name": "Mean Reversion Exhaustion",
            "setup_type": "mean_reversion_exhaustion",
            "thesis": "Price extended 2.5 SD beyond 1-min VWAP/outer Bollinger is a statistical "
                      "extreme, and heavy iceberg absorption against the trend while CVD pushes on "
                      "but price stalls is the tell-tale divergence of exhaustion.",
            "market_context": "Liquid index futures only. Counter-trend — the widest stop "
                              "distribution of all setups; patience and small size are the edge.",
            "entry_rules": [
                "Price ≥ 2.5 SD from 1-min VWAP / outside outer Bollinger band",
                "Heavy iceberg absorption visible against the trend on Bookmap",
                "CVD keeps pushing but price fails to make new highs/lows (divergence)",
                "Retries only at BETTER prices — never chase the same or worse price",
                "Iceberg absorption re-confirmed on every entry attempt",
            ],
            "exit_rules": "Do NOT exit at the VWAP mean — the edge is the opposite-side 1.5 SD "
                          "overshoot. Hold conviction through retraces. Hard time rules: 22:45 HKT "
                          "exit freeloaders, 23:00 HKT flat, no overnight.",
            "invalidation": "Absorption lifts (icebergs stop reloading) or price accepts at a new "
                            "extreme with confirming CVD.",
            "risk_guidance": "Conservative shares — oversizing is the primary killer of this "
                             "strategy. Widest stops of all setups.",
        },
    ]
    for s in seeds:
        conn.execute(
            "INSERT OR IGNORE INTO playbook (name, setup_type, thesis, market_context, "
            "entry_rules, exit_rules, invalidation, risk_guidance, status) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            [s["name"], s["setup_type"], s["thesis"], s["market_context"],
             json.dumps(s["entry_rules"]), s["exit_rules"], s["invalidation"],
             s["risk_guidance"], "testing"],
        )


def _seed_playbook(conn: sqlite3.Connection) -> None:
    """Seed the three detector setups as starter playbook entries (first run only)."""
    if conn.execute("SELECT COUNT(*) FROM playbook").fetchone()[0]:
        return
    import json

    from config import SIGNAL_PARAMS as P

    seeds = [
        {
            "name": "Absorption",
            "setup_type": "absorption",
            "thesis": "A large passive player is absorbing aggressive flow at a level without "
                      "letting price move. When sellers exhaust into a wall of resting bids "
                      "(or vice versa), price snaps back the other way.",
            "market_context": "Works best at obvious levels: prior day high/low, overnight extremes, "
                              "big round numbers. Needs real volume — dead tape gives false walls.",
            "entry_rules": [
                f"AVR (absorbed-vs-result ratio) ≥ {P['absorption_avr_threshold']} on the signal bar",
                f"Traded volume ≥ {P['absorption_min_vol']} contracts at the level",
                f"Price stability ≤ {P['absorption_price_stability']} ticks while volume prints",
                "Order book imbalance is extreme toward the absorbing side",
                "Level lines up with visible heatmap liquidity in Bookmap",
                "Session is RTH — no news window in the next 15 minutes",
            ],
            "exit_rules": f"Target {P['target_ticks']} ticks / stop {P['stop_ticks']} ticks. "
                          "Scale half at 1R, trail the rest behind the absorption level.",
            "invalidation": "The absorbing wall pulls (liquidity vanishes from the book) or price "
                            "trades through the level by more than 2 ticks — get out, do not argue.",
            "risk_guidance": "Standard 1% risk. Skip if spread is wide or tape is thin.",
        },
        {
            "name": "Iceberg",
            "setup_type": "iceberg",
            "thesis": "Hidden orders replenish at one price: executed volume massively exceeds "
                      "what the visible book showed. Someone big is accumulating — join them.",
            "market_context": "Most reliable during RTH open and close rotations when institutions "
                              "work large orders. Watch for repeated same-price prints on the tape.",
            "entry_rules": [
                f"Iceberg ratio (traded ÷ visible book) ≥ {P['iceberg_ratio_threshold']}",
                f"Book refresh rate ≥ {P['iceberg_refresh_threshold']} — size keeps reloading",
                "Price holds the iceberg price on multiple touches",
                "Enter in the direction the iceberg defends (buy above bid iceberg, sell below ask iceberg)",
                f"Volume ratio ≥ {P['min_vol_ratio']} vs rolling average — real participation",
            ],
            "exit_rules": f"Target {P['target_ticks']} ticks / stop {P['stop_ticks']} ticks. "
                          "If the iceberg finishes and price accelerates, let the runner work.",
            "invalidation": "Replenishment stops and the level trades through — the iceberg is done "
                            "or was never there.",
            "risk_guidance": "Standard 1% risk. Do not add to the position while the level is being tested.",
        },
        {
            "name": "Delta Divergence",
            "setup_type": "delta_divergence",
            "thesis": "Price makes a new extreme but cumulative delta refuses to confirm — the "
                      "aggressors are trapped. Fade the move back toward value.",
            "market_context": "Best at exhaustion points after an extended push: late RTH_open drive "
                              "or into the close. Avoid fresh-trend starts where delta simply lags.",
            "entry_rules": [
                f"Divergence score ≥ {P['divergence_threshold']} (price vs cumulative delta)",
                "Price at/beyond a meaningful extreme (swing high/low, value area edge)",
                "Aggressive volume drying up on the push (declining vol ratio)",
                "No major news pending; session in allowed list",
                "Confirm with the tape: buyers hitting into offers but price stalls",
            ],
            "exit_rules": f"Target {P['target_ticks']} ticks / stop {P['stop_ticks']} ticks beyond "
                          "the extreme. Take profit into the prior balance area — do not overstay a fade.",
            "invalidation": "Delta flips and confirms the move, or price holds beyond the extreme for "
                            "more than a few bars — the 'trap' was real initiative flow.",
            "risk_guidance": "Standard 1% risk. Never fade twice in a row after a stop-out on the same level.",
        },
    ]
    for s in seeds:
        conn.execute(
            "INSERT INTO playbook (name, setup_type, thesis, market_context, entry_rules, "
            "exit_rules, invalidation, risk_guidance, status) VALUES (?,?,?,?,?,?,?,?,?)",
            [s["name"], s["setup_type"], s["thesis"], s["market_context"],
             json.dumps(s["entry_rules"]), s["exit_rules"], s["invalidation"],
             s["risk_guidance"], "testing"],
        )

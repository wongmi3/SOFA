"""journal.py — SQLite trade journal for live and backtest trade tracking."""
from __future__ import annotations
import sqlite3, json
import pandas as pd
from datetime import datetime
from config import JOURNAL_DB

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_type TEXT DEFAULT 'live',
    rule_version TEXT DEFAULT 'v1.0',
    timestamp_entry TEXT NOT NULL,
    timestamp_exit TEXT,
    instrument TEXT DEFAULT '',
    setup_type TEXT,
    direction TEXT,
    session TEXT,
    entry_price REAL, exit_price REAL, stop_price REAL, target_price REAL,
    contracts INTEGER DEFAULT 1,
    outcome TEXT,
    pnl_ticks REAL, r_multiple REAL, commission REAL DEFAULT 5.0,
    pre_trade_score REAL, emotional_state TEXT, exit_grade TEXT,
    daily_pnl_before REAL DEFAULT 0, trade_num_today INTEGER DEFAULT 1,
    avr REAL, imbalance REAL, divergence_score REAL, vol_ratio REAL,
    notes TEXT, metadata_json TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS rule_versions (
    version TEXT PRIMARY KEY, deployed_at TEXT, hypothesis TEXT,
    backtest_oos_wr REAL, backtest_oos_exp REAL, live_wr REAL,
    live_exp REAL, live_n_trades INTEGER DEFAULT 0, status TEXT DEFAULT 'active', notes TEXT
);
CREATE INDEX IF NOT EXISTS idx_ts   ON trades(timestamp_entry);
CREATE INDEX IF NOT EXISTS idx_type ON trades(setup_type);
CREATE INDEX IF NOT EXISTS idx_sess ON trades(session);
CREATE INDEX IF NOT EXISTS idx_emo  ON trades(emotional_state);
"""

class TradeJournal:
    def __init__(self):
        JOURNAL_DB.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(JOURNAL_DB), check_same_thread=False)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def log_trade(self, **kw) -> int:
        if "metadata_json" in kw and isinstance(kw["metadata_json"], dict):
            kw["metadata_json"] = json.dumps(kw["metadata_json"])
        cols = ", ".join(kw); ph = ", ".join("?"*len(kw))
        cur  = self.conn.execute(f"INSERT INTO trades ({cols}) VALUES ({ph})", list(kw.values()))
        self.conn.commit()
        return cur.lastrowid

    def import_backtest_results(self, df: pd.DataFrame, version: str = "v1.0") -> int:
        rows = []
        for _, r in df.iterrows():
            rows.append(dict(trade_type="backtest", rule_version=version,
                timestamp_entry=str(r.get("timestamp","")), setup_type=r.get("setup_type",""),
                direction=r.get("direction",""), session=r.get("session",""),
                entry_price=r.get("entry_price"), exit_price=r.get("exit_price"),
                outcome=r.get("outcome"), pnl_ticks=r.get("pnl_ticks"),
                r_multiple=r.get("r_multiple"), avr=r.get("avr"),
                imbalance=r.get("imbalance"), divergence_score=r.get("divergence_score")))
        self.conn.executemany(
            "INSERT INTO trades (trade_type,rule_version,timestamp_entry,setup_type,"
            "direction,session,entry_price,exit_price,outcome,pnl_ticks,r_multiple,"
            "avr,imbalance,divergence_score) VALUES "
            "(:trade_type,:rule_version,:timestamp_entry,:setup_type,:direction,:session,"
            ":entry_price,:exit_price,:outcome,:pnl_ticks,:r_multiple,:avr,:imbalance,:divergence_score)", rows)
        self.conn.commit()
        return len(rows)

    def get_trades(self, trade_type="live") -> pd.DataFrame:
        return pd.read_sql_query("SELECT * FROM trades WHERE trade_type=? ORDER BY timestamp_entry",
                                 self.conn, params=[trade_type])

    def twenty_trade_check(self) -> dict:
        df = self.get_trades("live").tail(20)
        if len(df) < 20:
            return {"eligible": False, "reason": f"Only {len(df)} live trades (need 20)"}
        wr  = (df["outcome"]=="win").mean()
        exp = df["r_multiple"].mean()
        mc  = 0; cur = 0
        for o in df["outcome"]: cur = cur+1 if o!="win" else 0; mc=max(mc,cur)
        ok  = exp>=0.25 and wr>=0.42 and mc<=6
        return {"eligible":ok,"win_rate":round(wr,3),"expectancy":round(exp,4),
                "max_consec_losses":mc,"verdict":"SCALE UP ELIGIBLE" if ok else "HOLD SIZE"}

    def weekly_ai_prompt(self, n: int = 20) -> str:
        df = self.get_trades("live").tail(n)
        if df.empty: return "No live trades yet."
        csv = df[["timestamp_entry","setup_type","session","direction",
                  "outcome","r_multiple","emotional_state","exit_grade",
                  "pre_trade_score","avr","divergence_score"]].to_csv(index=False)
        return f"""Here are my last {len(df)} live trades:\n\n{csv}
Analyze:
1. Win rate and expectancy vs targets (>45% WR, >0.3R)
2. Which emotional state correlated with losses
3. Best and worst session
4. Exit grade distribution — am I following the plan?
5. Pre-trade score on wins vs losses — is the checker predicting outcomes?
6. One specific actionable change for next week"""

    def segment_analysis(self) -> pd.DataFrame:
        df = self.get_trades("live")
        if df.empty: return pd.DataFrame()
        df["win"] = (df["outcome"]=="win").astype(int)
        segs = []
        for col in ["setup_type","session","emotional_state","direction"]:
            if col not in df.columns: continue
            g = df.groupby(col).agg(n=("win","count"),win_rate=("win","mean"),
                                    expectancy=("r_multiple","mean"),
                                    total_r=("r_multiple","sum")).reset_index()
            g["var"] = col; g.rename(columns={col:"val"}, inplace=True)
            segs.append(g)
        return pd.concat(segs,ignore_index=True).sort_values("expectancy",ascending=False)

    def close(self): self.conn.close()

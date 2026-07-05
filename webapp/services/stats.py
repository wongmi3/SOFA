"""webapp/services/stats.py — derived trade fields + journal statistics.

All dollar-PnL math lives here (single source of truth):
    pnl_dollars = pnl_ticks * tick_value * contracts - commission - fees
"""
from __future__ import annotations

from typing import Any, Optional

import pandas as pd

import config
from webapp import db, repositories as repo


# ── instrument helpers ────────────────────────────────────────────────────────

def tick_value_for(instrument: str) -> float:
    """$ per tick per contract. Exact key first, then longest substring match."""
    instrument = (instrument or "").upper()
    if instrument in config.TICK_VALUES:
        return config.TICK_VALUES[instrument]
    for key in sorted(config.TICK_VALUES, key=len, reverse=True):
        if key.upper() in instrument:
            return config.TICK_VALUES[key]
    return config.TICK_VALUE_DEFAULT


def tick_size_for(instrument: str) -> float:
    return config.tick_size_for(instrument or None)


# ── derived trade fields ──────────────────────────────────────────────────────

DERIVED_FIELDS = ("pnl_ticks", "r_multiple", "pnl_dollars", "outcome")


def derive_trade_fields(t: dict[str, Any], force: bool = False) -> dict[str, Any]:
    """Compute pnl_ticks / r_multiple / pnl_dollars / outcome from trade inputs.

    force=False fills only missing values (create); force=True recomputes all
    (used after a price/size edit). Returns just the four derived fields.
    """
    tick_size = tick_size_for(t.get("instrument", ""))
    tick_val = tick_value_for(t.get("instrument", ""))
    sign = -1 if t.get("direction") == "short" else 1
    entry, exit_ = t.get("entry_price"), t.get("exit_price")
    stop = t.get("stop_price")
    contracts = t.get("contracts") or 1
    costs = (t.get("commission") or 0) + (t.get("fees") or 0)

    pnl_ticks = t.get("pnl_ticks")
    if (force or pnl_ticks is None) and entry is not None and exit_ is not None:
        pnl_ticks = round(sign * (exit_ - entry) / tick_size, 2)

    r_multiple = t.get("r_multiple")
    if (force or r_multiple is None) and pnl_ticks is not None and stop is not None and entry is not None:
        risk_ticks = abs(entry - stop) / tick_size
        if risk_ticks > 0:
            r_multiple = round(pnl_ticks / risk_ticks, 3)

    pnl_dollars = t.get("pnl_dollars")
    if (force or pnl_dollars is None) and pnl_ticks is not None:
        pnl_dollars = round(pnl_ticks * tick_val * contracts - costs, 2)

    outcome = t.get("outcome")
    if force or not outcome:
        basis = pnl_dollars if pnl_dollars is not None else pnl_ticks
        if basis is not None:
            outcome = "win" if basis > 0 else ("loss" if basis < 0 else "scratch")

    return {"pnl_ticks": pnl_ticks, "r_multiple": r_multiple,
            "pnl_dollars": pnl_dollars, "outcome": outcome}


# ── statistics ────────────────────────────────────────────────────────────────

def load_df(filters: dict[str, Any]) -> pd.DataFrame:
    where, params = repo.trade_where(filters)
    return pd.read_sql_query(
        f"SELECT * FROM trades{where} ORDER BY timestamp_entry, id",
        db.get_conn(), params=params,
    )


def summary(filters: dict[str, Any]) -> dict:
    df = load_df(filters)
    n = len(df)
    if n == 0:
        return {"n": 0}
    r = df["r_multiple"].astype(float)
    dollars = df["pnl_dollars"].astype(float)
    wins = df["outcome"] == "win"
    losses = df["outcome"] == "loss"

    gross_win = r[r > 0].sum()
    gross_loss = abs(r[r < 0].sum())
    cum = r.fillna(0).cumsum()
    max_dd = (cum.cummax() - cum).max()

    return {
        "max_drawdown_r": _f(max_dd),
        "n": n,
        "wins": int(wins.sum()),
        "losses": int(losses.sum()),
        "scratches": int((df["outcome"] == "scratch").sum()),
        "win_rate": _f(wins.mean()),
        "expectancy": _f(r.mean()),
        "total_r": _f(r.sum()),
        "net_dollars": _f(dollars.sum()) if dollars.notna().any() else None,
        "profit_factor": _f(gross_win / gross_loss) if gross_loss > 0 else None,
        "avg_win_r": _f(r[wins].mean()),
        "avg_loss_r": _f(r[losses].mean()),
        "best_r": _f(r.max()),
        "worst_r": _f(r.min()),
        "max_win_streak": _max_streak(df["outcome"], "win"),
        "max_loss_streak": _max_streak(df["outcome"], "loss"),
        "current_streak": _current_streak(df["outcome"]),
        "first_trade": df["timestamp_entry"].iloc[0],
        "last_trade": df["timestamp_entry"].iloc[-1],
    }


def equity(filters: dict[str, Any]) -> dict:
    df = load_df(filters)
    if df.empty:
        return {"timestamps": [], "cum_r": [], "cum_dollars": None}
    r = df["r_multiple"].astype(float).fillna(0)
    d = df["pnl_dollars"].astype(float)
    has_dollars = d.notna().any()
    return {
        "timestamps": df["timestamp_entry"].tolist(),
        "cum_r": r.cumsum().round(2).tolist(),
        "cum_dollars": d.fillna(0).cumsum().round(2).tolist() if has_dollars else None,
    }


def calendar(year: int, month: int, filters: dict[str, Any]) -> dict:
    filters = dict(filters)
    filters["date_from"] = f"{year:04d}-{month:02d}-01"
    filters["date_to"] = f"{year:04d}-{month:02d}-31"
    df = load_df(filters)
    if df.empty:
        return {}
    df["day"] = df["timestamp_entry"].str[:10]
    out = {}
    for day, g in df.groupby("day"):
        d = g["pnl_dollars"].astype(float)
        out[day] = {
            "n": len(g),
            "r": _f(g["r_multiple"].astype(float).sum()),
            "dollars": _f(d.sum()) if d.notna().any() else None,
        }
    return out


_DOW_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
BREAKDOWN_DIMS = ("setup_type", "session", "direction", "emotional_state", "mistake",
                  "root_cause", "dow", "hour")


def breakdown(by: str, filters: dict[str, Any]) -> list[dict]:
    df = load_df(filters)
    if df.empty:
        return []
    ts = pd.to_datetime(df["timestamp_entry"], errors="coerce")
    if by == "dow":
        df["_key"] = ts.dt.day_name()
    elif by == "hour":
        df["_key"] = ts.dt.hour.astype("Int64").astype(str).str.zfill(2) + ":00"
    else:
        df["_key"] = df[by].fillna("—").replace("", "—")

    df["_win"] = (df["outcome"] == "win").astype(int)
    df["_r"] = df["r_multiple"].astype(float)
    df["_d"] = df["pnl_dollars"].astype(float)
    g = df.groupby("_key").agg(
        n=("_win", "count"), win_rate=("_win", "mean"),
        expectancy=("_r", "mean"), total_r=("_r", "sum"), dollars=("_d", "sum"),
    ).reset_index().rename(columns={"_key": "value"})
    has_dollars = df["_d"].notna().any()

    rows = []
    for _, row in g.iterrows():
        rows.append({
            "value": row["value"], "n": int(row["n"]),
            "win_rate": _f(row["win_rate"]), "expectancy": _f(row["expectancy"]),
            "total_r": _f(row["total_r"]),
            "dollars": _f(row["dollars"]) if has_dollars else None,
        })
    if by == "dow":
        rows.sort(key=lambda x: _DOW_ORDER.index(x["value"]) if x["value"] in _DOW_ORDER else 99)
    elif by == "hour":
        rows.sort(key=lambda x: x["value"])
    else:
        rows.sort(key=lambda x: (x["expectancy"] is None, -(x["expectancy"] or 0)))
    return rows


SCORE_BUCKETS = [(0, 6, "< 6"), (6, 7, "6–7"), (7, 8, "7–8"), (8, 9, "8–9"), (9, 10.01, "9–10")]


def score_correlation(filters: dict[str, Any]) -> dict:
    df = load_df(filters)
    df = df[df["pre_trade_score"].notna()]
    if df.empty:
        return {"buckets": [], "points": []}
    buckets = []
    for lo, hi, label in SCORE_BUCKETS:
        seg = df[(df["pre_trade_score"] >= lo) & (df["pre_trade_score"] < hi)]
        if len(seg) == 0:
            buckets.append({"label": label, "n": 0, "win_rate": None, "expectancy": None})
        else:
            buckets.append({
                "label": label, "n": len(seg),
                "win_rate": _f((seg["outcome"] == "win").mean()),
                "expectancy": _f(seg["r_multiple"].astype(float).mean()),
            })
    pts = df[["pre_trade_score", "r_multiple"]].dropna()
    if len(pts) > 500:
        pts = pts.sample(500, random_state=1)
    points = [[_f(s), _f(r)] for s, r in pts.itertuples(index=False)]
    return {"buckets": buckets, "points": points}


def playbook_stats(setup_type: str, trade_type: str = "live") -> dict:
    df = load_df({"trade_type": trade_type, "setup_type": setup_type})
    if df.empty:
        return {"n": 0, "sparkline": [], "suggested_status": lifecycle_suggestion(0, None)}
    r = df["r_multiple"].astype(float).fillna(0)
    last20 = df.tail(20)
    n = len(df)
    win_rate = _f((df["outcome"] == "win").mean())
    return {
        "n": n,
        "win_rate": win_rate,
        "expectancy": _f(df["r_multiple"].astype(float).mean()),
        "total_r": _f(r.sum()),
        "last20_win_rate": _f((last20["outcome"] == "win").mean()),
        "last20_expectancy": _f(last20["r_multiple"].astype(float).mean()),
        "sparkline": r.cumsum().round(2).tolist()[-60:],
        "suggested_status": lifecycle_suggestion(n, win_rate),
    }


def lifecycle_suggestion(n: int, win_rate: Optional[float]) -> dict:
    """TradingCopilot's quantified pattern lifecycle, computed from live stats."""
    cfg = config.PLAYBOOK_LIFECYCLE
    if n <= cfg["observing_max_n"]:
        return {"stage": "observing", "label": f"Observing ({n}/10 trades)"}
    if n <= cfg["testing_max_n"]:
        return {"stage": "testing", "label": f"Testing ({n}/20 trades)"}
    wr = win_rate or 0
    if wr < cfg["retire_wr"]:
        return {"stage": "retire", "label": f"Suggest retire — WR {wr:.0%} < {cfg['retire_wr']:.0%} over {n}"}
    if wr > cfg["active_min_wr"]:
        return {"stage": "active", "label": f"Active edge — WR {wr:.0%} over {n}"}
    return {"stage": "testing", "label": f"Inconclusive — WR {wr:.0%} over {n}, keep testing"}


def hold_time(filters: dict[str, Any]) -> dict:
    """Hold-time discipline (from the Gamma terminal): are losers held longer than winners?"""
    df = load_df(filters)
    df = df[df["timestamp_exit"].notna() & (df["timestamp_exit"] != "")]
    if df.empty:
        return {"n": 0}
    entry = pd.to_datetime(df["timestamp_entry"], errors="coerce")
    exit_ = pd.to_datetime(df["timestamp_exit"], errors="coerce")
    df = df.assign(_hold=(exit_ - entry).dt.total_seconds() / 60)
    df = df[df["_hold"].notna() & (df["_hold"] >= 0)]
    if df.empty:
        return {"n": 0}
    wins = df[df["outcome"] == "win"]
    losses = df[df["outcome"] == "loss"]
    avg_win_hold = _f(wins["_hold"].mean())
    avg_loss_hold = _f(losses["_hold"].mean())
    pts = df[["_hold", "r_multiple"]].dropna()
    if len(pts) > 400:
        pts = pts.sample(400, random_state=1)
    return {
        "n": len(df),
        "avg_win_hold": avg_win_hold,
        "avg_loss_hold": avg_loss_hold,
        "median_hold": _f(df["_hold"].median()),
        "discipline_failure": (avg_win_hold is not None and avg_loss_hold is not None
                               and len(wins) > 0 and len(losses) > 0
                               and avg_loss_hold > avg_win_hold),
        "points": [[_f(h), _f(r)] for h, r in pts.itertuples(index=False)],
    }


def today_risk() -> dict:
    """Live risk guardrail for the Today page, from today's journal trades."""
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    df = load_df({"trade_type": "live", "date_from": today, "date_to": today})
    limit = config.DAILY_LOSS_LIMIT_R
    if df.empty:
        return {"date": today, "n": 0, "total_r": 0, "loss_r_used": 0, "limit_r": limit,
                "consecutive_losses": 0, "status": "ok", "win_rate": None}
    r = df["r_multiple"].astype(float).fillna(0)
    total_r = float(r.sum())
    loss_r_used = abs(min(total_r, 0.0))
    consec = 0
    for o in reversed(list(df["outcome"])):
        if o == "loss":
            consec += 1
        elif o == "win":
            break
    status = "stop" if loss_r_used >= limit else ("caution" if loss_r_used >= limit - 1 else "ok")
    closed = df[df["outcome"].isin(["win", "loss"])]
    return {
        "date": today, "n": len(df), "total_r": _f(total_r),
        "loss_r_used": _f(loss_r_used), "limit_r": limit,
        "consecutive_losses": consec,
        "consecutive_loss_break": config.CONSECUTIVE_LOSS_BREAK,
        "status": status,
        "win_rate": _f((closed["outcome"] == "win").mean()) if len(closed) else None,
    }


def _f(v) -> Optional[float]:
    """NaN-safe float for JSON."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else round(f, 4)


def _max_streak(outcomes: pd.Series, kind: str) -> int:
    best = cur = 0
    for o in outcomes:
        cur = cur + 1 if o == kind else 0
        best = max(best, cur)
    return best


def _current_streak(outcomes: pd.Series) -> dict:
    seq = [o for o in outcomes if o in ("win", "loss")]
    if not seq:
        return {"kind": None, "n": 0}
    kind, n = seq[-1], 0
    for o in reversed(seq):
        if o != kind:
            break
        n += 1
    return {"kind": kind, "n": n}

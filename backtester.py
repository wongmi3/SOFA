"""backtester.py — walk-forward backtest engine with realistic fills."""
from __future__ import annotations
import numpy as np
import pandas as pd
from detector import Signal, SignalParams
from config import SLIPPAGE_TICKS


def _simulate(df, sig: Signal, params: SignalParams) -> dict:
    tick = params.tick_size
    slip = SLIPPAGE_TICKS * tick
    d    = sig.direction
    e    = sig.entry_price + (slip if d=="long" else -slip)
    stop = sig.stop_price
    tgt  = sig.target_price
    px   = df["price"].values
    out, ep = "timeout", e
    for j in range(sig.idx+1, min(sig.idx+200, len(px))):
        p = px[j]
        if d == "long":
            if p <= stop: out="loss"; ep=stop-slip; break
            if p >= tgt:  out="win";  ep=tgt-slip;  break
        else:
            if p >= stop: out="loss"; ep=stop+slip; break
            if p <= tgt:  out="win";  ep=tgt+slip;  break
    pnl  = (ep-e)/tick if d=="long" else (e-ep)/tick
    r    = pnl/params.stop_ticks if params.stop_ticks else 0
    return dict(
        timestamp=sig.timestamp, setup_type=sig.setup_type,
        direction=d, session=sig.session,
        entry_price=round(e,2), exit_price=round(ep,2),
        stop_price=round(stop,2), target_price=round(tgt,2),
        outcome=out, pnl_ticks=round(pnl,2), r_multiple=round(r,3),
        commission=params.commission_per_side*2, confidence=sig.confidence,
        avr=sig.metadata.get("avr",0), imbalance=sig.metadata.get("imbalance",0),
        divergence_score=sig.metadata.get("divergence_score",0),
        vol_ratio=sig.metadata.get("vol_ratio",0),
    )


def run_backtest(df, signals, params, label=""):
    if not signals: return pd.DataFrame()
    out = pd.DataFrame([_simulate(df, s, params) for s in signals])
    out["label"] = label
    return out


def compute_stats(trades: pd.DataFrame, label: str = "") -> dict:
    if trades is None or trades.empty or len(trades) < 5:
        return {"label":label,"n_trades":0,"expectancy":-9,"win_rate":0,
                "profit_factor":0,"sharpe":0,"max_drawdown_r":0,"avg_rr":0,"total_r":0,"max_consec_losses":0}
    wins   = trades[trades["outcome"]=="win"]
    losses = trades[trades["outcome"]=="loss"]
    n      = len(trades)
    wr     = len(wins)/n
    aw     = wins["r_multiple"].mean()  if len(wins)   else 0
    al     = losses["r_multiple"].abs().mean() if len(losses) else 0
    exp    = wr*aw-(1-wr)*al
    gp     = wins["r_multiple"].sum()   if len(wins)   else 0
    gl     = losses["r_multiple"].abs().sum() if len(losses) else 0.01
    pf     = gp/gl
    eq     = trades["r_multiple"].cumsum().values
    dd     = (np.maximum.accumulate(eq)-eq).max()
    std    = trades["r_multiple"].std()
    sh     = (exp/std*np.sqrt(240)) if std>0 else 0
    mc,cur = 0,0
    for o in (trades["outcome"]=="win").values:
        cur = 0 if o else cur+1; mc=max(mc,cur)
    return dict(label=label,n_trades=n,win_rate=round(wr,3),
                avg_win_r=round(aw,3),avg_loss_r=round(al,3),
                expectancy=round(exp,4),profit_factor=round(pf,3),
                max_drawdown_r=round(dd,2),sharpe=round(sh,3),
                max_consec_losses=mc,avg_rr=round(aw/max(al,0.01),2),
                total_r=round(trades["r_multiple"].sum(),2))


def walk_forward_split(df, signals, pct=0.70):
    if not signals: return [],[]
    cut = signals[int(len(signals)*pct)].timestamp
    return [s for s in signals if s.timestamp<cut],[s for s in signals if s.timestamp>=cut]


def print_stats(s: dict) -> None:
    print(f"\n── {s['label']} ({s['n_trades']} trades) {'─'*30}")
    if s["n_trades"]<5: print("  Insufficient trades"); return
    print(f"  Win rate:      {s['win_rate']:.1%}")
    print(f"  Avg R:R:       {s['avg_rr']:.2f}")
    print(f"  Expectancy:    {s['expectancy']:+.4f}R")
    print(f"  Profit factor: {s['profit_factor']:.2f}")
    print(f"  Max drawdown:  {s['max_drawdown_r']:.2f}R")
    print(f"  Sharpe(ann.):  {s['sharpe']:.2f}")
    print(f"  Total R:       {s['total_r']:+.1f}R")

"""
Cluster backtester.

For each discovered cluster, simulates what would have happened
if you entered a trade at every instance of that cluster.

This is how raw data clusters become named, proven setups:
  - High win-rate cluster → becomes a setup you trade
  - Low win-rate cluster  → avoid or investigate further
  - Mixed cluster         → may need sub-clustering or extra filters

Outputs a ranked table: best clusters to trade sorted by expectancy.
"""

from __future__ import annotations
import numpy as np
import pandas as pd


DEFAULT_STOP_TICKS   = 6
DEFAULT_TARGET_TICKS = 12
TICK_SIZE            = 0.25
SLIPPAGE_TICKS       = 1
COMMISSION           = 5.00   # per round-trip
FORWARD_BARS         = 150    # max bars to look forward per trade


def simulate_from_cluster(
    raw_df: pd.DataFrame,
    features_df: pd.DataFrame,
    cluster_id: int,
    direction: str = "auto",    # "long" | "short" | "auto"
    stop_ticks: int   = DEFAULT_STOP_TICKS,
    target_ticks: int = DEFAULT_TARGET_TICKS,
    min_gap_ticks: int = 20,    # cooldown between trades in same cluster
) -> pd.DataFrame:
    """
    Find every instance of cluster_id in features_df.
    For each instance, simulate a forward trade in raw_df.
    Return trade-level results DataFrame.
    """
    instances = features_df[features_df["cluster"] == cluster_id].copy()
    if instances.empty:
        return pd.DataFrame()

    prices    = raw_df["price"].values
    slip      = SLIPPAGE_TICKS * TICK_SIZE
    trades    = []
    last_i    = -min_gap_ticks

    for _, snap in instances.iterrows():
        raw_idx = int(snap["_idx"])
        if raw_idx - last_i < min_gap_ticks:
            continue
        if raw_idx >= len(prices) - FORWARD_BARS:
            continue

        # Auto-determine direction from imbalance + delta
        if direction == "auto":
            dir_ = "long" if snap["f_imbalance_now"] > 0.5 else "short"
        else:
            dir_ = direction

        entry = prices[raw_idx] + (slip if dir_ == "long" else -slip)
        stop  = entry - stop_ticks  * TICK_SIZE if dir_ == "long" \
                else entry + stop_ticks  * TICK_SIZE
        tgt   = entry + target_ticks * TICK_SIZE if dir_ == "long" \
                else entry - target_ticks * TICK_SIZE

        outcome, exit_p = "timeout", entry
        for j in range(raw_idx + 1, min(raw_idx + FORWARD_BARS, len(prices))):
            p = prices[j]
            if dir_ == "long":
                if p <= stop:   outcome = "loss"; exit_p = stop - slip;  break
                if p >= tgt:    outcome = "win";  exit_p = tgt  - slip;  break
            else:
                if p >= stop:   outcome = "loss"; exit_p = stop + slip;  break
                if p <= tgt:    outcome = "win";  exit_p = tgt  + slip;  break

        pnl_t = (exit_p - entry) / TICK_SIZE if dir_ == "long" \
                else (entry - exit_p) / TICK_SIZE
        r     = pnl_t / stop_ticks

        trades.append({
            "cluster":     cluster_id,
            "timestamp":   snap["_timestamp"],
            "session":     snap["_session"],
            "direction":   dir_,
            "entry":       round(entry, 2),
            "exit":        round(exit_p, 2),
            "outcome":     outcome,
            "pnl_ticks":   round(pnl_t, 2),
            "r_multiple":  round(r, 3),
            "imbalance":   round(snap["f_imbalance_now"], 3),
            "avr_now":     round(snap["f_avr_now"], 2),
            "delta_div":   round(snap["f_delta_div"], 3),
            "vol_ratio":   round(snap["f_vol_ratio_now"], 2),
            "hour":        snap["_hour"],
        })
        last_i = raw_idx

    return pd.DataFrame(trades)


def compute_cluster_stats(trades_df: pd.DataFrame, cluster_id: int) -> dict:
    """Full statistics for one cluster's trade results."""
    if trades_df.empty or len(trades_df) < 8:
        return {"cluster": cluster_id, "n_trades": len(trades_df),
                "expectancy": -9, "win_rate": 0, "viable": False}

    wins   = trades_df[trades_df["outcome"] == "win"]
    losses = trades_df[trades_df["outcome"] == "loss"]
    n      = len(trades_df)
    wr     = len(wins) / n
    aw     = wins["r_multiple"].mean()  if len(wins)   else 0
    al     = losses["r_multiple"].abs().mean() if len(losses) else 0
    exp    = wr * aw - (1 - wr) * al
    gp     = wins["r_multiple"].sum()   if len(wins)   else 0
    gl     = losses["r_multiple"].abs().sum() if len(losses) else 0.01
    pf     = gp / gl

    eq     = trades_df["r_multiple"].cumsum().values
    peak   = np.maximum.accumulate(eq)
    max_dd = (peak - eq).max()

    # Best session
    sess_exp = trades_df.groupby("session")["r_multiple"].mean()
    best_sess = sess_exp.idxmax() if not sess_exp.empty else "N/A"

    # Best hour range
    trades_df = trades_df.copy()
    trades_df["hour_bin"] = (trades_df["hour"] // 1).astype(int)
    hour_exp   = trades_df.groupby("hour_bin")["r_multiple"].mean()
    best_hour  = int(hour_exp.idxmax()) if not hour_exp.empty else 0

    viable = (wr >= 0.42 and exp >= 0.20 and n >= 20 and pf >= 1.2)

    return {
        "cluster":      cluster_id,
        "n_trades":     n,
        "win_rate":     round(wr, 3),
        "avg_win_r":    round(aw, 3),
        "avg_loss_r":   round(al, 3),
        "expectancy":   round(exp, 4),
        "profit_factor":round(pf, 3),
        "max_dd_r":     round(max_dd, 2),
        "total_r":      round(trades_df["r_multiple"].sum(), 2),
        "best_session": best_sess,
        "best_hour":    best_hour,
        "viable":       viable,
    }


def backtest_all_clusters(
    raw_df: pd.DataFrame,
    features_df: pd.DataFrame,
    cluster_descriptions: dict[int, str],
    stop_ticks: int   = DEFAULT_STOP_TICKS,
    target_ticks: int = DEFAULT_TARGET_TICKS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Run forward simulation for every cluster.
    Returns:
      summary  — one row per cluster, sorted by expectancy
      all_trades — all trades from all clusters combined
    """
    cluster_ids = [c for c in features_df["cluster"].unique() if c != -1]
    print(f"\nBacktesting {len(cluster_ids)} clusters...")

    summaries  = []
    all_trades = []

    for cid in sorted(cluster_ids):
        n_inst = (features_df["cluster"] == cid).sum()
        trades = simulate_from_cluster(
            raw_df, features_df, cid,
            stop_ticks=stop_ticks, target_ticks=target_ticks
        )
        stats = compute_cluster_stats(trades, cid)
        stats["description"]  = cluster_descriptions.get(cid, "")
        stats["n_instances"]  = n_inst
        summaries.append(stats)

        if not trades.empty:
            all_trades.append(trades)

        marker = "✓ VIABLE" if stats["viable"] else "  skip"
        print(f"  Cluster {cid:2d}: WR={stats['win_rate']:.0%}  "
              f"Exp={stats['expectancy']:+.3f}R  n={stats['n_trades']:3d}  "
              f"{marker}  [{stats['description'][:40]}]")

    summary_df   = pd.DataFrame(summaries).sort_values("expectancy", ascending=False)
    all_trades_df = pd.concat(all_trades, ignore_index=True) if all_trades else pd.DataFrame()

    return summary_df, all_trades_df

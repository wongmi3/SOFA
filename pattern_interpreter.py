"""
Pattern interpreter.

Takes the viable clusters from the backtester and generates:
  1. Plain-English setup descriptions (what the pattern looks like)
  2. Bookmap visual cues (what you'd see on screen)
  3. A rule checklist for the pre-trade checker
  4. AI prompt to deepen understanding using Claude

This is the bridge between "cluster 3 has 61% win rate" and
"here's what you're actually looking for on the Bookmap heatmap."
"""

from __future__ import annotations
import pandas as pd
import numpy as np


# Feature → visual Bookmap observation mapping
VISUAL_CUES = {
    "f_avr_now":         (3.0,  "Large resting orders at price level absorbing aggressive hits without moving price"),
    "f_avr_spike":       (2.0,  "Sharp spike in absorbed volume — a wall appeared and is holding"),
    "f_iceberg_score":   (2.5,  "Volume trading far exceeds what's visible in the book — hidden orders replenishing"),
    "f_book_refresh":    (0.7,  "Book size keeps replenishing after being hit — classic iceberg behaviour on heatmap"),
    "f_delta_div":       (0.6,  "Price moving in one direction but cumulative delta disagrees — divergence bar on footprint"),
    "f_imbalance_now":   (0.7,  "Bid/ask imbalance extreme — one side dominating the book"),
    "f_imbalance_trend": (0.4,  "Imbalance shifting direction — aggressive side changing"),
    "f_book_depth":      (1.5,  "Significant size difference between bid and ask walls on heatmap"),
    "f_book_stability":  (3.0,  "Book very stable despite trading — orders not being pulled"),
    "f_vol_ratio_now":   (2.0,  "Volume spike — above-average participation at this level"),
    "f_delta_short":     (1.5,  "Strong one-sided delta — aggressive buyers or sellers in control"),
    "f_delta_accel":     (1.5,  "Delta accelerating — momentum building in one direction"),
    "f_price_momentum":  (0.7,  "Strong directional price momentum — trend move in progress"),
}

PATTERN_ARCHETYPES = {
    "absorption":       ["f_avr_now", "f_avr_spike", "f_book_stability", "f_imbalance_now"],
    "iceberg":          ["f_iceberg_score", "f_book_refresh", "f_avr_now", "f_vol_ratio_now"],
    "delta_divergence": ["f_delta_div", "f_delta_short", "f_price_momentum"],
    "momentum":         ["f_delta_short", "f_delta_accel", "f_vol_ratio_now", "f_price_momentum"],
    "exhaustion":       ["f_vol_ratio_now", "f_delta_accel", "f_price_range_n"],
}


def interpret_cluster(
    cluster_id: int,
    cluster_stats: dict,
    features_df: pd.DataFrame,
    all_features_mean: pd.Series,
    all_features_std: pd.Series,
) -> dict:
    """
    Generate a full interpretation of a viable cluster.
    """
    grp = features_df[features_df["cluster"] == cluster_id]
    feat_cols = [c for c in features_df.columns if c.startswith("f_")]
    cluster_mean = grp[feat_cols].mean()

    # Z-scores vs global distribution
    z = (cluster_mean - all_features_mean) / (all_features_std + 1e-6)

    # Identify top distinguishing features
    top_features = z.abs().nlargest(6)

    # Match to known archetype
    archetype, archetype_score = _match_archetype(z)

    # Generate visual cues
    visual_observations = []
    for feat, z_score in top_features.items():
        threshold, cue = VISUAL_CUES.get(feat, (1.0, f"{feat} is elevated"))
        if abs(z_score) >= 1.0:
            visual_observations.append(f"  • {cue}")

    # Determine natural direction of this cluster
    imb_mean   = cluster_mean.get("f_imbalance_now", 0.5)
    delta_mean = cluster_mean.get("f_delta_short", 0)
    if imb_mean > 0.6 and delta_mean > 0:
        natural_direction = "long (buyers in control)"
        trade_direction   = "long"
    elif imb_mean < 0.4 and delta_mean < 0:
        natural_direction = "short (sellers in control)"
        trade_direction   = "short"
    else:
        natural_direction = "mixed (needs context filter)"
        trade_direction   = "context-dependent"

    # Build checklist
    checklist = _build_checklist(cluster_mean, cluster_stats, trade_direction)

    return {
        "cluster_id":        cluster_id,
        "archetype":         archetype,
        "archetype_score":   round(archetype_score, 2),
        "direction":         trade_direction,
        "natural_direction": natural_direction,
        "win_rate":          cluster_stats["win_rate"],
        "expectancy":        cluster_stats["expectancy"],
        "best_session":      cluster_stats.get("best_session", "RTH_open"),
        "n_trades":          cluster_stats["n_trades"],
        "top_z_features":    top_features.round(2).to_dict(),
        "visual_cues":       visual_observations,
        "checklist":         checklist,
        "ai_prompt":         _make_ai_prompt(cluster_id, archetype, visual_observations,
                                             cluster_stats),
    }


def _match_archetype(z: pd.Series) -> tuple[str, float]:
    """Score this cluster against known archetypes."""
    best, best_score = "unknown", 0
    for name, features in PATTERN_ARCHETYPES.items():
        score = sum(abs(z.get(f, 0)) for f in features if f in z.index)
        if score > best_score:
            best, best_score = name, score
    return best, best_score


def _build_checklist(
    cluster_mean: pd.Series,
    stats: dict,
    direction: str,
) -> list[str]:
    checks = []

    if cluster_mean.get("f_avr_now", 0) > 2:
        val = cluster_mean["f_avr_now"]
        checks.append(f"Absorbed volume ratio > {val:.1f} (Bookmap: price not moving despite hits)")

    if cluster_mean.get("f_iceberg_score", 0) > 1.5:
        checks.append("Volume at level > 2× visible book size (hidden order present)")

    if cluster_mean.get("f_book_refresh", 0) > 0.6:
        checks.append("Book replenishes quickly after being hit (heatmap: size keeps appearing)")

    if abs(cluster_mean.get("f_delta_div", 0)) > 0.4:
        checks.append("Delta diverging from price (footprint: delta disagrees with candle direction)")

    if cluster_mean.get("f_imbalance_now", 0.5) > 0.65:
        checks.append("Bid-side imbalance > 65% (heatmap: more bids than asks visible)")
    elif cluster_mean.get("f_imbalance_now", 0.5) < 0.35:
        checks.append("Ask-side imbalance > 65% (heatmap: more asks than bids visible)")

    if cluster_mean.get("f_vol_ratio_now", 1) > 1.5:
        checks.append("Volume > 1.5× rolling average (above-normal participation)")

    if cluster_mean.get("f_book_stability", 0) > 2:
        checks.append("Book very stable despite active trading (orders not being pulled)")

    # Session context
    session = stats.get("best_session", "RTH_open")
    checks.append(f"Session: {session} (historically best for this pattern)")

    if direction != "context-dependent":
        checks.append(f"Direction: {direction}")

    return checks


def _make_ai_prompt(
    cluster_id: int,
    archetype: str,
    visual_cues: list[str],
    stats: dict,
) -> str:
    cues_text = "\n".join(visual_cues)
    return f"""I discovered a recurring order flow pattern in my Bookmap data (Cluster {cluster_id}).

Backtest results: {stats['win_rate']:.0%} win rate, {stats['expectancy']:+.3f}R expectancy, {stats['n_trades']} trades.
The algorithm classified it as closest to: {archetype}

Visual characteristics on the Bookmap heatmap and footprint chart:
{cues_text}

Please explain:
1. What is this pattern called in order flow trading?
2. What is the market microstructure reason it tends to work?
3. What does it look like visually on the Bookmap heatmap specifically?
4. What additional confirmation should I look for before entering?
5. What would make this pattern fail — what's the invalidation?"""


def print_interpretation(interp: dict) -> None:
    print(f"\n{'='*60}")
    print(f"  Cluster {interp['cluster_id']} — {interp['archetype'].upper()} archetype")
    print(f"{'='*60}")
    print(f"  Win rate:    {interp['win_rate']:.0%}  |  "
          f"Expectancy: {interp['expectancy']:+.3f}R  |  "
          f"n={interp['n_trades']}")
    print(f"  Direction:   {interp['natural_direction']}")
    print(f"  Best in:     {interp['best_session']}")

    print(f"\n  What you'd see on Bookmap:")
    for cue in interp["visual_cues"][:5]:
        print(cue)

    print(f"\n  Pre-trade checklist:")
    for i, check in enumerate(interp["checklist"], 1):
        print(f"    {i}. {check}")

    print(f"\n  ── Ask Claude to explain this pattern ────────────────")
    print(interp["ai_prompt"])


def interpret_all_viable(
    viable_clusters: pd.DataFrame,
    features_df: pd.DataFrame,
    all_trades: pd.DataFrame,
) -> list[dict]:
    """Interpret all clusters that passed the viability gate."""
    feat_cols = [c for c in features_df.columns if c.startswith("f_")]
    global_mean = features_df[feat_cols].mean()
    global_std  = features_df[feat_cols].std()

    interpretations = []
    for _, row in viable_clusters.iterrows():
        cid   = int(row["cluster"])
        stats = row.to_dict()
        ct    = all_trades[all_trades["cluster"] == cid] if not all_trades.empty else pd.DataFrame()
        interp = interpret_cluster(cid, stats, features_df, global_mean, global_std)
        interp["cluster_trades"] = ct
        interpretations.append(interp)
        print_interpretation(interp)

    return interpretations

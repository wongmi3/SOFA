"""
Visualization suite.
Saves charts to results/ for review.
"""

from __future__ import annotations
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
COLORS  = plt.rcParams["axes.prop_cycle"].by_key()["color"]


def plot_cluster_map(
    features_df: pd.DataFrame,
    pca_coords: np.ndarray,
    cluster_descriptions: dict,
    save_path: Path = RESULTS / "cluster_map.png",
) -> None:
    """2D PCA scatter — each dot = one market moment, coloured by cluster."""
    fig, ax = plt.subplots(figsize=(12, 8))
    labels  = features_df["cluster"].values
    unique  = sorted(set(labels))

    for i, cid in enumerate(unique):
        mask = labels == cid
        col  = "#aaaaaa" if cid == -1 else COLORS[i % len(COLORS)]
        desc = cluster_descriptions.get(cid, "")[:30]
        ax.scatter(
            pca_coords[mask, 0], pca_coords[mask, 1],
            c=col, s=4, alpha=0.4,
            label=f"C{cid}: {desc}" if cid != -1 else "noise"
        )

    ax.set_xlabel("PCA component 1", fontsize=11)
    ax.set_ylabel("PCA component 2", fontsize=11)
    ax.set_title("Order Flow Cluster Map — each dot is one market moment",
                 fontsize=13, fontweight="bold")
    ax.legend(fontsize=7, loc="upper right", ncol=2,
              markerscale=3, framealpha=0.8)
    ax.grid(True, alpha=0.2)
    fig.tight_layout()
    fig.savefig(save_path, dpi=150)
    plt.close(fig)
    print(f"  Saved: {save_path.name}")


def plot_cluster_equity_curves(
    all_trades: pd.DataFrame,
    viable_ids: list[int],
    save_path: Path = RESULTS / "equity_curves.png",
) -> None:
    """Equity curves (cumulative R) for viable clusters."""
    if all_trades.empty or not viable_ids:
        return
    n   = len(viable_ids)
    fig, axes = plt.subplots(1, n, figsize=(5 * n, 4), squeeze=False)

    for ax, cid in zip(axes[0], viable_ids):
        t  = all_trades[all_trades["cluster"] == cid].sort_values("timestamp")
        eq = t["r_multiple"].cumsum().values
        wr = (t["outcome"] == "win").mean()
        exp= t["r_multiple"].mean()
        col= "#185FA5" if eq[-1] > 0 else "#A32D2D"

        ax.plot(eq, color=col, linewidth=1.5)
        ax.axhline(0, color="#ccc", linewidth=0.7, linestyle="--")
        ax.fill_between(range(len(eq)), eq, 0,
                        where=(np.array(eq) > 0),
                        alpha=0.12, color="#185FA5")
        ax.fill_between(range(len(eq)), eq, 0,
                        where=(np.array(eq) <= 0),
                        alpha=0.12, color="#A32D2D")

        ax.set_title(f"Cluster {cid}\nWR {wr:.0%}  Exp {exp:+.3f}R",
                     fontsize=10, fontweight="bold")
        ax.set_xlabel("Trade #", fontsize=9)
        ax.set_ylabel("Cumulative R", fontsize=9)
        ax.grid(True, alpha=0.2)

    fig.suptitle("Equity Curves — Viable Clusters", fontsize=13, fontweight="bold", y=1.02)
    fig.tight_layout()
    fig.savefig(save_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  Saved: {save_path.name}")


def plot_cluster_heatmap(
    summary_df: pd.DataFrame,
    save_path: Path = RESULTS / "cluster_heatmap.png",
) -> None:
    """Feature-mean heatmap: rows = clusters, cols = key features."""
    feat_cols = [c for c in summary_df.columns if c.startswith("mean_f_")]
    if not feat_cols:
        return

    display_df = summary_df.set_index("cluster")[feat_cols].copy()
    display_df.columns = [c.replace("mean_f_", "") for c in feat_cols]
    normalized = (display_df - display_df.mean()) / (display_df.std() + 1e-6)

    fig, ax = plt.subplots(figsize=(14, max(5, len(display_df) * 0.55)))
    im = ax.imshow(normalized.values, cmap="RdYlGn", aspect="auto",
                   vmin=-2, vmax=2)

    ax.set_xticks(range(len(display_df.columns)))
    ax.set_xticklabels(display_df.columns, rotation=45, ha="right", fontsize=8)
    ax.set_yticks(range(len(display_df)))
    ax.set_yticklabels([
        f"C{r['cluster']} ({r.get('expectancy', 0):+.2f}R)"
        for _, r in summary_df.iterrows()
    ], fontsize=9)

    # Annotate viability
    for i, (_, row) in enumerate(summary_df.iterrows()):
        label = "✓ VIABLE" if row.get("viable") else ""
        ax.text(len(feat_cols) - 0.3, i, label,
                va="center", ha="left", fontsize=7,
                color="#15803d" if row.get("viable") else "#aaa")

    plt.colorbar(im, ax=ax, label="Z-score vs global mean", shrink=0.6)
    ax.set_title("Cluster Feature Heatmap — green = high, red = low",
                 fontsize=12, fontweight="bold", pad=12)
    fig.tight_layout()
    fig.savefig(save_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  Saved: {save_path.name}")


def plot_session_breakdown(
    all_trades: pd.DataFrame,
    viable_ids: list[int],
    save_path: Path = RESULTS / "session_breakdown.png",
) -> None:
    """Win rate by session for each viable cluster."""
    if all_trades.empty or not viable_ids:
        return

    sessions = ["RTH_open", "RTH_mid", "RTH_close"]
    fig, ax  = plt.subplots(figsize=(10, 5))
    x        = np.arange(len(sessions))
    width    = 0.8 / max(len(viable_ids), 1)

    for i, cid in enumerate(viable_ids):
        t   = all_trades[all_trades["cluster"] == cid]
        wrs = []
        for sess in sessions:
            ts = t[t["session"] == sess]
            wrs.append((ts["outcome"] == "win").mean() if len(ts) >= 3 else 0)
        ax.bar(x + i * width, wrs, width, label=f"Cluster {cid}",
               color=COLORS[i % len(COLORS)], alpha=0.8)

    ax.axhline(0.5, color="k", linewidth=0.8, linestyle="--", label="50% WR")
    ax.set_xticks(x + width * len(viable_ids) / 2)
    ax.set_xticklabels(sessions, fontsize=10)
    ax.set_ylabel("Win Rate", fontsize=10)
    ax.set_title("Win Rate by Session — Viable Clusters", fontsize=12, fontweight="bold")
    ax.legend(fontsize=9)
    ax.set_ylim(0, 1)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(save_path, dpi=150)
    plt.close(fig)
    print(f"  Saved: {save_path.name}")


def plot_summary_table(
    summary_df: pd.DataFrame,
    save_path: Path = RESULTS / "summary_table.png",
) -> None:
    """Clean summary table image of all clusters."""
    cols = ["cluster", "n_trades", "win_rate", "expectancy",
            "profit_factor", "max_dd_r", "viable", "description"]
    df   = summary_df[[c for c in cols if c in summary_df.columns]].copy()
    df["win_rate"]   = df["win_rate"].apply(lambda x: f"{x:.0%}")
    df["expectancy"] = df["expectancy"].apply(lambda x: f"{x:+.3f}R")
    df["viable"]     = df["viable"].apply(lambda x: "✓ YES" if x else "—")
    df["description"]= df["description"].str[:35] if "description" in df.columns else ""

    fig, ax = plt.subplots(figsize=(14, max(3, len(df) * 0.45 + 1)))
    ax.axis("off")
    tbl = ax.table(
        cellText=df.values,
        colLabels=df.columns,
        cellLoc="center", loc="center"
    )
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(9)
    tbl.scale(1.2, 1.6)

    for (r, c), cell in tbl.get_celld().items():
        if r == 0:
            cell.set_facecolor("#1e3a5f")
            cell.set_text_props(color="white", fontweight="bold")
        elif "✓" in str(cell.get_text().get_text()):
            cell.set_facecolor("#dcfce7")
        elif r % 2 == 0:
            cell.set_facecolor("#f9f9f9")

    ax.set_title("Pattern Discovery Results", fontsize=13,
                 fontweight="bold", pad=12)
    fig.tight_layout()
    fig.savefig(save_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  Saved: {save_path.name}")

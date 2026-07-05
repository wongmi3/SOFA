"""
features.py — unified feature engine.

compute_bar_features()    → used by detector, backtester, live scanner
compute_moment_vectors()  → used by clustering / discovery
"""

from __future__ import annotations
import numpy as np
import pandas as pd

SHORT, MEDIUM, LONG = 10, 30, 60

FEATURE_COLS = [
    "f_price_momentum", "f_price_range_n",
    "f_delta_short", "f_delta_med", "f_delta_accel",
    "f_vol_ratio_now", "f_vol_ratio_short",
    "f_imbalance_now", "f_imbalance_trend",
    "f_book_depth", "f_book_stability",
    "f_avr_now", "f_avr_spike",
    "f_iceberg_score", "f_book_refresh",
    "f_delta_div",
]


def compute_bar_features(df: pd.DataFrame) -> pd.DataFrame:
    """One row per tick — powers the rule-based detector and backtester."""
    df = df.copy().sort_values("timestamp").reset_index(drop=True)

    df["tick_delta"]      = df["bid_vol"] - df["ask_vol"]
    df["cum_delta"]       = df["tick_delta"].cumsum()
    df["delta_short"]     = df["cum_delta"].diff(SHORT)
    df["delta_long"]      = df["cum_delta"].diff(LONG)
    df["vol_avg"]         = df["traded_vol"].rolling(MEDIUM, min_periods=1).mean()
    df["vol_ratio"]       = df["traded_vol"] / (df["vol_avg"] + 1)
    df["imbalance"]       = df["bid_vol"] / (df["bid_vol"] + df["ask_vol"] + 1)

    book_change           = (df["book_bid_size"].shift(1) - df["book_bid_size"]).abs()
    df["avr"]             = (df["traded_vol"] / (book_change + 1)).clip(upper=50)

    visible               = df["book_bid_size"] + df["book_ask_size"] + 1
    df["iceberg_ratio"]   = df["traded_vol"] / visible
    df["book_refresh"]    = (
        df["book_bid_size"].rolling(5, min_periods=1)
        .apply(lambda x: (np.diff(x) > 0).sum() / max(len(x)-1,1), raw=True)
    )

    pc                    = df["price"].diff(SHORT)
    dn                    = df["delta_short"] / (df["delta_short"].abs().rolling(LONG).mean() + 1)
    pn                    = pc / (pc.abs().rolling(LONG).mean() + 1)
    df["divergence_score"]= -(pn - dn) / 2

    pr                    = df["price"].rolling(8, min_periods=1).apply(
                                lambda x: x.max()-x.min(), raw=True)
    df["price_stability"] = 1 / (pr + 0.01)
    df["hour"]            = df["timestamp"].dt.hour + df["timestamp"].dt.minute / 60
    df["date"]            = df["timestamp"].dt.date
    df["daily_cum_delta"] = df.groupby("date")["tick_delta"].cumsum()

    fill = ["delta_short","delta_long","vol_avg","vol_ratio","imbalance",
            "avr","iceberg_ratio","book_refresh","divergence_score",
            "price_stability","daily_cum_delta"]
    df[fill] = df[fill].fillna(0)
    return df


def compute_moment_vectors(df: pd.DataFrame, stride: int = 8) -> pd.DataFrame:
    """One row per sampled window — powers the unsupervised clusterer."""
    rows = []
    for i in range(LONG, len(df) - LONG, stride):
        row   = df.iloc[i]
        short = df.iloc[i-SHORT:i]
        med   = df.iloc[i-MEDIUM:i]
        lng   = df.iloc[i-LONG:i]

        if row.get("session","RTH_mid") == "overnight": continue
        if row.get("is_news_window", False):             continue

        prs = short["price"].max() - short["price"].min()
        prm = med["price"].max()   - med["price"].min()
        pds = short["price"].iloc[-1] - short["price"].iloc[0]
        pdm = med["price"].iloc[-1]   - med["price"].iloc[0]

        cds  = short["tick_delta"].sum()
        cdm  = med["tick_delta"].sum()
        cdl  = lng["tick_delta"].sum()
        da   = cds / (abs(cdm) + 1)

        imb  = row["imbalance"]
        bdr  = row["book_bid_size"] / (row["book_ask_size"] + 1)
        bs   = min(1/(short[["book_bid_size","book_ask_size"]].std().mean()+0.01), 100)
        avrs = short["avr"].mean()
        div  = -(pdm/(prm+0.01)) - (cdm/(abs(cdl)+1))

        rows.append({
            "_idx": i, "_timestamp": row["timestamp"],
            "_price": row["price"], "_session": row.get("session","RTH_mid"),
            "_hour": round(row["hour"],2),
            "f_price_momentum":  float(np.clip(pds/(prs+0.01),-3,3)),
            "f_price_range_n":   float(prs/(prm+0.01)),
            "f_delta_short":     float(np.clip(cds/100,-5,5)),
            "f_delta_med":       float(np.clip(cdm/200,-5,5)),
            "f_delta_accel":     float(np.clip(da,-5,5)),
            "f_vol_ratio_now":   float(np.clip(row["vol_ratio"],0,5)),
            "f_vol_ratio_short": float(np.clip(short["traded_vol"].sum()/(short["vol_avg"].mean()*SHORT+1),0,5)),
            "f_imbalance_now":   float(imb),
            "f_imbalance_trend": float(np.clip(imb - med["imbalance"].mean(),-1,1)),
            "f_book_depth":      float(np.clip(np.log1p(bdr),-3,3)),
            "f_book_stability":  float(np.clip(bs/10,0,10)),
            "f_avr_now":         float(np.clip(row["avr"],0,20)),
            "f_avr_spike":       float(np.clip(row["avr"]/(avrs+1),0,10)),
            "f_iceberg_score":   float(np.clip(short["iceberg_ratio"].max(),0,10)),
            "f_book_refresh":    float((short["book_bid_size"].diff()>0).mean()),
            "f_delta_div":       float(np.clip(div,-3,3)),
        })
    out = pd.DataFrame(rows)
    print(f"Moment vectors: {len(out):,} snapshots")
    return out

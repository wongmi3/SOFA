"""
detector.py — vectorized rule-based signal detection.

SignalParams holds all tunable thresholds.
detect_signals() scans the feature DataFrame and returns Signal objects.
"""

from __future__ import annotations
import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from config import SIGNAL_PARAMS


@dataclass
class SignalParams:
    absorption_avr_threshold:   float = SIGNAL_PARAMS["absorption_avr_threshold"]
    absorption_min_vol:         int   = SIGNAL_PARAMS["absorption_min_vol"]
    absorption_price_stability: float = SIGNAL_PARAMS["absorption_price_stability"]
    iceberg_ratio_threshold:    float = SIGNAL_PARAMS["iceberg_ratio_threshold"]
    iceberg_refresh_threshold:  float = SIGNAL_PARAMS["iceberg_refresh_threshold"]
    divergence_threshold:       float = SIGNAL_PARAMS["divergence_threshold"]
    allowed_sessions:           tuple = SIGNAL_PARAMS["allowed_sessions"]
    exclude_news:               bool  = SIGNAL_PARAMS["exclude_news"]
    min_vol_ratio:              float = SIGNAL_PARAMS["min_vol_ratio"]
    stop_ticks:                 int   = SIGNAL_PARAMS["stop_ticks"]
    target_ticks:               int   = SIGNAL_PARAMS["target_ticks"]
    tick_size:                  float = SIGNAL_PARAMS["tick_size"]
    commission_per_side:        float = SIGNAL_PARAMS["commission_per_side"]
    min_bars_between_signals:   int   = SIGNAL_PARAMS["min_bars_between_signals"]


@dataclass
class Signal:
    idx:           int
    timestamp:     pd.Timestamp
    setup_type:    str
    direction:     str          # "long" | "short"
    entry_price:   float
    stop_price:    float
    target_price:  float
    confidence:    float        # 0..1
    session:       str
    symbol:        str = ""
    metadata:      dict = field(default_factory=dict)

    @property
    def rr_ratio(self) -> float:
        risk   = abs(self.entry_price - self.stop_price)
        reward = abs(self.entry_price - self.target_price)
        return round(reward / risk, 2) if risk > 0 else 0

    @property
    def direction_emoji(self) -> str:
        return "🟢" if self.direction == "long" else "🔴"


def detect_signals(df: pd.DataFrame, params: SignalParams | None = None) -> list[Signal]:
    """Vectorized detection — builds boolean masks then applies cooldown."""
    if params is None:
        params = SignalParams()

    base = (
        df["session"].isin(params.allowed_sessions) &
        (df["vol_ratio"] >= params.min_vol_ratio) &
        (df.index >= 30)
    )
    if params.exclude_news and "is_news_window" in df.columns:
        base &= ~df["is_news_window"]

    abs_mask = (
        base &
        (df["avr"] >= params.absorption_avr_threshold) &
        (df["traded_vol"] >= params.absorption_min_vol) &
        (df["price_stability"] >= params.absorption_price_stability) &
        ((df["imbalance"] > 0.6) | (df["imbalance"] < 0.4))
    )
    ice_mask = (
        base & ~abs_mask &
        (df["iceberg_ratio"] >= params.iceberg_ratio_threshold) &
        (df["book_refresh"] >= params.iceberg_refresh_threshold)
    )
    div_mask = (
        base & ~abs_mask & ~ice_mask &
        (df["divergence_score"].abs() >= params.divergence_threshold)
    )

    cands = df[abs_mask | ice_mask | div_mask].copy()
    if cands.empty:
        return []

    setup_arr = ["absorption"] * len(cands)
    for i2, idx in enumerate(cands.index):
        if ice_mask[idx]: setup_arr[i2] = "iceberg"
        elif div_mask[idx]: setup_arr[i2] = "delta_divergence"
    cands["_setup"] = setup_arr
    cands["_dir"] = "long"
    cands.loc[cands["_setup"]=="absorption",   "_dir"] = np.where(
        cands.loc[cands["_setup"]=="absorption",   "imbalance"] > 0.6, "long","short")
    cands.loc[cands["_setup"]=="iceberg",      "_dir"] = np.where(
        cands.loc[cands["_setup"]=="iceberg",      "imbalance"] > 0.5, "long","short")
    cands.loc[cands["_setup"]=="delta_divergence","_dir"] = np.where(
        cands.loc[cands["_setup"]=="delta_divergence","divergence_score"] > 0, "long","short")

    signals: list[Signal] = []
    last = -params.min_bars_between_signals

    for i, row in cands.iterrows():
        if i - last < params.min_bars_between_signals:
            continue
        st = row["_setup"]
        d  = row["_dir"]
        tk = params.tick_size
        e  = row["price"]
        if d == "long":
            stop, tgt = e - params.stop_ticks*tk, e + params.target_ticks*tk
        else:
            stop, tgt = e + params.stop_ticks*tk, e - params.target_ticks*tk

        if st == "absorption":
            conf = min((row["avr"]/params.absorption_avr_threshold-1)*0.5 + row["price_stability"]/10, 1.0)
        elif st == "iceberg":
            conf = min(row["iceberg_ratio"]/params.iceberg_ratio_threshold*0.6, 1.0)
        else:
            conf = min(abs(row["divergence_score"]), 1.0)

        signals.append(Signal(
            idx=i, timestamp=row["timestamp"], setup_type=st, direction=d,
            entry_price=e, stop_price=stop, target_price=tgt,
            confidence=round(conf, 3), session=row["session"],
            metadata={
                "avr": round(row["avr"],2),
                "imbalance": round(row["imbalance"],3),
                "iceberg_ratio": round(row["iceberg_ratio"],2),
                "divergence_score": round(row["divergence_score"],3),
                "vol_ratio": round(row["vol_ratio"],2),
            }
        ))
        last = i
    return signals

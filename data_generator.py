"""
Synthetic Bookmap data generator.
Replace generate_bookmap_data() with your real CSV loader once you have live data.
Output schema matches what the real Bookmap API/CSV export produces.
"""

import numpy as np
import pandas as pd
from datetime import datetime, timedelta


def generate_bookmap_data(
    days: int = 60,
    start_price: float = 4500.0,
    tick_size: float = 0.25,
    seed: int = 42,
) -> pd.DataFrame:
    """
    Generates synthetic intraday tick-level data matching Bookmap CSV structure.

    Real Bookmap CSV columns this mirrors:
      timestamp, price, bid_vol, ask_vol, traded_vol, trade_side,
      book_bid_size, book_ask_size, session, is_news_window
    """
    rng = np.random.default_rng(seed)
    rows = []

    session_start_hour = 9
    session_open_end = 9.5      # first 30 min
    session_mid_start = 9.5
    session_mid_end = 15.5
    session_close_start = 15.5
    session_end_hour = 16

    for day in range(days):
        date = datetime(2024, 1, 2) + timedelta(days=day)
        if date.weekday() >= 5:
            continue

        price = start_price + rng.normal(0, 20)
        trend = rng.choice([-1, 0, 0, 1])           # trending or choppy day
        daily_vol_multiplier = rng.uniform(0.7, 1.4)

        # Generate news windows (high-risk no-trade zones)
        news_times = []
        if rng.random() < 0.3:
            news_h = rng.choice([8, 9, 10, 14])
            news_m = rng.integers(0, 60)
            news_times.append(date.replace(hour=news_h, minute=news_m))

        # Tick-by-tick simulation — ~1 tick per second during RTH
        t = date.replace(hour=session_start_hour, minute=0, second=0)
        session_end = date.replace(hour=session_end_hour, minute=0, second=0)

        while t < session_end:
            hour_frac = t.hour + t.minute / 60

            # Session label
            if hour_frac < session_open_end:
                session = "RTH_open"
                vol_boost = 2.0
            elif hour_frac < session_mid_end:
                session = "RTH_mid"
                vol_boost = 1.0
            elif hour_frac < session_end_hour:
                session = "RTH_close"
                vol_boost = 1.5
            else:
                session = "overnight"
                vol_boost = 0.4

            # News window flag
            is_news = any(abs((t - nt).total_seconds()) < 300 for nt in news_times)

            # Price movement — mean-reverting with trend bias
            drift = trend * 0.02
            vol = 0.3 * vol_boost * daily_vol_multiplier
            dp = rng.normal(drift, vol)
            price = round(price + dp, 2)

            # Occasionally inject an institutional-level event
            inject_absorption = rng.random() < 0.003
            inject_iceberg = rng.random() < 0.002
            inject_delta_div = rng.random() < 0.002

            if inject_absorption:
                book_bid = rng.integers(400, 1200)
                book_ask = rng.integers(50, 150)
                traded = rng.integers(300, 900)
                bid_v = rng.integers(200, traded)
                ask_v = traded - bid_v
                price = price   # price holds
            elif inject_iceberg:
                book_bid = rng.integers(20, 60)  # thin visible
                book_ask = rng.integers(20, 60)
                traded = rng.integers(300, 800)  # but lots traded
                bid_v = traded
                ask_v = rng.integers(10, 40)
            elif inject_delta_div:
                book_bid = rng.integers(80, 200)
                book_ask = rng.integers(80, 200)
                traded = rng.integers(60, 180)
                bid_v = rng.integers(10, 30)  # negative delta on up price
                ask_v = traded - bid_v
            else:
                base_vol = int(40 * vol_boost * daily_vol_multiplier)
                traded = max(1, rng.integers(base_vol // 2, base_vol * 2))
                side_bias = 0.5 + trend * 0.1
                bid_v = int(traded * rng.uniform(max(0.1, side_bias - 0.3),
                                                  min(0.9, side_bias + 0.3)))
                ask_v = traded - bid_v
                book_bid = rng.integers(30, 200)
                book_ask = rng.integers(30, 200)

            trade_side = "buy" if bid_v > ask_v else "sell"

            rows.append({
                "timestamp": t,
                "price": price,
                "bid_vol": int(bid_v),
                "ask_vol": int(ask_v),
                "traded_vol": int(traded),
                "trade_side": trade_side,
                "book_bid_size": int(book_bid),
                "book_ask_size": int(book_ask),
                "session": session,
                "is_news_window": is_news,
            })

            t += timedelta(seconds=int(rng.integers(1, 4)))

    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.sort_values("timestamp").reset_index(drop=True)
    print(f"Generated {len(df):,} ticks over {days} calendar days")
    return df


def load_real_bookmap_csv(path: str) -> pd.DataFrame:
    """
    Loader for real Bookmap CSV exports.
    Adapt column names to match your actual export format.
    """
    df = pd.read_csv(path, parse_dates=["timestamp"])
    required = ["timestamp", "price", "bid_vol", "ask_vol",
                "traded_vol", "book_bid_size", "book_ask_size"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Missing columns in CSV: {missing}")

    # Tag sessions if not already present
    if "session" not in df.columns:
        h = df["timestamp"].dt.hour + df["timestamp"].dt.minute / 60
        df["session"] = "overnight"
        df.loc[(h >= 9) & (h < 9.5), "session"] = "RTH_open"
        df.loc[(h >= 9.5) & (h < 15.5), "session"] = "RTH_mid"
        df.loc[(h >= 15.5) & (h < 16), "session"] = "RTH_close"

    if "is_news_window" not in df.columns:
        df["is_news_window"] = False

    return df.sort_values("timestamp").reset_index(drop=True)

"""
monitor.py — live market monitoring entry point.

Usage:
  # Live monitoring via dxFeed (recommended — no Bookmap desktop needed)
  python3 monitor.py --dxfeed
    → Requires: pip install websockets
    → Set DXFEED_TOKEN in config.py (from Bookmap → Connections → dxFeed Realtime)

  # Live monitoring via Bookmap Python API
  python3 monitor.py --bookmap
    → Requires: pip install bookmap, Bookmap desktop running, Python Add-On enabled

  # Live monitoring via Futu OpenD
  python3 monitor.py

  # Live monitoring for specific Futu symbols
  python3 monitor.py --symbol HK.HSImain --symbol HK.00700

  # Replay recorded data (no live connection required)
  python3 monitor.py --replay

  # Collect Futu data only (no alerting — builds up historical DB)
  python3 monitor.py collect --symbol HK.HSImain

  # Check journal stats
  python3 monitor.py journal

  # Weekly review prompt
  python3 monitor.py review
"""

import argparse
import sys
from config import WATCH_LIST, tick_size_for, DEFAULT_TICK_SIZE
from deps import ensure_deps
from detector import SignalParams
from live_monitor import LiveMonitor


def main():
    ensure_deps()
    parser = argparse.ArgumentParser(description="Bookmap AI Trading Monitor")
    parser.add_argument("command", nargs="?", default="monitor",
                        choices=["monitor","collect","journal","review"],
                        help="Command to run (default: monitor)")
    parser.add_argument("--symbol",  action="append", help="Symbol to watch e.g. HK.HSImain")
    parser.add_argument("--market",  default="HK")
    parser.add_argument("--dxfeed", action="store_true",
                        help="Use dxFeed directly via dxLink WebSocket — no Bookmap desktop needed. "
                             "Set DXFEED_TOKEN in config.py first. Requires pip install websockets.")
    parser.add_argument("--bookmap", action="store_true",
                        help="Use Bookmap Python API for live feed instead of Futu "
                             "(requires pip install bookmap and Bookmap desktop running)")
    parser.add_argument("--replay",  action="store_true",
                        help="Replay from DB instead of live connection")
    parser.add_argument("--interval",type=int, default=3,
                        help="Scan interval in seconds (default 3)")
    parser.add_argument("--stop",    type=int, default=6,   help="Stop in ticks")
    parser.add_argument("--target",  type=int, default=12,  help="Target in ticks")
    args = parser.parse_args()

    # ── Monitor ───────────────────────────────────────────────────────────────
    if args.command == "monitor":
        watch = WATCH_LIST
        if args.symbol:
            watch = [
                {"symbol": s, "market": args.market, "name": s,
                 "tick_size": tick_size_for(s, default=DEFAULT_TICK_SIZE)}
                for s in args.symbol
            ]

        params = SignalParams(
            stop_ticks=args.stop,
            target_ticks=args.target,
        )
        mon = LiveMonitor(
            symbols=watch,
            params=params,
            scan_interval_sec=args.interval,
            use_dxfeed=args.dxfeed,
            use_bookmap=args.bookmap,
        )
        mon.start(replay=args.replay)

    # ── Collect data only ─────────────────────────────────────────────────────
    elif args.command == "collect":
        if not args.symbol:
            print("Specify a symbol: python3 monitor.py collect --symbol HK.HSImain")
            sys.exit(1)
        from futu_collector import FutuCollector
        for sym in args.symbol:
            print(f"\nStarting collector for {sym}")
            c = FutuCollector(sym, args.market)
            c.start()

    # ── Journal stats ─────────────────────────────────────────────────────────
    elif args.command == "journal":
        from journal import TradeJournal
        j = TradeJournal()
        live = j.get_trades("live")
        back = j.get_trades("backtest")
        print(f"\nJournal summary:")
        print(f"  Live trades:      {len(live)}")
        print(f"  Backtest trades:  {len(back)}")
        if not live.empty:
            print(f"\n20-trade check:")
            result = j.twenty_trade_check()
            for k, v in result.items():
                print(f"  {k}: {v}")
            print(f"\nSegment analysis (live):")
            print(j.segment_analysis().to_string(index=False))
        j.close()

    # ── Weekly review ─────────────────────────────────────────────────────────
    elif args.command == "review":
        from journal import TradeJournal
        j = TradeJournal()
        print("\n" + "="*60)
        print("  WEEKLY AI REVIEW PROMPT")
        print("="*60)
        print("Copy everything below and paste into Claude:\n")
        print(j.weekly_ai_prompt())
        j.close()


if __name__ == "__main__":
    main()

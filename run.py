"""
run.py — main CLI for research modes.

  python3 run.py discover  --days 20 --k 10
  python3 run.py backtest  --csv bookmap_export.csv
  python3 run.py optimize  --csv bookmap_export.csv
  python3 run.py discover  --symbol HK.HSImain  (from Futu DB)
"""

import argparse
from pathlib import Path
from config import RESULTS_DIR, CHARTS_DIR, DEFAULT_TICK_SIZE, tick_size_for
from deps import ensure_deps


def _signal_params(args) -> "SignalParams":
    from detector import SignalParams
    tick = args.tick_size
    if tick is None:
        tick = tick_size_for(getattr(args, "symbol", None))
    return SignalParams(
        stop_ticks=args.stop,
        target_ticks=args.target,
        tick_size=tick,
    )


def get_data(args):
    from data_layer import load_data
    from config import DXFEED_WS_URL, DXFEED_TOKEN

    # dxFeed: --dxfeed-symbols accepts one or more dxFeed symbols
    dx_syms = getattr(args, "dxfeed_symbols", None)

    return load_data(
        dxfeed_symbols  = dx_syms,
        dxfeed_ws_url   = getattr(args, "dxfeed_url",     None) or DXFEED_WS_URL,
        dxfeed_token    = getattr(args, "dxfeed_token",   None) or DXFEED_TOKEN,
        dxfeed_timeout  = getattr(args, "dxfeed_timeout", None),
        bookmap_alias   = getattr(args, "bookmap_alias", None),
        bookmap_date    = getattr(args, "bookmap_date",  None),
        bookmap_bmf     = getattr(args, "bmf", None),
        bookmap_csv     = getattr(args, "csv", None),
        futu_symbol     = getattr(args, "symbol", None),
        synthetic_days  = getattr(args, "days", 20),
        market          = getattr(args, "market", "US"),
    )


def cmd_discover(args):
    from features import compute_bar_features, compute_moment_vectors, FEATURE_COLS
    from clusterer import OrderFlowClusterer
    from cluster_backtester import backtest_all_clusters
    from pattern_interpreter import interpret_all_viable
    from visualizer import (plot_cluster_map, plot_cluster_heatmap,
                             plot_cluster_equity_curves, plot_session_breakdown,
                             plot_summary_table)

    df_raw = get_data(args)
    df_bar = compute_bar_features(df_raw)
    df_vec = compute_moment_vectors(df_bar, stride=args.stride)

    clust  = OrderFlowClusterer(n_clusters=args.k, algorithm=args.algo)
    if args.auto_k:
        args.k = clust.find_optimal_k(df_vec)
        clust  = OrderFlowClusterer(n_clusters=args.k, algorithm=args.algo)

    labels         = clust.fit(df_vec)
    df_vec["cluster"] = labels

    X_scaled = clust.scaler.transform(df_vec[FEATURE_COLS].values)
    X_pca    = clust.pca.transform(X_scaled)

    summary, all_trades = backtest_all_clusters(
        df_bar, df_vec, clust.cluster_descriptions,
        stop_ticks=args.stop, target_ticks=args.target,
    )

    viable = summary[summary["viable"]==True]
    print(f"\n{len(viable)} viable clusters found")

    interpretations = []
    if not viable.empty:
        interpretations = interpret_all_viable(viable, df_vec, all_trades)

    summary.to_csv(RESULTS_DIR/"cluster_summary.csv", index=False)
    if not all_trades.empty:
        all_trades.to_csv(RESULTS_DIR/"cluster_trades.csv", index=False)

    plot_cluster_map(df_vec, X_pca, clust.cluster_descriptions, CHARTS_DIR/"cluster_map.png")
    plot_cluster_heatmap(clust.cluster_stats, CHARTS_DIR/"cluster_heatmap.png")
    plot_summary_table(summary, CHARTS_DIR/"summary_table.png")
    if not viable.empty and not all_trades.empty:
        vids = viable["cluster"].astype(int).tolist()
        plot_cluster_equity_curves(all_trades, vids, CHARTS_DIR/"equity_curves.png")
        plot_session_breakdown(all_trades, vids, CHARTS_DIR/"session_breakdown.png")

    if interpretations:
        with open(RESULTS_DIR/"ai_prompts.txt","w") as f:
            for interp in interpretations:
                f.write(f"\n{'='*60}\nCLUSTER {interp['cluster_id']} — {interp['archetype'].upper()}\n")
                f.write(f"WR: {interp['win_rate']:.0%}  Exp: {interp['expectancy']:+.3f}R\n\n")
                f.write("PASTE THIS INTO CLAUDE:\n\n" + interp["ai_prompt"] + "\n")
        print(f"AI prompts → {RESULTS_DIR}/ai_prompts.txt")

    print(f"\nCharts → {CHARTS_DIR}/")
    print(f"Results → {RESULTS_DIR}/")


def cmd_backtest(args):
    from features import compute_bar_features
    from detector import detect_signals
    from backtester import run_backtest, compute_stats, walk_forward_split, print_stats
    from journal import TradeJournal
    import pandas as pd

    df  = compute_bar_features(get_data(args))
    p   = _signal_params(args)
    sig = detect_signals(df, p)
    print(f"Signals detected: {len(sig)}")
    in_s, out_s = walk_forward_split(df, sig)
    ti = run_backtest(df, in_s,  p, "in_sample")
    to = run_backtest(df, out_s, p, "out_of_sample")
    print_stats(compute_stats(ti,  "In-sample"))
    print_stats(compute_stats(to,  "Out-of-sample"))
    all_t = pd.concat([ti,to], ignore_index=True)
    all_t.to_csv(RESULTS_DIR/"backtest_trades.csv", index=False)
    j = TradeJournal()
    j.import_backtest_results(to, "v1.0")
    j.close()
    print(f"\nTrades saved → {RESULTS_DIR}/backtest_trades.csv")


def cmd_optimize(args):
    from features import compute_bar_features
    from optimizer import grid_search, random_search

    df   = compute_bar_features(get_data(args))
    mode = getattr(args,"mode","grid")
    if mode == "random":
        res = random_search(df, n_trials=getattr(args,"trials",200))
    else:
        res = grid_search(df)
    if not res.empty:
        res.to_csv(RESULTS_DIR/f"{mode}_results.csv", index=False)
        print("\nTop 5:")
        print(res[["score","oos_expectancy","oos_win_rate","n_oos","overfit_gap"]].head(5).to_string(index=False))
        print(f"\nFull results → {RESULTS_DIR}/{mode}_results.csv")


def main():
    ensure_deps()
    p = argparse.ArgumentParser(description="Bookmap AI Trading System")
    sub = p.add_subparsers(dest="cmd")

    # Shared args
    def add_data(sp):
        # ── dxFeed (direct, no Bookmap desktop needed) ────────────────────────
        sp.add_argument("--dxfeed-symbols", nargs="+", default=None,
                        metavar="SYMBOL",
                        help='dxFeed symbols, e.g. /NQ:XCME /ES:XCME. '
                             'Reads DXFEED_WS_URL and DXFEED_TOKEN from config.py. '
                             'Use --dxfeed-url and --dxfeed-token to override.')
        sp.add_argument("--dxfeed-url",     default=None, metavar="URL",
                        help="Override DXFEED_WS_URL from config.py")
        sp.add_argument("--dxfeed-token",   default=None, metavar="TOKEN",
                        help="Override DXFEED_TOKEN from config.py")
        sp.add_argument("--dxfeed-timeout", type=float, default=None, metavar="SEC",
                        help="Stop collecting after SEC seconds (default: Ctrl-C)")
        # ── Bookmap API ───────────────────────────────────────────────────────
        sp.add_argument("--bookmap-alias", default=None,
                        metavar="ALIAS",
                        help='Bookmap instrument alias, e.g. "NQ@CME". '
                             'Requires Bookmap desktop + pip install bookmap. '
                             'Use with --bookmap-date.')
        sp.add_argument("--bookmap-date", default=None,
                        metavar="YYYY-MM-DD",
                        help="Recording date for --bookmap-alias (required for "
                             "correct session tagging during .bmf replay).")
        sp.add_argument("--bmf",    default=None, help="Bookmap .bmf recording file")
        sp.add_argument("--csv",    default=None, help="Bookmap CSV export (legacy)")
        sp.add_argument("--symbol", default=None, help="Futu symbol, e.g. HK.HSImain")
        sp.add_argument("--market", default="US")
        sp.add_argument("--days",   type=int, default=20)
        sp.add_argument("--stop",   type=int, default=6)
        sp.add_argument("--target", type=int, default=12)
        sp.add_argument("--tick-size", type=float, default=None,
                        help=f"Price tick size (default: from WATCH_LIST or {DEFAULT_TICK_SIZE})")

    d = sub.add_parser("discover"); add_data(d)
    d.add_argument("--k",      type=int, default=10)
    d.add_argument("--algo",   default="kmeans", choices=["kmeans","gmm","dbscan"])
    d.add_argument("--stride", type=int, default=8)
    d.add_argument("--auto-k", dest="auto_k", action="store_true")

    b = sub.add_parser("backtest"); add_data(b)

    o = sub.add_parser("optimize"); add_data(o)
    o.add_argument("--mode",   default="grid", choices=["grid","random"])
    o.add_argument("--trials", type=int, default=200)

    args = p.parse_args()

    if args.cmd == "discover":  cmd_discover(args)
    elif args.cmd == "backtest": cmd_backtest(args)
    elif args.cmd == "optimize": cmd_optimize(args)
    else:
        p.print_help()
        print("\nExamples:")
        print("  # dxFeed direct (recommended — no Bookmap desktop needed):")
        print("  python3 run.py discover --dxfeed-symbols /NQ:XCME --dxfeed-timeout 3600 --k 12 --auto-k")
        print("  python3 run.py backtest --dxfeed-symbols /NQ:XCME /ES:XCME --dxfeed-timeout 3600")
        print("  python3 run.py optimize --dxfeed-symbols /NQ:XCME --dxfeed-timeout 3600")
        print()
        print("  # Bookmap API (.bmf replay — requires Bookmap desktop open):")
        print('  python3 run.py discover --bookmap-alias "NQ@CME" --bookmap-date 2024-01-15 --k 12 --auto-k')
        print('  python3 run.py backtest --bookmap-alias "NQ@CME" --bookmap-date 2024-01-15')
        print()
        print("  # Futu DB:")
        print("  python3 run.py discover  --symbol HK.HSImain")
        print()
        print("  # Synthetic demo:")
        print("  python3 run.py discover  --days 20 --k 10")
        print()
        print("  # Live monitoring:")
        print("  python3 monitor.py --dxfeed       # via dxFeed direct (no Bookmap needed)")
        print("  python3 monitor.py --bookmap      # via Bookmap Python API")
        print("  python3 monitor.py                # via Futu OpenD")
        print("  python3 monitor.py --replay       # replay from DB")


if __name__ == "__main__":
    main()

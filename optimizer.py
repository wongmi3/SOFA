"""optimizer.py — grid search + random search + robustness test."""
from __future__ import annotations
import itertools, random, time
import numpy as np
import pandas as pd
from dataclasses import asdict
from detector import SignalParams, detect_signals
from backtester import run_backtest, compute_stats, walk_forward_split

FAST_GRID = {
    "absorption_avr_threshold":  [2.5, 3.5, 5.0],
    "absorption_min_vol":        [150, 300],
    "divergence_threshold":      [0.35, 0.5],
    "iceberg_ratio_threshold":   [2.0, 3.5],
    "min_vol_ratio":             [0.7, 1.0],
    "stop_ticks":                [4, 6, 8],
    "target_ticks":              [10, 14],
    "min_bars_between_signals":  [15, 25],
}
FIXED = {
    "allowed_sessions":("RTH_open","RTH_mid","RTH_close"),
    "exclude_news":True,"tick_size":0.25,"commission_per_side":2.50,
    "absorption_price_stability":2.0,"iceberg_refresh_threshold":0.6,
}

def _score(oos, is_):
    if oos["n_trades"]<20: return -999
    gap = max(0, is_["expectancy"]-oos["expectancy"])*0.5
    smp = min(oos["n_trades"]/100,0.5)*0.05
    ddr = max(0, oos["max_drawdown_r"]-10)*0.02
    return oos["expectancy"]-gap+smp-ddr

def grid_search(df, param_grid=None, max_combinations=300, verbose=True):
    grid  = param_grid or FAST_GRID
    keys  = list(grid.keys())
    combos= list(itertools.product(*[grid[k] for k in keys]))
    if len(combos)>max_combinations:
        combos=random.sample(combos,max_combinations)
    print(f"\nGrid search: {len(combos)} combinations")
    results=[]; t0=time.time()
    for i,combo in enumerate(combos):
        d={**dict(zip(keys,combo)),**FIXED}
        try: p=SignalParams(**d)
        except TypeError: continue
        sigs=detect_signals(df,p)
        if len(sigs)<25: continue
        in_s,out_s=walk_forward_split(df,sigs)
        if len(out_s)<15: continue
        ti=run_backtest(df,in_s,p,"IS"); to=run_backtest(df,out_s,p,"OOS")
        si=compute_stats(ti); so=compute_stats(to)
        sc=_score(so,si)
        results.append({**d,"n_signals":len(sigs),"n_oos":so["n_trades"],
                        "score":round(sc,5),"oos_expectancy":so["expectancy"],
                        "oos_win_rate":so["win_rate"],"oos_profit_factor":so["profit_factor"],
                        "oos_max_dd":so["max_drawdown_r"],"oos_sharpe":so["sharpe"],
                        "is_expectancy":si["expectancy"],
                        "overfit_gap":round(si["expectancy"]-so["expectancy"],4)})
        if verbose and (i+1)%50==0:
            best=max((r["score"] for r in results),default=-999)
            print(f"  {i+1}/{len(combos)} — best {best:.4f} — {time.time()-t0:.0f}s")
    if not results: return pd.DataFrame()
    return pd.DataFrame(results).sort_values("score",ascending=False)

def random_search(df, n_trials=200, verbose=True):
    ranges={
        "absorption_avr_threshold":(1.5,6.0),"absorption_min_vol":(50,500),
        "divergence_threshold":(0.2,0.7),"iceberg_ratio_threshold":(1.5,5.0),
        "min_vol_ratio":(0.4,1.2),"stop_ticks":(3,12),"target_ticks":(6,24),
        "min_bars_between_signals":(5,40),
    }
    print(f"\nRandom search: {n_trials} trials")
    rng=np.random.default_rng(99); results=[]
    for i in range(n_trials):
        d={}
        for k,(lo,hi) in ranges.items():
            d[k]=int(rng.integers(lo,hi+1)) if isinstance(lo,int) else float(rng.uniform(lo,hi))
        d.update(FIXED)
        try: p=SignalParams(**d)
        except TypeError: continue
        sigs=detect_signals(df,p)
        if len(sigs)<25: continue
        in_s,out_s=walk_forward_split(df,sigs)
        if len(out_s)<15: continue
        ti=run_backtest(df,in_s,p); to=run_backtest(df,out_s,p)
        si=compute_stats(ti); so=compute_stats(to)
        sc=_score(so,si)
        results.append({**d,"n_signals":len(sigs),"n_oos":so["n_trades"],
                        "score":round(sc,5),"oos_expectancy":so["expectancy"],
                        "oos_win_rate":so["win_rate"],"oos_profit_factor":so["profit_factor"],
                        "oos_max_dd":so["max_drawdown_r"],"oos_sharpe":so["sharpe"],
                        "is_expectancy":si["expectancy"],
                        "overfit_gap":round(si["expectancy"]-so["expectancy"],4)})
        if verbose and (i+1)%50==0:
            best=max((r["score"] for r in results),default=-999)
            print(f"  {i+1}/{n_trials} — best {best:.4f}")
    if not results: return pd.DataFrame()
    return pd.DataFrame(results).sort_values("score",ascending=False)

def robustness_test(df, best_params: SignalParams, n=30):
    numeric=["absorption_avr_threshold","absorption_min_vol","divergence_threshold",
             "iceberg_ratio_threshold","min_vol_ratio","stop_ticks","target_ticks"]
    d0=asdict(best_params)
    sigs=detect_signals(df,best_params); _,oos=walk_forward_split(df,sigs)
    base=compute_stats(run_backtest(df,oos,best_params))["expectancy"]
    rng=np.random.default_rng(7); exps=[]
    for _ in range(n):
        f=rng.choice(numeric); v=d0[f]*rng.uniform(0.8,1.2)
        d={**d0,f:int(round(v)) if isinstance(d0[f],int) else v}
        try: p=SignalParams(**d)
        except: continue
        s=detect_signals(df,p); _,o=walk_forward_split(df,s)
        exps.append(compute_stats(run_backtest(df,o,p))["expectancy"])
    arr=np.array(exps)
    robust=bool(arr.mean()>0 and arr.std()<abs(base)*1.5)
    print(f"Robustness: base={base:+.4f}R  mean={arr.mean():+.4f}R  "
          f"std={arr.std():.4f}  %positive={((arr>0).mean()):.0%}  "
          f"verdict={'ROBUST' if robust else 'FRAGILE'}")
    return {"base":base,"mean":float(arr.mean()),"std":float(arr.std()),
            "pct_positive":float((arr>0).mean()),"robust":robust}

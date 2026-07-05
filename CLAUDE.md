# Bookmap AI Trading System

## Quick start
```bash
pip install pandas numpy scikit-learn matplotlib requests bookmap

# ── Web app (dashboard / journal / analysis / playbook / knowledge) ───────────
# 0. Install web deps and launch, then open http://127.0.0.1:8000
pip install fastapi "uvicorn[standard]" jinja2 python-multipart anthropic
python3 run_web.py
# Optional — enable the AI guru engine (Claude reviews your trades):
#   export ANTHROPIC_API_KEY="sk-ant-..."   (before launching)
#   Deep model (weekly/game plan/EOD): SOFA_CLAUDE_MODEL, default claude-fable-5
#   Fast model (idea grading, per-trade): SOFA_CLAUDE_FAST_MODEL, default claude-sonnet-4-6
# The DB is backed up automatically on each launch (data/backups/, last 7 days kept)

# ── Bookmap API (recommended — no CSV export needed) ──────────────────────────
# 1. Open Bookmap with your .bmf recording. Enable Python Add-On:
#       Bookmap → Strategies → Add-Ons → + → Python Add-On → point here
# 2. Pattern discovery from .bmf replay
python3 run.py discover --bookmap-alias "NQ@CME" --bookmap-date 2024-01-15 --k 12 --auto-k

# 3. Backtest from .bmf replay
python3 run.py backtest --bookmap-alias "NQ@CME" --bookmap-date 2024-01-15

# 4. Optimize from .bmf replay
python3 run.py optimize --bookmap-alias "NQ@CME" --bookmap-date 2024-01-15

# 5. Live monitor via Bookmap (Bookmap must be running with live broker data)
python3 monitor.py --bookmap

# ── Futu OpenD (alternative live data source) ─────────────────────────────────
# 6. Live monitor via Futu (reads WATCH_LIST from config.py)
python3 monitor.py

# 7. Monitor specific Futu symbols
python3 monitor.py --symbol HK.HSImain --symbol HK.00700

# 8. Test without any live connection (replays from DB or synthetic demo)
python3 monitor.py --replay

# 9. Collect Futu data (run daily during market hours)
python3 monitor.py collect --symbol HK.HSImain

# 10. Weekly review
python3 monitor.py review
```

## Setup Telegram alerts (5 min)
1. Message @BotFather on Telegram → /newbot → copy TOKEN
2. Message your new bot → visit https://api.telegram.org/bot<TOKEN>/getUpdates → find chat_id
3. Edit config.py:
   TELEGRAM_ENABLED = True
   TELEGRAM_TOKEN   = "your_token"
   TELEGRAM_CHAT_ID = "your_chat_id"

## Setup Bookmap Python API (recommended)
1. pip install bookmap
2. Open Bookmap desktop with your instrument/recording loaded
3. Bookmap → Strategies → Add-Ons → + → Python Add-On → select this project folder
4. Edit config.py → set BOOKMAP_ALIAS and BOOKMAP_LIVE_ALIASES
5. Historical: python3 run.py discover --bookmap-alias "NQ@CME" --bookmap-date 2024-01-15
6. Live: python3 monitor.py --bookmap

## Setup Futu live data
1. Download Futu OpenD: https://openapi.futunn.com/
2. pip install futu-api
3. Start OpenD, log in with your Futu account
4. Edit config.py → WATCH_LIST with your symbols
5. python3 monitor.py

## File map
| File | Purpose |
|------|---------|
| config.py | ALL settings (edit this first) |
| monitor.py | Live monitoring entry point |
| run.py | Research/backtest entry point |
| run_web.py | Web app entry point (dashboard/journal/analysis/playbook/knowledge) |
| webapp/ | FastAPI web app: routers/, services/, templates/, static/ |
| webapp/db.py | Additive DB migrations + shared connection (backs up DB on first run) |
| webapp/services/ai_reviewer.py | Claude guru engine (weekly + per-trade reviews) |
| bookmap_adapter.py | Bookmap Python API adapter (batch + live) |
| live_monitor.py | Monitoring engine + Futu/Bookmap connection |
| alert_manager.py | Console + Telegram alerts |
| pre_trade_checker.py | Signal scoring before alerting |
| futu_collector.py | Records Futu ticks to SQLite DB |
| data_layer.py | Unified data ingestion (Bookmap API / BMF / Futu DB / synthetic) |
| features.py | Feature engineering |
| detector.py | Rule-based signal detection |
| backtester.py | Walk-forward backtester |
| optimizer.py | Grid/random search optimization |
| clusterer.py | Unsupervised pattern discovery |
| cluster_backtester.py | Forward simulation per cluster |
| pattern_interpreter.py | Translates clusters to plain English |
| visualizer.py | Charts and heatmaps |
| journal.py | SQLite trade journal |
| data_generator.py | Synthetic data for testing |

## Data sources (priority order)
1. Bookmap API — live addon feed or .bmf historical replay (pip install bookmap)
2. Bookmap BMF — binary recording, needs Bookmap desktop open
3. Bookmap CSV — legacy, Bookmap no longer exports raw CSV natively
4. Futu DB — built by running monitor.py collect daily
5. Synthetic — demo and testing only

## Workflow
1. Collect data daily via monitor.py collect
2. After 2-4 weeks: python3 run.py discover
3. Open results/ai_prompts.txt → paste into Claude to learn patterns
4. Tune config.py with what you learned
5. Run monitor.py for live alerts
6. Every Sunday: python3 monitor.py review → paste into Claude

## Web app workflow (the evolution loop)
1. python3 run_web.py → http://127.0.0.1:8000
2. Today — the daily loop (merged from TradingCopilot + Gamma-Magnet terminal):
   pre-market game plan (type exact Bookmap level prices + attach heatmap
   screenshot → ✦ Generate — Claude vision builds bias/setups/invalidations,
   mental state <6/10 forces NO_TRADE), live risk guardrails (3R daily limit,
   consecutive-loss break), session timeline checklist (config TODAY_CHECKLIST),
   pre-trade advisor (✦ Grade this idea → A+/B/C/No-Trade + GO/WAIT/SKIP) with
   ATR position sizing ($/point presets in config POINT_VALUES); approved ideas
   convert to journal trades in one click; after the close → ✦ Run EOD debrief
   (plan adherence, process grade independent of PnL, tomorrow's focus)
3. Journal — log every trade (prices auto-compute R and $ PnL; rate setup,
   execution, emotion, mistake + root cause; attach Bookmap screenshots)
4. Playbook — tick the entry checklist before every trade; only trade what's
   written. ⚙ lifecycle badges auto-suggest status from live stats
   (Observing <10 → Testing 10–19 → Active ≥20 & WR>55% → retire WR<40%)
5. Dashboard / Analysis — expectancy, win rate, hold-time discipline (losers
   held longer than winners = alert), breakdowns incl. root cause
6. Knowledge → ✦ Run weekly review — Claude proposes lessons from your trades;
   accept → hypothesis → promote to rule (rule_versions) → 20-trade check validates
7. The web app shares data/trade_journal.db with the CLI — both stay in sync
   (a one-time backup trade_journal.pre_webapp_backup.db is created on first launch)

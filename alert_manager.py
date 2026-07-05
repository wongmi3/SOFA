"""
alert_manager.py — multi-channel alert delivery.

Channels:
  1. Console  — always on, coloured terminal output
  2. Telegram — push notification to your phone (configure in config.py)
  3. Log file — permanent record of all alerts

Setup Telegram (5 minutes):
  1. Open Telegram → search @BotFather → /newbot → get TOKEN
  2. Send any message to your new bot
  3. Visit: https://api.telegram.org/bot<TOKEN>/getUpdates → find chat_id
  4. Fill TELEGRAM_TOKEN and TELEGRAM_CHAT_ID in config.py
  5. Set TELEGRAM_ENABLED = True
"""

from __future__ import annotations
import json
import logging
from datetime import datetime
from pathlib import Path

from config import (
    TELEGRAM_ENABLED, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID,
    LOGS_DIR, ACCOUNT_SIZE, RISK_PCT,
)
from pre_trade_checker import CheckerOutput

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_FILE = LOGS_DIR / f"alerts_{datetime.now():%Y%m%d}.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler(),
    ]
)
log = logging.getLogger("alerts")


# ── Console colours ───────────────────────────────────────────────────────────
GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
BOLD   = "\033[1m"
RESET  = "\033[0m"


def _console_alert(out: CheckerOutput) -> None:
    sig   = out.signal
    col   = GREEN if sig.direction == "long" else RED
    arrow = "▲ LONG" if sig.direction == "long" else "▼ SHORT"

    print(f"\n{BOLD}{'─'*52}{RESET}")
    print(f"{BOLD}{col}🔔 SIGNAL: {sig.setup_type.upper().replace('_',' ')} {arrow}{RESET}")
    print(f"{'─'*52}")
    print(f"  Symbol:    {sig.symbol or 'N/A'}")
    print(f"  Time:      {sig.timestamp.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Session:   {sig.session}")
    print(f"  Entry:     {sig.entry_price}")
    print(f"  Stop:      {sig.stop_price}  "
          f"({abs(sig.entry_price - sig.stop_price):.2f} away)")
    print(f"  Target:    {sig.target_price}  "
          f"({abs(sig.target_price - sig.entry_price):.2f} away)")
    print(f"  R:R:       {sig.rr_ratio:.1f} : 1")
    print(f"  Confidence:{sig.confidence:.2f}")
    print(f"\n  {BOLD}Pre-trade score: {out.score}/10{RESET}  "
          f"{'✅ TRADE' if out.approved else '❌ SKIP'}")
    for line in out.summary_lines():
        print(f"    {line}")
    print(f"\n  Suggested size: {out.position_size} contract(s)  "
          f"(risk ${out.dollar_risk:,.0f})")
    print(f"{'─'*52}\n")


def _telegram_message(out: CheckerOutput) -> str:
    sig   = out.signal
    arrow = "🟢 LONG" if sig.direction == "long" else "🔴 SHORT"
    verdict = "✅ *TRADE APPROVED*" if out.approved else "⚠️ *LOW SCORE — review*"

    lines = [
        f"🔔 *SIGNAL ALERT*",
        f"━━━━━━━━━━━━━━━━━━━",
        f"*{sig.setup_type.upper().replace('_',' ')}* — {arrow}",
        f"Symbol: `{sig.symbol or 'N/A'}`",
        f"Time: `{sig.timestamp.strftime('%H:%M:%S')}` | {sig.session}",
        f"",
        f"Entry:  `{sig.entry_price}`",
        f"Stop:   `{sig.stop_price}`",
        f"Target: `{sig.target_price}`",
        f"R:R:    `{sig.rr_ratio:.1f} : 1`",
        f"",
        f"Score: *{out.score}/10*",
        verdict,
        f"",
        f"*Checklist:*",
    ]
    for c in out.checks:
        icon = "✅" if c.passed else ("🚫" if c.hard else "⚠️")
        lines.append(f"{icon} {c.name}: {c.value}")

    lines += [
        f"",
        f"Size: *{out.position_size}* contract(s)  |  Risk: ${out.dollar_risk:,.0f}",
    ]
    return "\n".join(lines)


def _send_telegram(text: str) -> bool:
    try:
        import requests
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        r   = requests.post(url, json={
            "chat_id":    TELEGRAM_CHAT_ID,
            "text":       text,
            "parse_mode": "Markdown",
        }, timeout=10)
        return r.status_code == 200
    except Exception as e:
        log.warning(f"Telegram send failed: {e}")
        return False


# ── Public API ────────────────────────────────────────────────────────────────

def send_alert(out: CheckerOutput) -> None:
    """Send alert to all configured channels."""
    sig = out.signal

    # Always log to file + console
    log.info(
        f"ALERT | {sig.symbol} | {sig.setup_type} | {sig.direction} | "
        f"entry={sig.entry_price} stop={sig.stop_price} tgt={sig.target_price} | "
        f"score={out.score} approved={out.approved}"
    )
    _console_alert(out)

    # Telegram
    if TELEGRAM_ENABLED:
        msg = _telegram_message(out)
        ok  = _send_telegram(msg)
        if ok:
            log.info("Telegram alert sent ✓")
        else:
            log.warning("Telegram alert failed")


def send_info(message: str) -> None:
    """Send a plain status message (market open/close, errors, etc.)."""
    log.info(message)
    print(f"\n{CYAN}ℹ  {message}{RESET}")
    if TELEGRAM_ENABLED:
        _send_telegram(f"ℹ️ {message}")


def send_daily_summary(stats: dict) -> None:
    """Send end-of-day performance summary."""
    lines = [
        "📊 *Daily Summary*",
        f"Signals fired:  {stats.get('signals',0)}",
        f"Alerts sent:    {stats.get('alerts',0)}",
        f"Suppressed:     {stats.get('suppressed',0)}",
        f"Trades taken:   {stats.get('trades',0)}",
        f"Session:        {stats.get('date','today')}",
    ]
    msg = "\n".join(lines)
    print(f"\n{BOLD}{'='*52}")
    print(msg.replace("*","").replace("📊",""))
    print(f"{'='*52}{RESET}\n")
    if TELEGRAM_ENABLED:
        _send_telegram(msg)

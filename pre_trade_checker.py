"""
pre_trade_checker.py

Scores every detected signal before the alert fires.
A low score suppresses the alert entirely — keeps noise out of your feed.

Each check is either:
  HARD — must pass or trade is blocked regardless of total score
  SOFT — contributes to score (max 10 total)
"""

from __future__ import annotations
from dataclasses import dataclass
from detector import Signal, SignalParams
from config import MIN_SCORE_TO_ALERT, ACCOUNT_SIZE, RISK_PCT


@dataclass
class CheckResult:
    name:    str
    passed:  bool
    hard:    bool
    value:   str
    points:  float      # 0 if hard check


@dataclass
class CheckerOutput:
    signal:       Signal
    checks:       list[CheckResult]
    score:        float       # 0..10
    hard_blocked: bool
    approved:     bool
    position_size: int        # contracts
    dollar_risk:  float

    @property
    def score_pct(self) -> float:
        return self.score / 10

    def summary_lines(self) -> list[str]:
        lines = []
        for c in self.checks:
            icon = "✅" if c.passed else ("🚫" if c.hard else "⚠️")
            lines.append(f"{icon} {c.name}: {c.value}")
        return lines


def score_signal(
    signal: Signal,
    df,                     # bar-feature DataFrame
    params: SignalParams,
    daily_pnl_r: float = 0.0,
    trades_today: int   = 0,
    losses_in_row: int  = 0,
) -> CheckerOutput:
    """
    Run all pre-trade checks and return a CheckerOutput.
    Called by the live monitor before every alert.
    """
    checks: list[CheckResult] = []
    hard_blocked = False

    def hard(name: str, passed: bool, value: str):
        nonlocal hard_blocked
        if not passed:
            hard_blocked = True
        checks.append(CheckResult(name, passed, True, value, 0))

    def soft(name: str, passed: bool, value: str, pts: float = 1.0):
        checks.append(CheckResult(name, passed, False, value, pts if passed else 0))

    # ── HARD checks ───────────────────────────────────────────────────────────
    hard("Session allowed",
         signal.session in params.allowed_sessions,
         signal.session)

    hard("Daily loss limit not hit",
         daily_pnl_r > -10,    # >10R daily loss = stop trading
         f"{daily_pnl_r:+.1f}R today")

    hard("Not 3+ consecutive losses",
         losses_in_row < 3,
         f"{losses_in_row} in a row")

    hard("Scanner alert (not manual)",
         True,    # True by construction — signal came from scanner
         "Scanner fired")

    # ── SOFT checks (2 pts each max 10 total) ─────────────────────────────────
    soft("Volume above average",
         signal.metadata.get("vol_ratio", 0) >= 1.0,
         f"{signal.metadata.get('vol_ratio',0):.1f}× avg",
         pts=1.5)

    soft("Strong imbalance",
         abs(signal.metadata.get("imbalance", 0.5) - 0.5) > 0.15,
         f"{signal.metadata.get('imbalance',0.5):.0%} bid",
         pts=1.5)

    if signal.setup_type == "absorption":
        soft("High absorption ratio",
             signal.metadata.get("avr", 0) >= params.absorption_avr_threshold * 1.2,
             f"AVR {signal.metadata.get('avr',0):.1f}",
             pts=2.0)
    elif signal.setup_type == "iceberg":
        soft("Strong iceberg ratio",
             signal.metadata.get("iceberg_ratio", 0) >= params.iceberg_ratio_threshold * 1.2,
             f"ICE {signal.metadata.get('iceberg_ratio',0):.1f}×",
             pts=2.0)
    elif signal.setup_type == "delta_divergence":
        soft("Strong divergence",
             abs(signal.metadata.get("divergence_score", 0)) >= params.divergence_threshold * 1.3,
             f"Div {signal.metadata.get('divergence_score',0):+.2f}",
             pts=2.0)

    soft("Confidence ≥ 0.6",
         signal.confidence >= 0.6,
         f"{signal.confidence:.2f}",
         pts=1.5)

    soft("RTH open session (best session)",
         signal.session == "RTH_open",
         signal.session,
         pts=1.0)

    soft("Favourable R:R ≥ 1.5",
         signal.rr_ratio >= 1.5,
         f"{signal.rr_ratio:.1f}:1",
         pts=2.0)

    # ── Score ─────────────────────────────────────────────────────────────────
    raw_score = sum(c.points for c in checks)
    score     = min(raw_score, 10.0)
    approved  = (not hard_blocked) and (score >= MIN_SCORE_TO_ALERT)

    # ── Position sizing ───────────────────────────────────────────────────────
    dollar_risk = ACCOUNT_SIZE * RISK_PCT
    risk_per_contract = abs(signal.entry_price - signal.stop_price)
    pos_size = max(1, int(dollar_risk / (risk_per_contract + 0.01))) if risk_per_contract > 0 else 1

    return CheckerOutput(
        signal=signal, checks=checks, score=round(score,1),
        hard_blocked=hard_blocked, approved=approved,
        position_size=pos_size, dollar_risk=round(dollar_risk, 2),
    )

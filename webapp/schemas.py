"""webapp/schemas.py — Pydantic request models shared by the API routers."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

import config


def normalize_ts(v: str) -> str:
    """Normalize any incoming timestamp to 'YYYY-MM-DD HH:MM:SS'.

    All web writes must keep this format so lexicographic ORDER BY
    timestamp_entry stays correct alongside existing str(pd.Timestamp) rows.
    """
    v = v.strip().replace("T", " ")
    if len(v) == 10:                       # date only
        v += " 00:00:00"
    elif len(v) == 16:                     # datetime-local, no seconds
        v += ":00"
    v = v[:19]
    datetime.strptime(v, "%Y-%m-%d %H:%M:%S")  # raises on garbage
    return v


def _check_grade(v: Optional[str]) -> Optional[str]:
    if v in (None, ""):
        return None
    if v not in config.GRADE_SCALE:
        raise ValueError(f"grade must be one of {config.GRADE_SCALE}")
    return v


class TradeIn(BaseModel):
    trade_type: Literal["live", "backtest", "sim"] = "live"
    rule_version: str = "v1.0"
    account: str = ""
    instrument: str = ""
    setup_type: str = ""
    direction: Literal["long", "short"] = "long"
    session: str = ""
    timestamp_entry: str
    timestamp_exit: Optional[str] = None
    entry_price: float
    exit_price: Optional[float] = None
    stop_price: Optional[float] = None
    take_profit_price: Optional[float] = None
    contracts: int = Field(1, ge=1)
    commission: float = 0.0
    fees: float = 0.0
    pnl_ticks: Optional[float] = None
    pnl_dollars: Optional[float] = None
    r_multiple: Optional[float] = None
    outcome: Optional[Literal["win", "loss", "scratch"]] = None
    pre_trade_score: Optional[float] = Field(None, ge=0, le=10)
    emotional_state: Optional[str] = None
    setup_rating: Optional[str] = None
    execution_rating: Optional[str] = None
    star_rating: Optional[int] = Field(None, ge=1, le=5)
    mistake: str = "No Mistake"
    root_cause: Optional[str] = None
    entry_reason: str = ""
    exit_reason: str = ""
    review_notes: str = ""
    notes: str = ""

    @field_validator("timestamp_entry")
    @classmethod
    def _v_entry(cls, v: str) -> str:
        return normalize_ts(v)

    @field_validator("timestamp_exit")
    @classmethod
    def _v_exit(cls, v: Optional[str]) -> Optional[str]:
        return normalize_ts(v) if v else None

    @field_validator("setup_rating", "execution_rating")
    @classmethod
    def _v_grades(cls, v: Optional[str]) -> Optional[str]:
        return _check_grade(v)


class TradeUpdate(BaseModel):
    """Partial update — only fields present in the request are written."""
    account: Optional[str] = None
    instrument: Optional[str] = None
    setup_type: Optional[str] = None
    direction: Optional[Literal["long", "short"]] = None
    session: Optional[str] = None
    timestamp_entry: Optional[str] = None
    timestamp_exit: Optional[str] = None
    entry_price: Optional[float] = None
    exit_price: Optional[float] = None
    stop_price: Optional[float] = None
    take_profit_price: Optional[float] = None
    contracts: Optional[int] = Field(None, ge=1)
    commission: Optional[float] = None
    fees: Optional[float] = None
    pnl_ticks: Optional[float] = None
    pnl_dollars: Optional[float] = None
    r_multiple: Optional[float] = None
    outcome: Optional[Literal["win", "loss", "scratch"]] = None
    pre_trade_score: Optional[float] = Field(None, ge=0, le=10)
    emotional_state: Optional[str] = None
    setup_rating: Optional[str] = None
    execution_rating: Optional[str] = None
    star_rating: Optional[int] = Field(None, ge=1, le=5)
    mistake: Optional[str] = None
    root_cause: Optional[str] = None
    entry_reason: Optional[str] = None
    exit_reason: Optional[str] = None
    review_notes: Optional[str] = None
    notes: Optional[str] = None
    rule_version: Optional[str] = None

    @field_validator("timestamp_entry", "timestamp_exit")
    @classmethod
    def _v_ts(cls, v: Optional[str]) -> Optional[str]:
        return normalize_ts(v) if v else None

    @field_validator("setup_rating", "execution_rating")
    @classmethod
    def _v_grades(cls, v: Optional[str]) -> Optional[str]:
        return _check_grade(v)


class PlaybookIn(BaseModel):
    name: str = Field(min_length=1)
    setup_type: str = Field(min_length=1)
    thesis: str = ""
    market_context: str = ""
    entry_rules: list[str] = []
    exit_rules: str = ""
    invalidation: str = ""
    risk_guidance: str = ""
    status: Literal["testing", "active", "retired"] = "testing"
    rule_version: Optional[str] = None


class LessonIn(BaseModel):
    title: str = Field(min_length=1)
    body: str = Field(min_length=1)
    category: str
    status: Literal["proposed", "hypothesis", "validated", "retired"] = "hypothesis"
    source: str = "manual"
    linked_setup: Optional[str] = None
    linked_trade_ids: list[int] = []

    @field_validator("category")
    @classmethod
    def _v_cat(cls, v: str) -> str:
        if v not in config.LESSON_CATEGORIES:
            raise ValueError(f"category must be one of {config.LESSON_CATEGORIES}")
        return v


class LessonUpdate(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = None
    category: Optional[str] = None
    status: Optional[Literal["proposed", "hypothesis", "validated", "retired"]] = None
    linked_setup: Optional[str] = None
    linked_trade_ids: Optional[list[int]] = None

    @field_validator("category")
    @classmethod
    def _v_cat(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in config.LESSON_CATEGORIES:
            raise ValueError(f"category must be one of {config.LESSON_CATEGORIES}")
        return v


class PromoteIn(BaseModel):
    version: str = Field(min_length=1)
    hypothesis_override: Optional[str] = None


class KeyLevel(BaseModel):
    price: str = Field(min_length=1)
    type: Literal["HVN", "LVN", "Iceberg", "Stop-cluster", "Other"] = "HVN"
    note: str = ""


class GamePlanIn(BaseModel):
    instrument: str = ""
    key_levels: list[KeyLevel] = []
    vix: str = ""
    premarket_range: str = ""
    overnight: str = ""
    events: str = ""
    yesterday: str = ""
    mental_state: Optional[int] = Field(None, ge=1, le=10)
    mindset: str = ""


class TradeIdeaIn(BaseModel):
    instrument: str = ""
    direction: Literal["long", "short"] = "long"
    entry_price: Optional[float] = None
    stop_price: Optional[float] = None
    target_price: Optional[float] = None
    setup_type: str = ""
    conviction: Literal["high", "medium", "low"] = "medium"
    tape_read: str = ""
    atr: Optional[float] = None

"""webapp/routers/stats.py — dashboard + analysis data endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from webapp import db
from webapp.services import stats

router = APIRouter(prefix="/api/stats")


def _filters(trade_type: str, date_from: str, date_to: str,
             setup_type: str, session: str, account: str) -> dict:
    return {"trade_type": trade_type, "date_from": date_from, "date_to": date_to,
            "setup_type": setup_type, "session": session, "account": account}


@router.get("/summary")
def summary(trade_type: str = "live", date_from: str = "", date_to: str = "",
            setup_type: str = "", session: str = "", account: str = "") -> dict:
    return stats.summary(_filters(trade_type, date_from, date_to, setup_type, session, account))


@router.get("/equity")
def equity(trade_type: str = "live", date_from: str = "", date_to: str = "",
           setup_type: str = "", session: str = "", account: str = "") -> dict:
    return stats.equity(_filters(trade_type, date_from, date_to, setup_type, session, account))


@router.get("/calendar")
def calendar(year: int, month: int, trade_type: str = "live",
             setup_type: str = "", session: str = "", account: str = "") -> dict:
    if not (1 <= month <= 12):
        raise HTTPException(422, "month must be 1-12")
    return stats.calendar(year, month, _filters(trade_type, "", "", setup_type, session, account))


@router.get("/breakdown")
def breakdown(by: str, trade_type: str = "live", date_from: str = "", date_to: str = "",
              setup_type: str = "", session: str = "", account: str = "") -> list[dict]:
    if by not in stats.BREAKDOWN_DIMS:
        raise HTTPException(422, f"by must be one of {stats.BREAKDOWN_DIMS}")
    return stats.breakdown(by, _filters(trade_type, date_from, date_to, setup_type, session, account))


@router.get("/score-correlation")
def score_correlation(trade_type: str = "live", date_from: str = "", date_to: str = "",
                      setup_type: str = "", session: str = "", account: str = "") -> dict:
    return stats.score_correlation(_filters(trade_type, date_from, date_to, setup_type, session, account))


@router.get("/hold-time")
def hold_time(trade_type: str = "live", date_from: str = "", date_to: str = "",
              setup_type: str = "", session: str = "", account: str = "") -> dict:
    return stats.hold_time(_filters(trade_type, date_from, date_to, setup_type, session, account))


@router.get("/twenty-check")
def twenty_check() -> dict:
    return db.get_journal().twenty_trade_check()

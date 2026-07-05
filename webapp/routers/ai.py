"""webapp/routers/ai.py — Claude guru engine endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

import config
from webapp import repositories as repo
from webapp.services import ai_reviewer

router = APIRouter(prefix="/api/ai")


def _require_enabled() -> None:
    if not ai_reviewer.is_enabled():
        raise HTTPException(
            409,
            "AI reviews are disabled — install the anthropic package and set "
            "ANTHROPIC_API_KEY, then restart the web app",
        )


@router.get("/status")
def status() -> dict:
    return {
        "enabled": ai_reviewer.is_enabled(),
        "model": config.CLAUDE_MODEL,
        "fast_model": config.CLAUDE_FAST_MODEL,
        "last_weekly_review": repo.last_weekly_review_at(),
    }


@router.post("/weekly-review")
def weekly_review() -> dict:
    _require_enabled()
    try:
        return ai_reviewer.weekly_review()
    except ai_reviewer.AIReviewError as e:
        raise HTTPException(502, str(e))


@router.post("/trade-review/{trade_id}")
def trade_review(trade_id: int) -> dict:
    _require_enabled()
    try:
        return ai_reviewer.trade_review(trade_id)
    except ai_reviewer.AIReviewError as e:
        raise HTTPException(502, str(e))


@router.get("/reviews")
def reviews() -> list[dict]:
    return repo.list_ai_reviews()

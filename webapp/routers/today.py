"""webapp/routers/today.py — daily loop: game plan, risk guardrails, trade advisor."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Form, HTTPException, UploadFile

import config
from webapp import repositories as repo
from webapp.schemas import GamePlanIn, TradeIdeaIn
from webapp.services import ai_reviewer, stats, uploads

router = APIRouter(prefix="/api/today")


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


@router.get("/risk")
def risk() -> dict:
    return stats.today_risk()


@router.get("/checklist")
def checklist() -> list[dict]:
    return config.TODAY_CHECKLIST


# ── game plan ─────────────────────────────────────────────────────────────────

@router.get("/gameplan")
def get_gameplan(date: str = "") -> dict:
    plan = repo.get_game_plan(date or _today())
    if not plan:
        return {"exists": False, "plan_date": date or _today()}
    plan["exists"] = True
    plan["attachments"] = repo.list_attachments("gameplan", plan["id"])
    return plan


@router.post("/gameplan")
def save_gameplan(body: GamePlanIn) -> dict:
    fields = body.model_dump()
    fields["key_levels"] = [l for l in (body.model_dump()["key_levels"] or [])]
    pid = repo.upsert_game_plan(_today(), fields)
    return get_gameplan()


@router.post("/gameplan/screenshots", status_code=201)
async def upload_gameplan_screenshot(file: UploadFile, caption: str = Form("")) -> dict:
    plan = repo.get_game_plan(_today())
    if not plan:
        pid = repo.upsert_game_plan(_today(), {"instrument": ""})
    else:
        pid = plan["id"]
    relpath = await uploads.save_screenshot("gameplan", pid, file)
    return repo.add_attachment("gameplan", pid, relpath, caption)


@router.post("/gameplan/generate")
def generate_gameplan(body: GamePlanIn) -> dict:
    if not ai_reviewer.is_enabled():
        raise HTTPException(409, "AI is disabled — set ANTHROPIC_API_KEY and restart")
    fields = body.model_dump()
    pid = repo.upsert_game_plan(_today(), fields)
    shots = [a["filename"] for a in repo.list_attachments("gameplan", pid)]
    try:
        result = ai_reviewer.game_plan_review(fields, shots)
    except ai_reviewer.AIReviewError as e:
        raise HTTPException(502, str(e))
    repo.update_game_plan(pid, {"response_json": result,
                                "verdict": result.get("verdict"),
                                "model": config.CLAUDE_MODEL})
    return get_gameplan()


# ── trade ideas (pre-entry advisor) ───────────────────────────────────────────

@router.get("/ideas")
def list_ideas() -> list[dict]:
    return repo.list_trade_ideas(date=_today())


@router.post("/ideas/grade")
def grade_idea(body: TradeIdeaIn) -> dict:
    if not ai_reviewer.is_enabled():
        raise HTTPException(409, "AI is disabled — set ANTHROPIC_API_KEY and restart")
    fields = body.model_dump()
    try:
        result = ai_reviewer.trade_idea_review(fields)
    except ai_reviewer.AIReviewError as e:
        raise HTTPException(502, str(e))
    fields.update({"response_json": result, "grade": result.get("grade"),
                   "verdict": result.get("verdict"), "status": "graded"})
    iid = repo.insert_trade_idea(fields)
    idea = repo.get_trade_idea(iid)
    return idea


@router.post("/ideas/{iid}/take")
def take_idea(iid: int) -> dict:
    """Convert a graded idea into a live journal trade (complete it in the Journal)."""
    idea = repo.get_trade_idea(iid)
    if not idea:
        raise HTTPException(404, "Idea not found")
    if idea.get("trade_id"):
        raise HTTPException(409, f"Already logged as trade #{idea['trade_id']}")
    resp = idea.get("response") or {}
    trade = {
        "trade_type": "live",
        "timestamp_entry": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "instrument": idea.get("instrument") or "",
        "setup_type": idea.get("setup_type") or "",
        "direction": idea.get("direction") or "long",
        "entry_price": idea.get("entry_price"),
        "stop_price": idea.get("stop_price"),
        "take_profit_price": idea.get("target_price"),
        "notes": f"From graded idea #{iid} — grade {idea.get('grade')}, "
                 f"verdict {idea.get('verdict')}. {resp.get('reason', '')}".strip(),
    }
    tid = repo.insert_trade(trade)
    repo.update_trade_idea(iid, {"status": "taken", "trade_id": tid})
    return {"trade_id": tid, "idea": repo.get_trade_idea(iid)}


@router.post("/eod-review")
def eod_review() -> dict:
    if not ai_reviewer.is_enabled():
        raise HTTPException(409, "AI is disabled — set ANTHROPIC_API_KEY and restart")
    try:
        return ai_reviewer.eod_review()
    except ai_reviewer.AIReviewError as e:
        raise HTTPException(502, str(e))


@router.post("/ideas/{iid}/skip")
def skip_idea(iid: int) -> dict:
    if not repo.get_trade_idea(iid):
        raise HTTPException(404, "Idea not found")
    repo.update_trade_idea(iid, {"status": "skipped"})
    return repo.get_trade_idea(iid)

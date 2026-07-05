"""webapp/routers/lessons.py — knowledge base: lessons lifecycle + rule promotion.

Lesson lifecycle:
    proposed (AI suggestion) → accept → hypothesis → validated / retired
    promote: writes a row into the existing rule_versions table (status 'testing')
    so the twenty-trade check can validate the rule change on live trades.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from webapp import repositories as repo
from webapp.schemas import LessonIn, LessonUpdate, PromoteIn

router = APIRouter(prefix="/api")


@router.get("/lessons")
def list_lessons(status: str = "", category: str = "", source: str = "",
                 linked_setup: str = "") -> list[dict]:
    return repo.list_lessons(status, category, source, linked_setup)


@router.post("/lessons", status_code=201)
def create_lesson(lesson: LessonIn) -> dict:
    lid = repo.insert_lesson(lesson.model_dump())
    return repo.get_lesson(lid)


@router.put("/lessons/{lid}")
def update_lesson(lid: int, patch: LessonUpdate) -> dict:
    if not repo.get_lesson(lid):
        raise HTTPException(404, "Lesson not found")
    updates = patch.model_dump(exclude_unset=True)
    if updates:
        repo.update_lesson(lid, updates)
    return repo.get_lesson(lid)


@router.delete("/lessons/{lid}", status_code=204)
def delete_lesson(lid: int) -> None:
    if not repo.get_lesson(lid):
        raise HTTPException(404, "Lesson not found")
    repo.delete_lesson(lid)


@router.post("/lessons/{lid}/accept")
def accept_lesson(lid: int) -> dict:
    lesson = repo.get_lesson(lid)
    if not lesson:
        raise HTTPException(404, "Lesson not found")
    if lesson["status"] != "proposed":
        raise HTTPException(409, f"Only proposed lessons can be accepted (this one is {lesson['status']})")
    repo.update_lesson(lid, {"status": "hypothesis"})
    return repo.get_lesson(lid)


@router.post("/lessons/{lid}/reject", status_code=204)
def reject_lesson(lid: int) -> None:
    lesson = repo.get_lesson(lid)
    if not lesson:
        raise HTTPException(404, "Lesson not found")
    if lesson["status"] != "proposed":
        raise HTTPException(409, "Only proposed lessons can be rejected — retire accepted ones instead")
    repo.delete_lesson(lid)  # the originating ai_reviews row keeps the audit trail


@router.post("/lessons/{lid}/promote")
def promote_lesson(lid: int, body: PromoteIn) -> dict:
    lesson = repo.get_lesson(lid)
    if not lesson:
        raise HTTPException(404, "Lesson not found")
    if lesson["status"] not in ("hypothesis", "validated"):
        raise HTTPException(409, "Accept the lesson before promoting it to a rule")
    if repo.get_rule_version(body.version):
        raise HTTPException(409, f"Rule version '{body.version}' already exists")
    hypothesis = body.hypothesis_override or f"{lesson['title']} — {lesson['body']}"
    repo.insert_rule_version(body.version, hypothesis, status="testing",
                             notes=f"Promoted from lesson #{lid}")
    repo.update_lesson(lid, {"rule_version": body.version, "status": "validated"})
    return repo.get_lesson(lid)


@router.get("/rules")
def list_rules() -> list[dict]:
    """Rule versions with live performance auto-computed from journal trades."""
    from webapp.services import stats

    rules = repo.list_rule_versions()
    for rule in rules:
        s = stats.summary({"trade_type": "live", "rule_version": rule["version"]})
        if s.get("n"):
            rule["live_n_trades"] = s["n"]
            rule["live_wr"] = s["win_rate"]
            rule["live_exp"] = s["expectancy"]
    return rules

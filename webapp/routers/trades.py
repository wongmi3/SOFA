"""webapp/routers/trades.py — trade CRUD + screenshot attachments."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Form, HTTPException, Query, UploadFile

from webapp import repositories as repo
from webapp.schemas import TradeIn, TradeUpdate
from webapp.services import stats, uploads

router = APIRouter(prefix="/api")

# Editing any of these invalidates the derived pnl/r/outcome values.
_CORE_INPUTS = {"entry_price", "exit_price", "stop_price", "direction",
                "contracts", "commission", "fees", "instrument"}


@router.get("/trades")
def list_trades(
    trade_type: str = "live",
    date_from: str = "", date_to: str = "",
    setup_type: str = "", session: str = "", outcome: str = "",
    mistake: str = "", direction: str = "", account: str = "",
    emotional_state: str = "", instrument: str = "",
    limit: int = Query(100, le=500), offset: int = 0,
) -> dict:
    filters = {
        "trade_type": trade_type, "date_from": date_from, "date_to": date_to,
        "setup_type": setup_type, "session": session, "outcome": outcome,
        "mistake": mistake, "direction": direction, "account": account,
        "emotional_state": emotional_state, "instrument": instrument,
    }
    return repo.list_trades(filters, limit=limit, offset=offset)


@router.post("/trades", status_code=201)
def create_trade(trade: TradeIn) -> dict:
    fields = trade.model_dump()
    fields.update(stats.derive_trade_fields(fields))
    tid = repo.insert_trade(fields)
    return repo.get_trade(tid)


@router.get("/trades/{tid}")
def get_trade(tid: int) -> dict:
    t = repo.get_trade(tid)
    if not t:
        raise HTTPException(404, "Trade not found")
    return t


@router.put("/trades/{tid}")
def update_trade(tid: int, patch: TradeUpdate) -> dict:
    existing = repo.get_trade(tid)
    if not existing:
        raise HTTPException(404, "Trade not found")
    updates = patch.model_dump(exclude_unset=True)
    core_changed = bool(updates.keys() & _CORE_INPUTS)
    cleared = [f for f in stats.DERIVED_FIELDS if updates.get(f, "skip") is None]
    if core_changed or cleared:
        merged = {**existing, **updates}
        for field in cleared:            # explicit null means "recompute this"
            merged[field] = None
        derived = stats.derive_trade_fields(merged, force=core_changed)
        for field in stats.DERIVED_FIELDS:
            if field not in updates or updates[field] is None:
                updates[field] = derived[field]
    repo.update_trade(tid, updates)
    return repo.get_trade(tid)


@router.delete("/trades/{tid}", status_code=204)
def delete_trade(tid: int) -> None:
    t = repo.get_trade(tid)
    if not t:
        raise HTTPException(404, "Trade not found")
    for att in t["attachments"]:
        uploads.delete_file(att["filename"])
    repo.delete_trade(tid)


@router.post("/trades/{tid}/screenshots", status_code=201)
async def upload_trade_screenshot(tid: int, file: UploadFile, caption: str = Form("")) -> dict:
    if not repo.get_trade(tid):
        raise HTTPException(404, "Trade not found")
    relpath = await uploads.save_screenshot("trade", tid, file)
    return repo.add_attachment("trade", tid, relpath, caption)


@router.post("/playbook/{pid}/screenshots", status_code=201)
async def upload_playbook_screenshot(pid: int, file: UploadFile, caption: str = Form("")) -> dict:
    if not repo.get_playbook(pid):
        raise HTTPException(404, "Playbook entry not found")
    relpath = await uploads.save_screenshot("playbook", pid, file)
    return repo.add_attachment("playbook", pid, relpath, caption)


@router.delete("/screenshots/{aid}", status_code=204)
def delete_screenshot(aid: int) -> None:
    att = repo.get_attachment(aid)
    if not att:
        raise HTTPException(404, "Attachment not found")
    uploads.delete_file(att["filename"])
    repo.delete_attachment(aid)

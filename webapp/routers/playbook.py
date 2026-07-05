"""webapp/routers/playbook.py — playbook setup CRUD + live stats per setup."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException

from webapp import repositories as repo
from webapp.schemas import PlaybookIn
from webapp.services import stats, uploads

router = APIRouter(prefix="/api/playbook")


@router.get("")
def list_playbook(trade_type: str = "live") -> list[dict]:
    entries = repo.list_playbook()
    for e in entries:
        e["stats"] = stats.playbook_stats(e["setup_type"], trade_type)
    return entries


@router.post("", status_code=201)
def create_playbook(entry: PlaybookIn) -> dict:
    try:
        pid = repo.insert_playbook(entry.model_dump())
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"A setup named '{entry.name}' already exists")
    return get_playbook(pid)


@router.get("/{pid}")
def get_playbook(pid: int, trade_type: str = "live") -> dict:
    e = repo.get_playbook(pid)
    if not e:
        raise HTTPException(404, "Playbook entry not found")
    e["stats"] = stats.playbook_stats(e["setup_type"], trade_type)
    e["attachments"] = repo.list_attachments("playbook", pid)
    e["lessons"] = [l for l in repo.list_lessons(linked_setup=e["setup_type"])
                    if l["status"] != "retired"]
    e["rule_version_info"] = repo.get_rule_version(e["rule_version"]) if e.get("rule_version") else None
    return e


@router.put("/{pid}")
def update_playbook(pid: int, entry: PlaybookIn) -> dict:
    if not repo.get_playbook(pid):
        raise HTTPException(404, "Playbook entry not found")
    try:
        repo.update_playbook(pid, entry.model_dump())
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"A setup named '{entry.name}' already exists")
    return get_playbook(pid)


@router.delete("/{pid}", status_code=204)
def delete_playbook(pid: int) -> None:
    e = repo.get_playbook(pid)
    if not e:
        raise HTTPException(404, "Playbook entry not found")
    for att in repo.list_attachments("playbook", pid):
        uploads.delete_file(att["filename"])
    repo.delete_playbook(pid)

"""webapp/routers/pages.py — HTML page shells (data is loaded by page JS)."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")

_PAGES = {
    "/": ("dashboard.html", "dashboard", "Dashboard"),
    "/today": ("today.html", "today", "Today"),
    "/journal": ("journal.html", "journal", "Journal"),
    "/analysis": ("analysis.html", "analysis", "Analysis"),
    "/playbook": ("playbook.html", "playbook", "Playbook"),
    "/knowledge": ("knowledge.html", "knowledge", "Knowledge"),
}


def _make_handler(template: str, active: str, title: str):
    def handler(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request, template, {"active": active, "title": title}
        )
    return handler


for path, (template, active, title) in _PAGES.items():
    router.get(path, response_class=HTMLResponse, name=active)(
        _make_handler(template, active, title)
    )

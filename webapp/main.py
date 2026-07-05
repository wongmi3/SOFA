"""webapp/main.py — FastAPI app wiring for the SOFA web app."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import config
from webapp import db
from webapp.routers import ai, lessons, pages, playbook, stats, today, trades

app = FastAPI(title="SOFA Trading System", docs_url="/api/docs")

# Opens the shared journal connection and runs backup + additive migrations.
db.get_journal()

_BASE = Path(__file__).parent
app.mount("/static", StaticFiles(directory=_BASE / "static"), name="static")
app.mount("/screenshots", StaticFiles(directory=config.SCREENSHOTS_DIR), name="screenshots")

app.include_router(pages.router)
app.include_router(trades.router)
app.include_router(stats.router)
app.include_router(playbook.router)
app.include_router(lessons.router)
app.include_router(ai.router)
app.include_router(today.router)


@app.get("/api/meta")
def meta() -> dict:
    """Fixed lists + values seen in the DB, for form dropdowns and filters."""
    conn = db.get_conn()

    def distinct(col: str) -> list[str]:
        rows = conn.execute(
            f"SELECT DISTINCT {col} FROM trades WHERE {col} IS NOT NULL AND {col} != '' ORDER BY 1"
        ).fetchall()
        return [r[0] for r in rows]

    from webapp.services import ai_reviewer

    return {
        "emotions": sorted(set(config.EMOTIONS) | set(distinct("emotional_state"))),
        "mistakes": config.MISTAKE_CATEGORIES,
        "root_causes": config.ROOT_CAUSES,
        "grades": config.GRADE_SCALE,
        "lesson_categories": config.LESSON_CATEGORIES,
        "sessions": ["RTH_open", "RTH_mid", "RTH_close", "overnight"],
        "setup_types": sorted(set(distinct("setup_type"))
                              | {"absorption", "iceberg", "delta_divergence"}),
        "instruments": sorted(set(distinct("instrument"))
                              | {w["symbol"] for w in config.WATCH_LIST}),
        "accounts": distinct("account"),
        "outcomes": ["win", "loss", "scratch"],
        "ai": {"enabled": ai_reviewer.is_enabled(), "model": config.CLAUDE_MODEL},
        "account_size": config.ACCOUNT_SIZE,
        "risk_pct": config.RISK_PCT,
        "daily_loss_limit_r": config.DAILY_LOSS_LIMIT_R,
        "point_values": config.POINT_VALUES,
    }

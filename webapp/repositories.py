"""webapp/repositories.py — SQL access for trades, playbook, lessons, attachments, ai_reviews.

All writes go through db.write_lock; reads use the shared connection directly.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from webapp import db

# ── trades ────────────────────────────────────────────────────────────────────

# filter name → SQL condition
_TRADE_FILTERS = {
    "trade_type":      "trade_type = ?",
    "setup_type":      "setup_type = ?",
    "session":         "session = ?",
    "outcome":         "outcome = ?",
    "mistake":         "mistake = ?",
    "direction":       "direction = ?",
    "account":         "account = ?",
    "emotional_state": "emotional_state = ?",
    "instrument":      "instrument = ?",
    "rule_version":    "rule_version = ?",
    "date_from":       "timestamp_entry >= ?",
    "date_to":         "timestamp_entry <= ?",
}


def trade_where(filters: dict[str, Any]) -> tuple[str, list]:
    conds, params = [], []
    for key, cond in _TRADE_FILTERS.items():
        val = filters.get(key)
        if val in (None, ""):
            continue
        if key == "date_to" and len(str(val)) == 10:
            val = f"{val} 23:59:59"
        conds.append(cond)
        params.append(val)
    return (" WHERE " + " AND ".join(conds)) if conds else "", params


def list_trades(filters: dict[str, Any], limit: int = 100, offset: int = 0) -> dict:
    conn = db.get_conn()
    where, params = trade_where(filters)
    total = conn.execute(f"SELECT COUNT(*) FROM trades{where}", params).fetchone()[0]
    cur = conn.execute(
        f"SELECT * FROM trades{where} ORDER BY timestamp_entry DESC, id DESC LIMIT ? OFFSET ?",
        params + [limit, offset],
    )
    trades = db.rows_to_dicts(cur)
    _attach_screenshots(trades)
    return {"total": total, "trades": trades}


def _attach_screenshots(trades: list[dict]) -> None:
    if not trades:
        return
    ids = [t["id"] for t in trades]
    ph = ",".join("?" * len(ids))
    cur = db.get_conn().execute(
        f"SELECT * FROM attachments WHERE entity_type='trade' AND entity_id IN ({ph})", ids
    )
    by_id: dict[int, list] = {}
    for a in db.rows_to_dicts(cur):
        by_id.setdefault(a["entity_id"], []).append(a)
    for t in trades:
        t["attachments"] = by_id.get(t["id"], [])


def get_trade(tid: int) -> Optional[dict]:
    cur = db.get_conn().execute("SELECT * FROM trades WHERE id = ?", [tid])
    rows = db.rows_to_dicts(cur)
    if not rows:
        return None
    _attach_screenshots(rows)
    return rows[0]


def insert_trade(fields: dict[str, Any]) -> int:
    with db.write_lock:
        return db.get_journal().log_trade(**fields)


def update_trade(tid: int, fields: dict[str, Any]) -> None:
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    with db.write_lock:
        conn = db.get_conn()
        conn.execute(f"UPDATE trades SET {sets} WHERE id = ?", list(fields.values()) + [tid])
        conn.commit()


def delete_trade(tid: int) -> None:
    with db.write_lock:
        conn = db.get_conn()
        conn.execute("DELETE FROM attachments WHERE entity_type='trade' AND entity_id=?", [tid])
        conn.execute("DELETE FROM trades WHERE id = ?", [tid])
        conn.commit()


# ── attachments ───────────────────────────────────────────────────────────────

def add_attachment(entity_type: str, entity_id: int, filename: str, caption: str = "") -> dict:
    with db.write_lock:
        conn = db.get_conn()
        cur = conn.execute(
            "INSERT INTO attachments (entity_type, entity_id, filename, caption) VALUES (?,?,?,?)",
            [entity_type, entity_id, filename, caption],
        )
        conn.commit()
        aid = cur.lastrowid
    return {"id": aid, "entity_type": entity_type, "entity_id": entity_id,
            "filename": filename, "caption": caption}


def get_attachment(aid: int) -> Optional[dict]:
    cur = db.get_conn().execute("SELECT * FROM attachments WHERE id = ?", [aid])
    rows = db.rows_to_dicts(cur)
    return rows[0] if rows else None


def list_attachments(entity_type: str, entity_id: int) -> list[dict]:
    cur = db.get_conn().execute(
        "SELECT * FROM attachments WHERE entity_type=? AND entity_id=? ORDER BY id", [entity_type, entity_id]
    )
    return db.rows_to_dicts(cur)


def delete_attachment(aid: int) -> None:
    with db.write_lock:
        conn = db.get_conn()
        conn.execute("DELETE FROM attachments WHERE id = ?", [aid])
        conn.commit()


# ── playbook ──────────────────────────────────────────────────────────────────

def _decode_playbook(row: dict) -> dict:
    row["entry_rules"] = json.loads(row.get("entry_rules") or "[]")
    return row


def list_playbook() -> list[dict]:
    cur = db.get_conn().execute(
        "SELECT * FROM playbook ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'testing' THEN 1 ELSE 2 END, name"
    )
    return [_decode_playbook(r) for r in db.rows_to_dicts(cur)]


def get_playbook(pid: int) -> Optional[dict]:
    cur = db.get_conn().execute("SELECT * FROM playbook WHERE id = ?", [pid])
    rows = db.rows_to_dicts(cur)
    return _decode_playbook(rows[0]) if rows else None


def insert_playbook(fields: dict[str, Any]) -> int:
    fields = dict(fields)
    fields["entry_rules"] = json.dumps(fields.get("entry_rules") or [])
    cols = ", ".join(fields)
    ph = ", ".join("?" * len(fields))
    with db.write_lock:
        conn = db.get_conn()
        cur = conn.execute(f"INSERT INTO playbook ({cols}) VALUES ({ph})", list(fields.values()))
        conn.commit()
        return cur.lastrowid


def update_playbook(pid: int, fields: dict[str, Any]) -> None:
    fields = dict(fields)
    if "entry_rules" in fields:
        fields["entry_rules"] = json.dumps(fields["entry_rules"] or [])
    fields["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in fields)
    with db.write_lock:
        conn = db.get_conn()
        conn.execute(f"UPDATE playbook SET {sets} WHERE id = ?", list(fields.values()) + [pid])
        conn.commit()


def delete_playbook(pid: int) -> None:
    with db.write_lock:
        conn = db.get_conn()
        conn.execute("DELETE FROM attachments WHERE entity_type='playbook' AND entity_id=?", [pid])
        conn.execute("DELETE FROM playbook WHERE id = ?", [pid])
        conn.commit()


# ── lessons ───────────────────────────────────────────────────────────────────

def _decode_lesson(row: dict) -> dict:
    row["linked_trade_ids"] = json.loads(row.get("linked_trade_ids") or "[]")
    if row.get("ai_metadata_json"):
        try:
            row["ai_metadata"] = json.loads(row["ai_metadata_json"])
        except ValueError:
            row["ai_metadata"] = None
    return row


def list_lessons(status: str = "", category: str = "", source: str = "",
                 linked_setup: str = "") -> list[dict]:
    conds, params = [], []
    for col, val in [("status", status), ("category", category),
                     ("source", source), ("linked_setup", linked_setup)]:
        if val:
            conds.append(f"{col} = ?")
            params.append(val)
    where = (" WHERE " + " AND ".join(conds)) if conds else ""
    cur = db.get_conn().execute(
        f"SELECT * FROM lessons{where} ORDER BY "
        "CASE status WHEN 'proposed' THEN 0 WHEN 'hypothesis' THEN 1 WHEN 'validated' THEN 2 ELSE 3 END, "
        "id DESC", params
    )
    return [_decode_lesson(r) for r in db.rows_to_dicts(cur)]


def get_lesson(lid: int) -> Optional[dict]:
    cur = db.get_conn().execute("SELECT * FROM lessons WHERE id = ?", [lid])
    rows = db.rows_to_dicts(cur)
    return _decode_lesson(rows[0]) if rows else None


def insert_lesson(fields: dict[str, Any]) -> int:
    fields = dict(fields)
    fields["linked_trade_ids"] = json.dumps(fields.get("linked_trade_ids") or [])
    if isinstance(fields.get("ai_metadata_json"), dict):
        fields["ai_metadata_json"] = json.dumps(fields["ai_metadata_json"])
    cols = ", ".join(fields)
    ph = ", ".join("?" * len(fields))
    with db.write_lock:
        conn = db.get_conn()
        cur = conn.execute(f"INSERT INTO lessons ({cols}) VALUES ({ph})", list(fields.values()))
        conn.commit()
        return cur.lastrowid


def update_lesson(lid: int, fields: dict[str, Any]) -> None:
    fields = dict(fields)
    if "linked_trade_ids" in fields:
        fields["linked_trade_ids"] = json.dumps(fields["linked_trade_ids"] or [])
    fields["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in fields)
    with db.write_lock:
        conn = db.get_conn()
        conn.execute(f"UPDATE lessons SET {sets} WHERE id = ?", list(fields.values()) + [lid])
        conn.commit()


def delete_lesson(lid: int) -> None:
    with db.write_lock:
        conn = db.get_conn()
        conn.execute("DELETE FROM lessons WHERE id = ?", [lid])
        conn.commit()


# ── rule versions ─────────────────────────────────────────────────────────────

def list_rule_versions() -> list[dict]:
    cur = db.get_conn().execute("SELECT * FROM rule_versions ORDER BY deployed_at DESC")
    return db.rows_to_dicts(cur)


def get_rule_version(version: str) -> Optional[dict]:
    cur = db.get_conn().execute("SELECT * FROM rule_versions WHERE version = ?", [version])
    rows = db.rows_to_dicts(cur)
    return rows[0] if rows else None


def insert_rule_version(version: str, hypothesis: str, status: str = "testing",
                        notes: str = "") -> None:
    with db.write_lock:
        conn = db.get_conn()
        conn.execute(
            "INSERT INTO rule_versions (version, deployed_at, hypothesis, status, notes) "
            "VALUES (?,?,?,?,?)",
            [version, _now(), hypothesis, status, notes],
        )
        conn.commit()


# ── game plans (Today page) ───────────────────────────────────────────────────

def _decode_plan(row: dict) -> dict:
    row["key_levels"] = json.loads(row.get("key_levels") or "[]")
    if row.get("response_json"):
        try:
            row["response"] = json.loads(row["response_json"])
        except ValueError:
            row["response"] = None
    row.pop("response_json", None)
    return row


def get_game_plan(date: str) -> Optional[dict]:
    cur = db.get_conn().execute(
        "SELECT * FROM game_plans WHERE plan_date = ? ORDER BY id DESC LIMIT 1", [date])
    rows = db.rows_to_dicts(cur)
    return _decode_plan(rows[0]) if rows else None


def get_game_plan_by_id(pid: int) -> Optional[dict]:
    cur = db.get_conn().execute("SELECT * FROM game_plans WHERE id = ?", [pid])
    rows = db.rows_to_dicts(cur)
    return _decode_plan(rows[0]) if rows else None


def upsert_game_plan(date: str, fields: dict[str, Any]) -> int:
    fields = dict(fields)
    fields["key_levels"] = json.dumps(fields.get("key_levels") or [])
    existing = get_game_plan(date)
    with db.write_lock:
        conn = db.get_conn()
        if existing:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(f"UPDATE game_plans SET {sets} WHERE id = ?",
                         list(fields.values()) + [existing["id"]])
            conn.commit()
            return existing["id"]
        fields["plan_date"] = date
        cols = ", ".join(fields)
        ph = ", ".join("?" * len(fields))
        cur = conn.execute(f"INSERT INTO game_plans ({cols}) VALUES ({ph})",
                           list(fields.values()))
        conn.commit()
        return cur.lastrowid


def update_game_plan(pid: int, fields: dict[str, Any]) -> None:
    fields = dict(fields)
    if isinstance(fields.get("response_json"), dict):
        fields["response_json"] = json.dumps(fields["response_json"])
    sets = ", ".join(f"{k} = ?" for k in fields)
    with db.write_lock:
        conn = db.get_conn()
        conn.execute(f"UPDATE game_plans SET {sets} WHERE id = ?",
                     list(fields.values()) + [pid])
        conn.commit()


# ── trade ideas (pre-trade advisor) ───────────────────────────────────────────

def insert_trade_idea(fields: dict[str, Any]) -> int:
    fields = dict(fields)
    if isinstance(fields.get("response_json"), dict):
        fields["response_json"] = json.dumps(fields["response_json"])
    cols = ", ".join(fields)
    ph = ", ".join("?" * len(fields))
    with db.write_lock:
        conn = db.get_conn()
        cur = conn.execute(f"INSERT INTO trade_ideas ({cols}) VALUES ({ph})",
                           list(fields.values()))
        conn.commit()
        return cur.lastrowid


def get_trade_idea(iid: int) -> Optional[dict]:
    cur = db.get_conn().execute("SELECT * FROM trade_ideas WHERE id = ?", [iid])
    rows = db.rows_to_dicts(cur)
    if not rows:
        return None
    row = rows[0]
    if row.get("response_json"):
        try:
            row["response"] = json.loads(row.pop("response_json"))
        except ValueError:
            row["response"] = None
    return row


def update_trade_idea(iid: int, fields: dict[str, Any]) -> None:
    fields = dict(fields)
    if isinstance(fields.get("response_json"), dict):
        fields["response_json"] = json.dumps(fields["response_json"])
    sets = ", ".join(f"{k} = ?" for k in fields)
    with db.write_lock:
        conn = db.get_conn()
        conn.execute(f"UPDATE trade_ideas SET {sets} WHERE id = ?",
                     list(fields.values()) + [iid])
        conn.commit()


def list_trade_ideas(date: str = "", limit: int = 20) -> list[dict]:
    where, params = "", []
    if date:
        where = " WHERE created_at LIKE ?"
        params = [f"{date}%"]
    cur = db.get_conn().execute(
        f"SELECT * FROM trade_ideas{where} ORDER BY id DESC LIMIT ?", params + [limit])
    rows = db.rows_to_dicts(cur)
    for row in rows:
        if row.get("response_json"):
            try:
                row["response"] = json.loads(row.pop("response_json"))
            except ValueError:
                row["response"] = None
    return rows


# ── ai reviews ────────────────────────────────────────────────────────────────

def insert_ai_review(review_type: str, model: str, prompt: str, response: dict,
                     trade_id: Optional[int] = None) -> int:
    with db.write_lock:
        conn = db.get_conn()
        cur = conn.execute(
            "INSERT INTO ai_reviews (review_type, trade_id, model, prompt_snapshot, response_json) "
            "VALUES (?,?,?,?,?)",
            [review_type, trade_id, model, prompt, json.dumps(response)],
        )
        conn.commit()
        return cur.lastrowid


def list_ai_reviews(limit: int = 50) -> list[dict]:
    cur = db.get_conn().execute(
        "SELECT * FROM ai_reviews ORDER BY id DESC LIMIT ?", [limit]
    )
    rows = db.rows_to_dicts(cur)
    for r in rows:
        try:
            r["response"] = json.loads(r.pop("response_json") or "{}")
        except ValueError:
            r["response"] = {}
    return rows


def last_weekly_review_at() -> Optional[str]:
    row = db.get_conn().execute(
        "SELECT created_at FROM ai_reviews WHERE review_type='weekly' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return row[0] if row else None


def _now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

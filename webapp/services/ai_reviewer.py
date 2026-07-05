"""webapp/services/ai_reviewer.py — Claude API integration for the guru engine.

Two review types:
  weekly_review()      — last N live trades + stats + existing lessons + playbook
                         → summary, metrics assessment, proposed lessons, rule suggestions
  trade_review(id)     — one trade + its playbook rules + relevant lessons
                         → assessment, rule adherence, suggested rating/mistakes, lessons

Proposed lessons are stored with status='proposed' for the user to accept/reject
on the Knowledge page; every call is audited in the ai_reviews table.

Gracefully degrades: if the anthropic SDK is missing or no API key is set,
is_enabled() returns False and the UI hides every AI feature.

Claude Fable 5 specifics honored here: the `thinking` parameter is omitted
(always on, explicit config is rejected), no sampling params, structured output
via output_config json_schema, stop_reason == "refusal" checked before reading
content, and the server-side fallback beta re-serves classifier declines on
claude-opus-4-8.
"""
from __future__ import annotations

import json

import config
from webapp import db
from webapp import repositories as repo
from webapp.services import stats as stats_svc


class AIReviewError(Exception):
    """User-facing failure from a Claude review call."""


def is_enabled() -> bool:
    if not config.ANTHROPIC_API_KEY:
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


# ── response schemas (all objects need additionalProperties: false) ──────────

def _lesson_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "body": {"type": "string"},
            "category": {"type": "string", "enum": list(config.LESSON_CATEGORIES)},
            "linked_setup": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "evidence_trade_ids": {"type": "array", "items": {"type": "integer"}},
            "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        },
        "required": ["title", "body", "category", "linked_setup",
                     "evidence_trade_ids", "confidence"],
        "additionalProperties": False,
    }


def _weekly_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "metrics_assessment": {"type": "string"},
            "lessons": {"type": "array", "items": _lesson_schema()},
            "rule_change_suggestions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "affected_setup": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                        "expected_impact": {"type": "string"},
                    },
                    "required": ["description", "affected_setup", "expected_impact"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["summary", "metrics_assessment", "lessons", "rule_change_suggestions"],
        "additionalProperties": False,
    }


def _trade_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "assessment": {"type": "string"},
            "rule_adherence": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "rule": {"type": "string"},
                        "followed": {"type": "boolean"},
                        "comment": {"type": "string"},
                    },
                    "required": ["rule", "followed", "comment"],
                    "additionalProperties": False,
                },
            },
            "suggested_execution_rating": {"type": "string", "enum": list(config.GRADE_SCALE)},
            "mistakes_identified": {
                "type": "array",
                "items": {"type": "string", "enum": list(config.MISTAKE_CATEGORIES)},
            },
            "root_cause": {"type": "string", "enum": list(config.ROOT_CAUSES)},
            "proposed_lessons": {"type": "array", "items": _lesson_schema()},
        },
        "required": ["assessment", "rule_adherence", "suggested_execution_rating",
                     "mistakes_identified", "root_cause", "proposed_lessons"],
        "additionalProperties": False,
    }


def _gameplan_schema() -> dict:
    level_types = ["HVN", "LVN", "Iceberg", "Stop-cluster", "Other"]
    return {
        "type": "object",
        "properties": {
            "heatmap_analysis": {"type": "string"},
            "key_levels": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "price": {"type": "string"},
                        "type": {"type": "string", "enum": level_types},
                        "expectation": {"type": "string"},
                        "high_conviction": {"type": "boolean"},
                    },
                    "required": ["price", "type", "expectation", "high_conviction"],
                    "additionalProperties": False,
                },
            },
            "bias": {"type": "string", "enum": ["long", "short", "neutral"]},
            "bias_reason": {"type": "string"},
            "setups": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "level": {"type": "string"},
                        "direction": {"type": "string", "enum": ["long", "short"]},
                        "trigger": {"type": "string"},
                        "invalidation": {"type": "string"},
                    },
                    "required": ["level", "direction", "trigger", "invalidation"],
                    "additionalProperties": False,
                },
            },
            "playbook_flags": {"type": "array", "items": {"type": "string"}},
            "verdict": {"type": "string", "enum": ["GO", "WAIT", "NO_TRADE"]},
            "verdict_reason": {"type": "string"},
            "discipline_reminder": {"type": "string"},
        },
        "required": ["heatmap_analysis", "key_levels", "bias", "bias_reason", "setups",
                     "playbook_flags", "verdict", "verdict_reason", "discipline_reminder"],
        "additionalProperties": False,
    }


def _idea_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "tape_assessment": {"type": "string"},
            "grade": {"type": "string", "enum": ["A+", "B", "C", "No-Trade"]},
            "verdict": {"type": "string", "enum": ["GO", "WAIT", "SKIP"]},
            "reason": {"type": "string"},
            "entry_zone": {"type": "string"},
            "invalidation": {"type": "string"},
            "target": {"type": "string"},
            "size_guidance": {"type": "string", "enum": ["full", "half", "quarter", "none"]},
            "playbook_flag": {"type": "string"},
        },
        "required": ["tape_assessment", "grade", "verdict", "reason", "entry_zone",
                     "invalidation", "target", "size_guidance", "playbook_flag"],
        "additionalProperties": False,
    }


SYSTEM_PROMPT = (
    "You are a trading performance coach for a solo discretionary order-flow "
    "futures trader who scalps setups like absorption, iceberg replenishment, "
    "and delta divergence. Your job is to find real, data-supported patterns in "
    "their journal — not generic advice. Cite evidence trade ids for every "
    "lesson you propose. Do not re-propose lessons that already exist. Be "
    "direct about mistakes and emotional leaks; a losing pattern named early "
    "saves weeks of drawdown. Propose at most 4 lessons per weekly review and "
    "at most 2 per trade review, only when the data genuinely supports them."
)


# ── Claude call ───────────────────────────────────────────────────────────────

def _image_block(relpath: str) -> dict | None:
    """Build a base64 vision block from a stored screenshot (path relative to SCREENSHOTS_DIR)."""
    import base64

    path = (config.SCREENSHOTS_DIR / relpath).resolve()
    if not path.is_relative_to(config.SCREENSHOTS_DIR.resolve()) or not path.is_file():
        return None
    media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".webp": "image/webp"}.get(path.suffix.lower())
    if not media:
        return None
    return {"type": "image",
            "source": {"type": "base64", "media_type": media,
                       "data": base64.standard_b64encode(path.read_bytes()).decode()}}


def _call_claude(user_content: "str | list", schema: dict, model: str = "") -> dict:
    import anthropic

    model = model or config.CLAUDE_MODEL
    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    kwargs: dict = dict(
        model=model,
        max_tokens=config.AI_MAX_TOKENS,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_content}],
        output_config={"format": {"type": "json_schema", "schema": schema}},
    )
    try:
        if model == "claude-fable-5":
            # Server-side fallback: a spurious classifier decline is re-served
            # by claude-opus-4-8 inside the same call.
            response = client.beta.messages.create(
                **kwargs,
                betas=["server-side-fallback-2026-06-01"],
                fallbacks=[{"model": config.CLAUDE_FALLBACK_MODEL}],
            )
        else:
            response = client.messages.create(**kwargs)
    except anthropic.AuthenticationError:
        raise AIReviewError("Anthropic API key was rejected — check ANTHROPIC_API_KEY")
    except anthropic.APIStatusError as e:
        raise AIReviewError(f"Claude API error ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError:
        raise AIReviewError("Could not reach the Claude API — check your connection")

    if response.stop_reason == "refusal":
        raise AIReviewError("Claude declined this request (safety classifier). "
                            "Try again or review manually.")
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except ValueError:
        raise AIReviewError("Claude returned malformed JSON — try running the review again")


# ── prompt assembly ───────────────────────────────────────────────────────────

_TRADE_CSV_COLS = ["id", "timestamp_entry", "instrument", "setup_type", "session",
                   "direction", "outcome", "r_multiple", "pnl_dollars", "contracts",
                   "pre_trade_score", "emotional_state", "mistake", "setup_rating",
                   "execution_rating", "star_rating", "exit_grade",
                   "entry_reason", "exit_reason", "review_notes"]


def _recent_trades_csv(n: int) -> str:
    df = db.get_journal().get_trades("live").tail(n)
    if df.empty:
        return ""
    cols = [c for c in _TRADE_CSV_COLS if c in df.columns]
    return df[cols].to_csv(index=False)


def _existing_lessons_block() -> str:
    lessons = [l for l in repo.list_lessons() if l["status"] != "retired"]
    if not lessons:
        return "(none yet)"
    return "\n".join(f"- [{l['id']}] ({l['category']}/{l['status']}) {l['title']}"
                     for l in lessons)


def _playbook_block() -> str:
    entries = repo.list_playbook()
    if not entries:
        return "(empty)"
    return "\n".join(f"- {e['name']} [{e['setup_type']}, {e['status']}]: "
                     f"{(e['thesis'] or '')[:160]}"
                     for e in entries)


def weekly_review() -> dict:
    trades_csv = _recent_trades_csv(config.AI_REVIEW_TRADE_COUNT)
    if not trades_csv:
        raise AIReviewError("No live trades to review yet — log some trades first")
    seg = db.get_journal().segment_analysis()
    seg_csv = seg.to_csv(index=False) if not seg.empty else "(not enough data)"

    prompt = f"""Review my recent live trading.

<recent_trades>
{trades_csv}
</recent_trades>

<segment_stats>
{seg_csv}
</segment_stats>

<existing_lessons>
{_existing_lessons_block()}
</existing_lessons>

<playbook>
{_playbook_block()}
</playbook>

Analyze:
1. Win rate and expectancy vs my targets (>45% WR, >0.3R expectancy)
2. Which emotional states and mistake categories correlate with losses
3. Best and worst session / setup — where is the edge, where is the leak
4. Am I following my playbook? (setup_rating vs execution_rating vs outcome)
5. Is the pre-trade score predicting outcomes? Should I raise my threshold?
6. The single most impactful change for next week

Propose lessons only where the trades genuinely support them, citing trade ids."""

    result = _call_claude(prompt, _weekly_schema())
    review_id = repo.insert_ai_review("weekly", config.CLAUDE_MODEL, prompt, result)
    lessons_created = _store_proposed_lessons(result.get("lessons", []),
                                              "weekly_review", review_id)
    return {"review_id": review_id, "response": result, "lessons_created": lessons_created}


def trade_review(trade_id: int) -> dict:
    trade = repo.get_trade(trade_id)
    if not trade:
        raise AIReviewError(f"Trade #{trade_id} not found")
    trade_block = json.dumps(
        {k: v for k, v in trade.items()
         if k not in ("metadata_json", "attachments") and v not in (None, "")},
        indent=2, default=str)

    playbook_block = "(no playbook entry for this setup)"
    for e in repo.list_playbook():
        if e["setup_type"] == trade.get("setup_type"):
            playbook_block = (f"{e['name']} [{e['status']}]\nThesis: {e['thesis']}\n"
                              f"Entry rules:\n" +
                              "\n".join(f"- {r}" for r in e["entry_rules"]) +
                              f"\nExit rules: {e['exit_rules']}\nInvalidation: {e['invalidation']}")
            break

    relevant = [l for l in repo.list_lessons()
                if l["status"] in ("hypothesis", "validated")
                and (l.get("linked_setup") == trade.get("setup_type")
                     or l["category"] in ("execution", "psychology"))]
    lessons_block = "\n".join(f"- {l['title']}: {l['body'][:160]}" for l in relevant) or "(none)"

    prompt = f"""Review this single trade against my playbook and lessons.

<trade>
{trade_block}
</trade>

<playbook_entry>
{playbook_block}
</playbook_entry>

<my_active_lessons>
{lessons_block}
</my_active_lessons>

Assess: did this trade follow the playbook rules (rule_adherence, one entry per
entry rule)? Was the execution rating honest — suggest what it should be. Which
mistake categories actually apply. Propose at most 2 new lessons and only if
this trade teaches something my active lessons don't already cover."""

    result = _call_claude(prompt, _trade_schema(), model=config.CLAUDE_FAST_MODEL)
    review_id = repo.insert_ai_review("trade", config.CLAUDE_FAST_MODEL, prompt, result,
                                      trade_id=trade_id)
    lessons_created = _store_proposed_lessons(result.get("proposed_lessons", []),
                                              "trade_review", review_id,
                                              default_trade_id=trade_id)
    return {"review_id": review_id, "response": result, "lessons_created": lessons_created}


def _eod_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "plan_adherence": {"type": "string"},
            "process_grade": {"type": "string", "enum": ["A", "B", "C", "F"]},
            "best_decision": {"type": "string"},
            "worst_decision": {"type": "string"},
            "lessons": {"type": "array", "items": _lesson_schema()},
            "tomorrow_focus": {"type": "string"},
        },
        "required": ["summary", "plan_adherence", "process_grade", "best_decision",
                     "worst_decision", "lessons", "tomorrow_focus"],
        "additionalProperties": False,
    }


def eod_review() -> dict:
    """End-of-day debrief: today's trades vs today's game plan. Process over outcome."""
    from datetime import datetime

    today = datetime.now().strftime("%Y-%m-%d")
    df = db.get_journal().get_trades("live")
    df = df[df["timestamp_entry"].str.startswith(today)]
    if df.empty:
        raise AIReviewError("No live trades logged today — nothing to debrief")
    cols = [c for c in _TRADE_CSV_COLS if c in df.columns]
    trades_csv = df[cols].to_csv(index=False)

    plan = repo.get_game_plan(today)
    plan_block = "(no game plan was generated today — flag this as a rule violation)"
    if plan and plan.get("response"):
        r = plan["response"]
        plan_block = (f"Verdict: {r.get('verdict')} | Bias: {r.get('bias')} — {r.get('bias_reason', '')}\n"
                      "Planned setups:\n" +
                      "\n".join(f"- {s['level']} {s['direction']}: {s['trigger']} "
                                f"(invalid: {s['invalidation']})" for s in r.get("setups", [])))

    risk = stats_svc.today_risk()

    prompt = f"""End-of-day debrief for {today}. Grade my PROCESS separately from the outcome.

<todays_trades>
{trades_csv}
</todays_trades>

<todays_game_plan>
{plan_block}
</todays_game_plan>

Day stats: {risk['total_r']}R over {risk['n']} trades, max consecutive losses {risk['consecutive_losses']}, daily limit used {risk['loss_r_used']}/{risk['limit_r']}R.

<my_active_lessons>
{_existing_lessons_block()}
</my_active_lessons>

Answer:
1. Did I trade the plan or improvise? Call out every trade that wasn't a planned setup.
2. Process grade A/B/C/F — independent of PnL. A profitable improvised trade is still a C.
3. Best and worst DECISION of the day (not best/worst outcome).
4. Did I repeat any active lesson's mistake? Name it.
5. One specific focus for tomorrow.
Propose at most 2 lessons, only if today's trades genuinely teach something new."""

    result = _call_claude(prompt, _eod_schema())
    review_id = repo.insert_ai_review("eod", config.CLAUDE_MODEL, prompt, result)
    lessons_created = _store_proposed_lessons(result.get("lessons", []),
                                              "trade_review", review_id)
    return {"review_id": review_id, "response": result, "lessons_created": lessons_created}


def game_plan_review(plan: dict, screenshot_paths: list[str]) -> dict:
    """Pre-market game plan (from TradingCopilot): levels + context + screenshot → plan."""
    levels = plan.get("key_levels") or []
    levels_text = "\n".join(
        f"  {l['price']} — {l['type']}{' (' + l['note'] + ')' if l.get('note') else ''}"
        for l in levels) or "  (no levels entered)"
    mental = plan.get("mental_state")

    prompt = f"""Build my pre-market game plan for today.

The EXACT prices I read from the Bookmap axis for the bright bands I see
(use these exact numbers — do not infer prices from the screenshot axis):
{levels_text}

─── MACRO CONTEXT ───
Instrument : {plan.get('instrument') or '—'}
Overnight  : {plan.get('overnight') or '—'}
Events     : {plan.get('events') or 'None noted'}
VIX        : {plan.get('vix') or '—'}   Pre-market range: {plan.get('premarket_range') or '—'}
Yesterday  : {plan.get('yesterday') or '—'}
Mental state: {mental if mental is not None else '—'}/10  ({plan.get('mindset') or '—'})

─── MY PLAYBOOK ───
{_playbook_block()}

─── MY ACTIVE LESSONS ───
{_existing_lessons_block()}

Rules for your plan:
- For every key level: what it is (HVN/LVN/Iceberg/Stop-cluster), what happens on touch,
  and flag the 1–2 highest-conviction levels.
- Every setup MUST have an explicit invalidation — never a level without one.
- Bias in one sentence.
- If my mental state is below 6/10, the verdict must be NO_TRADE.
- Flag any of my lessons that apply to today's conditions.
- Be specific, reference prices by number, no generic advice."""

    content: list = []
    for rel in screenshot_paths:
        block = _image_block(rel)
        if block:
            content.append(block)
    content.append({"type": "text", "text": prompt})

    result = _call_claude(content, _gameplan_schema())
    repo.insert_ai_review("gameplan", config.CLAUDE_MODEL, prompt, result)
    return result


def trade_idea_review(idea: dict) -> dict:
    """Real-time pre-entry advisor: grade the idea before the trade is taken."""
    from datetime import datetime

    plan = repo.get_game_plan(datetime.now().strftime("%Y-%m-%d"))
    plan_block = "(no game plan generated today)"
    if plan and plan.get("response"):
        r = plan["response"]
        plan_block = (f"Bias: {r.get('bias')} — {r.get('bias_reason', '')}\n"
                      f"Verdict: {r.get('verdict')}\n"
                      "Planned setups:\n" +
                      "\n".join(f"- {s['level']} {s['direction']}: {s['trigger']} "
                                f"(invalid: {s['invalidation']})"
                                for s in r.get("setups", [])))

    risk = stats_svc.today_risk()
    pb_entry = "(no playbook entry for this setup)"
    for e in repo.list_playbook():
        if e["setup_type"] == idea.get("setup_type"):
            pb_entry = (f"{e['name']}\nEntry rules:\n" +
                        "\n".join(f"- {r}" for r in e["entry_rules"]) +
                        f"\nInvalidation: {e['invalidation']}")
            break

    prompt = f"""Grade this trade idea BEFORE I take it. Keep it brief — I need to act fast.

TRADE IDEA:
  Instrument : {idea.get('instrument') or '—'}
  Direction  : {idea.get('direction')}
  Entry      : {idea.get('entry_price')}   Stop: {idea.get('stop_price')}   Target: {idea.get('target_price')}
  Setup      : {idea.get('setup_type') or '—'}   Conviction: {idea.get('conviction')}
  1-min ATR  : {idea.get('atr') or '—'}

What I see on the tape right now:
  {idea.get('tape_read') or '(not described — penalize this)'}

Account state today: {risk['total_r']}R over {risk['n']} trades, {risk['consecutive_losses']} consecutive losses, daily limit {risk['limit_r']}R (used {risk['loss_r_used']}R)

TODAY'S GAME PLAN:
{plan_block}

PLAYBOOK ENTRY FOR THIS SETUP:
{pb_entry}

MY ACTIVE LESSONS:
{_existing_lessons_block()}

Grade honestly: is this a planned level from the game plan or a chase? Does the tape read
justify entry per the playbook rules? Does R:R clear 1.5:1? If daily limits or consecutive-loss
rules are threatened, the verdict is SKIP. Flag any of my lessons this idea is about to repeat."""

    result = _call_claude(prompt, _idea_schema(), model=config.CLAUDE_FAST_MODEL)
    repo.insert_ai_review("idea", config.CLAUDE_FAST_MODEL, prompt, result)
    return result


def _store_proposed_lessons(lessons: list[dict], source: str, review_id: int,
                            default_trade_id: int | None = None) -> list[dict]:
    created = []
    for l in lessons:
        trade_ids = l.get("evidence_trade_ids") or ([default_trade_id] if default_trade_id else [])
        lid = repo.insert_lesson({
            "title": l["title"],
            "body": l["body"],
            "category": l["category"],
            "source": source,
            "status": "proposed",
            "linked_setup": l.get("linked_setup"),
            "linked_trade_ids": trade_ids,
            "ai_metadata_json": json.dumps({
                "model": config.CLAUDE_MODEL,
                "review_id": review_id,
                "confidence": l.get("confidence"),
            }),
        })
        created.append(repo.get_lesson(lid))
    return created

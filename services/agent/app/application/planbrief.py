"""Making a day plan from the team's briefs (see domain/planbrief.py): the four briefs are gathered at once, merged, and one planning job places the work, checked as ever; without a
model, or when the job's answer does not hold up, code places it. What comes out has the same shape as a plan the all-in-one planner made, plus who asked for each block.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Any

from app.application.ports import DataGateway
from app.application.services import Who
from app.application.toolpacks.agenda import _compact, _present  # noqa: PLC2701  the card shows each thing from its record, the same way everywhere
from app.domain.dayplan import (
    all_day_on,
    busy_blocks,
    calendar_on,
    call_only_blocks,
    clock,
    follow_ups_on,
    free_windows,
    hearings_on,
    is_open,
    meetings_on,
    overdue_follow_ups,
    overdue_tasks,
    tasks_on,
)
from app.domain.planbrief import CALENDAR, DOER, INBOX, PEOPLE, PLAN_DAY, empty, fallback_plan, merge, work_item
from app.domain.rituals import carried

log = logging.getLogger(__name__)


def _case_ref(r: dict[str, Any], cases: dict[str, Any]) -> str | None:
    rel = r.get("related") or r.get("subject") or {}
    c = cases.get(r.get("caseId") or (rel.get("id") if rel.get("kind") == "case" else None))
    return c.get("reference") if c else None


# --- the four briefs --------------------------------------------------------------------------------------------------------------------------


async def calendar_brief(data: DataGateway, day: str) -> dict[str, Any]:
    hearings, meetings, tasks, follow_ups = await data.hearings(), await data.records("meetings"), await data.records("tasks"), await data.records("follow-ups")
    calendar = await data.calendar_events(day, day)
    cases = {c["id"]: c for c in await data.cases()}
    busy = busy_blocks(day, hearings, meetings, tasks, follow_ups, calendar=calendar)
    calls = call_only_blocks(day, meetings, calendar)
    fixed: list[dict[str, Any]] = []
    for h in hearings_on(day, hearings):
        c = cases.get(h.get("caseId") or "") or {}
        fixed.append({"type": "hearing", "id": h["id"], "time": clock(h["time"]) if h.get("time") is not None else None, "title": f"Hearing: {h.get('purpose') or 'hearing'}" + (f" ({c['reference']})" if c.get("reference") else "")})
    for m in meetings_on(day, meetings):
        slot = m.get("slot") or {}
        fixed.append({"type": "meeting", "id": m["id"], "time": clock(slot.get("start")), "title": f"Meeting: {m.get('title')}" + (f" with {m['counterpart']}" if m.get("counterpart") else "")})
    for e in calendar_on(day, calendar):
        fixed.append({"type": "calendar", "id": e.get("id"), "time": f"{clock(e['startMinute'])}–{clock(e.get('endMinute'))}", "title": str(e.get("title") or "Event")})
    fixed += [{"type": "note", "id": None, "time": None, "title": str(e.get("title") or "All-day event")} for e in all_day_on(day, calendar)]
    return {"source": CALENDAR, "ok": True, "fixed": fixed, "free": [list(w) for w in free_windows(busy)], "callWindows": [list(b) for b in calls], "_busy": [list(b) for b in busy], "_calls": [list(b) for b in calls]}


async def doer_brief(data: DataGateway, actions: Any, who: Who, day: str) -> dict[str, Any]:
    tasks, follow_ups = await data.records("tasks"), await data.records("follow-ups")
    moves = await actions.carry_counts(who)

    def late(due: str | None) -> int:
        return (date.fromisoformat(day) - date.fromisoformat(due)).days if due and due < day else 0

    work: list[dict[str, Any]] = []
    for t in [*tasks_on(day, tasks), *overdue_tasks(day, tasks)]:
        if (t.get("slot") or {}).get("date") == day or any(w["id"] == t["id"] and w["kind"] == "task" for w in work):
            continue  # it already has its time on that day
        work.append(work_item("task", t, day, carried(moves.get(f"task:{t['id']}", 0), late(t.get("dueDate"))), False))
    for f in [*follow_ups_on(day, follow_ups), *overdue_follow_ups(day, follow_ups)]:
        if (f.get("due") or {}).get("time") is not None and (f["due"].get("date") == day) or any(w["id"] == f["id"] and w["kind"] == "followUp" for w in work):
            continue
        work.append(work_item("followUp", f, day, carried(moves.get(f"followUp:{f['id']}", 0), late((f.get("due") or {}).get("date"))), False))
    return {"source": DOER, "ok": True, "work": work}


async def inbox_brief(actions: Any, who: Who, token: str, workspace: str) -> dict[str, Any]:
    loaded = await actions.load(who, token)
    mail = [{"id": i.ref, "title": i.title} for i in loaded.items if i.kind == "mail" and i.status == "open" and (not workspace or i.workspace == workspace)]
    return {"source": INBOX, "ok": True, "mail": mail}


async def people_brief(data: DataGateway, day: str) -> dict[str, Any]:
    promised = []
    for f in await data.records("follow-ups"):
        tries = f.get("attempts") or []
        if is_open(f) and tries and str((tries[-1] or {}).get("promisedFor") or "")[:10] == day:
            due = f.get("due") or {}
            promised.append({"kind": "followUp", "id": f["id"], "title": str(f.get("title") or ""), **({"at": clock(due["time"])} if due.get("time") is not None else {})})
    return {"source": PEOPLE, "ok": True, "promised": promised}


async def briefs(data: DataGateway, actions: Any, who: Who, token: str, day: str, workspace: str) -> dict[str, Any]:
    """The merged brief. A brief that can't be made is an empty one that says why: the plan is made without it, and says so."""
    made = await asyncio.gather(calendar_brief(data, day), doer_brief(data, actions, who, day), inbox_brief(actions, who, token, workspace), people_brief(data, day), return_exceptions=True)
    names = (CALENDAR, DOER, INBOX, PEOPLE)
    got = []
    for name, b in zip(names, made, strict=True):
        if isinstance(b, BaseException):
            log.warning("the %s brief for %s could not be made: %s", name, day, b)
            got.append(empty(name, "it could not be read just now"))
        else:
            got.append(b)
    return merge(day, workspace, *got)


# --- the plan ---------------------------------------------------------------------------------------------------------------------------------


async def plan_from(brief: dict[str, Any], runner: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """The plan for a merged brief, and how it was made: {"by": "model" | "code", "attempts": n, "problems": [...]}. Never fails: code plans when the model can't."""
    if runner is None or not brief.get("free"):
        return fallback_plan(brief), {"by": "code", "attempts": 0, "problems": []}
    result = await runner.run(PLAN_DAY, brief)
    return result.output, {"by": "model" if result.ok else "code", "attempts": result.attempts, "problems": result.problems}


def _placed(brief: dict[str, Any], blocks: list[dict[str, Any]]) -> list[tuple[int, int, str]]:
    return [*[tuple(b) for b in brief.get("_busy", [])], *[(b["start"], b["start"] + b["duration"], b["title"]) for b in blocks]]


def attribution(brief: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """One line for each of the team: what it saw and what came of it, so a plan says who said what."""
    blocks = plan["blocks"]
    left = len(brief["work"]) - len(blocks)
    free = sum(b - a for a, b in brief["free"])
    lines = [
        f"{CALENDAR}: {len(brief['fixed'])} fixed, {free // 60}h{free % 60:02d} free.",
        f"{DOER}: {len(brief['work'])} to place, {len(blocks)} placed" + (f", {left} without room." if left > 0 else "."),
    ]
    if brief["mail"]:
        lines.append(f"{INBOX}: {len(brief['mail'])} mail need you.")
    if brief["promised"]:
        lines.append(f"{PEOPLE}: {len(brief['promised'])} call{'s' if len(brief['promised']) != 1 else ''} promised for today.")
    lines += [f"Not seen: {m['source']} ({m['why']})." for m in brief["missing"]]
    return lines


async def card_of(data: DataGateway, brief: dict[str, Any], plan: dict[str, Any], day: str) -> dict[str, Any]:
    """The briefing card, with each item shown from its own record and tagged with who asked for it."""
    cases = {c["id"]: c for c in await data.cases()}
    plans = {p["id"]: p for p in await data.records("plans")}
    by = {"hearing": {h["id"]: h for h in await data.hearings()}, "meeting": {m["id"]: m for m in await data.records("meetings")}, "task": {t["id"]: t for t in await data.records("tasks")}, "followUp": {f["id"]: f for f in await data.records("follow-ups")}}
    case_ref = lambda r: _case_ref(r, cases)  # noqa: E731
    sections: list[dict[str, Any]] = []
    fixed = [{"type": "note", "note": f["title"], "by": CALENDAR} if f["type"] in ("note", "calendar") else _compact({**_present(f["type"], by[f["type"]][f["id"]], day, case_ref, cases, plans), "by": CALENDAR}) for f in brief["fixed"] if f["type"] in ("note", "calendar") or f["id"] in by.get(f["type"], {})]
    if fixed:
        sections.append({"kind": "fixed", "title": "Fixed", "items": fixed})
    for kind, name, title in (("followUp", "calls", "Calls to make"), ("task", "work", "Work to do")):
        items = []
        for b in plan["blocks"]:
            record = by[kind].get(b["id"]) if b["kind"] == kind else None
            if record is not None:
                items.append(_compact({**_present(kind, record, day, case_ref, cases, plans), "time": f"{clock(b['start'])}–{clock(b['start'] + b['duration'])}", "note": b.get("why") or None, "by": b["by"]}))
        if items:
            sections.append({"kind": name, "title": title, "items": items})
    attention = [{"type": "note", "note": m["title"], "by": INBOX} for m in brief["mail"]] + [{"type": "note", "note": n["text"], "by": n["by"]} for n in plan["notes"]]
    if attention:
        sections.append({"kind": "attention", "title": "Needs your attention", "items": attention})
    free = free_windows(_placed(brief, plan["blocks"]))
    return _compact({"kind": "briefing", "id": f"briefing:{day}", "date": day, "headline": plan["headline"], "summary": plan.get("summary") or None, "sections": sections, "free": [{"from": clock(s), "to": clock(e), "minutes": e - s} for s, e in free], "missing": brief["missing"] or None})

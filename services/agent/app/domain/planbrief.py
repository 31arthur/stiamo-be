"""The day plan from briefs. Pure: no network, no framework.

Each part of the team gives a brief about the day: Calendar what is fixed and what is free, Doer the work that is due or carried, Inbox the mail that needs time, People the calls that
were promised. A brief is a small, plain record that code builds from the records themselves, so it is always true to them; one that can't be read is an empty brief that says so
(`ok: false`), and the plan says what it could not see.

The briefs are merged, and ONE planning job turns them into blocks, checked by the same rules as ever (`check_blocks`). When no model is chosen, or the job's answer doesn't hold up
twice, the plan is made by code from the same briefs: the work in priority order, each in the first place it fits. A plan always comes out.
"""

from __future__ import annotations

import re
from typing import Any

from app.domain.aijobs import Checked, Job, Problem, one_of, short
from app.domain.dayplan import DAY_END, DAY_START, check_blocks, clock

#: Who said what, in the words people use for them.
CALENDAR, DOER, INBOX, PEOPLE = "Calendar", "Doer", "Inbox", "People"
SOURCES = (CALENDAR, DOER, INBOX, PEOPLE)
#: The buttons under a plan from briefs: one for each of the team that has something in it. A press asks that one about the day (button data `pl:<code>:<plan id>`).
SECTION_CODES = {"cal": CALENDAR, "doe": DOER, "inb": INBOX, "peo": PEOPLE}
SECTION_ICONS = {CALENDAR: "📅", DOER: "✅", INBOX: "✉️", PEOPLE: "👥"}
#: Who answers a section's button, and what it is asked ({day} is the plan's day).
SECTION_ASKS = {
    CALENDAR: ("calendar", "What is fixed on {day}, what is free, and does anything clash? Be brief."),
    DOER: ("doer", "What is due on {day} or has been put off, and which of it is not in the plan yet? Be brief."),
    INBOX: ("inbox", "Which mail needs me for {day}, and what does each want? Be brief."),
    PEOPLE: ("people", "Which calls did I promise for {day}, to whom, and what should I say? Be brief."),
}
PRIORITY = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
DEFAULT_MINUTES = {"task": 30, "followUp": 15}
#: A day plan places at most this many blocks, and a brief tells at most this much of each thing, so a long list can't fill the model's window.
MAX_BLOCKS = 14
MAX_WORK = 40
MAX_MAIL = 10
STEP = 15


def empty(source: str, why: str) -> dict[str, Any]:
    """A brief that could not be made: nothing in it, and why."""
    return {"source": source, "ok": False, "missing": why}


def work_item(kind: str, record: dict[str, Any], day: str, carried: int = 0, promised: bool = False) -> dict[str, Any]:
    """One thing to place, from its record. `kind` is task or followUp; `carried` how many times it has been put off."""
    due = record.get("dueDate") if kind == "task" else (record.get("due") or {}).get("date")
    minutes = int(record.get("estimate") or 0) if kind == "task" else int(record.get("duration") or 0)
    return {
        "kind": kind, "id": record["id"], "title": str(record.get("title") or "")[:120], "minutes": max(5, min(minutes or DEFAULT_MINUTES[kind], 480)),
        "priority": record.get("priority") or "normal", "due": due, "late": bool(due and due < day), "carried": max(0, carried),
        **({"contact": record["contact"]} if kind == "followUp" and record.get("contact") else {}), **({"promised": True} if promised else {}),
    }


def rank(work: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Most pressing first: what was promised for the day, then by priority, then what has waited longest, then what is due soonest."""
    return sorted(work, key=lambda w: (not w.get("promised"), PRIORITY.get(w.get("priority", "normal"), 2), -w.get("carried", 0), w.get("due") or "9999", w["title"]))


def merge(day: str, workspace: str, calendar: dict[str, Any], doer: dict[str, Any], inbox: dict[str, Any], people: dict[str, Any]) -> dict[str, Any]:
    """The four briefs as one: what the planning job is given, what the fallback plans from, and what the plan says it could not see."""
    work = rank([*doer.get("work", [])])[:MAX_WORK]
    promised = {(p["kind"], p["id"]) for p in people.get("promised", [])}
    for w in work:
        if (w["kind"], w["id"]) in promised:
            w["promised"] = True
    work = rank(work)
    return {
        "day": day, "workspace": workspace, "fixed": calendar.get("fixed", []), "free": calendar.get("free", []), "callWindows": calendar.get("callWindows", []),
        "work": work, "mail": inbox.get("mail", [])[:MAX_MAIL], "promised": people.get("promised", []),
        "missing": [{"source": b["source"], "why": b["missing"]} for b in (calendar, doer, inbox, people) if not b.get("ok", True)],
        # What checks a plan, and is not told to the model: the busy time and the stretches where only calls fit.
        "_busy": calendar.get("_busy", []), "_calls": calendar.get("_calls", []),
    }


def fits(block: dict[str, Any], placed: list[dict[str, Any]], brief: dict[str, Any]) -> bool:
    busy = [tuple(b) for b in brief.get("_busy", [])]
    calls = [tuple(b) for b in brief.get("_calls", [])]
    return not check_blocks([*placed, block], busy, calls)


def fallback_plan(brief: dict[str, Any]) -> dict[str, Any]:
    """The plan by code: the work in order, each in the first quarter hour where it fits (a call may go where only calls fit). What is left over is said, not dropped."""
    placed: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    for w in brief.get("work", []):
        if len(placed) >= MAX_BLOCKS:
            left.append(w)
            continue
        spot = None
        for start in range(DAY_START, DAY_END - 4, STEP):
            candidate = {"kind": w["kind"], "id": w["id"], "title": w["title"], "start": start, "duration": w["minutes"]}
            if fits(candidate, placed, brief):
                spot = candidate
                break
        if spot is None:
            left.append(w)
            continue
        by = PEOPLE if w.get("promised") else DOER
        placed.append({**spot, "why": "promised for today" if w.get("promised") else "overdue" if w.get("late") else f"put off {w['carried']} times" if w.get("carried") else "", "by": by, **({"contact": w["contact"]} if w.get("contact") else {})})
    notes = [{"text": f"No room today for “{w['title']}”.", "by": DOER} for w in left[:5]]
    return {"headline": f"{len(placed)} placed" + (f", {len(left)} without room" if left else ""), "summary": "", "blocks": sorted(placed, key=lambda b: b["start"]), "notes": notes}


# --- the planning job -----------------------------------------------------------------------------------------------------------------------------

PLAN_SYSTEM = """You plan one person's day from briefs written by their team: Calendar (what is fixed and what is free), Doer (the work to place), Inbox (mail that needs time), People (calls promised). You place the work in the free time.

Rules:
1. Place only items from the work list, by their kind and id. A block has kind (task or followUp), id, start (minutes after midnight: 9:30 is 570), duration (minutes, the item's own unless there is a reason), why (a few words), by (who asked for it: Doer, People or Inbox).
2. Blocks stay inside the free windows. Never overlap each other or the fixed items. During a stretch listed under callWindows only calls (followUp) fit, not tasks.
3. Promised calls go first at the time they were promised, if free. Then urgent and high, then what has been put off longest. Leave a few minutes between blocks. Do not place everything: if it does not fit, leave it out and say so in a note.
4. headline: one line about the day (at most 120 characters). summary: one or two sentences. notes: what you could not place, and anything from the mail the person should know, each with who said it.
5. Use only what the briefs say. Never add an item, a time or a person that isn't there.

Reply with one JSON object and nothing else: {"headline": "...", "summary": "...", "blocks": [{"kind": "task", "id": "...", "start": 570, "duration": 60, "why": "...", "by": "Doer"}], "notes": [{"text": "...", "by": "Inbox"}]}"""


def _window(a: int, b: int) -> str:
    return f"{clock(a)}–{clock(b)}"


def render(i: dict[str, Any]) -> str:
    work = "\n".join(f"- {w['kind']} {w['id']}: {w['title']} ({w['minutes']} min, {w['priority']}{', due ' + w['due'] if w.get('due') else ''}{', LATE' if w.get('late') else ''}{', put off ' + str(w['carried']) + ' times' if w.get('carried') else ''}{', PROMISED for today' if w.get('promised') else ''})" for w in i.get("work", [])) or "- (nothing)"
    fixed = "\n".join(f"- {f.get('time') or 'all day'} {f['title']}" for f in i.get("fixed", [])) or "- (nothing)"
    free = ", ".join(_window(a, b) for a, b in i.get("free", [])) or "(none)"
    calls = ", ".join(f"{_window(a, b)} during {n}" for a, b, n in i.get("callWindows", [])) or "(none)"
    mail = "\n".join(f"- {m['title']}" for m in i.get("mail", [])) or "- (nothing)"
    promised = "\n".join(f"- {p['title']}{' at ' + p['at'] if p.get('at') else ''}" for p in i.get("promised", [])) or "- (nothing)"
    missing = "\n".join(f"- {m['source']}: {m['why']}" for m in i.get("missing", [])) or "- (nothing)"
    return f"Day: {i['day']}\n\nCalendar. Fixed:\n{fixed}\nFree windows: {free}\nOnly calls fit: {calls}\n\nDoer. Work to place:\n{work}\n\nInbox. Mail that needs time:\n{mail}\n\nPeople. Calls promised:\n{promised}\n\nNot seen:\n{missing}"


def source_of(value: Any) -> str:
    """Which of the team said it, from a model's word for it; Doer when it isn't one of them."""
    return next((s for s in SOURCES if s.lower() == str(value or "").strip().lower()), DOER)


def _minutes(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or "").strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def check(out: dict[str, Any], i: dict[str, Any]) -> Checked:
    """Keeps the blocks that are real items placed where they fit; anything wrong about the schedule as a whole is a Problem the model hears and answers once more."""
    by_id = {(w["kind"], w["id"]): w for w in i.get("work", [])}
    raw = out.get("blocks")
    if not isinstance(raw, list):
        raise Problem("Give blocks as a list (it may be empty).")
    blocks: list[dict[str, Any]] = []
    dropped: list[str] = []
    seen: set[tuple[str, str]] = set()
    for b in raw[:MAX_BLOCKS * 2]:
        if not isinstance(b, dict):
            continue
        key = (one_of(b.get("kind"), ("task", "followup"), "task").replace("followup", "followUp"), str(b.get("id") or "").strip())
        item = by_id.get(key)
        if item is None or key in seen:
            dropped.append(f"{key[0]} {key[1]} is not an item to place")
            continue
        start = _minutes(b.get("start"))
        if start is None:
            raise Problem(f"“{item['title']}” needs a start in minutes after midnight (9:30 is 570).")
        length = _minutes(b.get("duration")) or item["minutes"]
        seen.add(key)
        blocks.append({"kind": key[0], "id": key[1], "title": item["title"], "start": start, "duration": length, "why": short(b.get("why"), 120) or "", "by": source_of(b.get("by")), **({"contact": item["contact"]} if item.get("contact") else {})})
    busy, calls = [tuple(x) for x in i.get("_busy", [])], [tuple(x) for x in i.get("_calls", [])]
    problems = check_blocks(blocks, busy, calls)
    if problems:
        raise Problem(" ".join(problems[:4]))
    if i.get("work") and i.get("free") and not blocks:
        raise Problem("Nothing was placed although there is work and free time. Place what fits.")
    notes = [{"text": t, "by": source_of(n.get("by"))} for n in (out.get("notes") if isinstance(out.get("notes"), list) else []) if isinstance(n, dict) and (t := short(n.get("text"), 200))][:6]
    headline = short(out.get("headline"), 160) or f"{len(blocks)} placed"
    return Checked({"headline": headline, "summary": short(out.get("summary"), 400) or "", "blocks": sorted(blocks, key=lambda b: b["start"]), "notes": notes}, dropped)


PLAN_DAY = Job(
    name="plan_day", version="1", purpose="Plans one day from the team's briefs: places the work in the free time.",
    system=PLAN_SYSTEM,
    examples=((
        {"day": "2026-12-08", "workspace": "sb", "fixed": [{"time": "11:00–12:00", "title": "Hearing: Alur v NHAI"}], "free": [[540, 660], [720, 1020]], "callWindows": [],
         "work": [{"kind": "task", "id": "t1", "title": "Draft the rejoinder", "minutes": 90, "priority": "high", "due": "2026-12-08", "late": False, "carried": 0},
                  {"kind": "followUp", "id": "f1", "title": "Call Ramesh", "minutes": 15, "priority": "normal", "due": "2026-12-08", "late": False, "carried": 0, "promised": True}],
         "mail": [{"title": "The bank wants the 2023 ITR"}], "promised": [{"kind": "followUp", "id": "f1", "title": "Call Ramesh", "at": "09:30"}], "missing": [],
         "_busy": [[660, 720, "Hearing"]], "_calls": []},
        {"headline": "A hearing at 11:00; the rejoinder fits after lunch.", "summary": "Ramesh is promised for 09:30.",
         "blocks": [{"kind": "followUp", "id": "f1", "start": 570, "duration": 15, "why": "promised for 09:30", "by": "People"}, {"kind": "task", "id": "t1", "start": 780, "duration": 90, "why": "due today, high priority", "by": "Doer"}],
         "notes": [{"text": "The bank wants the 2023 ITR: worth a reply today.", "by": "Inbox"}]},
    ),),
    render=render, check=check, fallback=fallback_plan,
)


def plan_sources(card: dict[str, Any] | None) -> list[str]:
    """Which of the team a plan's card has something from (the team's order): the sections its message can offer buttons for. Empty for a plan the older planner made."""
    seen = {it.get("by") for s in (card or {}).get("sections", []) for it in s.get("items", [])}
    return [s for s in SOURCES if s in seen]

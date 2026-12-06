"""The daily rituals, in numbers: how much a day can hold, and when something has been carried too long. Pure: no network, no framework.

Start the day by choosing what must happen; close it by seeing what did. A day can hold only so much, so what is planned is set against what is free. And a thing
that keeps being pushed to another day must be decided: done, dropped or handed to someone, not carried a fourth time.
"""

from __future__ import annotations

from typing import Any

from app.domain.actionitems import ActionItem
from app.domain.actionitems import busy_for as busy_on
from app.domain.dayplan import free_windows

#: Carried this many times (pushed to another day, or days overdue), it has to be done, dropped or handed over.
CARRY_LIMIT = 3
#: The most that can be the day's must-dos.
MUST_DO = 3
#: What something takes when nobody said, in minutes, by kind.
ESTIMATE = {"task": 30, "call": 15, "message": 5, "mail": 10, "step": 20, "deadline": 30}
#: What counts as work to do, as opposed to something to be at (a meeting, a hearing, an event are busy time already).
WORK = tuple(ESTIMATE)


def carried(moves: int, days_late: int) -> int:
    """How many times something has been put off: each time it was pushed to another day, and each day it has been overdue."""
    return max(0, moves) + max(0, days_late)


def must_decide(count: int) -> bool:
    return count >= CARRY_LIMIT


def planned_minutes(items: list[ActionItem], today: str) -> int:
    """What is left to do, in minutes: open work due today or before, that has no time of its own today (a timed one is already busy time)."""
    total = 0
    for i in items:
        if i.status != "open" or i.kind not in WORK or i.fixed:
            continue
        there = i.day or i.due
        if not there or there > today or (i.day == today and i.start is not None):
            continue
        total += i.duration or ESTIMATE[i.kind]
    return total


def free_minutes(windows: list[tuple[int, int]], after: int) -> int:
    """What is free of the day from `after` (minutes after midnight) on."""
    return sum(max(0, b - max(a, after)) for a, b in windows)


def capacity(planned: int, free: int) -> dict[str, Any]:
    """Planned against free, and what to say about it: a day that is more than full cannot be kept, so something has to move."""
    return {"plannedMinutes": planned, "freeMinutes": free, "overBy": max(0, planned - free), "state": "over" if planned > free else ("tight" if free and planned > free * 0.8 else "ok")}


def day_load(items: list[ActionItem], records: dict[str, list[dict[str, Any]]], calendar: list[dict[str, Any]], today: str, after: int = 0) -> dict[str, Any]:
    """What a day can hold, from the records themselves: the work left against the free time left (from `after`, in minutes after midnight)."""
    windows = free_windows(busy_on(today, records.get("hearings", []), records.get("meetings", []), records.get("tasks", []), records.get("follow-ups", []), calendar, set()))
    return capacity(planned_minutes(items, today), free_minutes(windows, after))


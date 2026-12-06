"""The day kept: start it by choosing what must happen, close it by seeing how it went, and look back over the week.

Nothing here changes an item. It reads them (through ActionService), keeps one small record per day, and counts what the history says happened.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from stiamo_common.errors import ValidationFailed

from app.application.actions import ActionService, Loaded, _iso
from app.application.services import Who
from app.domain.rituals import CARRY_LIMIT, MUST_DO, WORK, carried


class RitualService:
    def __init__(self, actions: ActionService) -> None:
        self._actions = actions
        self._repo = actions._repo  # noqa: SLF001

    def _state_of(self, loaded: Loaded, ref: str) -> dict[str, Any]:
        it = loaded.get(ref)
        status = "done" if it is None else {"open": "open", "snoozed": "open", "done": "done", "cancelled": "dropped"}.get(it.status, "open")
        return {"ref": ref, "title": it.title if it else "(gone)", "workspace": it.workspace if it else "personal", "state": status}

    async def state(self, who: Who, token: str) -> dict[str, Any]:
        loaded = await self._actions.load(who, token)
        today = self._actions.today()
        row = await self._repo.ritual(who.user_id, today)
        return self._view(loaded, today, row)

    def _view(self, loaded: Loaded, today: str, row: dict[str, Any] | None) -> dict[str, Any]:
        row = row or {}
        return {
            "day": today,
            "startedAt": _iso(row["startedAt"]) if row.get("startedAt") else None,
            "closedAt": _iso(row["closedAt"]) if row.get("closedAt") else None,
            "mustDo": [self._state_of(loaded, r) for r in row.get("mustDo") or []],
            "summary": row.get("summary") or None,
            "capacity": self._actions.capacity(loaded, today),
            "limits": {"mustDo": MUST_DO, "carry": CARRY_LIMIT},
        }

    async def start(self, who: Who, token: str, must_do: list[str]) -> dict[str, Any]:
        """Opens the day with up to three things that must happen. Starting again changes the choice and keeps the first time."""
        loaded = await self._actions.load(who, token)
        today = self._actions.today()
        refs = list(dict.fromkeys(must_do))
        if len(refs) > MUST_DO:
            raise ValidationFailed(f"A day has at most {MUST_DO} must-dos. Choose the ones that really have to happen.")
        for r in refs:
            it = loaded.get(r)
            if it is None or it.status not in ("open", "snoozed"):
                raise ValidationFailed("One of those isn't open any more.")
        row = await self._repo.ritual(who.user_id, today) or {"day": today}
        row.update({"startedAt": row.get("startedAt") or self._actions._now(), "closedAt": None, "mustDo": refs})  # noqa: SLF001
        await self._repo.save_ritual(who.user_id, row)
        return self._view(loaded, today, row)

    async def close(self, who: Who, token: str) -> dict[str, Any]:
        """Closes the day and says how it went: what was finished, what of the must-dos was, and what is left to carry."""
        loaded = await self._actions.load(who, token)
        today = self._actions.today()
        row = await self._repo.ritual(who.user_id, today) or {"day": today}
        zone = ZoneInfo(self._actions.zone)
        now = self._actions._now()  # noqa: SLF001
        midnight = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
        done = len(await self._repo.events_since(who.user_id, midnight, ("completed",)))
        must = [self._state_of(loaded, r) for r in row.get("mustDo") or []]
        left = [i for i in loaded.items if i.status in ("open", "snoozed") and i.kind in WORK and not i.fixed and (i.day or i.due) and (i.day or i.due) <= today]  # type: ignore[operator]
        row.update({"closedAt": now, "startedAt": row.get("startedAt"), "mustDo": row.get("mustDo") or [], "summary": {"done": done, "mustDone": sum(1 for m in must if m["state"] == "done"), "mustTotal": len(must), "carried": len(left)}})
        await self._repo.save_ritual(who.user_id, row)
        return self._view(loaded, today, row)

    async def review(self, who: Who, token: str, days: int = 7) -> dict[str, Any]:
        """The week: how many days were started and closed, what was finished, dropped and pushed, and what is stuck (carried too many times)."""
        days = max(1, min(days, 31))
        loaded = await self._actions.load(who, token)
        today = self._actions.today()
        zone = ZoneInfo(self._actions.zone)
        first = (datetime.fromisoformat(today) - timedelta(days=days - 1)).date()
        since = datetime.combine(first, datetime.min.time(), tzinfo=zone)
        events = await self._repo.events_since(who.user_id, since, ("completed", "cancelled", "moved", "snoozed"))
        totals = {"done": 0, "dropped": 0, "moved": 0, "snoozed": 0}
        per_day: dict[str, int] = defaultdict(int)
        for e in events:
            key = {"completed": "done", "cancelled": "dropped", "moved": "moved", "snoozed": "snoozed"}[e["event"]]
            totals[key] += 1
            if key == "done" and e["at"]:
                per_day[datetime.fromisoformat(e["at"].replace("Z", "+00:00")).astimezone(zone).date().isoformat()] += 1
        rituals = {r["day"]: r for r in await self._repo.rituals_since(who.user_id, first.isoformat())}
        grid = []
        for n in range(days):
            d = (first + timedelta(days=n)).isoformat()
            r = rituals.get(d) or {}
            grid.append({"day": d, "started": bool(r.get("startedAt")), "closed": bool(r.get("closedAt")), "done": per_day.get(d, 0), "mustDone": (r.get("summary") or {}).get("mustDone"), "mustTotal": (r.get("summary") or {}).get("mustTotal")})
        moves = await self._actions.carry_counts(who)
        stuck = []
        for i in loaded.items:
            if i.status not in ("open", "snoozed") or i.kind not in WORK or i.fixed:
                continue
            late = i.view(today, self._actions.zone, self._actions.home).get("daysLate", 0)
            c = carried(moves.get(i.ref, 0), late)
            if c >= CARRY_LIMIT:
                stuck.append({"ref": i.ref, "title": i.title, "workspace": i.workspace, "kind": i.kind, "carried": c})
        stuck.sort(key=lambda s: -s["carried"])
        return {"days": days, "grid": grid, "totals": totals, "started": sum(1 for g in grid if g["started"]), "closed": sum(1 for g in grid if g["closed"]), "stuck": stuck[:30], "stuckTotal": len(stuck)}

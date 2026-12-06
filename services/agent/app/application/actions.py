"""Action items: one place that reads everything the owner has to do as items, changes any of it, and remembers every change.

Reading: tasks, calls and messages, meetings and hearings come from the practice service, events from Google, and what Chittu keeps himself (an email that needs
the owner) from the action_items table. Changing: every change, however small, is a *change set* of one or more operations that records what each record was and
what it becomes; applying one writes the records and the history, and undoing one puts the old values back. Nothing is ever changed without a history row.

Small changes the owner asks for (done, move this, snooze) are applied at once and can be undone; a bulk move is previewed first and applied only on a yes.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from stiamo_common.errors import Conflict, NotFound, ValidationFailed

from app.application.services import Who
from app.domain.actionitems import ActionItem, label_day, patch_for, pick, plan_move, resolve_day
from app.domain.actionitems import busy_for as busy_on
from app.domain.actionitems import from_event, from_follow_up, from_hearing, from_meeting, from_native, from_task
from app.domain.dayplan import clock, free_windows
from app.domain.zones import convert
from app.domain.llm import AiError
from app.domain.rituals import WORK, carried, day_load, must_decide
from app.infrastructure.db.actions import SqlActionRepository

STALE = timedelta(days=1)
ZONE = "Asia/Kolkata"
WRITABLE = ("tasks", "follow-ups", "meetings")
OUTCOMES = {"complete": "done", "cancel": "cancelled", "reopen": "open"}


@dataclass
class Loaded:
    items: list[ActionItem] = field(default_factory=list)
    records: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    calendar: list[dict[str, Any]] = field(default_factory=list)

    def get(self, ref: str) -> ActionItem | None:
        return next((i for i in self.items if i.ref == ref), None)


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class ActionService:
    def __init__(self, repo: SqlActionRepository, data_factory: Callable[[str], Any], now: Callable[[], datetime] = lambda: datetime.now(UTC), zones: Callable[[Who], Awaitable[tuple[str, str]]] | None = None) -> None:
        self._repo, self._data, self._now, self._zones = repo, data_factory, now, zones
        #: The clock the owner is on now, and the one their records are kept on (India's). Read from their settings by sync_zone.
        self.zone, self.home = ZONE, ZONE
        #: Called with (who, ref) when a new item is created, so the list in force can take it in (set by the app).
        self.on_created: Callable[..., Awaitable[Any]] | None = None

    async def sync_zone(self, who: Who) -> None:
        """Reads where the owner is now, so "today", "tomorrow" and the times they say are on their clock."""
        if self._zones is not None:
            self.zone, self.home = await self._zones(who)

    def today(self) -> str:
        return self._now().astimezone(ZoneInfo(self.zone)).date().isoformat()

    # --- reading ---------------------------------------------------------------------------------------------------------------------------

    async def load(self, who: Who, token: str, ahead: int = 60) -> Loaded:
        await self.sync_zone(who)
        data = self._data(token)
        today = self.today()
        try:
            tasks, follow_ups, meetings = await data.records("tasks"), await data.records("follow-ups"), await data.records("meetings")
            hearings, cases = await data.hearings(), await data.cases()
        except AiError as exc:
            raise ValidationFailed(str(exc)) from exc
        try:
            calendar = await data.calendar_events(today, (date.fromisoformat(today) + timedelta(days=ahead)).isoformat())
        except Exception:  # noqa: BLE001  Google being away is no reason to lose the rest
            calendar = []
        refs = {c["id"]: c.get("reference") for c in cases}

        def case_of(r: dict[str, Any]) -> str | None:
            rel = r.get("related") or r.get("subject") or {}
            return refs.get(r.get("caseId") or (rel.get("id") if rel.get("kind") == "case" else None))

        items = [from_task(r, case_of(r)) for r in tasks] + [from_follow_up(r, case_of(r)) for r in follow_ups] + [from_meeting(r, case_of(r)) for r in meetings] + [from_hearing(r, refs.get(r.get("caseId"))) for r in hearings]
        items += self._events(calendar)
        items += [from_native(r) for r in await self._repo.items(who.user_id, ["open", "snoozed"])]
        return Loaded(items, {"tasks": tasks, "follow-ups": follow_ups, "meetings": meetings, "hearings": hearings}, calendar)

    @staticmethod
    def _events(calendar: list[dict[str, Any]]) -> list[ActionItem]:
        """The events to attend: those with a time. A holiday or a birthday that fills a whole day is not something to act on, and one event that
        sits in two calendars (or is fetched twice) is one thing, not two."""
        seen: set[tuple[Any, ...]] = set()
        out = []
        for e in calendar:
            if e.get("allDay") or e.get("startMinute") is None:
                continue
            key = (str(e.get("title") or "").strip().lower(), e.get("date"), e.get("startMinute"))
            if key in seen:
                continue
            seen.add(key)
            out.append(from_event(e))
        return out

    async def carry_counts(self, who: Who) -> dict[str, int]:
        """How many times each item was pushed to another day lately (what was put back by an undo does not count)."""
        events = await self._repo.carry_events(who.user_id, self._now() - timedelta(days=90))
        undone = {c for _, e, c in events if e == "undone" and c}
        counts: dict[str, int] = {}
        for ref, e, cs in events:
            if e in ("moved", "snoozed") and cs not in undone:
                counts[ref] = counts.get(ref, 0) + 1
        return counts

    def capacity(self, loaded: Loaded, today: str) -> dict[str, Any]:
        """What is left to do today against what is left of the day."""
        local = self._now().astimezone(ZoneInfo(self.zone))
        after = local.hour * 60 + local.minute if today == local.date().isoformat() else 0
        return day_load(loaded.items, loaded.records, loaded.calendar, today, after)

    async def put_off_counts(self, who: Who, items: list[ActionItem], today: str) -> dict[str, int]:
        """How often each of these items has been put off (pushed to another day, plus days overdue), for the work that is not fixed. Only those put off at all appear."""
        moves = await self.carry_counts(who)
        out: dict[str, int] = {}
        for i in items:
            if i.kind in WORK and not i.fixed and i.status in ("open", "snoozed"):
                n = carried(moves.get(i.ref, 0), i.view(today, self.zone, self.home).get("daysLate", 0))
                if n:
                    out[i.ref] = n
        return out

    async def hand_over(self, who: Who, token: str, ref: str, to: str) -> dict[str, Any]:
        """Gives something to someone else: it is cancelled here (undoable) and a message to check on it is kept for three days on."""
        name = " ".join(to.split())[:60]
        if not name:
            raise ValidationFailed("Say who it is handed to.")
        it = (await self.load(who, token)).get(ref)
        if it is None:
            raise NotFound("I can't find that item.")
        out = await self.command(who, token, ref, "cancel", actor="owner", reason=f"handed over to {name}")
        check = (date.fromisoformat(self.today()) + timedelta(days=3)).isoformat()
        row = await self.create(who, kind="message", title=f"Check that {name} did: {it.title}"[:300], due=check, workspace=it.workspace, source="handover", actor="owner", reason=f"handed over to {name}")
        return {**out, "did": f"Handed over to {name}: {it.title}", "followUp": f"message:{row['id']}"}

    async def close_many(self, who: Who, token: str, refs: list[str], action: str) -> dict[str, Any]:
        """Finishes or cancels many items in one change that is undone as a whole."""
        preview = await self.preview_close(who, token, action=action, refs=refs[:200], actor="owner", why="from the app")
        if not preview["changesetId"]:
            return {"done": 0, "changesetId": None, "staying": preview["staying"]}
        out = await self.apply_changeset(who, token, preview["changesetId"], actor="owner")
        return {"done": out["applied"], "changesetId": preview["changesetId"], "staying": preview["staying"]}

    def free_on(self, loaded: Loaded, day: str) -> list[str]:
        """What is free of a day, inside the day Chittu keeps, as "09:15–11:00" (hearings, meetings, events and timed items are taken)."""
        r = loaded.records
        return [f"{clock(a)}–{clock(b)}" for a, b in free_windows(busy_on(day, r["hearings"], r["meetings"], r["tasks"], r["follow-ups"], loaded.calendar, set()))]

    async def find(self, who: Who, token: str, *, day: str | None = None, until: str | None = None, kinds: list[str] | None = None, workspace: str | None = None, priority_below: str | None = None, include_overdue: bool = False, with_free: bool = False) -> Any:
        """The open items asked for. With `with_free` (one day), also what is free of that day: returns (items, free windows)."""
        loaded = await self.load(who, token)
        found = pick(loaded.items, day=day, until=until, kinds=kinds, workspace=workspace, priority_below=priority_below)
        if include_overdue and day:
            seen = {i.ref for i in found}
            found += [i for i in pick(loaded.items, kinds=kinds, workspace=workspace, priority_below=priority_below) if i.ref not in seen and (i.due or i.day) and (i.due or i.day) < day]  # type: ignore[operator]
        return (found, self.free_on(loaded, day or self.today())) if with_free else found

    # --- history ---------------------------------------------------------------------------------------------------------------------------

    async def _log(self, who: Who, ref: str, event: str, actor: str, title: str, before: Any, after: Any, reason: str = "", changeset_id: str | None = None, run_id: str | None = None) -> None:
        await self._repo.add_event(who.user_id, str(uuid.uuid4()), ref, event, actor, title, before, after, reason, changeset_id, run_id, self._now())

    async def note(self, who: Who, ref: str, event: str, actor: str, title: str, reason: str = "") -> None:
        """Writes a line of history for something that changed nothing in the record (an item was shown, noted or skipped)."""
        await self._log(who, ref, event, actor, title, None, None, reason)

    async def history(self, who: Who, ref: str | None = None, limit: int = 30, hours: int | None = None) -> list[dict[str, Any]]:
        since = self._now() - timedelta(hours=hours) if hours else None
        return await self._repo.history(who.user_id, ref, max(1, min(limit, 200)), since)

    # --- change sets -----------------------------------------------------------------------------------------------------------------------

    async def preview_move(self, who: Who, token: str, *, to: str, day: str | None = None, until: str | None = None, kinds: list[str] | None = None, workspace: str | None = None, priority_below: str | None = None,
                           refs: list[str] | None = None, include_overdue: bool = False, include_fixed: bool = False, actor: str = "chittu", channel_id: str | None = None, why: str = "") -> dict[str, Any]:
        """Works out a move and keeps it as a pending change set: nothing is changed until it is applied. `to` is a day in words; it is resolved here, in code."""
        await self.sync_zone(who)
        today = self.today()
        target = resolve_day(to, today)
        if target is None:
            raise ValidationFailed(f"I can't tell which day “{to}” is. Give a date like 2026-11-25, or a day like tomorrow or next Monday.")
        if target < today:
            raise ValidationFailed(f"{target} is in the past. Which day should it go to?")
        source = resolve_day(day, today) if day else None
        last = resolve_day(until, today) if until else None
        if day and source is None:
            raise ValidationFailed(f"I can't tell which day “{day}” is.")
        loaded = await self.load(who, token)
        chosen = pick(loaded.items, day=source, until=last, kinds=kinds, workspace=workspace, priority_below=priority_below, refs=refs)
        if include_overdue and source:
            have = {i.ref for i in chosen}
            chosen += [i for i in pick(loaded.items, kinds=kinds, workspace=workspace, priority_below=priority_below) if i.ref not in have and (i.due or i.day) and (i.due or i.day) < source]  # type: ignore[operator]
        r = loaded.records
        put_off = await self.put_off_counts(who, chosen, today)
        stuck = [i for i in chosen if must_decide(put_off.get(i.ref, 0))]  # put off often enough: not moved again, whoever asks
        chosen = [i for i in chosen if i not in stuck]
        busy = busy_on(target, r["hearings"], r["meetings"], r["tasks"], r["follow-ups"], loaded.calendar, {i.ref for i in chosen})
        plan = plan_move(chosen, target, busy, include_fixed=include_fixed)
        plan.stays.extend((i.ref, i.title, f"put off {put_off[i.ref]} times: do it, drop it or hand it over") for i in stuck)
        ops = []
        for m in plan.moves:
            it = loaded.get(m.ref)
            if it is None:
                continue
            patch = patch_for(it, m.to_day, m.to_start)
            table = it.table if it.table in (*WRITABLE, "native") else None
            if not patch or table is None:
                plan.stays.append((m.ref, m.title, "this kind of item can't be changed from here yet"))
                continue
            ops.append({"ref": m.ref, "table": table, "id": m.ref.split(":", 1)[1], "title": m.title, "before": {k: it.record.get(k) for k in patch}, "after": patch, "from": m.view()["from"], "to": m.view()["to"]})
        plan.moves = [m for m in plan.moves if any(o["ref"] == m.ref for o in ops)]
        what = f"{len(ops)} item{'s' if len(ops) != 1 else ''} to {label_day(target)}"
        warnings = []
        urgent = [loaded.get(m.ref).title for m in plan.moves if loaded.get(m.ref) and loaded.get(m.ref).priority == "urgent"]  # type: ignore[union-attr]
        due_moves = [loaded.get(m.ref).title for m in plan.moves if loaded.get(m.ref) and loaded.get(m.ref).priority != "urgent" and loaded.get(m.ref).due and loaded.get(m.ref).due < target]  # type: ignore[union-attr,operator]
        if urgent:
            warnings.append(f"Urgent: {'; '.join(f'“{t}”' for t in urgent[:5])}.")
        if date.fromisoformat(target).weekday() >= 5:
            warnings.append(f"{label_day(target)} is a {date.fromisoformat(target).strftime('%A')}.")
        if due_moves:
            warnings.append(f"{len(due_moves)} item{'s' if len(due_moves) != 1 else ''} had a due date before {label_day(target)}; their due dates move to {label_day(target)} too.")
        # what the filter left where it was, so "the urgent one stays" is said by the tool and not inferred
        left = [i for i in pick(loaded.items, day=source, until=last, workspace=workspace, refs=refs) if i.ref not in {m.ref for m in plan.moves} and i.ref not in {r for r, _, _ in plan.stays} and i.ref not in {r for r, _ in plan.overflow}]
        not_included = [{"ref": i.ref, "title": i.title, "why": f"{i.priority} priority is not below the line you gave" if priority_below else "not selected"} for i in left[:10]]
        cs = {"id": str(uuid.uuid4()), "title": f"Move {what}", "status": "pending", "ops": ops, "summary": {**plan.view(), "why": why}, "actor": actor, "channelId": channel_id, "createdAt": self._now()}
        if ops:
            await self._repo.add_changeset(who.user_id, cs)
        return {"changesetId": cs["id"] if ops else None, "title": cs["title"], "willMove": len(ops), **plan.view(), "warnings": warnings, "notIncluded": not_included, "free_on_target": self.free_on(loaded, target)}

    async def preview_close(self, who: Who, token: str, *, action: str, day: str | None = None, until: str | None = None, kinds: list[str] | None = None, workspace: str | None = None, priority_below: str | None = None,
                            refs: list[str] | None = None, include_overdue: bool = False, actor: str = "chittu", why: str = "") -> dict[str, Any]:
        """Previews marking many items done, or cancelling them. A pending change like a move: nothing is changed until it is applied, and it can be undone.
        Fixed items (hearings, meetings, events) are left alone: they are not the owner's to cancel from here."""
        if action not in ("complete", "cancel"):
            raise ValidationFailed("The action is complete or cancel.")
        await self.sync_zone(who)
        today = self.today()
        source = resolve_day(day, today) if day else None
        last = resolve_day(until, today) if until else None
        if day and source is None:
            raise ValidationFailed(f"I can't tell which day “{day}” is.")
        loaded = await self.load(who, token)
        chosen = pick(loaded.items, day=source, until=last, kinds=kinds, workspace=workspace, priority_below=priority_below, refs=refs)
        if include_overdue and source:
            have = {i.ref for i in chosen}
            chosen += [i for i in pick(loaded.items, kinds=kinds, workspace=workspace, priority_below=priority_below) if i.ref not in have and (i.due or i.day) and (i.due or i.day) < source]  # type: ignore[operator]
        ops, stays = [], []
        for it in chosen:
            if it.table not in (*WRITABLE, "native") or it.fixed or it.kind in ("hearing", "event", "meeting"):
                stays.append({"ref": it.ref, "title": it.title, "why": "a hearing, a meeting or an event is not cancelled or finished from here"})
                continue
            status = "done" if action == "complete" else "cancelled"
            patch: dict[str, Any] = {"status": status} if it.table == "native" else {"outcome": {**(it.record.get("outcome") or {}), "status": status, "recordedAt": _iso(self._now())}}
            ops.append({"ref": it.ref, "table": it.table, "id": it.ref.split(":", 1)[1], "title": it.title, "before": {k: it.record.get(k) for k in patch}, "after": patch, "from": it.when, "to": status, "event": "completed" if action == "complete" else "cancelled"})
        verb = "Finish" if action == "complete" else "Cancel"
        cs = {"id": str(uuid.uuid4()), "title": f"{verb} {len(ops)} item{'s' if len(ops) != 1 else ''}", "status": "pending", "ops": ops, "summary": {"why": why}, "actor": actor, "channelId": None, "createdAt": self._now()}
        if ops:
            await self._repo.add_changeset(who.user_id, cs)
        return {"changesetId": cs["id"] if ops else None, "title": cs["title"], "willChange": len(ops), "items": [{"ref": o["ref"], "title": o["title"]} for o in ops], "staying": stays, "warnings": [f"“{i.title}” is urgent." for i in chosen if i.priority == "urgent" and i.ref in {o["ref"] for o in ops}]}

    async def schedule_changeset(self, who: Who, token: str, day: str, blocks: list[dict[str, Any]], *, actor: str = "chittu", why: str = "") -> dict[str, Any]:
        """A plan for a day (blocks of {kind: task|followUp, id, start, duration}) as a pending change set: applying it puts a time on each task and call. The blocks
        the owner kept after looking at them one by one are what arrive here. Nothing is changed until it is applied; it can be undone."""
        loaded = await self.load(who, token)
        ops = []
        for b in blocks:
            ref = f"{b['kind']}:{b['id']}"
            it = loaded.get(ref)
            if it is None or it.status != "open" or it.table not in ("tasks", "follow-ups"):
                continue
            if it.table == "tasks":
                patch = {"slot": {"date": day, "start": int(b["start"]), "duration": int(b.get("duration") or it.duration or 30)}}
            else:
                patch = {"due": {"date": day, "time": int(b["start"])}, "duration": int(b.get("duration") or it.duration or 15)}
            ops.append({"ref": ref, "table": it.table, "id": b["id"], "title": it.title, "before": {k: it.record.get(k) for k in patch}, "after": patch, "from": it.when, "to": f"{label_day(day)} {clock(int(b['start']))}", "event": "moved"})
        title = f"Book {len(ops)} block{'s' if len(ops) != 1 else ''} on {label_day(day)}"
        cs = {"id": str(uuid.uuid4()), "title": title, "status": "pending", "ops": ops, "summary": {"why": why or "the day's plan"}, "actor": actor, "channelId": None, "createdAt": self._now()}
        if ops:
            await self._repo.add_changeset(who.user_id, cs)
        return {"changesetId": cs["id"] if ops else None, "title": title, "count": len(ops)}

    def busy_around(self, loaded: Loaded, day: str, skip: set[str]) -> list[tuple[int, int, str]]:
        """What is already fixed on a day (hearings, meetings, events, items with a time) apart from the items named in `skip`."""
        r = loaded.records
        return busy_on(day, r["hearings"], r["meetings"], r["tasks"], r["follow-ups"], loaded.calendar, skip)

    async def apply_changeset(self, who: Who, token: str, changeset_id: str, *, actor: str = "owner") -> dict[str, Any]:
        cs = await self._repo.changeset(who.user_id, changeset_id)
        if cs is None:
            raise NotFound("No such change.")
        if cs["status"] == "applied":
            return {"changesetId": changeset_id, "applied": len(cs["ops"]), "again": True}
        if cs["status"] != "pending":
            raise Conflict("That change was dropped or undone, so it can't be applied. Ask for it again.")
        if self._now() - cs["createdAt"] > STALE:
            raise Conflict("That was previewed more than a day ago, and things may have changed. Ask for it again.")
        data = self._data(token)
        done, gone = 0, []
        try:
            for op in cs["ops"]:
                if not await self._write(who, data, op, op["after"], op.get("event") or "moved", cs, actor):
                    gone.append(op["title"])
                    continue
                done += 1
            if any(op["table"] in ("tasks", "follow-ups") for op in cs["ops"]):
                await data.calendar_sync()
        except AiError as exc:
            raise ValidationFailed(str(exc)) from exc
        cs["status"], cs["decidedAt"] = "applied", self._now()
        await self._repo.save_changeset(cs)
        return {"changesetId": changeset_id, "applied": done, "gone": gone}

    async def undo_changeset(self, who: Who, token: str, changeset_id: str | None = None, *, actor: str = "owner") -> dict[str, Any]:
        cs = await (self._repo.changeset(who.user_id, changeset_id) if changeset_id else self._repo.last_applied(who.user_id))
        if cs is None or cs["status"] != "applied":
            raise NotFound("There is nothing to undo.")
        data = self._data(token)
        done = 0
        try:
            for op in cs["ops"]:
                if await self._write(who, data, op, op["before"], "undone", cs, actor):
                    done += 1
            if any(op["table"] in ("tasks", "follow-ups") for op in cs["ops"]):
                await data.calendar_sync()
        except AiError as exc:
            raise ValidationFailed(str(exc)) from exc
        cs["status"], cs["decidedAt"] = "undone", self._now()
        await self._repo.save_changeset(cs)
        return {"changesetId": cs["id"], "undone": done, "title": cs["title"]}

    async def drop_changeset(self, who: Who, changeset_id: str) -> None:
        cs = await self._repo.changeset(who.user_id, changeset_id)
        if cs is None:
            raise NotFound("No such change.")
        if cs["status"] == "pending":
            cs["status"], cs["decidedAt"] = "dropped", self._now()
            await self._repo.save_changeset(cs)

    async def _write(self, who: Who, data: Any, op: dict[str, Any], patch: dict[str, Any], event: str, cs: dict[str, Any], actor: str) -> bool:
        """Writes one operation's fields to the record and the history. False when the record has been deleted since."""
        if op["table"] == "native":
            row = await self._repo.item(who.user_id, op["id"])
            if row is None:
                return False
            row = {**row, **{k: v for k, v in patch.items() if k in row or k in ("day", "start", "status", "due", "duration", "priority")}}
            await self._repo.save_item(who.user_id, row, self._now())
        else:
            current = next((r for r in await data.records(op["table"]) if r.get("id") == op["id"]), None)
            if current is None:
                return False
            record = {**current, **{k: v for k, v in patch.items() if v is not None}}
            for k, v in patch.items():
                if v is None:
                    record.pop(k, None)
            await data.save_record(op["table"], record)
        await self._log(who, op["ref"], event, actor, op.get("title", ""), op["before"] if event != "undone" else op["after"], patch, cs["summary"].get("why") or "", cs["id"])
        return True

    # --- small changes, applied at once and undoable ------------------------------------------------------------------------------------

    async def command(self, who: Who, token: str, ref: str, action: str, *, to: str | None = None, start: int | None = None, actor: str = "chittu", reason: str = "", note: str | None = None, include_fixed: bool = False, tz: str | None = None, force: bool = False) -> dict[str, Any]:
        """complete, cancel, reopen, move (to a day, optionally a time) or snooze (to a day) one item. Applied now; the response says how to undo."""
        loaded = await self.load(who, token)
        it = loaded.get(ref)
        if it is None:
            raise NotFound(f"I can't find an item called {ref}. Look it up first with find_items.")
        await self.sync_zone(who)
        if it.table not in (*WRITABLE, "native"):
            what = "an event in a calendar that is not Stiamo's" if it.source == "google" else "a hearing"
            raise ValidationFailed(f"“{it.title}” is {what}; it can't be changed from here." + (" Its outcome is recorded on the case." if it.kind == "hearing" else ""))
        today = self.today()
        if action in OUTCOMES:
            outcome = {**(it.record.get("outcome") or {}), "status": OUTCOMES[action], "recordedAt": _iso(self._now()), **({"comment": note} if note else {})}
            patch: dict[str, Any] = {"status": OUTCOMES[action]} if it.table == "native" else {"outcome": outcome}
            before = {k: it.record.get(k) for k in patch}
            title = f"{'Done' if action == 'complete' else 'Cancelled' if action == 'cancel' else 'Reopened'}: {it.title}"
        elif action in ("move", "snooze"):
            n = (await self.put_off_counts(who, [it], today)).get(ref, 0)
            if not force and must_decide(n):  # put off often enough: it has to be decided, not carried again
                raise ValidationFailed(f"“{it.title}” has been put off {n} times. Do it, drop it or hand it over; it can't be put off again.")
            day = resolve_day(to or "", today)
            if day is None or day < today:
                raise ValidationFailed(f"I can't tell which day “{to}” is, or it is in the past. Give a date like 2026-11-25, or tomorrow, or next Monday.")
            if it.fixed and action == "move" and not include_fixed:
                raise ValidationFailed(f"“{it.title}” is fixed: it involves other people. If you really want it moved, say so, and I will move it and tell the others.")
            if start is not None:  # the time the owner said is on the clock they gave (or are on): stored on the home clock
                day, start = convert(day, start, tz or self.zone, self.home)
            patch = patch_for(it, day, start if start is not None else (it.start if action == "move" else None))
            if not patch:
                raise ValidationFailed(f"“{it.title}” can't be moved from here.")
            before = {k: it.record.get(k) for k in patch}
            new_start = (patch.get("slot") or {}).get("start") if "slot" in patch else (patch.get("due") or {}).get("time") if "due" in patch else patch.get("start")
            shown_day, shown_start = (convert(day, new_start, self.home, self.zone) if new_start is not None else (day, None))  # said on the clock the owner is on
            when = label_day(shown_day) + (f" {clock(shown_start)}" if shown_start is not None else "")
            title = f"{'Snoozed' if action == 'snooze' else 'Moved'} to {when}: {it.title}"
        else:
            raise ValidationFailed("The action is complete, cancel, reopen, move or snooze.")
        event = {"complete": "completed", "cancel": "cancelled", "reopen": "reopened", "snooze": "snoozed", "move": "moved"}[action]
        op = {"ref": ref, "table": it.table, "id": ref.split(":", 1)[1], "title": it.title, "before": before, "after": patch, "from": it.when, "to": title, "event": event}
        cs = {"id": str(uuid.uuid4()), "title": title, "status": "pending", "ops": [op], "summary": {"why": reason}, "actor": actor, "channelId": None, "createdAt": self._now()}
        await self._repo.add_changeset(who.user_id, cs)
        out = await self.apply_changeset(who, token, cs["id"], actor=actor)
        return {"ok": True, "item": it.title, "ref": ref, "did": title, "changesetId": cs["id"], "undo": "Say undo to put it back." if out.get("applied") else "", **({"note": "It was deleted meanwhile."} if out.get("gone") else {})}

    # --- items Chittu keeps himself ----------------------------------------------------------------------------------------------------------

    async def create(self, who: Who, *, kind: str, title: str, day: str | None = None, start: int | None = None, duration: int | None = None, due: str | None = None, priority: str = "normal",
                     workspace: str = "personal", source: str = "chittu", links: dict[str, Any] | None = None, notes: str | None = None, actor: str = "chittu", item_id: str | None = None, reason: str = "") -> dict[str, Any]:
        """A new native item (an email that needs the owner, a thing the owner told Chittu). An id given twice is the same item: nothing is doubled."""
        iid = item_id or str(uuid.uuid4())
        existing = await self._repo.item(who.user_id, iid)
        if existing is not None:
            return existing
        row = {"id": iid, "kind": kind, "title": title[:300], "workspace": workspace, "day": day, "start": start, "duration": duration, "due": due, "status": "open", "priority": priority, "source": source, "links": links or {}, "notes": notes}
        await self._repo.save_item(who.user_id, row, self._now())
        ref = f"{kind}:{iid}"
        await self._log(who, ref, "created", actor, title, None, {k: v for k, v in row.items() if v not in (None, {}, "")}, reason)
        if self.on_created is not None:
            try:  # the list in force takes it in; a failure here must never lose the item
                await self.on_created(who, ref)
            except Exception:  # noqa: BLE001
                pass
        return row

    async def record_mail(self, who: Who, *, agent_name: str, workflow_id: str, item_id: str, account: str, uid: int, folder: str, subject: str, sender: str, summary: str | None, priority: str, label: str, due: str | None, workspace: str) -> dict[str, Any]:
        """An email an agent judged to need the owner: kept as an action item, once, with where it is in the mailbox. now is high priority, digest normal."""
        iid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{who.user_id}|{workflow_id}|{item_id}"))
        return await self.create(
            who, kind="mail", title=f"{subject or '(no subject)'} · {sender}"[:300], due=due, priority="high" if (label == "now" or priority == "high") else "normal", workspace=workspace, source=agent_name,
            links={"mail": {"account": account, "uid": uid, "folder": folder, "agent": workflow_id, "item": item_id, "sender": sender, "subject": subject}, "label": label}, notes=summary, actor=agent_name, item_id=iid, reason=f"judged {label}",
        )

"""The evening plan: the daily planner is asked to plan tomorrow, what it proposes is kept until the owner approves it, and approving it books the time blocks."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from stiamo_common.errors import Conflict, NotFound, ValidationFailed

from app.application.availdata import AvailabilityData
from app.application.planbrief import attribution, briefs, card_of, plan_from
from app.application.ports import DataGateway, DayPlan, DayPlanRepository, SettingsRepository, UserSettings
from app.application.scope import PlannerData
from app.application.services import AgentService, Memo, Who
from app.domain.agents import WORKSPACES
from app.domain.dayplan import (
    busy_blocks,
    call_only_blocks,
    check_blocks,
    clock,
    day_label,
    hearings_on,
    is_open,
    meetings_on,
)
from app.domain.dial import phone_text
from app.domain.llm import AiError
from app.domain.planbrief import PLAN_DAY, SECTION_ASKS, SECTION_CODES, SECTION_ICONS, plan_sources
from app.domain.mailwatch import NAMES
from app.domain.phone import Style, render

log = logging.getLogger(__name__)

PLANNER = "daily-planner"
#: The day ends at ten in the evening, with a good night: that is when tomorrow gets planned.
DEFAULT_TIME = "22:00"
DEFAULT_ZONE = "Asia/Kolkata"
STATUSES = ("proposed", "applied", "dismissed")
#: The workspaces that plan their own day each evening, unless the person chose others. An empty choice is one plan across everything.
PLAN_WORKSPACES = ("personal", "sb", "fsa")


def planner_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    """What is set for the evening run, with the defaults filled in."""
    p = raw or {}
    chosen = p.get("workspaces")
    workspaces = [w for w in (chosen if isinstance(chosen, list) else PLAN_WORKSPACES) if w in WORKSPACES]
    return {"enabled": bool(p.get("enabled")), "time": p.get("time") or DEFAULT_TIME, "timezone": p.get("timezone") or DEFAULT_ZONE, "channels": p.get("channels", True) is not False, "workspaces": workspaces, "chittu": chittu_settings(p)}


def chittu_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    """When Chittu says good morning and good night, and whether he does. On unless switched off: the day opens at six and closes at ten."""
    c = (raw or {}).get("chittu") or {}
    after = c.get("remindAfter", 45)
    return {"enabled": c.get("enabled", True) is not False, "morning": c.get("morning") or "06:00", "night": c.get("night") or DEFAULT_TIME, "remindAfter": after if isinstance(after, int) and 0 <= after <= 240 else 45, "name": " ".join(str(c.get("name") or "").split())[:40], "fullName": " ".join(str(c.get("fullName") or "").split())[:80]}


def plan_buttons(plan_id: str, sources: tuple[str, ...] | list[str] = ()) -> list[list[dict[str, str]]]:
    """Under a day plan on the phone: approve it (books the times, and Google's calendar gets them too) or drop it. 64 bytes is Telegram's limit.
    A plan made from the team's briefs also has a button for each of them that has something in it: a press asks that one about the day."""
    code = {name: c for c, name in SECTION_CODES.items()}
    ask = [{"text": f"{SECTION_ICONS[s]} {s}", "callback_data": f"pl:{code[s]}:{plan_id}"} for s in sources if s in code]
    return [*([ask] if ask else []), [{"text": "🔎 Block by block", "callback_data": f"pl:r:{plan_id}"}], [{"text": "✅ Approve", "callback_data": f"pl:a:{plan_id}"}, {"text": "✖️ Not this", "callback_data": f"pl:x:{plan_id}"}]]


def approval_text(out: dict[str, Any]) -> str:
    """What happened when a plan was approved, in a few lines: what is on the planner, what was left out, and whether Google got it."""
    p = out["plan"]
    ws = NAMES.get(p.get("workspace") or "", "")
    n = out["booked"]
    lines = [f"✅ Plan approved{' · ' + ws if ws else ''} · {day_label(p['day'])}"]
    if n:
        lines += [f"• {b['from']}–{b['to']} {'📞' if b['kind'] == 'followUp' else '📝'} {b['title']}" + (f" · {phone_text(b.get('contact'))}" if phone_text(b.get("contact")) else "") for b in sorted(p["blocks"], key=lambda b: b["start"])]
    else:
        lines.append("Nothing booked: all of it was already done or removed.")
    if out.get("skipped") and n:
        lines.append(f"ℹ️ {out['skipped']} left out: already done or removed.")
    if n:
        cal = out.get("calendar")
        sent = (cal or {}).get("sent") or {}
        errors = (cal or {}).get("errors") or []
        done = ", ".join(f"{sent[k]} {k}" for k in ("added", "changed") if sent.get(k))
        if cal is None:
            lines.append("⚠️ Google didn't answer; your times are saved and will reach it within minutes.")
        elif done:
            lines.append(f"📆 Google Calendar updated: {done}")
        elif not errors:
            lines.append("📆 Google Calendar: already up to date.")
        if errors:
            lines.append(f"⚠️ Google said: {str(errors[0])[:100]}")
    return "\n".join(lines)


def zone_of(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValidationFailed("That isn't a time zone the service knows. Use a name like Asia/Kolkata.") from exc


def parse_time(value: str) -> tuple[int, int]:
    try:
        h, m = value.split(":")
        hh, mm = int(h), int(m)
    except ValueError as exc:
        raise ValidationFailed("Give the time as hours and minutes, like 21:00.") from exc
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValidationFailed("Give the time as hours and minutes, like 21:00.")
    return hh, mm


def seconds_until(now: datetime, at: str, zone: str) -> float:
    """How long until the next time the clock in `zone` shows `at`."""
    z = zone_of(zone)
    hh, mm = parse_time(at)
    local = now.astimezone(z)
    target = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if target <= local:
        target = (local + timedelta(days=1)).replace(hour=hh, minute=mm, second=0, microsecond=0)
    return (target - local).total_seconds()


def tomorrow_in(now: datetime, zone: str) -> str:
    return (now.astimezone(zone_of(zone)).date() + timedelta(days=1)).isoformat()


def today_in(now: datetime, zone: str) -> str:
    return now.astimezone(zone_of(zone)).date().isoformat()


class DayPlanService:
    def __init__(
        self,
        plans: DayPlanRepository,
        settings: SettingsRepository,
        agent: AgentService,
        data_factory: Callable[[str], DataGateway],
        announce: Callable[[Who, Callable[[Style, int], str], str, str, list[dict[str, Any]]], Awaitable[object]] | None = None,
        clock_now: Callable[[], datetime] = lambda: datetime.now(UTC),
        ask: Callable[[Who, str, str, str], Awaitable[int]] | None = None,
        editor: Callable[[Who, str, list[str]], Awaitable[Any]] | None = None,
    ) -> None:
        self._plans, self._settings, self._agent, self._data, self._announce, self._now, self._ask = plans, settings, agent, data_factory, announce, clock_now, ask
        self._editor = editor
        #: Whether the owner has taught the planner not to make the evening plan for a workspace (see application/teaching.py).
        self.muted: Callable[[Who, str], Awaitable[bool]] | None = None

    # --- what is set ----------------------------------------------------------------------------------------

    async def settings(self, who: Who) -> dict[str, Any]:
        s = await self._settings.get(who.user_id)
        return planner_settings(s.planner if s else None)

    async def skipped(self, who: Who, key: str) -> bool:
        """Whether the owner asked, from a bot's desk, for this scheduled send to be skipped today (see application/botdesk.py)."""
        s = await self._settings.get(who.user_id)
        skips = ((s.planner if s else None) or {}).get("desk", {}).get("skips") or {}
        return skips.get(key) == today_in(self._now(), (await self.settings(who))["timezone"])

    async def set_names(self, who: Who, name: str, full_name: str) -> dict[str, str]:
        """What everyone calls the owner, and their full name: set once, used by every agent. Nothing else in the planner settings changes."""
        name, full_name = " ".join(name.split()), " ".join(full_name.split())
        if len(name) > 40 or len(full_name) > 80:
            raise ValidationFailed("The name is at most 40 characters and the full name at most 80.")
        s = await self._settings.get(who.user_id) or UserSettings(who.user_id, who.email)
        planner = dict(s.planner or {})
        planner["chittu"] = {**(planner.get("chittu") or {}), "name": name, "fullName": full_name}
        s.planner = planner
        await self._settings.save(s)
        return {"name": name, "fullName": full_name}

    async def set_settings(self, who: Who, enabled: bool, at: str, timezone: str, channels: bool, workspaces: list[str] | None = None, chittu: dict[str, Any] | None = None) -> dict[str, Any]:
        parse_time(at)
        zone_of(timezone)
        if chittu is not None:
            for k in ("morning", "night"):
                if chittu.get(k) is not None:
                    parse_time(chittu[k])
            if chittu.get("fullName") is not None and len(str(chittu["fullName"]).strip()) > 80:
                raise ValidationFailed("The full name is at most 80 characters.")
            if chittu.get("name") is not None and len(str(chittu["name"]).strip()) > 40:
                raise ValidationFailed("The name is at most 40 characters.")
            if chittu.get("remindAfter") is not None and not 0 <= int(chittu["remindAfter"]) <= 240:
                raise ValidationFailed("Remind after is between 0 (never) and 240 minutes.")
        if workspaces is not None and any(w not in WORKSPACES for w in workspaces):
            raise ValidationFailed("That isn't one of your workspaces.")
        s = await self._settings.get(who.user_id) or UserSettings(who.user_id, who.email)
        keep = planner_settings(s.planner)["workspaces"] if workspaces is None else list(dict.fromkeys(workspaces))
        kept = {**((s.planner or {}).get("chittu") or {}), **{k: v for k, v in (chittu or {}).items() if v is not None}}
        trip = {k: s.planner[k] for k in ("home", "backOn", "desk", "orchestrator") if s.planner and k in s.planner}  # (where the owner is, when they are back, and what was cleared from a bot's desk, are not the evening plan's to forget)
        s.planner = {"enabled": enabled, "time": at, "timezone": timezone, "channels": channels, "workspaces": keep, **({"chittu": kept} if kept else {}), **trip}
        await self._settings.save(s)
        return planner_settings(s.planner)

    # --- making a plan -------------------------------------------------------------------------------------

    def _view(self, p: DayPlan) -> dict[str, Any]:
        iso = lambda d: d.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if d else None  # noqa: E731
        return {"id": p.id, "day": p.day, "status": p.status, "briefing": p.briefing, "blocks": [{**b, "from": clock(b["start"]), "to": clock(b["start"] + b["duration"])} for b in p.blocks], "workspace": p.workspace, "trigger": p.trigger, "card": p.card, "runId": p.run_id, "createdAt": iso(p.created_at), "decidedAt": iso(p.decided_at)}

    async def list(self, who: Who, limit: int = 24, workspace: str | None = None) -> dict[str, Any]:
        settings = await self.settings(who)
        plans = await self._plans.recent(who.user_id, limit, workspace)
        await self._expire(plans, settings["timezone"])
        return {"settings": settings, "plans": [self._view(p) for p in plans]}

    async def _expire(self, plans: list[DayPlan], zone: str) -> None:
        """A plan nobody answered, for a day that is over, is not waiting for anyone any more: it is closed, so it stops counting as something to approve."""
        today = today_in(self._now(), zone)
        for p in plans:
            if p.status == "proposed" and p.day < today:
                p.status, p.decided_at = "dismissed", self._now()
                await self._plans.save(p)

    async def generate(self, who: Who, token: str, *, day: str | None = None, trigger: str = "manual", force: bool = False, announce: bool = False, workspace: str = "") -> dict[str, Any]:
        """Asks the daily planner to plan the day (tomorrow, unless told), and keeps what it proposes. With a `workspace` it plans that workspace's
        own work around everything else on the day. A plan already approved is kept unless `force`."""
        if workspace and workspace not in WORKSPACES:
            raise ValidationFailed("That isn't one of your workspaces.")
        zone = (await self.settings(who))["timezone"]
        day = day or tomorrow_in(self._now(), zone)
        try:
            date.fromisoformat(day)
        except ValueError as exc:
            raise ValidationFailed("Give the day as YYYY-MM-DD.") from exc
        existing = await self._plans.for_day(who.user_id, day, workspace)
        if existing and existing.status == "applied" and not force:
            raise Conflict("That day's plan was already approved. Ask for a new one to replace it.")
        if await self._agent.orchestrator_on(who):  # Chittu's team gives briefs and the day is placed from them (see application/planbrief.py)
            blocks, card, answer = await self._from_briefs(who, token, day, workspace)
        else:
            scope = " for the " + NAMES.get(workspace, workspace) + " workspace only: plan its tasks and calls, around everything else already on the day" if workspace else ""
            run = await self._agent.chat(who, token, PLANNER, f"Plan {day}{scope}. Give me the briefing, and propose the schedule for the work that fits.", channel="the evening plan", trigger=trigger, plan_for=workspace or None)
            schedule = next((f for f in reversed(run.found) if f.get("kind") == "schedule" and f.get("date") == day), None)
            blocks = [{k: b[k] for k in ("kind", "id", "title", "start", "duration", "contact") if k in b} for b in (schedule or {}).get("blocks", [])]
            card = next((f for f in reversed(run.found) if f.get("kind") == "briefing" and f.get("date") == day), None)
            answer = run.answer or ""
        plan = DayPlan(existing.id if existing else str(uuid.uuid4()), who.user_id, day, "proposed", answer, blocks, None, trigger, existing.created_at if existing else self._now(), card=card, workspace=workspace)
        await self._plans.save(plan)
        if announce and self._announce and (await self.settings(who))["channels"]:
            try:
                await self._announce(who, self._message(plan), workspace, plan.id, [b for b in plan.blocks if b["kind"] == "followUp"], plan_sources(plan.card))
            except Exception:  # noqa: BLE001  telling a phone must never undo a plan that was made
                log.exception("could not send the plan for %s", day)
        return self._view(plan)

    async def _from_briefs(self, who: Who, token: str, day: str, workspace: str) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
        """The day placed from the team's briefs: the blocks (each with why and who asked for it), the briefing card, and the words that say who saw what."""
        s = await self._settings.get(who.user_id) or UserSettings(who.user_id)
        data: DataGateway = AvailabilityData(Memo(self._data(token)), s.availability)  # events marked with what the person said about their time in them
        if workspace:
            data = PlannerData(data, workspace)  # that workspace's own work, around the rest of the day as bare busy time
        brief = await briefs(data, self._agent.actions, who, token, day, workspace)
        plan, how = await plan_from(brief, self._agent.job_runners(s)(PLAN_DAY.name))
        log.info("plan for %s (%s) made by %s in %d attempt(s)", day, workspace or "everything", how["by"], how["attempts"])
        card = await card_of(data, brief, plan, day)
        text = "\n".join([plan["headline"], plan.get("summary") or "", "", *attribution(brief, plan)]).strip()
        return plan["blocks"], card, text

    async def evening(self, who: Who, token: str) -> list[dict[str, Any]]:
        """The evening run: each chosen workspace plans tomorrow (one across everything when none is chosen), and each plan goes to that
        workspace's own bot. A workspace with nothing to plan is left out, one that fails doesn't stop the others, and a day already
        approved is left as it is."""
        chosen = (await self.settings(who))["workspaces"] or [""]
        chosen = [ws for ws in chosen if not await self.skipped(who, f"evening-{ws}") and not (self.muted is not None and await self.muted(who, ws))]  # (one the owner skipped from the bot's desk, or taught it never to make)
        if not chosen:
            return []
        made: list[dict[str, Any]] = []
        failed: Exception | None = None
        for ws in chosen:
            try:
                if ws and not await self._has_work(who, token, ws):
                    continue
                if ws and self._ask is not None:
                    try:  # events that might leave time for calls are asked about first, as short questions on the workspace's bot
                        await self._ask(who, token, tomorrow_in(self._now(), (await self.settings(who))["timezone"]), ws)
                    except Exception:  # noqa: BLE001  not asking is no reason not to plan
                        log.exception("could not ask about the day for %s", ws)
                made.append(await self.generate(who, token, trigger="evening", force=False, announce=True, workspace=ws))
            except Conflict:
                continue
            except Exception as exc:  # noqa: BLE001
                failed = exc
                log.exception("the evening plan for %s failed", ws or "everything")
        if self._editor is not None:
            try:  # then the story editor: a quiet story's next question, and on its day the writers' room
                await self._editor(who, token, [w for w in chosen if w])
            except Exception:  # noqa: BLE001  the plans went out; the editor failing is not theirs
                log.exception("the story editor failed")
        if failed is not None and not made:
            raise failed
        return made

    async def _has_work(self, who: Who, token: str, workspace: str) -> bool:
        """Whether a workspace has anything open to plan, so an empty one doesn't cost a model run each evening."""
        data = self._data(token)
        try:
            tasks, follow_ups, meetings, hearings = await data.records("tasks"), await data.records("follow-ups"), await data.records("meetings"), await data.hearings()
        except AiError:
            return True  # can't tell: plan anyway
        day = tomorrow_in(self._now(), (await self.settings(who))["timezone"])
        own = lambda r: is_open(r) and r.get("workspace", workspace) == workspace  # noqa: E731
        return any(own(r) for r in (*tasks, *follow_ups)) or any(own(m) for m in meetings_on(day, meetings)) or (workspace == "sb" and bool(hearings_on(day, hearings)))

    async def section(self, who: Who, token: str, code: str, plan_id: str) -> Any:
        """A section's button was pressed: that one of the team is asked about the plan's day (as a run of its own, scoped to the plan's workspace), and its run comes back."""
        p = await self._mine(who, plan_id)
        name = SECTION_CODES.get(code)
        if name is None:
            raise ValidationFailed("That button is from an older message and doesn't work any more.")
        agent_id, question = SECTION_ASKS[name]
        return await self._agent.chat(who, token, agent_id, question.format(day=f"{day_label(p.day)} ({p.day})"), [], "Telegram", trigger="telegram", workspace=p.workspace or None)

    @staticmethod
    def _message(p: DayPlan) -> Callable[[Style, int], str]:
        """The evening plan, written for whichever chat it is sent to."""
        found: list[dict[str, Any]] = [p.card] if p.card else [{"kind": "briefing", "date": p.day, "headline": "", "sections": [], "free": []}]
        if p.blocks:
            found.append({"kind": "schedule", "buttons": True, "blocks": [{"from": clock(b["start"]), "title": b["title"], "phone": phone_text(b.get("contact"))} for b in sorted(p.blocks, key=lambda b: b["start"])]})
        title = f"{NAMES.get(p.workspace, p.workspace)} plan ·" if p.workspace else "Plan ·"
        return lambda style, limit: render(p.briefing, found, limit, "Daily planner", style, title=title)

    # --- deciding ------------------------------------------------------------------------------------------

    async def _mine(self, who: Who, plan_id: str) -> DayPlan:
        p = await self._plans.get(who.user_id, plan_id)
        if p is None:
            raise NotFound("No such plan.")
        return p

    async def apply(self, who: Who, token: str, plan_id: str) -> dict[str, Any]:
        """Books the proposed blocks: a time on each task, a time on each call. Checked again first, in case the day changed since."""
        p = await self._mine(who, plan_id)
        if p.status != "proposed":
            raise Conflict("That plan has already been dealt with.")
        data = AvailabilityData(self._data(token), (await self._settings.get(who.user_id) or UserSettings(who.user_id)).availability)  # (what was said about time inside events counts here too)
        try:
            tasks, follow_ups = await data.records("tasks"), await data.records("follow-ups")
            hearings, meetings = await data.hearings(), await data.records("meetings")
            calendar = await data.calendar_events(p.day, p.day)
        except AiError as exc:
            raise ValidationFailed(str(exc)) from exc
        skip = {f"{b['kind']}:{b['id']}" for b in p.blocks}
        problems = check_blocks(p.blocks, busy_blocks(p.day, hearings, meetings, tasks, follow_ups, skip=skip, calendar=calendar), call_only_blocks(p.day, meetings, calendar))
        if problems:
            raise Conflict("The day has changed since this was planned: " + " ".join(problems[:3]) + " Ask for a new plan.")
        by = {"task": {t["id"]: t for t in tasks if is_open(t)}, "followUp": {f["id"]: f for f in follow_ups if is_open(f)}}
        booked, skipped = 0, 0
        try:
            for b in p.blocks:
                record = by[b["kind"]].get(b["id"])
                if record is None:
                    skipped += 1
                    continue
                if b["kind"] == "task":
                    await data.save_record("tasks", {**record, "slot": {"date": p.day, "start": b["start"], "duration": b["duration"]}})
                else:
                    await data.save_record("follow-ups", {**record, "due": {"date": p.day, "time": b["start"]}, "duration": b["duration"]})
                booked += 1
        except AiError as exc:
            raise ValidationFailed(str(exc)) from exc
        p.status, p.decided_at = "applied", self._now()
        await self._plans.save(p)
        # Booked in Stiamo; now Google's calendar for this workspace should hold it too, without waiting for the next background sync.
        calendar = await data.calendar_sync() if booked else None
        return {"plan": self._view(p), "booked": booked, "skipped": skipped, "calendar": calendar}

    async def blocks_of(self, who: Who, plan_id: str) -> tuple[str, list[dict[str, Any]]]:
        """A plan's day and its proposed blocks, for looking at them one at a time."""
        p = await self._mine(who, plan_id)
        if p.status != "proposed":
            raise Conflict("That plan has been decided already.")
        return p.day, [{"kind": b["kind"], "id": b["id"], "start": b["start"], "duration": b["duration"]} for b in sorted(p.blocks, key=lambda b: b["start"])]

    async def dismiss(self, who: Who, plan_id: str) -> dict[str, Any]:
        p = await self._mine(who, plan_id)
        if p.status != "proposed":
            raise Conflict("That plan has already been dealt with.")
        p.status, p.decided_at = "dismissed", self._now()
        await self._plans.save(p)
        return self._view(p)

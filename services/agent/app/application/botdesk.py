"""The bot desk: what each Telegram bot is holding for the owner right now, from every place it lives, in one shape. The owner can take a line off a desk, clear a group, and
undo either: taking a line off only closes it where it lives (a proposal is dropped, a plan dismissed, an alert handled, a list entry set aside), never the thing it was about.

Waiting on you: proposals asked in that chat, day plans nobody has answered, mail alerts still open. The walking list: Chittu's one-at-a-time list. Scheduled: what the bot
will send by itself and when. Failed: what could not be delivered lately.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from stiamo_common.errors import NotFound, ValidationFailed

from app.application.channels import ChannelService
from app.application.dayplans import DayPlanService, today_in
from app.application.ports import AlertRepository, DayPlanRepository, DeliveryLog, ProposalRepository, SettingsRepository, UserSettings
from app.application.queue import QueueService
from app.application.teaching import TeachingService
from app.application.services import Who
from app.domain.botdesk import GROUPS, entry, route
from app.domain.teaching import REASONS

PROPOSAL_FRESH = timedelta(days=1)
FAILED_SINCE = timedelta(hours=24)
ROLE_LABEL = {"assistant": "Everything", "mail": "Mail alerts", "planner": "Daily plan"}


def _iso(d: datetime | None) -> str | None:
    return d.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if d else None


class BotDeskService:
    def __init__(
        self,
        channels: ChannelService,
        proposals: ProposalRepository,
        plans: DayPlanRepository,
        alerts: AlertRepository,
        deliveries: DeliveryLog,
        day_plans: DayPlanService,
        queue: QueueService,
        settings: SettingsRepository,
        teaching: TeachingService,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._channels, self._proposals, self._plans, self._alerts, self._deliveries, self._day_plans, self._queue, self._settings, self._teaching, self._now = channels, proposals, plans, alerts, deliveries, day_plans, queue, settings, teaching, now

    async def _bots(self, who: Who) -> list[dict[str, Any]]:
        out = []
        for c in await self._channels.all_for(who):
            if c["kind"] != "telegram":
                continue
            out.append({"id": c["id"], "name": c.get("name") or c.get("username") or "Telegram bot", "username": c.get("username") or "", "workspace": c.get("workspace") or None, "role": c.get("role") or "assistant", "paired": bool(c.get("paired"))})
        return out

    async def _entries(self, who: Who, token: str, bots: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        """Every line on every desk, by bot id."""
        desks: dict[str, list[dict[str, Any]]] = {b["id"]: [] for b in bots}
        paired = [b for b in bots if b["paired"]]

        def put(workspace: str | None, role: str, line: dict[str, Any]) -> None:
            ids, _ = route(paired, workspace, role)
            for i in ids:
                desks[i].append(line)

        now = self._now()
        settings = await self._day_plans.settings(who)
        today = today_in(now, settings["timezone"])

        for p in await self._proposals.pending(who.user_id, now - PROPOSAL_FRESH):
            line = entry("proposal", p.id, p.title, why="; ".join(p.lines[:2]), state="asked", since=_iso(p.created_at), source=p.agent_id)
            if p.channel_id and p.channel_id in desks:
                desks[p.channel_id].append(line)
            else:
                put(None, "assistant", line)

        for plan in await self._plans.recent(who.user_id, 40):
            if plan.status == "proposed" and plan.day >= today:
                put(plan.workspace or None, "planner", entry("plan", plan.id, f"Plan for {plan.day}", why=(plan.card or {}).get("headline") or plan.briefing[:160], state="asked", since=_iso(plan.created_at), source="daily planner", workspace=plan.workspace))

        for a in await self._alerts.recent(who.user_id, 60):
            if a.status == "open" and not a.sample:
                state = "waiting for your words" if a.awaiting else ("draft ready" if a.draft else "asked")
                put(a.workspace or None, "mail", entry("alert", a.id, a.subject or "(no subject)", why=a.action or a.summary[:160], state=state, since=_iso(a.created_at), source=a.sender_name or a.sender_address, workspace=a.workspace))

        queue = (await self._queue.view(who, token)).get("queue")
        if queue and queue.get("status") in ("waiting", "active", "paused"):
            left = [e for e in queue["entries"] if e["state"] in ("pending", "shown")]
            for n, e in enumerate(left, 1):
                put(None, "assistant", entry("walking", f"{queue['id']}:{e['ref']}", e.get("title") or e["ref"], why=e.get("note") or "", state="showing now" if e["state"] == "shown" else f"{n} of {len(left)}", source=queue.get("title") or "Your day", group="walking"))

        chittu = settings["chittu"]
        if chittu["enabled"]:
            put(None, "assistant", entry("schedule", "chittu-morning", f"Good morning at {chittu['morning']}", why="the day's list, one at a time", state="scheduled", source="Chittu", group="scheduled"))
            put(None, "assistant", entry("schedule", "chittu-night", f"Good night at {chittu['night']}", why="what got done and what is left", state="scheduled", source="Chittu", group="scheduled"))
        if settings["enabled"]:
            for ws in settings["workspaces"]:
                put(ws, "planner", entry("schedule", f"evening-{ws}", f"Plan for tomorrow at {settings['time']}", why="asks for a yes before anything is booked", state="scheduled", source="daily planner", workspace=ws, group="scheduled"))

        for d in await self._deliveries.recent(who.user_id, 60, True):
            if d.created_at and d.created_at >= now - FAILED_SINCE:
                role = "mail" if d.kind == "alert" else ("planner" if d.kind in ("plan", "reminder") else "assistant")
                put(d.workspace, role, entry("delivery", d.id, d.summary or d.kind, why=d.error[:160], state="not delivered", since=_iso(d.created_at), source=d.kind, workspace=d.workspace, group="failed"))
        cleared = await self._cleared(who)
        for bot_id, lines in desks.items():  # what the owner has already cleared is not shown again
            desks[bot_id] = [e for e in lines if e["group"] != "failed" or not cleared.get(bot_id) or (e["since"] or "") > cleared[bot_id]]
        return desks

    async def _cleared(self, who: Who) -> dict[str, str]:
        """When each bot's failed deliveries were last cleared, by bot id."""
        row = await self._settings.get(who.user_id)
        return dict(((row.planner if row else None) or {}).get("desk", {}).get("cleared") or {})

    async def _set_cleared(self, who: Who, bot_id: str, at: str | None) -> None:
        row = await self._settings.get(who.user_id) or UserSettings(who.user_id, who.email)
        planner = dict(row.planner or {})
        cleared = {k: v for k, v in dict((planner.get("desk") or {}).get("cleared") or {}).items() if k != bot_id}
        if at:
            cleared[bot_id] = at
        planner["desk"] = {"cleared": cleared}
        row.planner = planner
        await self._settings.save(row)

    async def bots(self, who: Who, token: str) -> list[dict[str, Any]]:
        bots = await self._bots(who)
        desks = await self._entries(who, token, bots)
        out = []
        proposed = await self._teaching.proposed_counts(who)
        for b in bots:
            lines = desks[b["id"]]
            counts = {g: sum(1 for e in lines if e["group"] == g) for g in GROUPS}
            out.append({**b, "scope": b["workspace"] or "all", "roleLabel": ROLE_LABEL.get(b["role"], b["role"]), "counts": counts, "total": counts["waiting"] + counts["walking"] + counts["failed"], "proposedRules": proposed.get(b["id"], 0)})
        return out

    async def desk(self, who: Who, token: str, channel_id: str) -> dict[str, Any]:
        bots = await self._bots(who)
        bot = next((b for b in bots if b["id"] == channel_id), None)
        if bot is None:
            raise NotFound("No such bot.")
        lines = (await self._entries(who, token, bots))[channel_id]
        return {"bot": {**bot, "scope": bot["workspace"] or "all", "roleLabel": ROLE_LABEL.get(bot["role"], bot["role"])}, "groups": {g: [e for e in lines if e["group"] == g] for g in GROUPS}}

    # --- steering a desk ----------------------------------------------------------------------------------------------------------------------

    async def _close(self, who: Who, kind: str, id_: str) -> dict[str, Any]:
        """Closes one line where it lives. Returns the step that puts it back."""
        now = self._now()
        if kind == "proposal":
            p = await self._proposals.get(who.user_id, id_)
            if p is None or p.status != "pending":
                raise NotFound("That question has already been answered.")
            p.status, p.decided_at = "dropped", now
            await self._proposals.save(p)
            return {"op": "proposal", "id": id_}
        if kind == "plan":
            plan = await self._plans.get(who.user_id, id_)
            if plan is None or plan.status != "proposed":
                raise NotFound("That plan has already been answered.")
            plan.status, plan.decided_at = "dismissed", now
            await self._plans.save(plan)
            return {"op": "plan", "id": id_}
        if kind == "alert":
            a = await self._alerts.get(id_)
            if a is None or a.user_id != who.user_id or a.status != "open":
                raise NotFound("That alert is already dealt with.")
            a.status, a.updated_at = "handled", now
            await self._alerts.save(a)
            return {"op": "alert", "id": id_}
        if kind == "walking":
            queue_id, _, ref = id_.partition(":")
            await self._queue.drop_entry(who, queue_id, ref)
            return {"op": "walking", "id": id_}
        raise ValidationFailed("That line can't be removed from here.")

    async def _sender(self, kind: str, id_: str, who: Who) -> str:
        if kind != "alert":
            return ""
        a = await self._alerts.get(id_)
        return (a.sender_address if a is not None and a.user_id == who.user_id else "") or ""

    async def remove(self, who: Who, token: str, channel_id: str, kind: str, id_: str, reason: str | None = None) -> dict[str, Any]:
        """Takes one line off a bot's desk. With a reason, the bot is taught from it, and may propose a rule."""
        if reason is not None and reason not in REASONS:
            raise ValidationFailed("Say why with one of: " + ", ".join(REASONS) + ".")
        line = next((e for e in (await self._entries(who, token, await self._bots(who))).get(channel_id, []) if e["kind"] == kind and e["id"] == id_), None)
        if line is None:
            raise NotFound("That is not on this bot's desk any more.")
        sender = await self._sender(kind, id_, who)
        undo = [await self._close(who, kind, id_)]
        rule = await self._teaching.record(who, channel_id, {"kind": kind, "title": line["title"], "source": line["source"], "workspace": line["workspace"], "sender": sender}, reason) if reason else None
        return {"removed": 1, "title": line["title"], "undo": undo, "proposedRule": rule}

    async def clear(self, who: Who, token: str, channel_id: str, group: str, reason: str | None = None) -> dict[str, Any]:
        """Clears a whole group from a bot's desk: what waits on you is closed line by line, the walking list is set aside, failures are marked as seen."""
        bots = await self._bots(who)
        if all(b["id"] != channel_id for b in bots):
            raise NotFound("No such bot.")
        lines = (await self._entries(who, token, bots))[channel_id]
        steps: list[dict[str, Any]] = []
        rule: dict[str, Any] | None = None
        if reason is not None and reason not in REASONS:
            raise ValidationFailed("Say why with one of: " + ", ".join(REASONS) + ".")
        if group == "waiting":
            for e in [e for e in lines if e["group"] == "waiting"]:
                sender = await self._sender(e["kind"], e["id"], who)
                steps.append(await self._close(who, e["kind"], e["id"]))
                if reason:
                    rule = await self._teaching.record(who, channel_id, {"kind": e["kind"], "title": e["title"], "source": e["source"], "workspace": e["workspace"], "sender": sender}, reason) or rule
        elif group == "walking":
            queue = (await self._queue.view(who, token)).get("queue")
            if any(e["group"] == "walking" for e in lines) and queue:
                await self._queue.clear_list(who, queue["id"])
                steps.append({"op": "list", "id": queue["id"]})
        elif group == "failed":
            if any(e["group"] == "failed" for e in lines):
                before = (await self._cleared(who)).get(channel_id)
                await self._set_cleared(who, channel_id, _iso(self._now()))
                steps.append({"op": "failed", "id": channel_id, "before": before})
        else:
            raise ValidationFailed("Only what waits on you, the walking list and the failures can be cleared.")
        return {"removed": len([e for e in lines if e["group"] == group]) if steps else 0, "undo": steps, "proposedRule": rule}

    async def undo(self, who: Who, steps: list[dict[str, Any]]) -> dict[str, Any]:
        """Puts back what a removal or a clear took off. Only the steps this service made are understood; anything else is refused."""
        put = 0
        for step in steps:
            op, id_ = step.get("op"), str(step.get("id") or "")
            if op == "proposal":
                p = await self._proposals.get(who.user_id, id_)
                if p is not None and p.status == "dropped":
                    p.status, p.decided_at = "pending", None
                    await self._proposals.save(p)
                    put += 1
            elif op == "plan":
                plan = await self._plans.get(who.user_id, id_)
                if plan is not None and plan.status == "dismissed":
                    plan.status, plan.decided_at = "proposed", None
                    await self._plans.save(plan)
                    put += 1
            elif op == "alert":
                a = await self._alerts.get(id_)
                if a is not None and a.user_id == who.user_id and a.status == "handled":
                    a.status, a.updated_at = "open", self._now()
                    await self._alerts.save(a)
                    put += 1
            elif op == "walking":
                queue_id, _, ref = id_.partition(":")
                await self._queue.restore_entry(who, queue_id, ref)
                put += 1
            elif op == "list":
                await self._queue.reopen_list(who, id_)
                put += 1
            elif op == "failed":
                before = step.get("before")
                await self._set_cleared(who, id_, before if isinstance(before, str) else None)
                put += 1
            else:
                raise ValidationFailed("That can't be put back.")
        return {"restored": put}

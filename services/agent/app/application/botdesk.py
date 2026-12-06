"""The bot desk: what each Telegram bot is holding for the owner right now, from every place it lives, in one shape. Read only: it looks, it changes nothing.

Waiting on you: proposals asked in that chat, day plans nobody has answered, mail alerts still open. The walking list: Chittu's one-at-a-time list. Scheduled: what the bot
will send by itself and when. Failed: what could not be delivered lately.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from stiamo_common.errors import NotFound

from app.application.channels import ChannelService
from app.application.dayplans import DayPlanService, chittu_settings, today_in
from app.application.ports import AlertRepository, DayPlanRepository, DeliveryLog, ProposalRepository
from app.application.services import Who
from app.domain.botdesk import GROUPS, entry, route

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
        walking: Callable[[Who, str], Awaitable[dict[str, Any]]],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._channels, self._proposals, self._plans, self._alerts, self._deliveries, self._day_plans, self._walking, self._now = channels, proposals, plans, alerts, deliveries, day_plans, walking, now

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

        queue = (await self._walking(who, token)).get("queue")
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
        return desks

    async def bots(self, who: Who, token: str) -> list[dict[str, Any]]:
        bots = await self._bots(who)
        desks = await self._entries(who, token, bots)
        out = []
        for b in bots:
            lines = desks[b["id"]]
            counts = {g: sum(1 for e in lines if e["group"] == g) for g in GROUPS}
            out.append({**b, "scope": b["workspace"] or "all", "roleLabel": ROLE_LABEL.get(b["role"], b["role"]), "counts": counts, "total": counts["waiting"] + counts["walking"] + counts["failed"]})
        return out

    async def desk(self, who: Who, token: str, channel_id: str) -> dict[str, Any]:
        bots = await self._bots(who)
        bot = next((b for b in bots if b["id"] == channel_id), None)
        if bot is None:
            raise NotFound("No such bot.")
        lines = (await self._entries(who, token, bots))[channel_id]
        return {"bot": {**bot, "scope": bot["workspace"] or "all", "roleLabel": ROLE_LABEL.get(bot["role"], bot["role"])}, "groups": {g: [e for e in lines if e["group"] == g] for g in GROUPS}}

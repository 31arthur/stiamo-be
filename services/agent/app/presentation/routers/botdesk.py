from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.application.botdesk import BotDeskService
from app.application.teaching import TeachingService
from app.presentation import deps

router = APIRouter(prefix="/v1/agent/bots", tags=["bots"])


def _service(request: Request, session: deps.Session) -> BotDeskService:
    return deps.build_bot_desk(request.app, session)


Desk = deps.Annotated[BotDeskService, deps.Depends(_service)]


@router.get("", summary="Every Telegram bot, with what each is holding for the owner right now")
async def bots(desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return {"bots": await desk.bots(me, token)}


@router.get("/{channel_id}/queue", summary="What one bot holds, in four groups: waiting on you, the walking list, scheduled, failed")
async def queue(channel_id: str, desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await desk.desk(me, token, channel_id)


class Remove(BaseModel):
    kind: str = Field(max_length=20)
    id: str = Field(max_length=200)
    #: Why, if the owner said: not_here, done, wrong_time, never.
    reason: str | None = Field(default=None, max_length=12)


class Clear(BaseModel):
    group: str = Field(max_length=20)
    reason: str | None = Field(default=None, max_length=12)


class Line(BaseModel):
    kind: str = Field(max_length=20)
    id: str = Field(max_length=200)


class Move(BaseModel):
    id: str = Field(max_length=200)
    where: str = Field(max_length=8)


class Skip(BaseModel):
    id: str = Field(max_length=200)


class Approve(BaseModel):
    #: The owner's own words for the rule, if they changed it.
    text: str | None = Field(default=None, max_length=300)


class Undo(BaseModel):
    steps: list[dict[str, Any]] = Field(max_length=200)


@router.post("/undo", summary="Puts back what a removal or a clear took off a desk")
async def undo(body: Undo, desk: Desk, me: deps.Me) -> dict[str, Any]:
    return await desk.undo(me, body.steps)


@router.post("/{channel_id}/remove", summary="Takes one line off a bot's desk (it is closed where it lives, never the thing it was about)")
async def remove(channel_id: str, body: Remove, desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await desk.remove(me, token, channel_id, body.kind, body.id, body.reason)


@router.post("/{channel_id}/clear", summary="Clears a group from a bot's desk: waiting, walking or failed")
async def clear(channel_id: str, body: Clear, desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await desk.clear(me, token, channel_id, body.group, body.reason)


@router.post("/{channel_id}/snooze", summary="Puts a line that waits on the owner off until tomorrow morning (it stays open where it lives)")
async def snooze(channel_id: str, body: Line, desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await desk.snooze(me, token, channel_id, body.kind, body.id)


@router.post("/{channel_id}/move", summary="Moves a waiting thing on the walking list up (next) or later (the end)")
async def move(channel_id: str, body: Move, desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await desk.reorder(me, token, channel_id, body.id, body.where)


@router.post("/{channel_id}/skip-next", summary="Skips the next time a scheduled message goes out")
async def skip_next(channel_id: str, body: Skip, desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await desk.skip_next(me, token, channel_id, body.id)


def _teaching(request: Request, session: deps.Session) -> TeachingService:
    return deps.build_teaching(request.app, session)


Teaching = deps.Annotated[TeachingService, deps.Depends(_teaching)]


@router.get("/{channel_id}/rules", summary="What the owner has taught this bot, and what it has proposed and waits for a yes")
async def rules(channel_id: str, svc: Teaching, me: deps.Me) -> dict[str, Any]:
    return {"rules": await svc.rules(me, channel_id)}


@router.post("/{channel_id}/rules/{rule_id}/approve", summary="Approve a proposed rule, with the owner's own words if they changed it")
async def approve(channel_id: str, rule_id: str, body: Approve, svc: Teaching, me: deps.Me) -> dict[str, Any]:
    return await svc.approve(me, channel_id, rule_id, body.text)


@router.post("/{channel_id}/rules/{rule_id}/dismiss", summary="Refuse a proposed rule; it is not proposed again")
async def dismiss(channel_id: str, rule_id: str, svc: Teaching, me: deps.Me) -> dict[str, Any]:
    await svc.dismiss(me, channel_id, rule_id)
    return {"ok": True}


@router.delete("/{channel_id}/rules/{rule_id}", summary="Forget a taught rule")
async def forget(channel_id: str, rule_id: str, svc: Teaching, me: deps.Me) -> dict[str, Any]:
    await svc.delete(me, channel_id, rule_id)
    return {"ok": True}


@router.get("/{channel_id}/scorecard", summary="How a bot is doing over the last month: approvals, time to answer, what was taken off and why")
async def scorecard(channel_id: str, svc: Teaching, me: deps.Me) -> dict[str, Any]:
    return await svc.scorecard(me, channel_id)

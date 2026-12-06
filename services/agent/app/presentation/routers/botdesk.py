from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.application.botdesk import BotDeskService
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


class Clear(BaseModel):
    group: str = Field(max_length=20)


class Undo(BaseModel):
    steps: list[dict[str, Any]] = Field(max_length=200)


@router.post("/undo", summary="Puts back what a removal or a clear took off a desk")
async def undo(body: Undo, desk: Desk, me: deps.Me) -> dict[str, Any]:
    return await desk.undo(me, body.steps)


@router.post("/{channel_id}/remove", summary="Takes one line off a bot's desk (it is closed where it lives, never the thing it was about)")
async def remove(channel_id: str, body: Remove, desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await desk.remove(me, token, channel_id, body.kind, body.id)


@router.post("/{channel_id}/clear", summary="Clears a group from a bot's desk: waiting, walking or failed")
async def clear(channel_id: str, body: Clear, desk: Desk, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await desk.clear(me, token, channel_id, body.group)

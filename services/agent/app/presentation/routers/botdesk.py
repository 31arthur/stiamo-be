from typing import Any

from fastapi import APIRouter, Request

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

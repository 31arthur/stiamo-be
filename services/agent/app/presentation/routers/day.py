from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.application.rituals import RitualService
from app.presentation import deps

router = APIRouter(prefix="/v1/agent/day", tags=["day"])


def _service(request: Request, session: deps.Session) -> RitualService:
    return RitualService(deps.build_services(request.app, session)[0].actions)


Rituals = deps.Annotated[RitualService, deps.Depends(_service)]


class Start(BaseModel):
    mustDo: list[str] = Field(default_factory=list, max_length=10)


@router.get("", summary="Today as it is kept: started or not, the must-dos, closed or not, and what the day can hold")
async def state(svc: Rituals, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await svc.state(me, token)


@router.post("/start", summary="Start the day with up to three things that must happen")
async def start(body: Start, svc: Rituals, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await svc.start(me, token, body.mustDo)


@router.post("/close", summary="Close the day: what was finished and what is left to carry")
async def close(svc: Rituals, me: deps.Me, token: deps.Token) -> dict[str, Any]:
    return await svc.close(me, token)


@router.get("/review", summary="The week: days started and closed, what was finished, dropped and pushed, and what is stuck")
async def review(svc: Rituals, me: deps.Me, token: deps.Token, days: int = 7) -> dict[str, Any]:
    return await svc.review(me, token, days)

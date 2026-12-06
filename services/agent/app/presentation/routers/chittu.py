from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.application.services import AgentService
from app.domain.delegation import SUB_AGENTS
from app.presentation import deps

router = APIRouter(prefix="/v1/agent/chittu", tags=["chittu"])


def _service(request: Request, session: deps.Session) -> AgentService:
    return deps.build_services(request.app, session)[0]


Agent = deps.Annotated[AgentService, deps.Depends(_service)]


class Switch(BaseModel):
    enabled: bool


async def _state(agent: AgentService, me: Any) -> dict[str, Any]:
    return {"enabled": await agent.orchestrator_on(me), "team": [{"tool": s.tool, "agentId": s.agent_id, "name": s.name, "about": s.about} for s in SUB_AGENTS]}


@router.get("", summary="Whether Chittu the orchestrator answers your conversations, and the team it asks")
async def state(agent: Agent, me: deps.Me) -> dict[str, Any]:
    return await _state(agent, me)


@router.put("", summary="Turn Chittu the orchestrator on (it answers, asking the team) or off (the older assistant that picks one agent)")
async def switch(body: Switch, agent: Agent, me: deps.Me) -> dict[str, Any]:
    await agent.set_orchestrator(me, body.enabled)
    return await _state(agent, me)

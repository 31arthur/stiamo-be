from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.application.services import AgentService
from app.domain.delegation import SUB_AGENTS
from stiamo_common.errors import ValidationFailed
from app.presentation import deps

router = APIRouter(prefix="/v1/agent/chittu", tags=["chittu"])


def _service(request: Request, session: deps.Session) -> AgentService:
    return deps.build_services(request.app, session)[0]


Agent = deps.Annotated[AgentService, deps.Depends(_service)]


class Switch(BaseModel):
    enabled: bool | None = None
    #: The sub-agents (by agent id) that are turned off. Leave out to keep as is.
    off: list[str] | None = None


async def _state(agent: AgentService, me: Any) -> dict[str, Any]:
    off = await agent.orchestrator_off(me)
    return {"enabled": await agent.orchestrator_on(me), "team": [{"tool": s.tool, "agentId": s.agent_id, "name": s.name, "about": s.about, "on": s.agent_id not in off} for s in SUB_AGENTS]}


@router.get("", summary="Whether Chittu the orchestrator answers your conversations, and the team it asks")
async def state(agent: Agent, me: deps.Me) -> dict[str, Any]:
    return await _state(agent, me)


@router.put("", summary="Turn Chittu the orchestrator on (it answers, asking the team) or off (the older assistant that picks one agent)")
async def switch(body: Switch, agent: Agent, me: deps.Me) -> dict[str, Any]:
    unknown = [i for i in body.off or [] if i not in {s.agent_id for s in SUB_AGENTS}]
    if unknown:
        raise ValidationFailed(f"Not one of the team: {', '.join(unknown)}.")
    await agent.set_orchestrator(me, body.enabled, body.off)
    return await _state(agent, me)

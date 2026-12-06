"""The delegate pack: how Chittu, the orchestrator, asks the sub-agents. One tool per sub-agent; each runs that agent as a run of its own (a child of Chittu's), scoped to the
workspace, and gives back its answer and the cards it made.

The limits are code, not trust: a few asks per turn, one level deep (a sub-agent has no delegate tool), a timeout per ask, and a failed ask comes back as words Chittu can
hear, never as a failed turn. Cards pass through untouched: a proposal a sub-agent made is still waiting for the owner's yes.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.application.runner import Tool, ToolOutput
from app.application.toolpacks import PackContext, ToolPack
from app.application.toolpacks.common import text
from app.domain.delegation import ASK_TIMEOUT, MAX_ASKS, SUB_AGENTS
from app.domain.llm import ToolSpec

log = logging.getLogger(__name__)
WORKSPACE_ARG = {"type": "string", "enum": ["personal", "sb", "fsa", "media"], "description": "Which workspace this is about. Leave out to use the one this conversation is in."}


class DelegatePack(ToolPack):
    name = "delegate"

    async def tools(self, ctx: PackContext) -> list[Tool]:
        if ctx.delegate is None:
            return []
        ask, asked = ctx.delegate, {"n": 0}

        def make(tool: str, agent_id: str, name: str, about: str) -> Tool:
            async def run(a: dict[str, Any]) -> ToolOutput:
                request = text(a.get("request"))
                if not request:
                    return ToolOutput({"error": f"Say what to ask {name}."})
                if asked["n"] >= MAX_ASKS:
                    return ToolOutput({"error": f"That is already {MAX_ASKS} questions to the team in one turn. Answer with what you have, and say what is left."})
                asked["n"] += 1
                workspace = text(a.get("workspace")) or None
                try:
                    out = await asyncio.wait_for(ask(agent_id, request, workspace), ASK_TIMEOUT)
                except TimeoutError:
                    return ToolOutput({"agent": name, "error": f"{name} took too long. Say so, and answer with what you have."})
                except Exception as exc:  # noqa: BLE001  one sub-agent failing is something Chittu can say, not a reason the turn fails
                    log.info("sub-agent %s failed: %s", agent_id, exc)
                    return ToolOutput({"agent": name, "error": str(exc) or f"{name} could not answer."})
                return ToolOutput({"agent": name, "answer": out.answer, "cards": len(out.found), "used": [s.call.name for s in out.steps]}, out.found)

            return Tool(
                ToolSpec(tool, f"Ask {name}: {about} It answers in words and may make cards (proposals) the owner approves; say so if it did. Ask for one thing at a time, in a full sentence with every detail it needs (names, days, the workspace). Several asks in one step run at the same time.",
                         {"type": "object", "properties": {"request": {"type": "string", "description": f"What to ask {name}, as a complete request."}, "workspace": WORKSPACE_ARG}, "required": ["request"]}),
                lambda a, n=name: f"Asked {n}: {text(a.get('request'))[:80]}", run, parallel=True)

        return [make(s.tool, s.agent_id, s.name, s.about) for s in SUB_AGENTS if s.agent_id not in ctx.off]

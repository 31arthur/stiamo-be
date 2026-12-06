"""Chittu the orchestrator: a message about one thing goes straight to the one who knows, a wider one is answered by Chittu asking the team (at the same time), and what the team
makes passes through: cards are still the owner's to approve, a sub-agent failing doesn't fail the turn, and a run is a tree."""

import asyncio
import time

from app.application.runner import AgentRun, run_agent
from app.application.toolpacks import PackContext
from app.application.toolpacks.delegate import DelegatePack
from app.domain.delegation import BY_AGENT, CHITTU_ID, MAX_ASKS, SUB_AGENTS, domains_of, grounded, plan_route
from app.domain.llm import ChatResult, Message, ToolCall

from .conftest import headers
from .test_agent_api import choose, connect
from .test_orchestrator import C, say, start, team_ready

CH = "/v1/agent/chittu"


# --- who answers -----------------------------------------------------------------------------------------------------------------------------


def test_a_message_about_one_thing_goes_to_the_one_who_knows_and_a_wider_one_to_chittu():
    assert plan_route("Which hearings are tomorrow?", None, False)[0] == "cases"
    assert plan_route("Any mail from the bank?", None, False)[0] == "inbox"
    assert plan_route("What is on tomorrow and do I owe anyone a call?", None, False)[0] == CHITTU_ID
    assert plan_route("Plan tomorrow", None, False)[0] == CHITTU_ID  # the whole day is Chittu's, whatever else it says
    assert plan_route("hello there", None, False)[0] == CHITTU_ID  # about nothing in particular: Chittu sorts it out
    assert plan_route("and the next one?", "doer", True)[0] == "doer"  # carries on with who just answered
    assert plan_route("and the next one?", CHITTU_ID, True)[0] == CHITTU_ID
    assert domains_of("no words of any") == []
    assert {s.agent_id for s in SUB_AGENTS} == set(BY_AGENT) and len(SUB_AGENTS) == 6


def test_numbers_in_an_answer_that_no_result_contains_are_what_may_have_been_made_up():
    assert grounded("Three calls, the first at 09:30.", ["Calls: 3. Ramesh at 09:30."]) == []
    assert grounded("7 calls.", ["Calls: 3."]) == ["7"]


# --- the delegate tools, on their own ----------------------------------------------------------------------------------------------------------


def ctx(delegate):
    return PackContext(None, "2026-12-07", delegate=delegate)  # type: ignore[arg-type]


async def tools_of(delegate):
    return {t.spec.name: t for t in await DelegatePack().tools(ctx(delegate))}


async def test_there_is_a_delegate_tool_for_each_sub_agent_and_none_without_a_way_to_ask():
    assert await DelegatePack().tools(ctx(None)) == []
    tools = await tools_of(lambda *a: None)
    assert set(tools) == {s.tool for s in SUB_AGENTS} and all(t.parallel for t in tools.values())


async def test_cards_a_sub_agent_made_pass_through_untouched_and_a_failure_is_words_not_an_error():
    card = {"kind": "proposal", "id": "p1", "title": "New task"}

    async def ask(agent_id, request, workspace):
        if agent_id == "inbox":
            raise RuntimeError("the mail is not connected")
        return AgentRun("Proposed it.", [], [card], [])

    tools = await tools_of(ask)
    done = await tools["ask_doer"].run({"request": "Add a task to call Hemla", "workspace": "sb"})
    assert done.found == [card] and done.result["answer"] == "Proposed it." and done.result["agent"] == "Doer"
    failed = await tools["ask_inbox"].run({"request": "What mail needs me?"})
    assert failed.found == [] and "not connected" in failed.result["error"]
    assert "error" in (await tools["ask_calendar"].run({"request": "  "})).result  # nothing to ask


async def test_chittu_may_ask_only_so_many_questions_in_a_turn():
    async def ask(agent_id, request, workspace):
        return AgentRun("ok", [], [], [])

    tools = await tools_of(ask)
    results = [(await tools["ask_doer"].run({"request": f"q{i}"})).result for i in range(MAX_ASKS + 1)]
    assert all("answer" in r for r in results[:MAX_ASKS]) and "error" in results[MAX_ASKS]


async def test_a_sub_agent_that_takes_too_long_is_given_up_on(monkeypatch):
    from app.application.toolpacks import delegate

    monkeypatch.setattr(delegate, "ASK_TIMEOUT", 0.05)

    async def ask(agent_id, request, workspace):
        await asyncio.sleep(1)
        return AgentRun("late", [], [], [])

    out = await (await tools_of(ask))["ask_doer"].run({"request": "q"})
    assert "too long" in out.result["error"]


class Scripted:
    def __init__(self, steps):
        self.steps = steps

    async def chat(self, *, model, messages, tools, thinking):
        return self.steps.pop(0)


async def test_several_asks_in_one_step_run_at_the_same_time():
    async def ask(agent_id, request, workspace):
        await asyncio.sleep(0.3)
        return AgentRun(f"{agent_id} says hi", [], [], [])

    tools = list((await tools_of(ask)).values())
    client = Scripted([ChatResult("", [ToolCall("a", "ask_calendar", {"request": "q"}), ToolCall("b", "ask_doer", {"request": "q"})]), ChatResult("Both said hi.")])
    began = time.monotonic()
    run = await run_agent(client=client, model="m", thinking="off", system="s", user="u", tools=tools)
    took = time.monotonic() - began
    assert run.answer == "Both said hi." and [s.call.name for s in run.steps] == ["ask_calendar", "ask_doer"] and took < 0.5  # not 0.6: they ran together


# --- the whole thing ---------------------------------------------------------------------------------------------------------------------------


async def chittu_on(rig):
    await team_ready(rig)
    await choose(rig, agent="/v1/agent/agents/chittu")
    on = await rig.client.put(CH, json={"enabled": True}, headers=headers())
    assert on.status_code == 200 and on.json()["enabled"] is True
    return on.json()


async def test_it_is_off_until_it_is_turned_on_and_names_its_team(rig):
    await connect(rig)
    state = (await rig.client.get(CH, headers=headers())).json()
    assert state["enabled"] is False and [t["tool"] for t in state["team"]] == ["ask_calendar", "ask_doer", "ask_inbox", "ask_matters", "ask_stories", "ask_people"]
    assert (await rig.client.put(CH, json={"enabled": True}, headers=headers())).json()["enabled"] is True
    assert (await rig.client.put(CH, json={"enabled": False}, headers=headers())).json()["enabled"] is False


async def test_a_message_about_one_thing_goes_straight_to_that_agent_with_no_orchestrator_call(rig):
    await chittu_on(rig)
    c = await start(rig, "sb")
    rig.script += [ChatResult("Two hearings tomorrow.")]
    before = len(rig.llm_log)
    turn = await say(rig, c["id"], "Which hearings are tomorrow in court?")
    assert turn["agentId"] == "cases" and turn["routedBy"] == "domain" and turn["answer"] == "Two hearings tomorrow."
    assert len(rig.llm_log) - before == 1  # one model call: nobody asked the orchestrator


async def test_a_wider_message_is_answered_by_chittu_asking_two_of_the_team_whose_runs_hang_under_its_own(rig):
    await chittu_on(rig)
    c = await start(rig, "sb")
    rig.script += [
        ChatResult("", [ToolCall("a", "ask_calendar", {"request": "What is on tomorrow and what is free?"}), ToolCall("b", "ask_doer", {"request": "Which calls are due?"})]),
        ChatResult("Tomorrow: a hearing at 11:00."),
        ChatResult("Calls due: Ramesh."),
        ChatResult("Tomorrow you have a hearing at 11:00, and you owe Ramesh a call."),
    ]
    before = len(rig.llm_log)
    turn = await say(rig, c["id"], "What is on tomorrow and do I owe anyone a call?")
    assert turn["agentId"] == "chittu" and turn["routedBy"] == "chittu" and turn["answer"] == "Tomorrow you have a hearing at 11:00, and you owe Ramesh a call."
    calls = rig.llm_log[before:]
    assert len(calls) == 4
    chittu_call = calls[0]
    assert set(chittu_call["tools"]) == {s.tool for s in SUB_AGENTS}  # Chittu has only the team to ask
    asked = [x for x in calls[1:3]]
    assert all(not any(t.startswith("ask_") for t in x["tools"]) for x in asked)  # one level deep: a sub-agent can't ask another
    assert {tuple(sorted(x["tools"]))[0] for x in asked} and any("day_agenda" in x["tools"] for x in asked) and any("find_items" in x["tools"] for x in asked)
    runs = (await rig.client.get("/v1/agent/agents/chittu/runs", headers=headers())).json()["items"]
    assert len(runs) == 1 and runs[0]["agentId"] == "chittu"
    tree = (await rig.client.get(f"/v1/agent/runs/{runs[0]['id']}", headers=headers())).json()
    assert tree["parentId"] is None and sorted(c["agentId"] for c in tree["children"]) == ["calendar", "doer"]
    assert [s["tool"] for s in tree["steps"]] == ["ask_calendar", "ask_doer"]
    child = (await rig.client.get(f"/v1/agent/runs/{tree['children'][0]['id']}", headers=headers())).json()
    assert child["parentId"] == tree["id"] and child["workspace"] == "sb" and child["trigger"] == "delegated"  # asked for S&B: stays in S&B


async def test_a_sub_agent_with_nothing_to_go_on_does_not_fail_the_turn(rig):
    from app.domain.llm import AiError

    await chittu_on(rig)
    c = await start(rig, "sb")
    rig.script += [
        ChatResult("", [ToolCall("a", "ask_calendar", {"request": "What is on tomorrow?"}), ToolCall("b", "ask_inbox", {"request": "What mail needs me?"})]),
        AiError("The model is down."),
        AiError("The model is down."),
        ChatResult("I couldn't reach either of them just now."),
    ]
    turn = await say(rig, c["id"], "What is on my agenda tomorrow and what mail needs me?")
    assert turn["agentId"] == "chittu" and turn["answer"] == "I couldn't reach either of them just now."


async def test_the_older_assistant_is_unchanged_while_chittu_is_off(rig):
    await team_ready(rig)
    c = await start(rig, "all")
    rig.script += [ChatResult("Call Hemla at 09:30.")]
    turn = await say(rig, c["id"], "What is on tomorrow and do I owe anyone a call?")
    assert turn["agentId"] == "daily-planner" and turn["routedBy"] != "chittu"
    assert C and Message  # (the ids the older tests rely on are the ones that answered)


# --- turning one of the team off, and the run as a tree ------------------------------------------------------------------------------------------


async def test_a_sub_agent_turned_off_is_not_offered_and_a_message_about_only_it_goes_to_chittu(rig):
    await chittu_on(rig)
    state = (await rig.client.put(CH, json={"off": ["cases"]}, headers=headers())).json()
    assert state["enabled"] is True and {t["agentId"]: t["on"] for t in state["team"]}["cases"] is False and sum(t["on"] for t in state["team"]) == 5  # the switch is left as it was
    bad = await rig.client.put(CH, json={"off": ["librarian"]}, headers=headers())
    assert bad.status_code == 422
    c = await start(rig, "sb")
    rig.script += [ChatResult("I can't look at hearings: Matters is turned off.")]
    before = len(rig.llm_log)
    turn = await say(rig, c["id"], "Which hearings are tomorrow in court?")
    assert turn["agentId"] == CHITTU_ID and turn["routedBy"] == "chittu"
    assert "ask_matters" not in rig.llm_log[before]["tools"] and "ask_doer" in rig.llm_log[before]["tools"]
    again = (await rig.client.put(CH, json={"off": []}, headers=headers())).json()
    assert all(t["on"] for t in again["team"])


async def test_a_run_a_sub_agent_was_asked_for_says_who_asked_in_its_own_list(rig):
    await chittu_on(rig)
    c = await start(rig, "sb")
    rig.script += [
        ChatResult("", [ToolCall("a", "ask_calendar", {"request": "What is on tomorrow?"})]),
        ChatResult("A hearing at 11:00."),
        ChatResult("Tomorrow: a hearing at 11:00."),
    ]
    await say(rig, c["id"], "What is on my agenda tomorrow and what mail needs me?")
    parent = (await rig.client.get("/v1/agent/agents/chittu/runs", headers=headers())).json()["items"][0]
    assert "parentId" not in parent
    child = (await rig.client.get("/v1/agent/agents/calendar/runs", headers=headers())).json()["items"][0]
    assert child["parentId"] == parent["id"] and child["trigger"] == "delegated"

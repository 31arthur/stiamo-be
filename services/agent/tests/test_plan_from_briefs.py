"""The day plan from briefs: the team's briefs are built from the records, merged, and one planning job places the work, checked as ever; without a model, or when the job's answer
doesn't hold up, code places it. Only when Chittu is on; off, the older planner is untouched."""

import json

import pytest

from app.domain.aijobs import Problem
from app.domain.dayplan import check_blocks
from app.domain.job_evals import SCORERS, SetScore
from app.domain.llm import ChatResult
from app.domain.planbrief import PLAN_DAY, check, fallback_plan, merge, rank, work_item

from .conftest import headers
from .test_agent_api import choose, connect
from .test_dayplans import GOOD, PLANS, generate, plan_script, planner_ready
from .test_planning import TOMORROW, fill

DAY = "2026-12-08"


def brief(**kw):
    base = {"day": DAY, "workspace": "", "fixed": [], "free": [[540, 660], [720, 1020]], "callWindows": [], "mail": [], "promised": [], "missing": [], "_busy": [[360, 540, "Busy"], [660, 720, "Hearing"], [1020, 1320, "Busy"]], "_calls": []}
    base.update(kw)
    base.setdefault("work", [])
    return base


def task(i, minutes=60, **kw):
    return work_item("task", {"id": i, "title": f"Task {i}", "estimate": minutes, **kw}, DAY)


def call(i, minutes=15, **kw):
    return work_item("followUp", {"id": i, "title": f"Call {i}", "duration": minutes, "due": {"date": DAY}, **kw}, DAY)


# --- the pieces, on their own ------------------------------------------------------------------------------------------------------------------


def test_work_is_ranked_by_promise_then_priority_then_how_long_it_has_waited():
    a, b, c, d = task("a", priority="low"), task("b", priority="high"), task("c", priority="high"), call("d")
    c["carried"] = 3
    d["promised"] = True
    assert [w["id"] for w in rank([a, b, c, d])] == ["d", "c", "b", "a"]


def test_the_briefs_merge_with_what_is_missing_named_and_a_promised_call_marked():
    f = call("f1")
    m = merge(DAY, "sb", {"source": "Calendar", "ok": True, "fixed": [], "free": [[540, 600]], "callWindows": []}, {"source": "Doer", "ok": True, "work": [task("t1"), f]},
              {"source": "Inbox", "ok": False, "missing": "it could not be read just now"}, {"source": "People", "ok": True, "promised": [{"kind": "followUp", "id": "f1", "title": "Call f1"}]})
    assert m["missing"] == [{"source": "Inbox", "why": "it could not be read just now"}] and m["mail"] == []
    assert [w["id"] for w in m["work"]] == ["f1", "t1"] and m["work"][0]["promised"] is True


def test_the_code_plan_places_the_work_in_order_around_the_day_and_keeps_calls_for_the_call_windows():
    b = brief(work=[task("t1", 90, priority="high"), call("f1"), task("t2", 60)], free=[[540, 660]], _busy=[[360, 540, "Busy"], [660, 1320, "Busy"]])
    plan = fallback_plan(b)
    assert [x["id"] for x in plan["blocks"]] == ["t1", "f1"] or [x["id"] for x in plan["blocks"]][0] == "t1"
    assert check_blocks(plan["blocks"], [tuple(x) for x in b["_busy"]]) == []
    assert all(x["by"] == "Doer" for x in plan["blocks"]) and any("Task t2" in n["text"] for n in plan["notes"])  # what had no room is said, not dropped
    only_calls = brief(work=[task("t1", 30), call("f1")], free=[], _busy=[[360, 600, "Busy"], [720, 1320, "Busy"]], _calls=[[600, 720, "Site visit"]], callWindows=[[600, 720, "Site visit"]])
    placed = {x["id"]: x for x in fallback_plan(only_calls)["blocks"]}
    assert set(placed) == {"f1"} and 600 <= placed["f1"]["start"] < 720  # the task has nowhere to go in a stretch where only calls fit


def test_a_promised_call_is_attributed_to_people():
    p = call("f1")
    p["promised"] = True
    assert fallback_plan(brief(work=[p]))["blocks"][0]["by"] == "People"


def test_the_plan_job_keeps_real_items_and_refuses_what_does_not_fit_or_is_empty():
    i = brief(work=[task("t1"), call("f1")])
    ok = check({"headline": "A day", "blocks": [{"kind": "task", "id": "t1", "start": 540, "duration": 60, "why": "due", "by": "doer"}, {"kind": "followUp", "id": "f1", "start": "12:00"}, {"kind": "task", "id": "ghost", "start": 800, "duration": 30}], "notes": [{"text": "x", "by": "Inbox"}]}, i)
    assert [b["id"] for b in ok.output["blocks"]] == ["t1", "f1"] and ok.output["blocks"][0]["by"] == "Doer" and ok.output["blocks"][1]["start"] == 720
    assert ok.output["blocks"][1]["duration"] == 15 and ok.dropped and ok.output["notes"] == [{"text": "x", "by": "Inbox"}]  # the item's own length; the invented one dropped
    with pytest.raises(Problem, match="Hearing"):
        check({"blocks": [{"kind": "task", "id": "t1", "start": 650, "duration": 60}]}, i)  # over the hearing
    with pytest.raises(Problem, match="Nothing was placed"):
        check({"blocks": []}, i)
    with pytest.raises(Problem, match="list"):
        check({"blocks": "all of them"}, i)
    assert check({"blocks": []}, brief()).output["blocks"] == []  # nothing to place is fine


def test_the_plan_day_test_set_loads_and_scores_and_a_good_plan_beats_a_bad_one():
    from app.scripts.eval_jobs import load

    cases = load("plan_day")
    assert len(cases) >= 5
    for c in cases:
        PLAN_DAY.render(c["input"])  # every case is a valid input for the job
        got = fallback_plan(c["input"])  # the code plan is the floor: it must pass its own test set
        s = SCORERS["plan_day"](c["name"], got, c["expect"])
        assert s.got == s.points, (c["name"], s.misses)
    first = cases[0]
    bad = SCORERS["plan_day"]("bad", {"blocks": [{"kind": "task", "id": "t1", "title": "x", "start": 600, "duration": 60}]}, first["expect"])
    assert bad.got < bad.points and SetScore("plan_day", "m", [bad]).agreement < 1


# --- the whole thing ---------------------------------------------------------------------------------------------------------------------------


async def chittu_on(rig):
    assert (await rig.client.put("/v1/agent/chittu", json={"enabled": True}, headers=headers())).json()["enabled"] is True


def model_says(rig, blocks, **kw):
    rig.script += [ChatResult(json.dumps({"headline": "A full day.", "summary": "Two things placed.", "blocks": blocks, "notes": [], **kw}))]


async def test_with_chittu_on_the_model_places_the_work_and_the_plan_says_who_saw_what(rig):
    await planner_ready(rig)
    await chittu_on(rig)
    model_says(rig, [{"kind": "followUp", "id": "f1", "start": 570, "duration": 15, "why": "due today", "by": "Doer"}, {"kind": "task", "id": "t1", "start": 660, "duration": 90, "why": "high priority, due today", "by": "Doer"}])
    before = len(rig.llm_log)
    out = (await generate(rig, day=TOMORROW)).json()
    assert out["status"] == "proposed" and [(b["id"], b["from"], b["to"]) for b in out["blocks"]] == [("f1", "09:30", "09:45"), ("t1", "11:00", "12:30")]
    assert len(rig.llm_log) - before == 1  # one planning call: the team gave briefs, nobody was asked in words
    assert rig.llm_log[before]["tools"] == [] and "Draft the rejoinder" in rig.llm_log[before]["last"]
    for line in ("Calendar:", "Doer:", "A full day."):
        assert line in out["briefing"]
    card = out["card"]
    assert card["kind"] == "briefing" and {i.get("by") for s in card["sections"] for i in s["items"]} >= {"Calendar", "Doer"}
    assert rig.data.saved == []  # still books nothing until it is approved
    done = (await rig.client.post(f"{PLANS}/{out['id']}/apply", headers=headers())).json()
    assert done["booked"] == 2


async def test_a_model_answer_that_does_not_fit_is_tried_again_then_the_code_plans(rig):
    await planner_ready(rig)
    await chittu_on(rig)
    over_the_hearing = [{"kind": "task", "id": "t1", "start": 605, "duration": 90}]
    model_says(rig, over_the_hearing)
    model_says(rig, over_the_hearing)
    out = (await generate(rig, day=TOMORROW)).json()
    ids = [b["id"] for b in out["blocks"]]
    assert "t1" in ids and out["status"] == "proposed"
    placed = {b["id"]: b for b in out["blocks"]}
    assert not (placed["t1"]["from"] < "11:00" and placed["t1"]["to"] > "10:00")  # the hearing is at 10:00, whatever the model said
    assert "Calendar:" in out["briefing"]


async def test_without_a_model_the_code_plans_from_the_same_briefs(rig):
    fill(rig)  # no key, no model chosen
    await chittu_on(rig)
    out = (await generate(rig, day=TOMORROW)).json()
    assert {b["id"] for b in out["blocks"]} >= {"t1", "f1"} and "Doer:" in out["briefing"]
    assert rig.llm_log == []


async def test_a_workspace_plan_from_briefs_places_only_that_workspaces_work(rig):
    fill(rig)
    await connect(rig)
    await choose(rig, agent="/v1/agent/agents/daily-planner")
    await chittu_on(rig)
    out = (await generate(rig, day=TOMORROW, workspace="sb")).json()
    assert out["workspace"] == "sb" and out["status"] == "proposed"


async def test_with_chittu_off_the_older_planner_still_makes_the_plan(rig):
    await planner_ready(rig)
    plan_script(rig, GOOD)
    out = (await generate(rig, day=TOMORROW)).json()
    assert [(b["id"], b["from"]) for b in out["blocks"]] == [("f1", "09:30"), ("t1", "11:00")] and "Calendar:" not in out["briefing"]

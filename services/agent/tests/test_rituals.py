"""The daily rituals: start the day with what must happen, close it, look back over the week; what a day can hold; what has been carried too often."""

from app.domain.actionitems import ActionItem
from app.domain.rituals import CARRY_LIMIT, capacity, carried, free_minutes, must_decide, planned_minutes

from .conftest import headers
from .test_actions import PLANNER, T, fill
from .test_agent_api import choose, connect

AI = "/v1/agent/action-items"
DAY = "/v1/agent/day"


def item(ref, kind="task", day=None, due=None, start=None, duration=None, status="open", fixed=False):
    return ActionItem(ref, kind, ref, "personal", day, start, duration, due, status, "normal", fixed)


def test_something_is_carried_for_each_push_to_another_day_and_each_day_overdue():
    assert carried(0, 0) == 0 and carried(2, 0) == 2 and carried(1, 4) == 5 and carried(-1, -3) == 0
    assert must_decide(CARRY_LIMIT) and not must_decide(CARRY_LIMIT - 1)


def test_what_is_planned_is_the_open_work_due_today_or_before_that_has_no_time_of_its_own():
    items = [
        item("a", "task", due="2026-12-06", duration=45),
        item("b", "call", due="2026-12-01"),  # overdue: a call is 15 minutes unless said
        item("c", "task", day="2026-12-06", start=600, duration=60),  # has its time: already busy time
        item("d", "task", due="2026-12-07", duration=30),  # tomorrow
        item("e", "meeting", day="2026-12-06", duration=60),  # something to be at, not work
        item("f", "task", due="2026-12-06", duration=30, status="done"),
        item("g", "message", due="2026-12-06"),  # a message is 5 minutes
    ]
    assert planned_minutes(items, "2026-12-06") == 45 + 15 + 5


def test_free_time_is_counted_from_now_and_a_day_that_cannot_hold_its_work_says_so():
    windows = [(360, 600), (660, 720)]
    assert free_minutes(windows, 0) == 300 and free_minutes(windows, 540) == 60 + 60 and free_minutes(windows, 900) == 0
    assert capacity(100, 300)["state"] == "ok" and capacity(250, 300)["state"] == "tight"
    over = capacity(400, 300)
    assert over["state"] == "over" and over["overBy"] == 100


async def ready(rig):
    fill(rig)
    await connect(rig)
    await choose(rig, agent=PLANNER)


async def listed(rig):
    return {i["ref"]: i for i in (await rig.client.get(AI, headers=headers())).json()["items"]}


async def test_what_has_been_pushed_to_another_day_is_counted_and_an_undo_takes_it_back(rig):
    await ready(rig)
    assert "carried" not in (await listed(rig))["task:t2"]
    changes = []
    for _ in range(3):
        r = await rig.client.post(f"{AI}/task:t2/act", json={"action": "move", "to": "tomorrow"}, headers=headers())
        assert r.status_code == 200, r.text
        changes.append(r.json()["changesetId"])
    assert (await listed(rig))["task:t2"]["carried"] == 3
    await rig.client.post(f"{AI}/changes/{changes[-1]}/undo", headers=headers())
    assert (await listed(rig))["task:t2"].get("carried", 0) == 2  # the undone push does not count


async def test_the_day_is_started_with_up_to_three_must_dos_and_closed_with_how_it_went(rig):
    await ready(rig)
    first = (await rig.client.get(DAY, headers=headers())).json()
    assert first["startedAt"] is None and first["mustDo"] == [] and first["limits"] == {"mustDo": 3, "carry": 3}
    assert first["capacity"]["plannedMinutes"] >= 20 and {"freeMinutes", "overBy", "state"} <= set(first["capacity"])
    too_many = await rig.client.post(f"{DAY}/start", json={"mustDo": ["task:t1", "task:t2", "followUp:f1", "task:t3"]}, headers=headers())
    assert too_many.status_code == 422
    nothing = await rig.client.post(f"{DAY}/start", json={"mustDo": ["task:nope"]}, headers=headers())
    assert nothing.status_code == 422
    started = (await rig.client.post(f"{DAY}/start", json={"mustDo": ["task:t2", "followUp:f1"]}, headers=headers())).json()
    assert started["startedAt"] and [(m["ref"], m["state"]) for m in started["mustDo"]] == [("task:t2", "open"), ("followUp:f1", "open")]
    await rig.client.post(f"{AI}/task:t2/act", json={"action": "complete"}, headers=headers())
    assert [m["state"] for m in (await rig.client.get(DAY, headers=headers())).json()["mustDo"]] == ["done", "open"]
    closed = (await rig.client.post(f"{DAY}/close", headers=headers())).json()
    assert closed["closedAt"] and closed["summary"]["mustDone"] == 1 and closed["summary"]["mustTotal"] == 2 and closed["summary"]["done"] >= 1
    again = (await rig.client.post(f"{DAY}/start", json={"mustDo": ["followUp:f1"]}, headers=headers())).json()  # starting again changes the choice, keeps the first time
    assert again["startedAt"] == started["startedAt"] and again["closedAt"] is None and len(again["mustDo"]) == 1


async def test_the_week_counts_what_was_finished_dropped_and_pushed_and_names_what_is_stuck(rig):
    await ready(rig)
    await rig.client.post(f"{DAY}/start", json={"mustDo": ["task:t2"]}, headers=headers())
    await rig.client.post(f"{AI}/task:t2/act", json={"action": "complete"}, headers=headers())
    await rig.client.post(f"{AI}/followUp:f1/act", json={"action": "cancel"}, headers=headers())
    for _ in range(3):
        await rig.client.post(f"{AI}/task:t1/act", json={"action": "move", "to": "tomorrow"}, headers=headers())
    week = (await rig.client.get(f"{DAY}/review", headers=headers())).json()
    assert week["totals"]["done"] == 1 and week["totals"]["dropped"] == 1 and week["totals"]["moved"] == 3
    assert week["started"] == 1 and week["closed"] == 0 and len(week["grid"]) == 7 and week["grid"][-1]["day"] == T and week["grid"][-1]["started"] is True
    assert [(s["ref"], s["carried"]) for s in week["stuck"]] == [("task:t1", 3)]


async def test_something_can_be_handed_to_someone_and_is_checked_on_later(rig):
    await ready(rig)
    r = await rig.client.post(f"{AI}/task:t2/hand-over", json={"to": "  Ramesh "}, headers=headers())
    assert r.status_code == 200 and r.json()["did"].startswith("Handed over to Ramesh") and r.json()["followUp"].startswith("message:")
    now = await listed(rig)
    assert "task:t2" not in now and r.json()["followUp"] in now and now[r.json()["followUp"]]["title"] == "Check that Ramesh did: File the receipts"
    assert (await rig.client.post(f"{AI}/task:t1/hand-over", json={"to": " "}, headers=headers())).status_code == 422


async def test_many_things_can_be_dropped_at_once_and_put_back_at_once(rig):
    await ready(rig)
    r = await rig.client.post(f"{AI}/bulk", json={"refs": ["task:t2", "followUp:f1"], "action": "cancel"}, headers=headers())
    assert r.status_code == 200 and r.json()["done"] == 2 and r.json()["changesetId"]
    now = await listed(rig)
    assert "task:t2" not in now and "followUp:f1" not in now
    await rig.client.post(f"{AI}/changes/{r.json()['changesetId']}/undo", headers=headers())
    back = await listed(rig)
    assert "task:t2" in back and "followUp:f1" in back
    assert (await rig.client.post(f"{AI}/bulk", json={"refs": ["task:t2"], "action": "explode"}, headers=headers())).status_code == 422

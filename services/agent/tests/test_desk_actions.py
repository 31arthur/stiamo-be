"""What the owner can do from a bot's desk beyond taking a line off: put it off until tomorrow, move it up or later in the walking list, skip the next scheduled
send, and answer (or drop) the planner's short questions."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.presentation.deps import chittu_run

from .conftest import headers
from .test_actions import WHO, fill
from .test_agent_api import connect
from .test_availability import day, planner, script
from .test_bot_desk import BOTS, bot, desk
from .test_dayplans import PLANS, planner_ready
from .test_leaks import evening
from .test_planning import TOMORROW
from .test_workspace_plans import SB, own, plan


async def post(rig, path, body):
    return await rig.client.post(f"{BOTS}{path}", json=body, headers=headers())


async def test_a_line_that_waits_on_you_can_be_put_off_until_tomorrow_and_undo_brings_it_back(rig):
    await planner_ready(rig)
    own(rig)
    general = await bot(rig, "123:abc", 555)
    plan(rig, SB)
    a = (await rig.client.post(f"{PLANS}/generate", json={"day": TOMORROW, "workspace": "sb"}, headers=headers())).json()
    done = await post(rig, f"/{general['id']}/snooze", {"kind": "plan", "id": a["id"]})
    assert done.status_code == 200 and done.json()["snoozed"] == 1 and done.json()["until"]
    assert (await desk(rig, general))["waiting"] == []  # hidden for now…
    assert next(p for p in (await rig.client.get(PLANS, headers=headers())).json()["plans"] if p["id"] == a["id"])["status"] == "proposed"  # …but still open where it lives
    await post(rig, "/undo", {"steps": done.json()["undo"]})
    assert [e["id"] for e in (await desk(rig, general))["waiting"]] == [a["id"]]


async def test_only_what_asks_something_of_the_owner_can_be_put_off(rig):
    general = await bot(rig, "123:abc", 555)
    refused = await post(rig, f"/{general['id']}/snooze", {"kind": "schedule", "id": "chittu-morning"})
    assert refused.status_code == 422
    assert (await post(rig, f"/{general['id']}/snooze", {"kind": "plan", "id": "nope"})).status_code == 404


async def walking(rig, general):
    fill(rig)
    await connect(rig)
    await chittu_run(rig.app, WHO, "morning")()
    return (await desk(rig, general))["walking"]


async def test_a_waiting_thing_moves_up_to_be_next_or_later_to_the_end_and_undo_puts_it_back(rig):
    general = await bot(rig, "123:abc", 555)
    lines = await walking(rig, general)
    assert len(lines) >= 3
    order = [e["id"] for e in lines]
    last = order[-1]
    up = await post(rig, f"/{general['id']}/move", {"id": last, "where": "up"})
    assert up.status_code == 200
    after = [e["id"] for e in (await desk(rig, general))["walking"]]
    assert set(after) == set(order) and after[0] == last or after[1] == last  # the one on show stays first, or nothing is on show yet
    assert after != order
    await post(rig, "/undo", {"steps": up.json()["undo"]})
    assert [e["id"] for e in (await desk(rig, general))["walking"]] == order
    first_waiting = order[0]
    later = await post(rig, f"/{general['id']}/move", {"id": first_waiting, "where": "later"})
    assert later.status_code == 200 and [e["id"] for e in (await desk(rig, general))["walking"]][-1] == first_waiting
    assert (await post(rig, f"/{general['id']}/move", {"id": first_waiting, "where": "sideways"})).status_code == 422


def pin(rig, days=0, hour=10):
    """The app's clock at `hour` o'clock in the owner's day (Asia/Kolkata), `days` from today."""
    ist = ZoneInfo("Asia/Kolkata")
    rig.app.state.clock = lambda: (datetime.now(UTC).astimezone(ist).replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=days)).astimezone(UTC)


async def test_a_scheduled_send_can_be_skipped_once_and_carries_on_after(rig):
    general = await bot(rig, "123:abc", 555)
    fill(rig)
    await connect(rig)
    pin(rig, 0, 10)
    skipped = await post(rig, f"/{general['id']}/skip-next", {"id": "chittu-morning"})  # the next good morning is tomorrow at six
    assert skipped.status_code == 200
    lines = {e["id"]: e for e in (await desk(rig, general))["scheduled"]}
    assert lines["chittu-morning"]["state"] == "skipping the next one" and lines["chittu-night"]["state"] == "scheduled"
    pin(rig, 1, 6)  # tomorrow, six o'clock: the skipped good morning makes no list
    await chittu_run(rig.app, WHO, "morning")()
    assert (await rig.client.get("/v1/agent/queue", headers=headers())).json()["queue"] is None
    pin(rig, 2, 6)  # the day after, it carries on
    await chittu_run(rig.app, WHO, "morning")()
    assert (await rig.client.get("/v1/agent/queue", headers=headers())).json()["queue"] is not None
    assert {e["id"]: e for e in (await desk(rig, general))["scheduled"]}["chittu-morning"]["state"] == "scheduled"


async def test_undoing_a_skip_puts_the_send_back(rig):
    general = await bot(rig, "123:abc", 555)
    pin(rig, 0, 10)
    skipped = await post(rig, f"/{general['id']}/skip-next", {"id": "chittu-night"})  # tonight at ten
    assert {e["id"]: e for e in (await desk(rig, general))["scheduled"]}["chittu-night"]["state"] == "skipping the next one"
    await post(rig, "/undo", {"steps": skipped.json()["undo"]})
    assert {e["id"]: e for e in (await desk(rig, general))["scheduled"]}["chittu-night"]["state"] == "scheduled"
    assert (await post(rig, f"/{general['id']}/skip-next", {"id": "chittu-nothing"})).status_code == 404


async def test_the_evening_plan_is_not_made_on_a_day_it_was_skipped(rig):
    bot_ = await planner(rig)
    day(rig)
    await rig.client.put(f"{PLANS}/settings", json={"enabled": True, "time": "21:00", "timezone": "Asia/Kolkata", "workspaces": ["sb"]}, headers=headers())
    pin(rig, 0, 10)
    skipped = await post(rig, f"/{bot_['id']}/skip-next", {"id": "evening-sb"})  # tonight at nine
    assert skipped.status_code == 200, skipped.text
    assert await evening(rig) == []  # the run that night makes nothing
    await post(rig, "/undo", {"steps": skipped.json()["undo"]})
    script(rig, "followUp", "f-sb", 600)
    assert len(await evening(rig)) == 1


async def test_a_question_about_an_event_is_on_the_planners_desk_and_can_be_dropped_and_put_back(rig):
    bot_ = await planner(rig)
    day(rig)
    script(rig, "followUp", "f-sb", 600)
    await evening(rig)
    waiting = (await desk(rig, bot_))["waiting"]
    questions = [e for e in waiting if e["kind"] == "question"]
    assert len(questions) == 1 and "Visit hospital" in questions[0]["title"] and questions[0]["workspace"] == "sb"
    gone = await post(rig, f"/{bot_['id']}/remove", {"kind": "question", "id": questions[0]["id"]})
    assert gone.status_code == 200 and [e for e in (await desk(rig, bot_))["waiting"] if e["kind"] == "question"] == []
    await post(rig, "/undo", {"steps": gone.json()["undo"]})
    assert [e["id"] for e in (await desk(rig, bot_))["waiting"] if e["kind"] == "question"] == [questions[0]["id"]]

"""The carry rule, enforced: something put off three times can't be put off again, wherever it is asked from (the app, a bulk move, the phone), only done,
dropped or handed over. And a day that is already full gives a new task tomorrow's date."""

from datetime import date, timedelta

from app.domain.llm import ChatResult, ToolCall

from .conftest import headers
from .test_actions import WHO, T, fill, service
from .test_agent_api import choose, connect
from .test_alerts import press
from .test_channels import send, telegram
from .test_planning import PLANNER, TOMORROW

AI = "/v1/agent/action-items"


async def ready(rig):
    fill(rig)
    await connect(rig)
    await choose(rig, agent=PLANNER)


async def put_off(rig, ref="task:t2", times=3):
    for _ in range(times):
        r = await rig.client.post(f"{AI}/{ref}/act", json={"action": "move", "to": "tomorrow"}, headers=headers())
        assert r.status_code == 200, r.text


async def test_something_put_off_three_times_cannot_be_put_off_again_but_can_be_done_or_dropped(rig):
    await ready(rig)
    await put_off(rig)
    again = await rig.client.post(f"{AI}/task:t2/act", json={"action": "move", "to": "tomorrow"}, headers=headers())
    assert again.status_code == 422 and "put off 3 times" in again.json()["error"]["message"] and "Do it, drop it or hand it over" in again.json()["error"]["message"]
    snooze = await rig.client.post(f"{AI}/task:t2/act", json={"action": "snooze", "to": "tomorrow"}, headers=headers())
    assert snooze.status_code == 422  # snoozing is putting off too
    other = await rig.client.post(f"{AI}/task:t1/act", json={"action": "move", "to": "tomorrow"}, headers=headers())
    assert other.status_code == 200  # only what has been put off often enough
    assert (await rig.client.post(f"{AI}/task:t2/act", json={"action": "complete"}, headers=headers())).status_code == 200


async def test_a_stuck_thing_is_not_moved_by_a_whole_day_being_moved_and_the_plan_says_why(rig):
    await ready(rig)
    await put_off(rig)
    svc, s, session = await service(rig)
    try:
        later = (date.fromisoformat(TOMORROW) + timedelta(days=7)).isoformat()
        preview = await svc.preview_move(WHO, "", to=later, day=TOMORROW)  # t2 was put off to tomorrow, three times
        stays = {x["ref"]: x for x in preview["staying"]}
        assert "task:t2" in stays and "put off 3 times" in str(stays["task:t2"])
        assert preview["willMove"] == 0 and len(preview["staying"]) == 1  # the one thing due then is the stuck one
    finally:
        await s.rollback()
        await session.__aexit__(None, None, None)


async def test_on_the_phone_a_stuck_item_offers_drop_it_and_not_a_later_day(rig):
    await ready(rig)
    c = await telegram(rig, agent="daily-planner")
    await send(rig, c, f"/start {c['pairingCode']}", chat=555, update=1)
    await put_off(rig)
    rig.telegram.sent.clear()
    rig.telegram.keyboards.clear()
    rig.script += [ChatResult("", [ToolCall("q1", "set_queue", {"title": "Today", "mode": "replace", "items": [{"ref": "task:t2"}]})]), ChatResult("Say stop whenever you like.")]
    await send(rig, c, "Walk me through File the receipts", chat=555, update=2)
    shown = next(t for _, t in rig.telegram.sent if "File the receipts" in t)
    assert "Put off 3 times" in shown
    buttons = {b["text"]: b["callback_data"] for row in rig.telegram.keyboards[1] for b in row}
    assert "✖️ Drop it" in buttons and not any("tomorrow" in t.lower() or "later" in t.lower() for t in buttons)
    assert all(len(d.encode()) <= 64 for d in buttons.values())
    await press(rig, c, buttons["✖️ Drop it"], update=3)
    assert "dropped" in rig.telegram.edits[-1][2]
    assert "task:t2" not in {i["ref"] for i in (await rig.client.get(AI, headers=headers())).json()["items"]}  # it is cancelled


async def propose_task(rig, args):
    rig.script += [ChatResult("", [ToolCall("c0", "add_task", args)]), ChatResult("I've proposed it. Approve to save.")]
    return (await rig.client.post(f"{PLANNER}/chat", json={"message": "add it"}, headers=headers())).json()["found"][0]


async def test_a_new_task_made_by_the_assistant_goes_to_tomorrow_when_today_is_already_full(rig):
    fill(rig)
    rig.data.tables["tasks"].append({"id": "big", "title": "Everything else", "dueDate": T, "estimate": 1200, "outcome": {"status": "open"}})  # a day that can't hold more
    await connect(rig)
    await choose(rig, agent=PLANNER)
    card = await propose_task(rig, {"title": "Buy stamps"})
    assert any("today is already full" in line for line in card["lines"])
    named = await propose_task(rig, {"title": "Buy ink", "due": T})
    assert not any("already full" in line for line in named["lines"])  # a day the owner named is theirs


async def test_a_new_task_keeps_today_when_today_has_room(rig):
    fill(rig)
    rig.data.tables["tasks"] = []
    rig.data.tables["follow-ups"] = []
    rig.data.tables["meetings"] = []
    rig.data.extra_hearings = []
    await connect(rig)
    await choose(rig, agent=PLANNER)
    card = await propose_task(rig, {"title": "Buy stamps"})
    assert not any("already full" in line for line in card["lines"])

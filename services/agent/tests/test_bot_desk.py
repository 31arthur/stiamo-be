"""The bot desk: what each bot holds for the owner, from every place it lives, and only the bot it belongs to."""

from app.domain.botdesk import entry, route

from .conftest import headers
from .test_channels import send, telegram
from .test_dayplans import PLANS, planner_ready
from .test_planning import TOMORROW
from .test_workspace_plans import FSA, SB, own, plan

BOTS = "/v1/agent/bots"
GENERAL = {"id": "g", "workspace": None, "role": "assistant"}
SB_PLAN = {"id": "sp", "workspace": "sb", "role": "planner"}
SB_ALL = {"id": "sa", "workspace": "sb", "role": "assistant"}
FSA_MAIL = {"id": "fm", "workspace": "fsa", "role": "mail"}


def test_a_thing_goes_to_its_workspaces_bot_for_that_purpose_else_its_everything_bot_else_the_general_bot():
    bots = [GENERAL, SB_PLAN, SB_ALL, FSA_MAIL]
    assert route(bots, "sb", "planner") == (["sp"], True)
    assert route(bots, "sb", "mail") == (["sa"], True)  # no mail bot: the workspace's everything-bot
    assert route(bots, "fsa", "planner") == (["g"], False)  # FSA has only a mail bot: the general bot plans for it
    assert route(bots, None, "assistant") == (["g"], False)
    assert route([SB_PLAN], "fsa", "planner") == ([], False)  # never another workspace's bot


def test_a_line_on_a_desk_is_clipped_and_always_has_every_field():
    line = entry("alert", "a1", "x" * 500, why="y" * 500)
    assert len(line["title"]) == 200 and len(line["why"]) == 200 and line["group"] == "waiting" and line["workspace"] == "" and line["since"] is None


async def bot(rig, token, chat, workspace=None, role="assistant", update=1):
    body = {"botToken": token, **({"workspace": workspace, "role": role} if workspace else {})}
    r = await rig.client.post("/v1/agent/channels/telegram", json=body, headers=headers())
    assert r.status_code == 201, r.text
    c = r.json()
    await send(rig, c, f"/start {c['pairingCode']}", chat=chat, update=update)
    return c


async def test_each_bot_holds_the_plans_of_its_own_workspace_and_the_general_bot_the_rest(rig):
    await planner_ready(rig)
    own(rig)
    general = await bot(rig, "123:abc", 555)
    sb = await bot(rig, "456:def", 888, "sb", "planner")
    plan(rig, SB)
    a = (await rig.client.post(f"{PLANS}/generate", json={"day": TOMORROW, "workspace": "sb"}, headers=headers())).json()
    plan(rig, FSA)
    b = (await rig.client.post(f"{PLANS}/generate", json={"day": TOMORROW, "workspace": "fsa"}, headers=headers())).json()
    listed = (await rig.client.get(BOTS, headers=headers())).json()["bots"]
    by = {x["id"]: x for x in listed}
    assert by[sb["id"]]["scope"] == "sb" and by[sb["id"]]["roleLabel"] == "Daily plan" and by[general["id"]]["scope"] == "all"
    mine = (await rig.client.get(f"{BOTS}/{sb['id']}/queue", headers=headers())).json()
    other = (await rig.client.get(f"{BOTS}/{general['id']}/queue", headers=headers())).json()
    assert [e["id"] for e in mine["groups"]["waiting"]] == [a["id"]]  # S&B's plan is on S&B's bot, and only there
    assert [e["id"] for e in other["groups"]["waiting"]] == [b["id"]]  # FSA has no bot of its own, so the general bot carries its plan
    assert by[sb["id"]]["counts"]["waiting"] == 1 and by[general["id"]]["total"] >= 1


async def test_what_a_bot_will_send_by_itself_is_on_its_desk_as_scheduled(rig):
    await planner_ready(rig)
    general = await bot(rig, "123:abc", 555)
    await rig.client.put(f"{PLANS}/settings", json={"enabled": True, "time": "21:30", "timezone": "Asia/Kolkata", "channels": True}, headers=headers())
    desk = (await rig.client.get(f"{BOTS}/{general['id']}/queue", headers=headers())).json()
    titles = [e["title"] for e in desk["groups"]["scheduled"]]
    assert "Good morning at 06:00" in titles and "Good night at 22:00" in titles
    assert desk["bot"]["scope"] == "all" and set(desk["groups"]) == {"waiting", "walking", "scheduled", "failed"}


async def test_a_bot_that_is_not_yours_has_no_desk(rig):
    await telegram(rig)
    assert (await rig.client.get(f"{BOTS}/nope/queue", headers=headers())).status_code == 404


async def desk(rig, c):
    return (await rig.client.get(f"{BOTS}/{c['id']}/queue", headers=headers())).json()["groups"]


async def test_a_plan_taken_off_a_desk_is_closed_and_comes_back_on_undo(rig):
    await planner_ready(rig)
    own(rig)
    general = await bot(rig, "123:abc", 555)
    plan(rig, SB)
    a = (await rig.client.post(f"{PLANS}/generate", json={"day": TOMORROW, "workspace": "sb"}, headers=headers())).json()
    gone = await rig.client.post(f"{BOTS}/{general['id']}/remove", json={"kind": "plan", "id": a["id"]}, headers=headers())
    assert gone.status_code == 200 and gone.json()["removed"] == 1
    assert (await desk(rig, general))["waiting"] == []
    assert next(p for p in (await rig.client.get(PLANS, headers=headers())).json()["plans"] if p["id"] == a["id"])["status"] == "dismissed"
    again = await rig.client.post(f"{BOTS}/{general['id']}/remove", json={"kind": "plan", "id": a["id"]}, headers=headers())
    assert again.status_code == 404  # not on the desk any more
    back = await rig.client.post(f"{BOTS}/undo", json={"steps": gone.json()["undo"]}, headers=headers())
    assert back.json() == {"restored": 1} and [e["id"] for e in (await desk(rig, general))["waiting"]] == [a["id"]]


async def test_clearing_what_waits_closes_every_line_and_undo_puts_them_all_back(rig):
    await planner_ready(rig)
    own(rig)
    general = await bot(rig, "123:abc", 555)
    for ws, blocks in (("sb", SB), ("fsa", FSA)):
        plan(rig, blocks)
        await rig.client.post(f"{PLANS}/generate", json={"day": TOMORROW, "workspace": ws}, headers=headers())
    assert len((await desk(rig, general))["waiting"]) == 2
    cleared = (await rig.client.post(f"{BOTS}/{general['id']}/clear", json={"group": "waiting"}, headers=headers())).json()
    assert cleared["removed"] == 2 and (await desk(rig, general))["waiting"] == []
    await rig.client.post(f"{BOTS}/undo", json={"steps": cleared["undo"]}, headers=headers())
    assert len((await desk(rig, general))["waiting"]) == 2
    for bad in ("scheduled", "nonsense"):
        assert (await rig.client.post(f"{BOTS}/{general['id']}/clear", json={"group": bad}, headers=headers())).status_code == 422


async def test_failed_deliveries_are_marked_seen_per_bot_and_undo_shows_them_again(rig):
    await planner_ready(rig)
    general = await bot(rig, "123:abc", 555)
    await rig.app.state.deliveries.add("u1", "message", "telegram", "@stiamo_bot", False, error="chat not found", summary="Good morning")
    assert [e["title"] for e in (await desk(rig, general))["failed"]] == ["Good morning"]
    cleared = (await rig.client.post(f"{BOTS}/{general['id']}/clear", json={"group": "failed"}, headers=headers())).json()
    assert cleared["removed"] == 1 and (await desk(rig, general))["failed"] == []
    await rig.client.post(f"{BOTS}/undo", json={"steps": cleared["undo"]}, headers=headers())
    assert len((await desk(rig, general))["failed"]) == 1
    # clearing is kept with the settings, and saving the evening plan's settings does not forget it
    await rig.client.post(f"{BOTS}/{general['id']}/clear", json={"group": "failed"}, headers=headers())
    await rig.client.put(f"{PLANS}/settings", json={"enabled": True, "time": "21:30", "timezone": "Asia/Kolkata", "channels": True}, headers=headers())
    assert (await desk(rig, general))["failed"] == []


async def test_a_list_cleared_from_the_desk_stops_being_walked_and_can_be_put_back(rig):
    from app.presentation.deps import chittu_run

    from .test_actions import WHO, fill
    from .test_agent_api import connect

    fill(rig)
    await connect(rig)
    general = await bot(rig, "123:abc", 555)
    await chittu_run(rig.app, WHO, "morning")()
    walking = (await desk(rig, general))["walking"]
    assert len(walking) >= 2
    one = await rig.client.post(f"{BOTS}/{general['id']}/remove", json={"kind": "walking", "id": walking[0]["id"]}, headers=headers())
    assert one.status_code == 200 and len((await desk(rig, general))["walking"]) == len(walking) - 1
    await rig.client.post(f"{BOTS}/undo", json={"steps": one.json()["undo"]}, headers=headers())
    assert len((await desk(rig, general))["walking"]) == len(walking)
    cleared = (await rig.client.post(f"{BOTS}/{general['id']}/clear", json={"group": "walking"}, headers=headers())).json()
    assert cleared["removed"] == len(walking) and (await desk(rig, general))["walking"] == []
    await rig.client.post(f"{BOTS}/undo", json={"steps": cleared["undo"]}, headers=headers())
    assert len((await desk(rig, general))["walking"]) == len(walking)


async def test_undo_refuses_what_the_desk_did_not_do(rig):
    await telegram(rig)
    assert (await rig.client.post(f"{BOTS}/undo", json={"steps": [{"op": "delete-everything", "id": "x"}]}, headers=headers())).status_code == 422

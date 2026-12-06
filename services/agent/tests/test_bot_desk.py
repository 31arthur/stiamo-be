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

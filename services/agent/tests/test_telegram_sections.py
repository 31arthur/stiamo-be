"""Telegram, with Chittu: a plan from briefs is one message in the team's sections (each with a button that asks that one), and a slow answer says who is being asked and then
becomes the answer. Older plans and older buttons are exactly as they were."""

from app.application.dayplans import plan_buttons
from app.application.progress import Progress, asking, watching
from app.domain.llm import ChatResult, ToolCall
from app.domain.phone import by_source, render, strip_markup
from app.domain.planbrief import plan_sources

from .conftest import headers
from .test_alerts import press
from .test_channels import send, telegram
from .test_dayplans import PLANS
from .test_planning import TOMORROW
from .test_workspace_plans import evening, own, pair, planner_ready

CARD = {
    "kind": "briefing", "date": "2026-12-08", "headline": "A hearing, then the rejoinder", "free": [],
    "sections": [
        {"kind": "fixed", "title": "Fixed", "items": [{"type": "hearing", "id": "h1", "time": "10:00", "title": "Hearing: Arguments", "by": "Calendar"}]},
        {"kind": "work", "title": "Work to do", "items": [{"type": "task", "id": "t1", "time": "11:00–12:30", "title": "Draft the rejoinder", "by": "Doer"}]},
        {"kind": "calls", "title": "Calls to make", "items": [{"type": "followUp", "id": "f1", "time": "09:30–09:45", "title": "Call Ramesh", "channel": "call", "by": "People"}]},
        {"kind": "attention", "title": "Needs your attention", "items": [{"type": "note", "note": "The bank wants the 2023 ITR", "by": "Inbox"}, {"type": "note", "note": "No room for the court fee", "by": "Doer"}]},
    ],
}


# --- the message --------------------------------------------------------------------------------------------------------------------------------


def test_a_plan_from_briefs_is_one_message_in_the_teams_sections_in_the_teams_order():
    text = strip_markup(render("", [CARD], 4000, "Daily planner", "telegram", title="Plan ·"))
    order = [text.index(x) for x in ("📅 Calendar", "✅ Doer", "👥 People", "✉️ Inbox")]
    assert order == sorted(order) and "Hearing: Arguments" in text and "Draft the rejoinder" in text and "Call Ramesh" in text and "The bank wants the 2023 ITR" in text
    assert text.count("No room for the court fee") == 1 and text.index("No room for the court fee") < text.index("👥 People")  # a note from Doer sits with Doer


def test_a_section_nobody_has_anything_in_is_left_out_and_an_older_plan_keeps_its_own_sections():
    only = {**CARD, "sections": [CARD["sections"][0]]}
    text = strip_markup(render("", [only], 4000, "Daily planner", "telegram", title="Plan ·"))
    assert "📅 Calendar" in text and "Doer" not in text and "Inbox" not in text
    older = {**CARD, "sections": [{**s, "items": [{k: v for k, v in it.items() if k != "by"} for it in s["items"]]} for s in CARD["sections"]]}
    assert by_source(older["sections"]) is older["sections"]
    assert "📌 Fixed" in strip_markup(render("", [older], 4000, "Daily planner", "telegram", title="Plan ·"))


def test_a_plan_has_a_button_for_each_of_the_team_that_has_something_in_it_and_the_old_ones_stay():
    assert plan_sources(CARD) == ["Calendar", "Doer", "Inbox", "People"] and plan_sources(None) == []
    old = plan_buttons("p1")
    assert [b["callback_data"] for row in old for b in row] == ["pl:r:p1", "pl:a:p1", "pl:x:p1"]
    new = plan_buttons("0123456789-0123456789-0123456789-0123456", plan_sources(CARD))
    asks = new[0]
    assert [b["callback_data"].split(":")[1] for b in asks] == ["cal", "doe", "inb", "peo"] and new[1:] == plan_buttons("0123456789-0123456789-0123456789-0123456")
    assert all(len(b["callback_data"].encode()) <= 64 for row in new for b in row)


# --- on the phone -----------------------------------------------------------------------------------------------------------------------------


async def chittu_plan(rig):
    await planner_ready(rig)
    own(rig)
    assert (await rig.client.put("/v1/agent/chittu", json={"enabled": True}, headers=headers())).json()["enabled"] is True
    sb = (await rig.client.post("/v1/agent/channels/telegram", json={"botToken": "456:def", "workspace": "sb"}, headers=headers())).json()
    await pair(rig, sb, 888)
    await rig.client.put(f"{PLANS}/settings", json={"enabled": False, "time": "21:00", "timezone": "Asia/Kolkata", "workspaces": ["sb"]}, headers=headers())
    return sb


async def test_the_evening_plan_comes_in_sections_and_a_section_button_asks_that_one_of_the_team(rig):
    sb = await chittu_plan(rig)
    rig.telegram.sent.clear()
    rig.telegram.keyboards.clear()
    made = await evening(rig)
    assert [p["workspace"] for p in made] == ["sb"]
    text = strip_markup(next(t for chat, t in rig.telegram.sent if chat == 888 and "plan ·" in t))
    assert "📅 Calendar" in text and "✅ Doer" in text and "Tap" in text
    keys = [b["callback_data"] for k in rig.telegram.keyboards if k for row in k for b in row]
    plan_id = made[0]["id"]
    assert f"pl:cal:{plan_id}" in keys and f"pl:doe:{plan_id}" in keys and f"pl:a:{plan_id}" in keys and f"pl:r:{plan_id}" in keys  # the old ones stay beside the new
    rig.script += [ChatResult("Nothing clashes: the hearing is at 10:00 and the rest is free.")]
    before = len(rig.llm_log)
    rig.telegram.sent.clear()
    rig.telegram.stripped.clear()
    await press(rig, sb, f"pl:cal:{plan_id}", update=60, chat=888)
    assert any("Nothing clashes" in t for _, t in rig.telegram.sent)
    assert len(rig.llm_log) - before == 1 and "day_agenda" in rig.llm_log[before]["tools"] and "ask_doer" not in rig.llm_log[before]["tools"]  # Calendar answered, as itself
    assert not rig.telegram.stripped  # the plan's buttons are still there
    assert any("Calendar" in t for t in rig.telegram.toasts)
    rig.telegram.sent.clear()
    await press(rig, sb, f"pl:a:{plan_id}", update=61, chat=888)  # approving still works from the same message
    assert "Plan approved" in rig.telegram.sent[-1][1]


async def test_a_plan_the_older_planner_made_has_no_section_buttons(rig):
    await planner_ready(rig)
    own(rig)
    sb = (await rig.client.post("/v1/agent/channels/telegram", json={"botToken": "456:def", "workspace": "sb"}, headers=headers())).json()
    await pair(rig, sb, 888)
    await rig.client.put(f"{PLANS}/settings", json={"enabled": False, "time": "21:00", "timezone": "Asia/Kolkata", "workspaces": ["sb"]}, headers=headers())
    rig.script += [ChatResult("", [ToolCall("a", "day_agenda", {}), ToolCall("b", "propose_schedule", {"blocks": [{"kind": "task", "id": "t1", "start": 660, "duration": 90}]})]), ChatResult("Here is the day.")]
    rig.telegram.keyboards.clear()
    await evening(rig)
    keys = [b["callback_data"] for k in rig.telegram.keyboards if k for row in k for b in row]
    assert sorted(k.split(":")[1] for k in keys if k.startswith("pl:")) == ["a", "r", "x"]


async def test_a_section_button_from_nowhere_says_so(rig):
    sb = await chittu_plan(rig)
    await press(rig, sb, "pl:cal:nope", update=70, chat=888)
    assert rig.telegram.sent[-1][1].startswith("⚠️")


# --- the wait ---------------------------------------------------------------------------------------------------------------------------------


async def test_progress_says_who_is_being_asked_once_each_and_never_fails_the_turn():
    said: list[str] = []

    async def show(line):
        said.append(line)

    progress = Progress(show)
    with watching(progress):
        await asking("Calendar")
        await asking("Inbox")
        await asking("Calendar")
        await asking("People")
    assert said == ["⏳ Asking Calendar…", "⏳ Asking Calendar and Inbox…", "⏳ Asking Calendar, Inbox and People…"]
    await asking("Doer")  # nobody watching: nothing happens

    async def broken(line):
        raise RuntimeError("Telegram is down")

    with watching(Progress(broken)):
        await asking("Calendar")


async def test_a_wider_message_on_telegram_says_who_is_asked_at_once_and_that_message_becomes_the_answer(rig):
    from .test_orchestrator import team_ready

    await team_ready(rig)
    await rig.client.put("/v1/agent/chittu", json={"enabled": True}, headers=headers())
    c = await telegram(rig, agent="assistant")
    await send(rig, c, f"/start {c['pairingCode']}", chat=555, update=1)
    rig.script += [
        ChatResult("", [ToolCall("a", "ask_calendar", {"request": "What is on tomorrow?"}), ToolCall("b", "ask_inbox", {"request": "What mail needs me?"})]),
        ChatResult("A hearing at 11:00."),
        ChatResult("Two mails."),
        ChatResult("Tomorrow: a hearing at 11:00, and two mails need you."),
    ]
    rig.telegram.sent.clear()
    rig.telegram.edits.clear()
    await send(rig, c, "What is on my agenda tomorrow and what mail needs me at S&B?", chat=555, update=2)
    assert len(rig.telegram.sent) == 1  # one message in the chat, not a "⏳" and then an answer
    assert "Tomorrow: a hearing at 11:00, and two mails need you." in rig.telegram.sent[0][1]
    edits = [text for _, _, text in rig.telegram.edits]
    assert edits[0] == "⏳ Asking Calendar and Inbox…" and "Tomorrow: a hearing at 11:00" in edits[-1]  # first the first one asked, then both, then the answer: all in the one message


async def test_a_message_about_one_thing_gets_no_waiting_message(rig):
    from .test_orchestrator import team_ready

    await team_ready(rig)
    await rig.client.put("/v1/agent/chittu", json={"enabled": True}, headers=headers())
    c = await telegram(rig, agent="assistant")
    await send(rig, c, f"/start {c['pairingCode']}", chat=555, update=1)
    rig.script += [ChatResult("Two hearings tomorrow.")]
    rig.telegram.sent.clear()
    rig.telegram.edits.clear()
    await send(rig, c, "Which hearings are tomorrow in court at S&B?", chat=555, update=2)
    assert len(rig.telegram.sent) == 1 and rig.telegram.edits == [] and "Two hearings tomorrow." in rig.telegram.sent[0][1]
    assert TOMORROW

"""Teaching a bot: why a line was taken off its desk, the rules that come of it (proposed by code, approved by the owner), what the bot is then told, and its scorecard."""

from app.application.services import Who
from app.domain.teaching import prompt_section, propose, rule_text, signature
from app.presentation import deps

from .conftest import headers
from .test_bot_desk import BOTS, bot, desk
from .test_dayplans import PLANS, planner_ready
from .test_planning import TOMORROW
from .test_workspace_plans import FSA, SB, own, plan

ME = Who("u1", "arjun@example.com")


def told(kind, source, reason, title="x", sender=""):
    return {"kind": kind, "source": source, "reason": reason, "title": title, "sender": sender, "workspace": "sb"}


def test_the_same_answer_three_times_for_the_same_sort_of_thing_proposes_a_rule_and_not_before():
    one = told("plan", "daily planner", "wrong_time")
    assert propose([one, one], set(), one) is None
    rule = propose([one, one, one], set(), one)
    assert rule and rule["kind"] == "note" and rule["evidence"] == 3 and "plans" in rule["text"] and "morning" in rule["text"]
    assert propose([one, one, one], {rule["params"]["sig"]}, one) is None  # already proposed, taught or refused
    other = told("plan", "someone else", "wrong_time")
    assert propose([one, one, other], set(), other) is None  # a different source is a different thing


def test_never_is_already_a_rule_and_a_mail_sender_is_muted_not_only_noted():
    a = propose([], set(), told("alert", "Acme Ltd", "never", title="Offer", sender="Sales@Acme.com"))
    assert a and a["kind"] == "mute_sender" and a["params"]["sender"] == "sales@acme.com" and a["params"]["workspace"] == "sb" and a["text"] == "Never raise mail alerts from Acme Ltd."
    b = propose([], set(), told("proposal", "cases", "never", title="Add the court fee"))
    assert b and b["kind"] == "note" and "Add the court fee" in b["text"]
    assert propose([], set(), told("alert", "x", "because"))is None  # not one of the four answers


def test_rules_are_told_to_the_bot_as_one_block_and_nothing_when_there_are_none():
    assert prompt_section([]) == "" and prompt_section(["Never raise mail alerts from Acme."]).endswith("- Never raise mail alerts from Acme.")
    assert signature("plan", " Daily Planner ", "done") == "done|plan|daily planner" and rule_text("plan", "", "", "done").startswith("Before raising plans")


async def with_plan(rig, day=TOMORROW, ws="sb"):
    plan(rig, SB if ws == "sb" else FSA)
    return (await rig.client.post(f"{PLANS}/generate", json={"day": day, "workspace": ws}, headers=headers())).json()


async def test_a_reason_given_on_removal_proposes_a_rule_the_owner_edits_approves_and_forgets(rig):
    await planner_ready(rig)
    own(rig)
    general = await bot(rig, "123:abc", 555)
    a = await with_plan(rig)
    bad = await rig.client.post(f"{BOTS}/{general['id']}/remove", json={"kind": "plan", "id": a["id"], "reason": "because"}, headers=headers())
    assert bad.status_code == 422 and (await desk(rig, general))["waiting"][0]["id"] == a["id"]  # refused before anything was closed
    out = (await rig.client.post(f"{BOTS}/{general['id']}/remove", json={"kind": "plan", "id": a["id"], "reason": "never"}, headers=headers())).json()
    rule = out["proposedRule"]
    assert rule["status"] == "proposed" and rule["kind"] == "mute_plan"
    listed = (await rig.client.get(BOTS, headers=headers())).json()["bots"]
    assert next(b for b in listed if b["id"] == general["id"])["proposedRules"] == 1
    got = (await rig.client.get(f"{BOTS}/{general['id']}/rules", headers=headers())).json()["rules"]
    assert [r["id"] for r in got] == [rule["id"]]
    async with rig.app.state.session_factory() as s:
        assert await deps.build_teaching(rig.app, s).prompt(ME, general["id"]) == ""  # proposed is not taught
    ok = await rig.client.post(f"{BOTS}/{general['id']}/rules/{rule['id']}/approve", json={"text": "  No plan questions on this bot  "}, headers=headers())
    assert ok.json()["status"] == "approved" and ok.json()["text"] == "No plan questions on this bot"
    async with rig.app.state.session_factory() as s:
        assert "- No plan questions on this bot" in await deps.build_teaching(rig.app, s).prompt(ME, general["id"])
    gone = await rig.client.delete(f"{BOTS}/{general['id']}/rules/{rule['id']}", headers=headers())
    assert gone.status_code == 200 and (await rig.client.get(f"{BOTS}/{general['id']}/rules", headers=headers())).json()["rules"] == []
    assert (await rig.client.post(f"{BOTS}/{general['id']}/rules/{rule['id']}/approve", json={}, headers=headers())).status_code == 404


async def test_a_refused_rule_is_not_proposed_again_and_another_bots_rules_are_not_reachable(rig):
    from datetime import date, timedelta

    await planner_ready(rig)
    own(rig)
    general = await bot(rig, "123:abc", 555)
    sb = await bot(rig, "456:def", 888, "sb", "planner")
    a = await with_plan(rig)  # S&B's plan lands on S&B's own bot
    out = (await rig.client.post(f"{BOTS}/{sb['id']}/remove", json={"kind": "plan", "id": a["id"], "reason": "never"}, headers=headers())).json()
    rule = out["proposedRule"]
    assert (await rig.client.post(f"{BOTS}/{general['id']}/rules/{rule['id']}/dismiss", headers=headers())).status_code == 404  # it is S&B's bot's rule
    assert (await rig.client.post(f"{BOTS}/{sb['id']}/rules/{rule['id']}/dismiss", headers=headers())).status_code == 200
    later = (date.fromisoformat(str(TOMORROW)) + timedelta(days=1)).isoformat()
    b = await with_plan(rig, day=later)
    again = (await rig.client.post(f"{BOTS}/{sb['id']}/remove", json={"kind": "plan", "id": b["id"], "reason": "never"}, headers=headers())).json()
    assert again["proposedRule"] is None and (await rig.client.get(f"{BOTS}/{sb['id']}/rules", headers=headers())).json()["rules"] == []


async def test_the_scorecard_counts_what_was_taken_off_and_why_and_how_questions_fared(rig):
    await planner_ready(rig)
    own(rig)
    general = await bot(rig, "123:abc", 555)
    empty = (await rig.client.get(f"{BOTS}/{general['id']}/scorecard", headers=headers())).json()
    assert empty["asked"] == 0 and empty["approvalRate"] is None and empty["medianMinutes"] is None and empty["removed"]["total"] == 0
    a = await with_plan(rig)
    await rig.client.post(f"{BOTS}/{general['id']}/remove", json={"kind": "plan", "id": a["id"], "reason": "done"}, headers=headers())
    card = (await rig.client.get(f"{BOTS}/{general['id']}/scorecard", headers=headers())).json()
    assert card["removed"] == {"total": 1, "byReason": {"not_here": 0, "done": 1, "wrong_time": 0, "never": 0}} and card["rules"] == {"approved": 0, "proposed": 0}


async def test_an_approved_rule_about_a_sender_stops_that_senders_alerts_on_that_workspace_only(rig):
    await planner_ready(rig)
    async with rig.app.state.session_factory() as s:
        teaching = deps.build_teaching(rig.app, s)
        row = await teaching._repo.add_rule("u1", "bot1", {"text": "Never raise mail alerts from Acme.", "kind": "mute_sender", "params": {"sig": "x", "sender": "sales@acme.com", "workspace": "sb"}, "evidence": 0}, rig.app.state.clock())  # noqa: SLF001
        assert not await teaching.is_muted(ME, "sb", "sales@acme.com")  # proposed only
        await teaching.approve(ME, "bot1", row["id"])
        assert await teaching.is_muted(ME, "sb", "Sales@Acme.com") and not await teaching.is_muted(ME, "fsa", "sales@acme.com") and not await teaching.is_muted(ME, "sb", "other@acme.com")
        await s.commit()


async def test_what_a_bot_was_taught_is_in_front_of_it_when_it_answers(rig):
    from app.domain.llm import ChatResult

    from .test_channels import send
    from .test_orchestrator import team_ready

    await team_ready(rig)
    general = await bot(rig, "123:abc", 555, "sb", "assistant")  # (a bot of one workspace answers at once; the general one asks which workspace first)
    async with rig.app.state.session_factory() as s:
        t = deps.build_teaching(rig.app, s)
        row = await t._repo.add_rule("u1", general["id"], {"text": "Never suggest evening calls.", "kind": "note", "params": {"sig": "s"}, "evidence": 0}, rig.app.state.clock())  # noqa: SLF001
        await t.approve(ME, general["id"], row["id"])
        await s.commit()
    rig.script += [ChatResult("Okay.")]
    await send(rig, general, "hello there", chat=555, update=2)
    first = next(m for m in rig.llm_log if "hello there" in m["last"])
    assert "Rules the owner has taught this bot" in first["last"] and "- Never suggest evening calls." in first["last"]

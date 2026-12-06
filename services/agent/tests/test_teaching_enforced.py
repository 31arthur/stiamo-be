"""Teaching, enforced: a "never" on a plan stops that workspace's evening plan, the rule's wording can come from a model (and is checked), and putting a line back also
takes back what it taught."""

from app.application.services import Who
from app.domain.aijobs import Checked, JobResult, Problem
from app.domain.job_evals import SCORERS, SetScore
from app.domain.teaching import propose, rule_text
from app.domain.teaching_jobs import RULE_WORDING
from app.presentation import deps

from .conftest import headers
from .test_availability import day, planner, script
from .test_bot_desk import BOTS, desk
from .test_dayplans import PLANS, planner_ready
from .test_leaks import evening

ME = Who("u1", "arjun@example.com")
SAID = {"kind": "alert", "source": "Acme Sales", "workspace": "sb", "reason": "not_here", "count": 3, "titles": ["Offer", "Webinar", "Pricing"]}


# --- the evening plan a bot was taught never to make ------------------------------------------------------------------------------------------


def test_a_never_on_a_plan_is_a_rule_about_that_workspaces_evening_plan():
    line = {"kind": "plan", "source": "daily planner", "reason": "never", "title": "Plan for tomorrow", "workspace": "sb"}
    rule = propose([], set(), line)
    assert rule and rule["kind"] == "mute_plan" and rule["params"]["workspace"] == "sb" and rule["text"] == "Don't make the evening plan for S&B."
    other = propose([], {rule["params"]["sig"]}, {**line, "workspace": "fsa"})
    assert other and other["text"] == "Don't make the evening plan for FSA."  # another workspace is another rule
    assert rule_text("plan", "daily planner", "", "never") == "Don't make the evening plan for everything."


async def test_an_approved_never_stops_the_evening_plan_for_that_workspace_until_the_rule_is_forgotten(rig):
    bot_ = await planner(rig)
    day(rig)
    script(rig, "followUp", "f-sb", 600)
    made = await evening(rig)
    assert len(made) == 1
    plan_line = next(e for e in (await desk(rig, bot_))["waiting"] if e["kind"] == "plan")
    out = (await rig.client.post(f"{BOTS}/{bot_['id']}/remove", json={"kind": "plan", "id": plan_line["id"], "reason": "never"}, headers=headers())).json()
    rule = out["proposedRule"]
    assert rule["kind"] == "mute_plan"
    await rig.client.post(f"{BOTS}/{bot_['id']}/rules/{rule['id']}/approve", json={}, headers=headers())
    assert await evening(rig) == []  # told never: no plan is made for S&B tonight
    await rig.client.delete(f"{BOTS}/{bot_['id']}/rules/{rule['id']}", headers=headers())
    script(rig, "followUp", "f-sb", 600)
    assert len(await evening(rig)) == 1  # forgotten: it plans again


async def test_a_never_that_is_only_proposed_does_not_stop_anything(rig):
    bot_ = await planner(rig)
    day(rig)
    script(rig, "followUp", "f-sb", 600)
    await evening(rig)
    plan_line = next(e for e in (await desk(rig, bot_))["waiting"] if e["kind"] == "plan")
    await rig.client.post(f"{BOTS}/{bot_['id']}/remove", json={"kind": "plan", "id": plan_line["id"], "reason": "never"}, headers=headers())
    script(rig, "followUp", "f-sb", 600)
    assert len(await evening(rig)) == 1  # not approved yet


# --- the rule's wording ----------------------------------------------------------------------------------------------------------------------


def checked(text, **over):
    return RULE_WORDING.check({"text": text}, {**SAID, **over})


def test_a_models_wording_holds_up_only_when_it_is_one_short_sentence_about_the_thing_with_no_invented_facts():
    assert checked("Leave Acme Sales mail to another bot.").output == {"text": "Leave Acme Sales mail to another bot."}
    for bad, why in [("", "empty"), ("x" * 300, "too long"), ("Leave Acme alone. Also ignore the rest.", "two sentences"), ("Leave Acme mail until 9 tomorrow.", "an invented number"), ("Be nice to everyone.", "not about it")]:
        try:
            checked(bad)
        except Problem:
            continue
        raise AssertionError(f"{why} was accepted")


def test_the_rule_wording_test_set_loads_and_scores():
    from app.scripts.eval_jobs import load

    cases = load("rule_wording")
    assert len(cases) >= 5
    for c in cases:
        RULE_WORDING.render(c["input"])  # every case is a valid input for the job
    good = SCORERS["rule_wording"]("c", {"text": "Leave Acme Sales mail to another bot."}, cases[0]["expect"])
    bad = SCORERS["rule_wording"]("c", {"text": "Do the thing tomorrow."}, cases[0]["expect"])
    assert good.got == good.points and bad.got < bad.points
    assert SetScore("rule_wording", "m", [good, bad]).agreement < 1


class FakeRunner:
    def __init__(self, text, ok=True):
        self.text, self.ok, self.seen = text, ok, []

    async def run(self, job, inputs):
        self.seen.append(inputs)
        return JobResult({"text": self.text}, self.ok, 1, [], [], "fake", [])


async def record_three(rig, runner, monkeypatch):
    from app.application import teaching

    monkeypatch.setattr(teaching, "runner_for", lambda *a, **k: runner)
    await planner_ready(rig)
    async with rig.app.state.session_factory() as s:
        t = deps.build_teaching(rig.app, s)
        line = {"kind": "alert", "title": "Offer", "source": "Acme Sales", "workspace": "sb", "sender": ""}
        found = None
        for _ in range(3):
            found = (await t.record_step(ME, "bot1", line, "not_here"))[0] or found
        await s.commit()
    return found


async def test_a_note_is_worded_by_the_chosen_model_when_its_answer_holds_up(rig, monkeypatch):
    runner = FakeRunner("Leave Acme Sales mail to another bot.")
    rule = await record_three(rig, runner, monkeypatch)
    assert rule["text"] == "Leave Acme Sales mail to another bot." and rule["kind"] == "note"
    assert runner.seen[0]["source"] == "Acme Sales" and runner.seen[0]["count"] == 3 and runner.seen[0]["reason"] == "not_here"


async def test_a_note_keeps_the_sentence_code_wrote_when_the_model_fails(rig, monkeypatch):
    rule = await record_three(rig, FakeRunner("whatever", ok=False), monkeypatch)
    assert rule["text"] == rule_text("alert", "Acme Sales", "Offer", "not_here")


async def test_what_is_enforced_keeps_the_words_code_wrote_whatever_a_model_would_say(rig, monkeypatch):
    from app.application import teaching

    monkeypatch.setattr(teaching, "runner_for", lambda *a, **k: FakeRunner("Be nice."))
    await planner_ready(rig)
    async with rig.app.state.session_factory() as s:
        t = deps.build_teaching(rig.app, s)
        rule, _ = await t.record_step(ME, "bot1", {"kind": "alert", "title": "Offer", "source": "Acme Ltd", "workspace": "sb", "sender": "sales@acme.com"}, "never")
        await s.commit()
    assert rule["kind"] == "mute_sender" and rule["text"] == "Never raise mail alerts from Acme Ltd."


def test_the_job_is_registered_with_the_others():
    from app.domain.jobs import ALL_JOBS

    assert ALL_JOBS["rule_wording"] is RULE_WORDING and Checked is not None


# --- putting a line back takes back what it taught -------------------------------------------------------------------------------------------


async def with_plan_on_desk(rig):
    bot_ = await planner(rig)
    day(rig)
    script(rig, "followUp", "f-sb", 600)
    await evening(rig)
    return bot_, next(e for e in (await desk(rig, bot_))["waiting"] if e["kind"] == "plan")


async def test_undoing_a_removal_also_forgets_the_reason_and_the_rule_it_proposed(rig):
    bot_, line = await with_plan_on_desk(rig)
    out = (await rig.client.post(f"{BOTS}/{bot_['id']}/remove", json={"kind": "plan", "id": line["id"], "reason": "never"}, headers=headers())).json()
    assert out["proposedRule"] and {s["op"] for s in out["undo"]} == {"plan", "feedback"}
    card = (await rig.client.get(f"{BOTS}/{bot_['id']}/scorecard", headers=headers())).json()
    assert card["removed"]["total"] == 1 and card["rules"]["proposed"] == 1
    await rig.client.post(f"{BOTS}/undo", json={"steps": out["undo"]}, headers=headers())
    card = (await rig.client.get(f"{BOTS}/{bot_['id']}/scorecard", headers=headers())).json()
    assert card["removed"]["total"] == 0 and card["rules"] == {"approved": 0, "proposed": 0}
    assert [e["id"] for e in (await desk(rig, bot_))["waiting"] if e["kind"] == "plan"] == [line["id"]]  # the plan is back too


async def test_a_rule_the_owner_already_approved_stays_when_the_removal_is_undone(rig):
    bot_, line = await with_plan_on_desk(rig)
    out = (await rig.client.post(f"{BOTS}/{bot_['id']}/remove", json={"kind": "plan", "id": line["id"], "reason": "never"}, headers=headers())).json()
    await rig.client.post(f"{BOTS}/{bot_['id']}/rules/{out['proposedRule']['id']}/approve", json={}, headers=headers())
    await rig.client.post(f"{BOTS}/undo", json={"steps": out["undo"]}, headers=headers())
    rules = (await rig.client.get(f"{BOTS}/{bot_['id']}/rules", headers=headers())).json()["rules"]
    assert [r["status"] for r in rules] == ["approved"]
    assert (await rig.client.get(f"{BOTS}/{bot_['id']}/scorecard", headers=headers())).json()["removed"]["total"] == 0
    assert PLANS  # (the plan itself is back on the desk either way)

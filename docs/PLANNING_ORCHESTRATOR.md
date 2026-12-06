# Chittu, the planning orchestrator, and its sub-agents

Status: all five phases built (below). The switch is off by default: nothing changes until Chittu is turned on (Agents page). Written 6 Dec 2026. Decided with the owner: the planning agent **replaces the Assistant** as the one bot; the redesign covers **the agent pages, the app shell and the Telegram messages**.

## 1. Where we are

- One **Assistant** (`domain/orchestrator.py`, id `assistant`) picks **one** agent per message (the Decision model, else keyword rules), hands it the message and a short account of the conversation, and returns that agent's answer. It never combines two agents, never answers by itself, and has no idea of "the day".
- Three agents exist (`app/agents`): daily planner (agenda, actions, changes, mail, news, rapport...), stories, cases. The daily planner is really five jobs in one prompt (about 3,000 words in `docs/CHITTU.md`), which is why it is hard to tune and slow to read.
- The evening plan (`DayPlanService.generate`) is one big model call that is given everything.
- A run is a flat row. There is no way to see that one question caused three.

## 2. The idea

**Chittu is the only front door.** It owns the conversation, the day and the rituals. It does not do the work itself: it asks **sub-agents**, each small, each with one job, a few tools and its own model choice, and puts their answers together in one voice.

```
You (web, Telegram, voice)
        |
     Chittu  (orchestrator: the conversation, the day, the rituals; one tool pack: delegate)
        |-- Calendar   what is free, what clashes, what time it is where         (agenda)
        |-- Doer       tasks, calls, follow-ups, the carry rule, undo            (actions, changes)
        |-- Inbox      mail, alerts, news, what needs a reply                    (mail, attention, news)
        |-- Matters    cases, hearings, documents, the drive                     (cases, drive)
        |-- Stories    stories, cast, chapters, the editor                       (stories)
        |-- People     contacts, rapport, what to say to whom                    (rapport, insight)
```

Rituals (start the day, close the day, the week) and **teaching** (desk rules, mutes) stay **code**, not agents: they must be the same every day. Chittu calls them; they are not models.

### Why this and not one big agent

| Today | With sub-agents |
|---|---|
| One 3,000-word prompt does five jobs | Six prompts of 300 to 600 words, each testable alone |
| A cheap model can't follow the big prompt | A small model can run Calendar; only Chittu needs a good one |
| A mail question loads every tool | Each sub-agent sees only its own tools, so fewer wrong calls and less cost |
| "Move my calls and tell me what mail needs me" is two messages | Chittu asks Doer and Inbox at the same time and answers once |
| You can't tell why the plan says what it says | The run is a tree: Chittu, then Calendar and Doer and Inbox, each with its tool calls |

## 3. How a message is handled

1. **Fast path (no orchestrator model).** The existing router still looks first. A message that is plainly one domain ("what hearings do I have tomorrow") goes straight to that sub-agent, and Chittu signs it. This is today's cost and speed for most messages.
2. **Orchestrated path.** A message that spans domains, asks for a plan, or carries on from a multi-part answer goes to Chittu's own model. Chittu has **one pack, `delegate`**, with one tool per sub-agent: `ask_calendar`, `ask_doer`, `ask_inbox`, `ask_matters`, `ask_stories`, `ask_people`. Each takes `{request, workspace}`.
3. **Delegation is code, not trust.**
   - Several tool calls in one step run **in parallel**.
   - At most **4 delegations per turn**, **depth 1** (a sub-agent can't call another), a **timeout** per call. A sub-agent that fails returns a short error as its result; Chittu says so, the turn does not fail.
   - A sub-agent runs through the same `AgentService.chat` as today, scoped to the workspace, so the leak rules (nothing from another workspace reaches a model) hold unchanged.
   - **Cards pass through untouched.** A proposal (new task, a move, a plan) made by a sub-agent is still a card that **you** approve. Chittu can describe it but can't approve it.
4. **One voice.** Chittu's answer is written from the sub-agents' results and signed once ("Chittu · S&B"), with the sections that came from each shown as attributions, not as separate messages.
5. **Memory** stays what it is (`conversations.py`: focus, digest, per-workspace thread). Sub-agents get the same short preface; they do not keep a thread of their own.

## 4. The day plan from briefs

`generate` stops being one giant call. It becomes:

1. Code asks the sub-agents **in parallel** for a typed **brief**: Calendar gives free windows and fixed events; Doer gives what is due or carried (with the carry count); Inbox gives mail that needs time; People gives calls promised. Each brief is a small JSON checked by code (the AI-jobs pattern: `Job`, `check`, `fallback`).
2. Code merges the briefs and works out capacity (`day_load`).
3. **One** planning call turns the merged brief into blocks; `check_blocks` validates it as now.
4. A sub-agent that fails or has no model gives an **empty brief**, not a failed plan: the plan says what it could not see.

Result: the evening plan costs less, each part is testable alone, and the plan's "why" lists which sub-agent said what.

## 5. Layout

### Agent pages (web)

- **Chittu** at the top: model, the day's rituals, today's cost, last run.
- Under it, **one lane per sub-agent**: name, what it is for, tools (switchable), its own model, last run, runs and cost this week, an on/off switch. Turning one off removes its `ask_*` tool; Chittu then says it can't do that.
- **Run view is a tree**: your message, Chittu's step, the delegations side by side (each opens to its tool calls, as today), the answer. A parallel pair is shown as two lanes, not a list.
- The workflow editor per agent stays, and now exists for Chittu too.

### App shell

The six places stay (Now, Day, Work, People, Inbox, Bots) with **Day as home**.

- **Day** opens with Chittu's brief: the plan, the must-dos, the capacity bar, and **sections attributed to the sub-agent that produced them** ("Calendar: two clashes", "Inbox: 3 need a reply", "Doer: one thing put off 3 times").
- A one-line **ask Chittu** bar on every page; the answer opens in the right sheet, with its cards.
- **Bots** gets Chittu's desk first, with the sub-agents listed under it (what each is holding), then the other bots.

### Telegram

- **One message per moment**, built from sections, each with its own buttons: `📅 Calendar`, `✅ Doer`, `✉️ Inbox`. A section with nothing to say is left out.
- Button data names the section (`pl:cal:...`) so a press goes to the right sub-agent; old buttons keep working (the current prefixes stay).
- Slow orchestrated answers send "⏳ asking Calendar and Inbox…" at once, then edit the message in place, as buttons already do.

## 6. What is kept, changed, removed

| Kept | Changed | Removed |
|---|---|---|
| Router and Decision model (fast path) | The daily planner's prompt is split into Calendar, Doer, Inbox, People | The idea that one agent answers every planning question |
| Cards and approvals, undo, change sets | `Assistant` becomes Chittu (id `assistant` kept so threads and bots keep working) | The 3,000-word planner prompt |
| Rituals, carry rule, capacity, desks, teaching | Runs gain `parent_run_id` (migration 0030) | |
| Workspace scoping and leak tests | `generate` builds from briefs | |
| Per-agent model choice and AI-jobs eval sets | | |

## 7. Phases

Each phase ships on its own, behind the existing behaviour, and is merged only when the regression suite passes.

1. **Delegation core.** `delegate` pack, the six sub-agent definitions (split from the planner and the existing stories and cases agents), `parent_run_id`, Chittu's prompt, parallel delegation with limits, the fast path kept. Scripted-model tests: single-domain goes direct; a two-domain message makes two parallel delegations; a failed sub-agent doesn't fail the turn; cards pass through; a workspace never leaks.
2. **Plan from briefs.** Brief jobs with checks, fallbacks and eval sets; `generate` rebuilt on them; plan "why" attributed.
3. **Agent pages.** Chittu card, sub-agent lanes, run tree.
4. **Telegram sections.** Sectioned messages, section buttons, in-place progress.
5. **Shell.** Day as home with attributed sections, the ask bar and sheet, Bots desk for Chittu and its sub-agents.

## 7a. Phase 1, as built

- **Switch:** `GET/PUT /v1/agent/chittu` (`{enabled}`), stored in `planner.orchestrator`. **Off by default**: with it off the older Assistant works exactly as before (daily planner, cases, stories). With it on, the daily planner leaves the router and Chittu and the team take over.
- **Agents (`app/agents/chittu.py`):** `chittu` (one pack, `delegate`), new `calendar` (agenda), `doer` (actions, changes), `inbox` (mail, news, attention), `people` (rapport, insight); Matters is the existing `cases` agent and Stories the existing `stories` agent. The old `daily-planner` is untouched, so bots and settings that name it keep working; its prompt is not deleted until the team has proved itself.
- **Routing (`domain/delegation.plan_route`):** a message about the whole day, or two or more things, or nothing in particular, is Chittu's; about one thing it goes straight to that agent (`routedBy: "domain"`, one model call); a short follow-up stays with who just answered.
- **Delegation (`toolpacks/delegate.py`):** `ask_calendar`, `ask_doer`, `ask_inbox`, `ask_matters`, `ask_stories`, `ask_people`; at most 4 per turn, 120 s each, a failure comes back as words. Several in one step run at the same time (the runner runs `parallel` tools together), each in a session of its own, committed when it answers.
- **Run tree:** `agent_runs.parent_id` (migration 0030); `GET /v1/agent/runs/{id}` gives `parentId` and `children`; a delegated run has trigger `delegated` and the same workspace as the turn.
- **Not yet:** the plan from briefs (phase 2), the agent pages and run tree view (3), Telegram sections (4), the shell (5); a per-sub-agent on/off switch; the answer-grounding check as an eval set (`domain/delegation.grounded` is the check, no set yet).

## 7b. Phase 2, as built

- **When:** only while Chittu's switch is on. `DayPlanService.generate` then places the day from briefs; off, the older planner agent makes the plan exactly as before.
- **The briefs are built by code, from the records** (`application/planbrief.py`), so they are always true to them and cost no model call: Calendar (fixed things, free windows, stretches where only calls fit, busy time), Doer (tasks and calls to place, with how long each was put off), Inbox (mail action items still open, for the workspace), People (calls promised for that day). The four are gathered at once; one that can't be read becomes an empty brief that says why.
- **One planning job, `plan_day`** (`domain/planbrief.py`, registered in `ALL_JOBS`, so it can have its own model like every job): given the merged brief it places the work. `check` keeps only real items, refuses overlaps, anything outside the free time, a task in a call-only stretch, or an empty answer when there is work and room; the model hears the problem and answers once more.
- **Fallback:** with no model, or when the job fails twice, `fallback_plan` places the work by code (promised, then priority, then longest put off; first quarter hour that fits), and says what had no room. A plan always comes out.
- **Attribution:** each block carries `why` and `by` (Doer, People or Inbox); the briefing card's items are tagged with who asked for them; the briefing text ends with a line for each of the team (what it saw, what came of it) and `Not seen: …` for a brief that could not be read.
- **Same shape as before:** blocks keep `kind, id, title, start, duration, contact`, so approving a plan books the same way. Workspace plans use the workspace's own work with the rest of the day as bare busy time.
- **Test set:** `evals/plan_day.jsonl` (6 cases, scored by `score_plan_day`: it fits, what must be placed is, what has no room isn't, the right one comes first). The code plan passes its own set.
- **Not yet:** a `plan_day` run is not recorded in the run log (the card and text are what is kept); no model has been scored on the set yet (`python -m app.scripts.eval_jobs --job plan_day`); the evening and morning messages show the attribution lines as plain text (sections are phase 4).

## 7c. Phase 3, as built

- **Switches (`/v1/agent/chittu`):** `PUT {enabled?, off?: [agent ids]}` (a field left out keeps its value); `GET` gives each of the team with `on`. Turned off: its `ask_*` tool is not offered to Chittu (`PackContext.off`), and a message about only that one goes to Chittu (`routedBy: "chittu"`, why "(turned off)"), who has no way to ask and says so.
- **Runs:** a run a sub-agent was asked for carries `parentId` in its summary, so its own list says who asked; `GET /v1/agent/runs/{id}` already gave `parentId` and `children`.
- **Web (stiamo repo):** the Agents page opens with **Chittu's card** (model, the on/off switch, link to its page) and **one lane per team member** (what it is for, last asked, runs and cost over 30 days, its model, a switch for whether Chittu may ask it, link to its own page); the team no longer repeats in the grid below. The run sheet shows **who asked** (link up) and **the team it asked**, side by side, each linking to its own run, marked "at the same time" when they overlapped. Trigger `delegated` reads "Asked by Chittu".
- **Not yet:** Chittu's own workflow editor tab; the tree as a drawn timeline (it is cards in a grid, ordered by start); a lane's tools switchable from the lane (they are on each agent's own page); the page was type-checked, built and unit-tested, not yet looked at against the live backend.

## 7d. Phase 4, as built

- **The plan message is in the team's sections** (`domain/phone.by_source`): when the items of a plan's card say who they are from (a plan made from briefs), the message groups them as 📅 Calendar, ✅ Doer, 👥 People, ✉️ Inbox, in that order, each only when it has something; a note Doer left ("no room for…") sits under Doer. A plan the older planner made has no `by` and reads exactly as it did.
- **Section buttons:** a plan from briefs gets a row of buttons, one for each of the team that has something in it: `pl:cal:<plan>`, `pl:doe:`, `pl:inb:`, `pl:peo:`. A press asks that sub-agent about the plan's day (`DayPlanService.section`, a run of its own scoped to the plan's workspace) and the answer arrives in the message that said it was asking; the plan's own buttons stay (approve, drop, block by block are `pl:a`, `pl:x`, `pl:r` as before, so older messages still work).
- **Waiting:** when Chittu asks the team on Telegram, the chat gets "⏳ Asking Calendar…" at once, changed in place to "Asking Calendar and Inbox…" as more are asked, and that same message becomes the answer (`application/progress.py`: the turn tells whoever is watching through a context variable, so the turn knows nothing of Telegram). A message about one thing, answered by one sub-agent with no delegation, has no waiting message. Failing to say who is being asked never fails the turn.
- **Not yet:** Chittu's morning and night messages and the one-thing-at-a-time list are not in sections (they are not plans); the section buttons are on Telegram only (WhatsApp has no buttons); the progress line is not shown on the web (the web app already shows the run as it is made).

## 7e. Phase 5, as built (web app, `stiamo` repo)

- **Day is home:** every workspace now opens on `/today` (including All; the all-workspaces overview is still under Work). The Day opens with **Chittu's brief** (`agents/ChittuBrief.tsx`): the day's ritual strip (must-dos, capacity) on today, and the day's plan for the workspace you are in (the one waiting for your yes first), whose sections say which of Calendar, Doer, People and Inbox each thing is from. A plan from briefs shows a count per source under the headline, a source tag on each item, and "Didn't see Inbox" when a brief could not be read. A plan the older planner made looks as it did.
- **Ask Chittu, on every page:** a one-line bar at the top of every page (not the Assistant, which is a page of its own) opens the answer in a sheet at the side, with its cards (`layout/AskChittu.tsx`); a follow-up goes in the same chat, "Open in Assistant" carries it on, and it is the same chat as the Assistant's, not a second one.
- **Bots:** the page opens with **Chittu and the team** (`bots/ChittuDesk.tsx`): whether Chittu answers, and for each of the team whether it may be asked, when it was last, and how many of its cards wait for your yes; the bot desks follow.
- **Not yet:** the sidebar still lists Now before Day (the order is unchanged, only where the app opens); the Assistant page itself is unchanged and not folded into the ask sheet; looked at only as a build and unit tests, not yet by eye against the live backend; the old planner agent and its 3,000-word prompt are still there.

## 8. Risks and how they are held

| Risk | Hold |
|---|---|
| Cost: an orchestrator plus three sub-agents is four model calls | Fast path for single-domain; small models for sub-agents; per-turn delegation cap; cost shown per lane |
| Latency | Parallel delegation; "asking…" at once; timeouts |
| Orchestrator invents what a sub-agent didn't say | Chittu's prompt says to use only the results; cards are shown as the sub-agent made them; an eval set checks that numbers and names in the answer appear in the results |
| Splitting the planner prompt loses behaviour | Move the existing examples and rules with their tools; the existing planner tests become the sub-agents' tests before anything is deleted |
| A loop of delegation | Depth 1, cap of 4, no `ask_*` tools inside a sub-agent |
| Approvals bypassed | Only people approve cards; no `delegate` tool can apply a proposal |

## 9. Open decisions

1. Sub-agents each have **their own model choice** (recommended: yes, cheap by default), or follow Chittu's.
2. Is **Media** a sub-agent or part of Stories and People?
3. Keep the id `assistant`, or migrate threads to `chittu`? (Recommended: keep the id, change the name.)

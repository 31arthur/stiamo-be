# Stiamo redesign: discipline, consistency, and bots that can be steered

Status: plan, nothing built yet. Written 6 Dec 2026 after the action-items sync fixes.

## 1. What is wrong today (found, not guessed)

| Symptom | Cause | Effect on discipline |
|---|---|---|
| About 20 sidebar items in 9 groups, and the sidebar changes per workspace (S&B gets Matters and Monitoring, FSA gets Delivery) | The app is organised by record type (Tasks, Follow-ups, Meetings, Plans, Goals, Cases...) and each workspace toggles its own pages | You re-learn the app in every workspace; nothing is where muscle memory expects |
| One thing to do appears in five places (Action items, Today, Tasks, Calendar, Overview) | No single definition of "a thing to do" in the screens, only in the backend | You can finish it in one place and still see it in another |
| Counts disagreed (badge 80, page 44 + 24) | Each screen counted for itself | Distrust of the numbers |
| Old plans and questions never expire | Nothing owns "this was asked and nobody answered" | A growing pile you stop looking at |
| Bots are invisible | What a bot holds (a walking list, a plan waiting for yes, a question, a mail alert) lives only in Telegram and the database | You cannot clear a bot, correct it, or see why it said something |
| Bots do not learn from you | Deleting or ignoring something teaches nothing | The same noise comes back |

## 2. Principles

1. **One verb per place.** Decide (Now), Do (Day), Know (Cases/People), Read (Inbox), Steer (Bots). A screen that does two verbs is split.
2. **Time before type.** The spine of the app is the day. Tasks, calls, meetings, hearings and mail are filters of one list, not separate worlds.
3. **One list, one number.** An action item is the only "thing to do". Every count comes from the same hook (`useActionItems`, `useWaiting`). Nothing else may count.
4. **A workspace is a lens, not a place.** The same six places in every workspace. A workspace changes what you see and the one noun that differs (Cases, Projects, Goals), never the shape of the app.
5. **Everything automatic is visible, undoable and clearable.** If a bot or agent holds it, you can see it, remove it, snooze it, and undo that.
6. **Rituals over reminders.** Start the day, close the day, review the week. The app asks for three decisions a day, not fifty.
7. **Quiet by default.** One primary button per row. Dense lists with hairlines, not cards. Counts only where something is waiting on you.

## 3. The shell

Six places, the same in every workspace, plus the Assistant on top.

| Place | Holds | Replaces |
|---|---|---|
| Now | Waiting for your yes, late, today, this week, the filters (Tasks, Calls, Meetings, Hearings, Mail) | Action items, Needs me, Tasks, Follow-ups, Meetings list pages, Attention |
| Day | Timeline (drag to plan) and Calendar as Day / Week / Month | Today, Calendar |
| Work | The workspace's matters: Cases (S&B), Projects and Clients (FSA), Goals and Action plans (Personal), Stories and Cast everywhere | Matters, Delivery, Direction, Stories groups |
| People | Contacts, Rapport, Campaigns | Relationships group |
| Inbox | Mail, News, Insights | Mail, News, Insights, Attention |
| Bots | One desk per bot, then Developer (builders) | Developer, Setup and health, Channels tab |

Record pages (a task, a meeting, a case) open in one right-hand sheet from anywhere (`RecordSheet` already exists). Create is one global plus. Page toggles per workspace are replaced by a workspace profile (name, colour, noun, working hours, ritual times, its bots), so there is nothing to switch off.

Phone: four tabs, Now, Day, plus, Bots (Inbox in the menu).

## 4. The Now screen

* A ritual strip at the top: Day started at, three must-dos, close-by time.
* A capacity bar: planned time against free time today. When it is nearly full, new items default to tomorrow.
* Waiting for your yes (plans, drafts, proposals), then Late, Today, This week.
* A row is the same everywhere: kind icon, title, one reason, one button, a menu. Keys: j / k, d done, t tomorrow, x drop.
* Carry rule: an item carried to a new day three times must be done, dropped or handed to someone. The row says so and offers exactly those three.

## 5. The Bot desk

One desk per Telegram bot (a bot is a channel with a role: master, planner, mail, per workspace).

Tabs: Queue, Taught rules, Skills, Log, Scorecard.

### Queue
What this bot holds right now, in four groups:

| Group | Source today | Actions |
|---|---|---|
| Waiting on you | proposals, day plans (proposed), mail alerts awaiting, availability questions | Snooze, Remove, Move to another bot |
| Walking list | `action_queues` entries (Chittu's one-at-a-time list) | Remove, Move up, Rebuild, Clear list |
| Scheduled | morning, night, evening plan, call reminders (from settings) | Skip next, change time |
| Failed | `deliveries` where `ok` is false | Retry, Remove |

Header actions: Pause bot, Clear group, Clear all. Every removal is a change set with history and an Undo toast (the machinery exists: `action_events`, `action_changesets`).

### Teach
Removing a line asks one question with four taps (Not for this bot, Already done, Wrong time, Never ask me this). Three of the same reason in a bot proposes a rule in words you can read, edit and approve ("No plan questions on Sundays"). Approved rules are kept per bot and written into its prompt by code, the same for any model. A rule is listed on the Taught rules tab and can be deleted.

### Skills and Scorecard
Skills are the tool packs a bot may use, each with a "try it" that runs the existing eval harness. Scorecard: how many of its proposals you approved, median time to answer, how many lines you removed. It is how you see a bot getting better or noisier.

## 6. What the backend needs

* `GET /v1/agent/bots` lists bots (channel, workspace, role, health, counts).
* `GET /v1/agent/bots/{id}/queue` returns typed entries `{id, kind, title, why, state, since, source, actions[]}` from the four sources above.
* `POST /v1/agent/bots/{id}/queue/{entry}/remove | snooze | move` and `POST .../queue/clear {group}`, each writing a change set, each undoable.
* `bot_feedback` table `{bot, entry kind, reason, at}` and a small typed AI job that proposes a rule from repeated reasons, with an eval.
* `bot_rules` table and a prompt section built from approved rules.
* Plans and questions expire by day (done for plans; extend to questions and alerts).
* Carry count on action items (how many days an item was carried) and a day record for the ritual (started, closed).

## 7. Order of work

1. Shared row, tokens and keyboard: one `ItemRow`, used by Now and every list.
2. Shell: six places, same in every workspace, workspace profile instead of page toggles; merge Tasks, Follow-ups and Meetings list pages into Now filters; merge Today and Calendar into Day.
3. Bot desk, read-only: list bots and show their queues from the four sources. (Built: `GET /v1/agent/bots`, `GET /v1/agent/bots/{id}/queue`, Bots > Desks. Availability questions are not on a desk yet.)
4. Bot desk, editing: remove, snooze, move, clear, undo. (Built: remove a line, clear waiting / walking list / failed, undo, all through `POST /v1/agent/bots/{id}/remove | clear` and `/v1/agent/bots/undo`. A removal closes the line where it lives and never the thing it was about. Also built: `POST .../snooze` (a line that waits on you is hidden until tomorrow morning and stays open where it lives; state in `planner.desk.snoozed`), `POST .../move` (up = next, later = the end of the walking list), `POST .../skip-next` (skips the next Chittu good morning, good night or evening plan, once; `planner.desk.skips`, checked in `chittu_run` and `DayPlanService.evening`), and the planner's short questions about events (`question` lines, from `availability.asked`) can be taken off. Every one is undoable. Not built: moving a line to another bot: where a thing lives is decided by its workspace and purpose (see `domain/botdesk.route`), so a line has no other bot to go to; change the bot's workspace or role instead.)
5. Rituals: start and close of day, capacity bar, carry rule, weekly review. (Built: `GET /v1/agent/day`, `POST /v1/agent/day/start | close`, `GET /v1/agent/day/review`, table `day_rituals` (migration 0028); `carried` on every action item (times pushed to another day plus days overdue, an undone push does not count); `POST /v1/agent/action-items/{ref}/hand-over` and `POST /v1/agent/action-items/bulk`. Now page: ritual strip with capacity bar, a Decide section for anything put off 3 times or more, and the Now > The week page. Also built: the carry rule is enforced, not only shown: `ActionService.command` refuses to move or snooze something put off 3 times (it must be done, dropped or handed over), a bulk move leaves such items where they are and says why, and on Telegram such an item shows a warning and a Drop it button instead of a later day. A task the assistant makes with no day of its own goes to tomorrow when today can't hold what is already on it (`day_load`, the same count as the capacity bar). Not built: that default does not apply to tasks made by hand in the app or from mail, which have no assistant in the way to say it.)
6. Teaching: removal reasons, proposed rules, taught rules tab, scorecard. (Built: four removal reasons kept in `bot_feedback`; the same reason three times for the same sort of thing from the same source, or one "never", makes `bot_rules` propose a rule written by code in plain words; the owner edits and approves or refuses it; approved rules are written into that bot's chat instructions, and a "never" on a mail alert mutes that sender's phone alerts in that workspace. Endpoints `GET /v1/agent/bots/{id}/rules`, `POST .../rules/{rule}/approve | dismiss`, `DELETE .../rules/{rule}`, `GET .../scorecard`; migration 0029. Bots > Desks has Queue, Taught rules and Scorecard tabs. Also built: a "never" on a plan is a `mute_plan` rule that stops that workspace's evening plan once approved; a plain note's wording can come from a model (AI job `rule_wording`, `domain/teaching_jobs.py`, test set `evals/rule_wording.jsonl`, checked for one short sentence about the thing with no invented numbers, and falling back to the template when no model is chosen or it fails; rules code enforces keep the sentence code wrote); undoing a removal also forgets its reason and a rule it proposed that is still waiting for a yes. Not built: rules do not yet silence questions or the walking list on their own, only the bot's chat answers, mail alerts and the evening plan.)

Each step ships on its own and leaves the app working.

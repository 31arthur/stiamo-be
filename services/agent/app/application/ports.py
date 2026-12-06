"""Ports: what the use cases need from the outside world."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.domain.llm import AiError, ChatResult, Message, ModelInfo, ToolSpec


class LlmClient(ABC):
    @abstractmethod
    async def list_models(self) -> list[ModelInfo]:
        """The models this key can use. Raises AiError."""

    @abstractmethod
    async def chat(self, *, model: str, messages: list[Message], tools: list[ToolSpec], thinking: str) -> ChatResult:
        """One turn. Raises AiError."""


class DecisionClient(ABC):
    @abstractmethod
    async def decide(self, *, model: str, state: Any, questions: dict[str, Any]) -> dict[str, Any]:
        """Typed answers (with probabilities) to typed questions about `state`. Raises AiError."""


class DataGateway(ABC):
    """The practice's own data, as the signed-in person would see it."""

    @abstractmethod
    async def cases(self) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def hearings(self) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def attachments(self) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def records(self, table: str) -> list[dict[str, Any]]:
        """Every record of a Stiamo collection (see `TABLES`), as the practice service gives them."""

    @abstractmethod
    async def mail_uids(self, account_id: str, folder: str, since: date | None, before: date | None) -> dict[str, Any]:
        """{uidValidity, uids}: the messages of a folder in a date range, newest first. Reads no mail."""

    @abstractmethod
    async def mail_summaries(self, account_id: str, folder: str, uids: list[int]) -> list[dict[str, Any]]:
        """List rows (sender, subject, date, start of the text) for up to 100 messages, newest first."""

    @abstractmethod
    async def feed_items(self, feeds: list[dict[str, Any]], since_days: int | None, known_ids: set[str], limit: int) -> tuple[list[dict[str, Any]], int]:
        """The newest news articles from the feeds that aren't already known (by id), up to `limit`, read from their publishers; and how
        many new ones there are in all."""

    @abstractmethod
    async def mail_message(self, account_id: str, folder: str, uid: int) -> dict[str, Any]:
        """One whole email as the mail service gives it: {subject, sender, to, date, text, ...}."""

    @abstractmethod
    async def create_meeting(self, record: dict[str, Any]) -> str:
        """Adds a meeting to the calendar (the practice service). Returns its id."""

    @abstractmethod
    async def mail_correspondents(self, account_id: str) -> list[str]: ...

    async def mail_sent_ids(self, account_id: str) -> list[str]:
        """The Message-IDs of what this mailbox has sent, so a reply can be matched to the mail it answers. Empty when it can't be told."""
        return []

    @abstractmethod
    async def mail_trash(self, account_id: str, folder: str, uids: list[int]) -> int:
        """Moves messages to the mailbox's Trash folder. Never deletes."""

    @abstractmethod
    async def mail_accounts(self) -> list[dict[str, Any]]:
        """The mailboxes the owner has connected: {id, workspace, label, address, ...}."""

    @abstractmethod
    async def mail_test(self, account_id: str) -> None:
        """Opens a connection to the mailbox's server and signs in. Raises with the server's own reason when it can't."""

    @abstractmethod
    async def mail_send(self, account_id: str, message: dict[str, Any]) -> str:
        """Sends a message from a mailbox ({to, subject, text, html, inReplyTo, references}). Returns the new message's id."""

    @abstractmethod
    async def drive_available(self) -> bool: ...

    @abstractmethod
    async def drive_search(self, query: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def drive_suggest(self, terms: list[str]) -> list[dict[str, Any]]: ...

    async def calendar_events(self, start: str, end: str) -> list[dict[str, Any]]:
        """The events in the owner's Google calendars between two days (YYYY-MM-DD), on their own clock. Empty when none are connected."""
        return []

    async def contacts(self, query: str = "", limit: int = 50) -> list[dict[str, Any]]:
        """People from the owner's Google contacts (each with name, phones, emails, organisation, workspaces), by a word in their name. Empty when none are connected."""
        return []

    async def contacts_recent(self, days: int = 14) -> list[dict[str, Any]]:
        """The contacts that appeared in the owner's Google contacts in the last so many days (not those already there when an account was first read), newest first."""
        return []

    async def contact_update(self, contact_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        """Changes what the owner knows about a contact (tags, profile, zone, "no rapport plan"). The contact as it is now, or None."""
        return None

    async def calendar_sync(self) -> dict[str, Any] | None:
        """Has Google's calendars read and Stiamo's meetings, tasks and calls sent to them now. What it did ({pulled, sent, errors}), or None when
        the calendar service couldn't be reached (nothing is lost: the background sync does it within minutes)."""
        return None

    async def chapters(self, story_id: str) -> list[dict[str, Any]]:
        """A story's chapters, in the order written."""
        return []

    async def write_chapter(self, story_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Writes a chapter in one step (the practice service's /chapters/write): the prose, and what it moves, adds and leaves."""
        raise AiError("Chapters can't be written from here.")

    async def join_cast(self, body: dict[str, Any]) -> dict[str, Any]:
        """Brings someone into the cast (the practice service's /characters/join): found by id, phone or Google contact before a new
        character is made, with their part in a story when one is given."""
        raise AiError("The cast can't be changed from here.")

    async def google_links(self) -> dict[str, dict[str, Any] | None]:
        """What is connected to Google, as the calendar service reports it: {"calendar": status, "contacts": status}. A value is None when the
        service didn't answer; an empty dict when it isn't asked at all."""
        return {}

    @abstractmethod
    async def save_record(self, table: str, record: dict[str, Any]) -> None:
        """Writes one task or follow-up back (create or replace), as the owner."""


@dataclass
class UserSettings:
    user_id: str
    email: str = ""
    #: provider id -> API key (decrypted).
    keys: dict[str, str] = field(default_factory=dict)
    #: agent id -> {providerId, modelId, thinking}. The key "*" is the choice made last anywhere, which an agent
    #: that has none of its own starts from.
    selections: dict[str, dict[str, Any]] = field(default_factory=dict)
    decision: dict[str, Any] | None = None
    #: agent id -> the prompt this person wrote for it. An agent with no entry uses its own default.
    prompts: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: agent id -> the workspaces it is shown in. An agent with no entry uses its own default.
    workspaces: dict[str, list[str]] = field(default_factory=dict)
    updated_at: datetime | None = None
    #: The daily planner's evening run: {enabled, time "HH:MM", timezone, channels}. Empty: never set.
    planner: dict[str, Any] = field(default_factory=dict)
    #: Reminders about calls not marked done: {enabled, voice, model, state}. `state` is where each day's reminders have got to.
    reminders: dict[str, Any] = field(default_factory=dict)
    #: Organisation themes: how replies to each organisation sound and look (see domain/themes.py).
    themes: list[dict[str, Any]] = field(default_factory=list)
    #: The priority mail watch: {off: [workspaces whose watch is switched off]}. See application/mailwatch.py.
    mailwatch: dict[str, Any] = field(default_factory=dict)
    #: What was said about time inside events: {events: {key: [mode, day]}, rules: {title: mode}, asked: {short: question}}. See application/availability.py.
    availability: dict[str, Any] = field(default_factory=dict)
    #: Reserved (the earlier, linear workflow form, no longer used): kept so existing rows still load.
    graphs: dict[str, Any] = field(default_factory=dict)
    #: Each agent's workflow in the item-passing form (see domain/flow.py), where it was changed from the default: {agent_id: {nodes, connections}}.
    flows: dict[str, Any] = field(default_factory=dict)
    #: Agents the person created from workflows: {agent_id: {name, description, system, packs, suggestions}}.
    custom_agents: dict[str, Any] = field(default_factory=dict)
    #: Workflows paused at an Ask me node, waiting for a button on the phone: {short id: what is needed to carry on}. See flowrun.py.
    flow_waits: dict[str, Any] = field(default_factory=dict)
    #: The story editor: {settings, stories: {id: ladder memory}, asked: {short: question}, sent: {workspace: day}, room, log}. See application/editor.py.
    editor: dict[str, Any] = field(default_factory=dict)


class SettingsRepository(ABC):
    @abstractmethod
    async def get(self, user_id: str) -> UserSettings | None: ...

    @abstractmethod
    async def save(self, settings: UserSettings) -> None: ...

    @abstractmethod
    async def planners(self) -> list[UserSettings]:
        """Everyone whose evening plan is switched on."""

    @abstractmethod
    async def with_reminders(self) -> list[UserSettings]:
        """Everyone whose reminders about calls are switched on."""

    @abstractmethod
    async def everyone(self) -> list[UserSettings]:
        """Everyone who has used the agents at all (they have a row of settings)."""


@dataclass
class Channel:
    id: str
    user_id: str
    kind: str  # "telegram" | "whatsapp"
    #: Secrets (decrypted): the bot token or the Twilio auth token, and the webhook secret.
    secrets: dict[str, str] = field(default_factory=dict)
    #: What can be shown: the bot's name, the sender number, who is allowed.
    public: dict[str, Any] = field(default_factory=dict)
    #: Working state: the pairing code, the last Telegram update handled.
    state: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None


class ChannelRepository(ABC):
    @abstractmethod
    async def get(self, channel_id: str) -> Channel | None: ...

    @abstractmethod
    async def for_user(self, user_id: str) -> list[Channel]: ...

    @abstractmethod
    async def save(self, channel: Channel) -> None: ...

    @abstractmethod
    async def delete(self, channel_id: str) -> None: ...

    @abstractmethod
    async def all_telegram(self) -> list[Channel]:
        """Every connected Telegram bot, of everyone."""


@dataclass
class RunRecord:
    """One time an agent was asked, kept so a person can see what it was given and what it did."""

    id: str
    user_id: str
    agent_id: str
    #: chat, telegram, whatsapp, test or schedule.
    trigger: str
    #: ok or error.
    status: str
    started_at: datetime
    duration_ms: int = 0
    provider: str = ""
    model: str = ""
    thinking: str = "off"
    #: What was asked, as typed.
    input: str = ""
    #: The message as the model got it (the input wrapped by the agent's template) and the system prompt, filled in.
    user_message: str = ""
    system_prompt: str = ""
    #: The tools the model was offered.
    tools: list[str] = field(default_factory=list)
    #: What the model did, one entry per tool call (see Step.to_log).
    steps: list[dict[str, Any]] = field(default_factory=list)
    #: How many steps, kept apart so the history list needn't load the steps themselves.
    steps_count: int = 0
    output: str = ""
    found_count: int = 0
    error: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    channel: str | None = None
    #: Which version of a workflow agent ran (0 for chat agents).
    version: int = 0
    #: The run that asked this one (Chittu's, when a sub-agent was asked), so a run is a tree.
    parent_id: str | None = None
    #: The agent's name at the time, for the usage history.
    agent_name: str = ""
    #: The workspace it ran under (its data was limited to that one); empty when it saw every workspace.
    workspace: str = ""
    #: What each node of the workflow did, in the order they ran (see application/flowrun.py).
    trace: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class UsageRow:
    """What one run used. See UsageModel."""

    id: str
    agent_id: str
    agent_name: str
    kind: str
    trigger: str
    status: str
    at: datetime
    duration_ms: int = 0
    provider: str = ""
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float | None = None
    items: int = 0


class RunLog(ABC):
    """Where runs are kept. Writes never share the request's transaction: a failed run is logged too."""

    @abstractmethod
    async def usage_rows(self, user_id: str, *, since: datetime | None = None, agent_id: str | None = None, before: datetime | None = None, limit: int = 50_000) -> list[UsageRow]:
        """What runs used, newest first."""

    @abstractmethod
    async def add(self, record: RunRecord) -> None: ...

    @abstractmethod
    async def recent(self, user_id: str, agent_id: str, *, limit: int, before: datetime | None = None) -> list[RunRecord]: ...

    @abstractmethod
    async def get(self, user_id: str, run_id: str) -> RunRecord | None: ...

    @abstractmethod
    async def children(self, user_id: str, parent_id: str) -> list[RunRecord]:
        """Light copies of the runs a run asked for, oldest first."""

    @abstractmethod
    async def since(self, user_id: str, agent_id: str, since: datetime) -> list[RunRecord]:
        """Light copies (no prompts or steps) of every run since a time, for statistics."""

    @abstractmethod
    async def count(self, user_id: str, agent_id: str) -> int: ...

    @abstractmethod
    async def clear(self, user_id: str, agent_id: str) -> int: ...


class TelegramApi(ABC):
    @abstractmethod
    async def get_me(self, token: str) -> dict[str, Any]: ...

    @abstractmethod
    async def set_webhook(self, token: str, url: str, secret: str) -> None: ...

    @abstractmethod
    async def delete_webhook(self, token: str) -> None: ...

    @abstractmethod
    async def send_message(self, token: str, chat_id: int | str, text: str, html: bool = False, buttons: list[list[dict[str, str]]] | None = None) -> int | None:
        """Sends a message, with an inline keyboard (`buttons`: rows of {text, url | callback_data}) if given. Returns its id in the chat."""


    @abstractmethod
    async def send_typing(self, token: str, chat_id: int | str) -> None: ...

    @abstractmethod
    async def answer_callback(self, token: str, callback_id: str, text: str = "") -> None:
        """Tells Telegram a button was pressed (it shows a spinner until then)."""

    @abstractmethod
    async def edit_buttons(self, token: str, chat_id: int | str, message_id: int, buttons: list[list[dict[str, str]]] | None) -> None:
        """Replaces the buttons under a message, or takes them away (None)."""

    @abstractmethod
    async def edit_message(self, token: str, chat_id: int | str, message_id: int, text: str, html: bool = False, buttons: list[list[dict[str, str]]] | None = None) -> None:
        """Changes the words of a message already sent, and its buttons (none, by default). Raises when Telegram refuses."""

    @abstractmethod
    async def delete_message(self, token: str, chat_id: int | str, message_id: int) -> None:
        """Takes a message the bot sent out of the chat. Raises when Telegram refuses (too old, already gone)."""

    @abstractmethod
    async def download_file(self, token: str, file_id: str) -> bytes:
        """What a person sent (a voice note, say), as bytes."""


class CallApi(ABC):
    """Rings a Telegram account and reads a message aloud when it is answered."""

    @abstractmethod
    async def call(self, user: str, text: str, lang: str, repeat: int) -> None:
        """`user` is a Telegram @username or a phone number with its country code. Raises ValidationFailed when the call can't be placed."""


class VoiceApi(ABC):
    """Turns what you say in a voice note into words."""

    @abstractmethod
    async def check(self, key: str) -> None:
        """Raises ValidationFailed when the service doesn't accept the key."""

    @abstractmethod
    async def transcribe(self, key: str, audio: bytes, mime: str) -> str:
        """What was said in the audio, as text."""


class TwilioApi(ABC):
    @abstractmethod
    async def check_account(self, sid: str, auth_token: str) -> str:
        """The account's friendly name. Raises AiError-like ValidationFailed on bad credentials."""

    @abstractmethod
    async def send_whatsapp(self, sid: str, auth_token: str, sender: str, to: str, text: str) -> None: ...


class AccessTokens(ABC):
    @abstractmethod
    def mint(self, user_id: str, email: str) -> str:
        """A short-lived access token for the owner, so the other services answer as they would to the browser."""


@dataclass
class Workflow:
    """An agent a person built: a source, filters, a prompt and labels. Configuration only; the pipeline is code."""

    id: str
    user_id: str
    name: str
    description: str
    config: dict[str, Any]
    version: int = 1
    created_at: datetime | None = None
    updated_at: datetime | None = None
    last_run_at: datetime | None = None


@dataclass
class LedgerEntry:
    """What was decided about one item, and what a person did with it. Keeps a re-run from deciding the same item twice."""

    id: str
    agent_id: str
    user_id: str
    item_id: str
    title: str = ""
    #: A short excerpt, not the whole item.
    excerpt: str = ""
    label: str | None = None
    confidence: float = 0.0
    reason: str = ""
    #: proposed, needs_review, approved, dismissed.
    status: str = "proposed"
    run_id: str = ""
    version: int = 1
    created_at: datetime | None = None
    decided_at: datetime | None = None
    #: What the agent worked out about the item: a summary, priority, suggested action and any event (see analysis in domain/workflows.py).
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Execution:
    """One real run of a workflow agent."""

    id: str
    agent_id: str
    user_id: str
    started_at: datetime
    duration_ms: int = 0
    status: str = "ok"
    summary: str = ""
    counts: dict[str, Any] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    version: int = 1


class WorkflowRepository(ABC):
    @abstractmethod
    async def all(self, user_id: str) -> list[Workflow]: ...

    @abstractmethod
    async def get(self, user_id: str, workflow_id: str) -> Workflow | None: ...

    @abstractmethod
    async def listening(self) -> list[Workflow]:
        """Every agent, for every person, that is set to listen to its mailbox. Read when the service starts."""

    @abstractmethod
    async def save(self, workflow: Workflow) -> None:
        """Creates it, or replaces it and keeps the earlier version's configuration."""

    @abstractmethod
    async def delete(self, user_id: str, workflow_id: str) -> None:
        """The workflow, its versions and its ledger."""

    @abstractmethod
    async def seen(self, workflow_id: str) -> set[str]:
        """The ids of every item already decided."""

    @abstractmethod
    async def record(self, entries: list[LedgerEntry]) -> None:
        """Adds entries, replacing an earlier entry for the same item."""

    @abstractmethod
    async def review(self, user_id: str, workflow_id: str, statuses: list[str], limit: int = 200) -> list[LedgerEntry]: ...

    @abstractmethod
    async def decide(self, user_id: str, workflow_id: str, item_ids: list[str], status: str, label: str | None = None, note: str | None = None) -> int:
        """Approve or dismiss items awaiting a person. Returns how many were changed."""

    @abstractmethod
    async def entry(self, user_id: str, workflow_id: str, item_id: str) -> LedgerEntry | None: ...

    @abstractmethod
    async def upstream_entries(self, user_id: str, workflow_id: str, statuses: list[str], limit: int = 2000) -> list[LedgerEntry]:
        """What an agent judged, in the given states, newest first: the mail a later agent goes on to read."""

    @abstractmethod
    async def since(self, user_id: str, since: datetime, limit: int = 20000) -> list[LedgerEntry]:
        """Everything every agent of the person decided since a moment, newest first: what the insights are counted from."""

    @abstractmethod
    async def queue(self, user_id: str, statuses: list[str], limit: int = 500) -> list[LedgerEntry]:
        """Items waiting on the person across every agent they built, newest first."""

    @abstractmethod
    async def settle(self, user_id: str, workflow_id: str, item_id: str, status: str, data: dict[str, Any] | None = None) -> bool:
        """Moves one item to a new state (and replaces its data when given). False if there is no such item."""

    @abstractmethod
    async def counts(self, workflow_id: str) -> dict[str, int]:
        """How many ledger entries are in each status."""

    @abstractmethod
    async def touch(self, workflow_id: str, when: datetime) -> None: ...

    @abstractmethod
    async def add_execution(self, execution: Execution) -> None: ...

    @abstractmethod
    async def executions(self, user_id: str, workflow_id: str, limit: int = 50) -> list[Execution]:
        """The real runs of a workflow, newest first."""

    @abstractmethod
    async def execution(self, user_id: str, workflow_id: str, run_id: str) -> Execution | None: ...

    @abstractmethod
    async def run_items(self, user_id: str, workflow_id: str, run_id: str, limit: int = 2000) -> list[LedgerEntry]:
        """What was decided in one run, as it stands now (a person may have approved or dismissed some since)."""

    @abstractmethod
    async def run_status_counts(self, workflow_id: str) -> dict[str, dict[str, int]]:
        """For each run: how many of its items are in each status now."""


@dataclass
class DayPlan:
    """The plan for one day: a written briefing, and the time blocks proposed for tasks and follow-ups."""

    id: str
    user_id: str
    day: str
    status: str  # proposed | applied | dismissed
    briefing: str
    blocks: list[dict[str, Any]]
    run_id: str | None
    trigger: str
    created_at: datetime
    decided_at: datetime | None = None
    #: The briefing as a card (sections of real items), when the planner laid it out that way.
    card: dict[str, Any] | None = None
    #: The workspace this plan is for; empty is a plan for everything at once.
    workspace: str = ""


@dataclass
class Alert:
    """An urgent email an agent raised on the phone, and where it has got to: the suggested replies, the draft being approved, who is waiting to be asked."""

    id: str
    user_id: str
    #: The email's id as an agent knows it (mailbox:validity:uid); "sample:…" for a test alert.
    item_id: str
    workflow_id: str | None
    workspace: str
    account_id: str
    folder: str
    uid: int
    subject: str
    sender_name: str
    sender_address: str
    #: The email's Message-ID, so a reply sits in its thread.
    message_id: str = ""
    summary: str = ""
    action: str = ""
    due: str = ""
    priority: str = "high"
    replies: list[dict[str, str]] = field(default_factory=list)
    theme_id: str | None = None
    status: str = "open"  # open | replied | handled
    #: The reply being approved: {to, subject, body, intent, instruction}.
    draft: dict[str, Any] | None = None
    #: Set while "write my own" waits for what to say: {chat, at}.
    awaiting: dict[str, Any] | None = None
    #: Where it was sent: [{channel, chat, message}].
    chats: list[dict[str, Any]] = field(default_factory=list)
    sample: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AlertRepository(ABC):
    @abstractmethod
    async def get(self, alert_id: str) -> Alert | None: ...

    @abstractmethod
    async def by_item(self, user_id: str, item_id: str) -> Alert | None: ...

    @abstractmethod
    async def waiting_for(self, user_id: str, chat: int | str) -> Alert | None:
        """The open alert whose "write my own" is waiting for this chat to say something."""

    @abstractmethod
    async def recent(self, user_id: str, limit: int = 30) -> list[Alert]: ...

    @abstractmethod
    async def save(self, alert: Alert) -> None: ...


@dataclass
class Delivery:
    """One thing sent to the person's phone: what, where, and whether it got there."""

    id: str
    user_id: str
    #: alert, reminder, plan, voice, call, message or test.
    kind: str
    #: telegram, whatsapp or call.
    channel: str
    #: Who it went to, as the person would recognise it: a bot and chat, a number, a username.
    target: str
    ok: bool
    error: str = ""
    #: A few words on what it was (an email's subject, how many calls were pending).
    summary: str = ""
    workspace: str | None = None
    created_at: datetime | None = None


class DeliveryLog(ABC):
    @abstractmethod
    async def add(self, user_id: str, kind: str, channel: str, target: str, ok: bool, error: str = "", summary: str = "", workspace: str | None = None) -> None: ...

    @abstractmethod
    async def recent(self, user_id: str, limit: int = 50, failed_only: bool = False) -> list[Delivery]: ...

    @abstractmethod
    async def counts(self, user_id: str, since: datetime) -> dict[str, int]:
        """{sent, failed} since a moment."""


class DayPlanRepository(ABC):
    @abstractmethod
    async def for_day(self, user_id: str, day: str, workspace: str = "") -> DayPlan | None: ...

    @abstractmethod
    async def recent(self, user_id: str, limit: int = 10, workspace: str | None = None) -> list[DayPlan]: ...

    @abstractmethod
    async def get(self, user_id: str, plan_id: str) -> DayPlan | None: ...

    @abstractmethod
    async def save(self, plan: DayPlan) -> None: ...


@dataclass
class Proposal:
    """Something an agent suggests adding or changing. Kept until the person approves it (it is then saved) or drops it."""

    id: str
    user_id: str
    agent_id: str
    #: What kind: task.create, task.update, followUp.create, followUp.update, hearing.create, case.create, plan.create.
    action: str
    title: str
    #: The details shown to the person, one per line.
    lines: list[str]
    #: What approving does, in order: {table, id, create, patch}. A create writes `patch` as the whole record; an update
    #: merges it into the record as it is when approved.
    ops: list[dict[str, Any]]
    status: str  # pending | applied | dropped
    channel_id: str | None
    created_at: datetime
    decided_at: datetime | None = None


class ProposalRepository(ABC):
    @abstractmethod
    async def add(self, p: Proposal) -> None: ...

    @abstractmethod
    async def get(self, user_id: str, proposal_id: str) -> Proposal | None: ...

    @abstractmethod
    async def pending_in(self, user_id: str, channel_id: str, since: datetime) -> list[Proposal]:
        """What was proposed in one chat since a time, still waiting, oldest first."""

    @abstractmethod
    async def pending(self, user_id: str, since: datetime, limit: int = 50) -> list[Proposal]:
        """Everything an agent proposed that is still waiting, in any chat or the app, newest first."""

    @abstractmethod
    async def since(self, user_id: str, since: datetime, channel_id: str) -> list[Proposal]:
        """Everything proposed in one chat since a time, whatever became of it."""

    @abstractmethod
    async def save(self, p: Proposal) -> None: ...


@dataclass
class Conversation:
    """One thread with one agent: what was asked and answered (for showing), and what the model was last told (for carrying on)."""

    id: str
    user_id: str
    agent_id: str
    #: A workspace id, or "all".
    workspace: str
    title: str
    turns: list[dict[str, Any]]
    messages: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    #: What the conversation has established across the agents that answered: its focus (case, day) and a line per older exchange.
    context: dict[str, Any] = field(default_factory=dict)
    #: Set for a thread that is a phone chat (Telegram or WhatsApp): which one, so the next message goes into it.
    channel_key: str | None = None


class ConversationRepository(ABC):
    @abstractmethod
    async def recent(self, user_id: str, workspace: str | None, limit: int = 200) -> list[Conversation]: ...

    @abstractmethod
    async def get(self, user_id: str, conversation_id: str) -> Conversation | None: ...

    @abstractmethod
    async def by_channel(self, user_id: str, channel_key: str) -> Conversation | None:
        """The thread a phone chat is in right now."""

    @abstractmethod
    async def save(self, c: Conversation) -> None: ...

    @abstractmethod
    async def delete(self, user_id: str, conversation_id: str) -> None: ...

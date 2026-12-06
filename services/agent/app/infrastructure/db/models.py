from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from stiamo_common.db import Base, UTCDateTime

Json = JSON().with_variant(JSONB(), "postgresql")


class SettingsModel(Base):
    """One row per person: their AI keys (sealed), the model in use, the decision model and the prompt."""

    __tablename__ = "agent_settings"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), default="")
    keys_sealed: Mapped[str | None] = mapped_column(Text)
    #: agent id -> the provider, model and thinking level chosen for it.
    selection: Mapped[dict[str, Any] | None] = mapped_column(Json)
    decision: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: agent id -> the prompt the person wrote for it.
    prompt: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: agent id -> the workspaces it is shown in.
    workspaces: Mapped[dict[str, list[str]] | None] = mapped_column(Json)
    #: The daily planner's evening run: whether it is on, when, in which time zone.
    planner: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: Reminders about calls not marked done: whether they are on, spoken or not, and where each day's have got to.
    reminders: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: Organisation themes: how replies to each organisation sound and look.
    themes: Mapped[list[dict[str, Any]] | None] = mapped_column(Json)
    #: The priority mail watch: which workspaces have it switched off.
    mailwatch: Mapped[dict[str, Any] | None] = mapped_column(Json)
    availability: Mapped[dict[str, Any] | None] = mapped_column(Json)
    graphs: Mapped[dict[str, Any] | None] = mapped_column(Json)
    flows: Mapped[dict[str, Any] | None] = mapped_column(Json)
    custom_agents: Mapped[dict[str, Any] | None] = mapped_column(Json)
    flow_waits: Mapped[dict[str, Any] | None] = mapped_column(Json)
    editor: Mapped[dict[str, Any] | None] = mapped_column(Json)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)


class ChannelModel(Base):
    """A Telegram bot or a WhatsApp (Twilio) number the person has connected."""

    __tablename__ = "agent_channels"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(12))
    secrets_sealed: Mapped[str | None] = mapped_column(Text)
    public: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    state: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_agent_channels_user", "user_id"),)


class RunModel(Base):
    """One time an agent was asked: what it was given, what it did, what it answered."""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    agent_id: Mapped[str] = mapped_column(String(64))
    trigger: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(8))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    provider: Mapped[str] = mapped_column(String(16), default="")
    model: Mapped[str] = mapped_column(String(200), default="")
    thinking: Mapped[str] = mapped_column(String(8), default="off")
    input: Mapped[str] = mapped_column(Text, default="")
    user_message: Mapped[str] = mapped_column(Text, default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    tools: Mapped[list[str]] = mapped_column(Json, default=list)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    steps_count: Mapped[int] = mapped_column(Integer, default=0)
    output: Mapped[str] = mapped_column(Text, default="")
    found_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    usage: Mapped[dict[str, int]] = mapped_column(Json, default=dict)
    channel: Mapped[str | None] = mapped_column(String(36))
    version: Mapped[int] = mapped_column(Integer, default=0)
    workspace: Mapped[str] = mapped_column(String(16), default="", server_default="")
    trace: Mapped[list[dict[str, Any]] | None] = mapped_column(Json)
    parent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    __table_args__ = (Index("ix_agent_runs_agent", "user_id", "agent_id", "started_at"), Index("ix_agent_runs_parent", "parent_id"))


class UsageModel(Base):
    """What one run of an agent used: kept apart from the run's own record, so history pruned or cleared doesn't take the totals with it."""

    __tablename__ = "agent_usage"

    #: The run's id.
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    agent_id: Mapped[str] = mapped_column(String(64))
    #: The agent's name when it ran, so the line still reads right after the agent is renamed or deleted.
    agent_name: Mapped[str] = mapped_column(String(100), default="")
    kind: Mapped[str] = mapped_column(String(8), default="chat")
    trigger: Mapped[str] = mapped_column(String(16), default="")
    status: Mapped[str] = mapped_column(String(8), default="ok")
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    provider: Mapped[str] = mapped_column(String(16), default="")
    model: Mapped[str] = mapped_column(String(200), default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    #: US dollars, when the provider says what it charged (OpenRouter and the decision model do); empty otherwise.
    cost: Mapped[float | None] = mapped_column(Float)
    #: How many emails or records a workflow run judged.
    items: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (Index("ix_agent_usage_user", "user_id", "at"), Index("ix_agent_usage_agent", "user_id", "agent_id", "at"))


class WorkflowModel(Base):
    """An agent a person built."""

    __tablename__ = "workflow_agents"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(300), default="")
    config: Mapped[dict[str, Any]] = mapped_column(Json)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_workflow_agents_user", "user_id"),)


class ExecutionModel(Base):
    """One real run of a workflow agent: what it read, what it decided, and how it went. The items are in the ledger, under the run's id."""

    __tablename__ = "workflow_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(36))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(8), default="ok")
    summary: Mapped[str] = mapped_column(Text, default="")
    counts: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    stats: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)

    __table_args__ = (Index("ix_workflow_executions_agent", "agent_id", "started_at"),)


class WorkflowVersionModel(Base):
    """Every configuration a workflow has had, so a change can be traced and rolled back."""

    __tablename__ = "workflow_versions"

    agent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(Json)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class LedgerModel(Base):
    """What was decided about each item of a workflow, and what happened to it."""

    __tablename__ = "workflow_ledger"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(200), default="")
    excerpt: Mapped[str] = mapped_column(Text, default="")
    label: Mapped[str | None] = mapped_column(String(40))
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16))
    run_id: Mapped[str] = mapped_column(String(36), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    data: Mapped[dict[str, Any] | None] = mapped_column(Json)

    __table_args__ = (UniqueConstraint("agent_id", "item_id", name="uq_ledger_item"), Index("ix_ledger_status", "agent_id", "status"))


class AlertModel(Base):
    """An urgent email raised on the phone, and where it has got to (the replies suggested, the draft being approved)."""

    __tablename__ = "mail_alerts"

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(200))
    workflow_id: Mapped[str | None] = mapped_column(String(64))
    workspace: Mapped[str] = mapped_column(String(16), default="")
    account_id: Mapped[str] = mapped_column(String(64), default="")
    folder: Mapped[str] = mapped_column(String(300), default="INBOX")
    uid: Mapped[int] = mapped_column(Integer, default=0)
    subject: Mapped[str] = mapped_column(String(400), default="")
    sender_name: Mapped[str] = mapped_column(String(200), default="")
    sender_address: Mapped[str] = mapped_column(String(320), default="")
    message_id: Mapped[str] = mapped_column(String(998), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    action: Mapped[str] = mapped_column(String(300), default="")
    due: Mapped[str] = mapped_column(String(10), default="")
    priority: Mapped[str] = mapped_column(String(8), default="high")
    replies: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    theme_id: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="open")
    draft: Mapped[dict[str, Any] | None] = mapped_column(Json)
    awaiting: Mapped[dict[str, Any] | None] = mapped_column(Json)
    chats: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    sample: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (UniqueConstraint("user_id", "item_id", name="uq_mail_alerts_item"), Index("ix_mail_alerts_user", "user_id", "created_at"))


class DeliveryModel(Base):
    """What was sent to the person's phone (an alert, a reminder, a call) and whether it got there. Kept for a month."""

    __tablename__ = "deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(12))
    channel: Mapped[str] = mapped_column(String(12))
    target: Mapped[str] = mapped_column(String(160), default="")
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(String(300), default="")
    workspace: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_deliveries_user", "user_id", "created_at"),)


class DayPlanModel(Base):
    """What the daily planner made for one day: the briefing and the schedule it proposed, until the person approves or dismisses it."""

    __tablename__ = "day_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    day: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(12))
    briefing: Mapped[str] = mapped_column(Text, default="")
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    run_id: Mapped[str | None] = mapped_column(String(36))
    trigger: Mapped[str] = mapped_column(String(12), default="evening")
    card: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: Which workspace's day this is; empty for one plan across all of them.
    workspace: Mapped[str] = mapped_column(String(16), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (UniqueConstraint("user_id", "day", "workspace", name="uq_day_plans_user_day_ws"),)


class ProposalModel(Base):
    """What an agent proposed to add or change, kept until the person approves or drops it."""

    __tablename__ = "agent_proposals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    agent_id: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(300))
    lines: Mapped[list[str]] = mapped_column(Json, default=list)
    ops: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    status: Mapped[str] = mapped_column(String(10))
    channel_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_agent_proposals_user", "user_id", "status"),)


class ConversationModel(Base):
    """A thread with one of the team's agents."""

    __tablename__ = "agent_conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    agent_id: Mapped[str] = mapped_column(String(64))
    workspace: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(120), default="")
    turns: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    messages: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    context: Mapped[dict[str, Any] | None] = mapped_column(Json)
    channel_key: Mapped[str | None] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_agent_conversations_user", "user_id", "updated_at"), Index("ix_agent_conversations_channel", "user_id", "channel_key"))



class ActionItemModel(Base):
    """An action item Chittu keeps himself: an email that needs the owner, something the owner told him. (Tasks, calls, meetings and hearings stay in the
    practice service and are read as items; see domain/actionitems.py.)"""

    __tablename__ = "action_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(12))
    title: Mapped[str] = mapped_column(String(300))
    workspace: Mapped[str] = mapped_column(String(16), default="personal")
    day: Mapped[str | None] = mapped_column(String(10))
    start: Mapped[int | None] = mapped_column()
    duration: Mapped[int | None] = mapped_column()
    due: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="open")
    priority: Mapped[str] = mapped_column(String(8), default="normal")
    source: Mapped[str] = mapped_column(String(24), default="chittu")
    #: What it points at: the mail (account, uid, agent), the case, the contact.
    links: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_action_items_user", "user_id", "status", "day"),)


class ActionEventModel(Base):
    """The history of every action item, one row per change, never edited: who did what to which item, what it was before and after, and why."""

    __tablename__ = "action_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    #: The item's ref ("task:ab12", "mail:cd34").
    item_ref: Mapped[str] = mapped_column(String(80))
    #: created, moved, completed, reopened, snoozed, cancelled, updated, queued, resolved, undone.
    event: Mapped[str] = mapped_column(String(16))
    #: Who: "owner", "chittu", an agent's name, or "system".
    actor: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300), default="")
    before: Mapped[dict[str, Any] | None] = mapped_column(Json)
    after: Mapped[dict[str, Any] | None] = mapped_column(Json)
    reason: Mapped[str] = mapped_column(String(400), default="")
    changeset_id: Mapped[str | None] = mapped_column(String(36))
    run_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_action_events_item", "user_id", "item_ref", "created_at"), Index("ix_action_events_changeset", "changeset_id"))


class ActionChangesetModel(Base):
    """A group of changes made together (move everything on Friday to Monday): previewed, then applied once, and undone as a whole."""

    __tablename__ = "action_changesets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    title: Mapped[str] = mapped_column(String(300))
    #: pending (previewed), applied, undone, dropped.
    status: Mapped[str] = mapped_column(String(10))
    #: [{ref, table, id, before, after}]: what each change was and what it becomes.
    ops: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    summary: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    actor: Mapped[str] = mapped_column(String(40), default="chittu")
    channel_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_action_changesets_user", "user_id", "status"),)


class ActionQueueModel(Base):
    """What Chittu is bringing to the owner on Telegram, one thing at a time: the order, where he is in it, and how it is going."""

    __tablename__ = "action_queues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    day: Mapped[str] = mapped_column(String(10))
    #: waiting (the hello was sent, the owner has not said start), active, paused, done.
    status: Mapped[str] = mapped_column(String(10))
    #: [{ref, state}] state: pending, shown, done, moved, skipped, snoozed.
    entries: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    cursor: Mapped[int] = mapped_column(default=0)
    #: Where it stands: the entry in front of the owner, how many were shown in this sitting, whether it was nudged, and what replaced it.
    shown: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: What the list is ("Your calls") and where it came from: morning, ask (a question) or ai (a list a model gave as JSON).
    title: Mapped[str] = mapped_column(String(80), default="", server_default="")
    source: Mapped[str] = mapped_column(String(12), default="ask", server_default="ask")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_action_queues_user", "user_id", "status"),)



class RapportPlanModel(Base):
    """A plan for staying in touch with one business contact: who they are (as it was when the plan began), the tier, and the touches with their dates, purposes and outcomes."""

    __tablename__ = "rapport_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    #: One plan per person: their first email, else their number, else the contact's id.
    contact_key: Mapped[str] = mapped_column(String(200))
    contact_id: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(200))
    workspaces: Mapped[list[str]] = mapped_column(Json, default=list)
    phone: Mapped[str] = mapped_column(String(32), default="")
    zone: Mapped[str] = mapped_column(String(64), default="")
    #: Organisation, title, tags and profile, as they were when the plan began or last changed.
    about: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    tier: Mapped[str] = mapped_column(String(1), default="B")
    #: active, paused, excluded, done.
    status: Mapped[str] = mapped_column(String(10), default="active")
    auto_send: Mapped[bool] = mapped_column(Boolean, default=True)
    #: The touches and how it is going: {touches, unanswered, pausedUntil, pauseReason, repliedOn, source}.
    plan: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (UniqueConstraint("user_id", "contact_key", name="uq_rapport_plans_contact"), Index("ix_rapport_plans_user", "user_id", "status"))


class CampaignModel(Base):
    """A message, a link or a picture to send to many contacts, one by one, and what came of it."""

    __tablename__ = "campaigns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    name: Mapped[str] = mapped_column(String(200))
    #: The words, with {name} for the contact's first name and {link} for the link (added at the end when it is not there).
    message: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    image_url: Mapped[str] = mapped_column(Text, default="")
    #: What WhatsApp will show for the link: {title, description, image, site, url}.
    preview: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    track_clicks: Mapped[bool] = mapped_column(Boolean, default=True)
    #: draft, active, closed.
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_campaigns_user", "user_id", "status"),)


class CampaignMemberModel(Base):
    """One contact in one campaign: whether it was sent, whether they answered, whether they opened the link."""

    __tablename__ = "campaign_members"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    campaign_id: Mapped[str] = mapped_column(String(36))
    user_id: Mapped[str] = mapped_column(String(36))
    contact_key: Mapped[str] = mapped_column(String(200))
    contact_id: Mapped[str] = mapped_column(String(80), default="")
    name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str] = mapped_column(String(32), default="")
    #: pending, sent, replied, declined, skipped.
    state: Mapped[str] = mapped_column(String(10), default="pending")
    #: The secret in this person's own link, so a click is theirs.
    token: Mapped[str] = mapped_column(String(32))
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    replied_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    clicked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (UniqueConstraint("campaign_id", "contact_key", name="uq_campaign_member"), Index("ix_campaign_members_campaign", "campaign_id", "state"), Index("ix_campaign_members_token", "token"))


class DayRitualModel(Base):
    """One day as the owner kept it: when it was started and what had to happen, when it was closed and how it went."""

    __tablename__ = "day_rituals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    day: Mapped[str] = mapped_column(String(10))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: The refs chosen to happen today (at most three).
    must_do: Mapped[list[str]] = mapped_column(Json, default=list)
    #: How the day went when it was closed: {done, mustDone, carried, planned}.
    summary: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)

    __table_args__ = (UniqueConstraint("user_id", "day", name="uq_day_rituals_day"),)


class BotFeedbackModel(Base):
    """Why the owner took a line off a bot's desk: one row per line, kept for a month."""

    __tablename__ = "bot_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    channel_id: Mapped[str] = mapped_column(String(36))
    #: What sort of line: proposal, plan, alert, walking, delivery.
    entry_kind: Mapped[str] = mapped_column(String(12))
    title: Mapped[str] = mapped_column(String(200), default="")
    #: Where it came from (a sender, an agent).
    source: Mapped[str] = mapped_column(String(200), default="")
    workspace: Mapped[str] = mapped_column(String(16), default="")
    #: not_here, done, wrong_time, never.
    reason: Mapped[str] = mapped_column(String(12))
    at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_bot_feedback_bot", "user_id", "channel_id", "at"),)


class BotRuleModel(Base):
    """A rule the owner taught a bot, in words: proposed by the bot after repeated answers, then approved or refused by the owner."""

    __tablename__ = "bot_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    channel_id: Mapped[str] = mapped_column(String(36))
    text: Mapped[str] = mapped_column(String(300))
    #: note (told to the bot) or mute_sender (also stops that sender's alerts).
    kind: Mapped[str] = mapped_column(String(12), default="note")
    params: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: proposed, approved, dismissed.
    status: Mapped[str] = mapped_column(String(10), default="proposed")
    evidence: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_bot_rules_bot", "user_id", "channel_id", "status"),)


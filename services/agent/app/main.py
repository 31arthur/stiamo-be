import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from stiamo_common.db import make_engine, make_session_factory
from stiamo_common.errors import install_error_handlers

from app.agents import default_registry
from app.application.daily import DailyManager
from app.application.listeners import ListenerManager
from app.application.reminders import ReminderManager
from app.application.schedules import ScheduleManager
from app.application.services import Who
from app.application.sweeps import SweepManager
from app.config import Settings, get_settings
from app.infrastructure.callmebot import CallMeBot
from app.infrastructure.data import HttpDataGateway
from app.infrastructure.db.deliveries import SqlDeliveryLog
from app.infrastructure.db.repositories import SqlSettingsRepository
from app.infrastructure.db.runs import SqlRunLog
from app.infrastructure.db.workflows import SqlWorkflowRepository
from app.infrastructure.llm.gemini import GeminiClient
from app.infrastructure.llm.jev import JevClient
from app.infrastructure.llm.openai_compat import OpenAiCompatibleClient
from app.infrastructure.linkpreview import HttpLinkPreview
from app.infrastructure.mailevents import HttpMailEvents
from app.infrastructure.messaging import HttpTelegramApi, HttpTwilioApi
from app.infrastructure.security import JwtAccessTokens, SecretBox
from app.infrastructure.voice import DeepgramVoice
from app.presentation.deps import apply_mail_triggers, apply_schedules, sync_chittu, sync_evening, sync_listener, sync_reminders, watch_everyone
from app.presentation.routers import (
    agent,
    actionitems,
    alerts,
    attention,
    campaigns,
    chittu as chittu_routes,
    availability,
    botdesk,
    channels,
    conversations,
    day as day_routes,
    dayplans,
    deliveries,
    health,
    insights,
    mailwatch,
    news,
    proposals,
    queue as queue_routes,
    rapport as rapport_routes,
    reminders,
    secrets,
    stories,
    themes,
    usage,
    webhooks,
    workflows,
)


async def start_listening(app: FastAPI) -> None:
    """After a restart, the agents that were listening listen again."""
    try:
        async with app.state.session_factory() as session:
            repo = SqlWorkflowRepository(session)
            settings_repo = SqlSettingsRepository(session, app.state.box)
            for w in await repo.listening():
                s = await settings_repo.get(w.user_id)
                await sync_listener(app, Who(w.user_id, s.email if s else ""), w.id, w.config, lambda wid, uid=w.user_id: _config_of(repo, uid, wid))
    except Exception:  # noqa: BLE001  a problem here must not keep the service from starting
        logging.getLogger(__name__).exception("could not start the mailbox listeners")


async def start_evenings(app: FastAPI) -> None:
    """After a restart, everyone whose evening plan is on gets it again at the same time."""
    try:
        async with app.state.session_factory() as session:
            for s in await SqlSettingsRepository(session, app.state.box).planners():
                sync_evening(app, Who(s.user_id, s.email), s.planner)
    except Exception:  # noqa: BLE001  a problem here must not keep the service from starting
        logging.getLogger(__name__).exception("could not start the evening plans")


async def start_chittu(app: FastAPI) -> None:
    """After a restart, Chittu says good morning at six and good night at ten again, for everyone."""
    try:
        async with app.state.session_factory() as session:
            for s in await SqlSettingsRepository(session, app.state.box).everyone():
                sync_chittu(app, Who(s.user_id, s.email), s.planner)
    except Exception:  # noqa: BLE001  a problem here must not keep the service from starting
        logging.getLogger(__name__).exception("could not start Chittu's day")


async def start_flow_schedules(app: FastAPI) -> None:
    """After a restart, every workflow with a schedule trigger runs at its time again."""
    try:
        async with app.state.session_factory() as session:
            from app.presentation.deps import build_services

            agent, _ = build_services(app, session)
            for s in await SqlSettingsRepository(session, app.state.box).everyone():
                if s.flows:
                    who = Who(s.user_id, s.email)
                    apply_schedules(app, who, await agent.schedules(who))
                    await apply_mail_triggers(app, who, await agent.mail_triggers(who))
    except Exception:  # noqa: BLE001  a problem here must not keep the service from starting
        logging.getLogger(__name__).exception("could not start the workflow schedules")


async def start_reminders(app: FastAPI) -> None:
    """After a restart, everyone who has the reminders on is checked again each minute."""
    try:
        async with app.state.session_factory() as session:
            for s in await SqlSettingsRepository(session, app.state.box).with_reminders():
                sync_reminders(app, Who(s.user_id, s.email), True)
    except Exception:  # noqa: BLE001  a problem here must not keep the service from starting
        logging.getLogger(__name__).exception("could not start the call reminders")


async def start_watches(app: FastAPI) -> None:
    """After a restart every workspace with a mailbox has its watch, and the watches are listening."""
    try:
        await watch_everyone(app)
    except Exception:  # noqa: BLE001  a problem here must not keep the service from starting
        logging.getLogger(__name__).exception("could not start the mail watches")


async def watch_loop(app: FastAPI, minutes: int) -> None:
    """A mailbox connected since the last look gets its watch, without anyone opening anything."""
    while True:
        await asyncio.sleep(minutes * 60)
        await start_watches(app)


async def rapport_run(app: FastAPI, scan: bool) -> None:
    """One pass for everyone: what is due is sent (inside the caps and the working hours), and with `scan`, new contacts get a plan. One person's trouble is not everyone's."""
    from app.presentation.deps import build_services

    async with app.state.session_factory() as session:
        try:
            _, channels = build_services(app, session)
            for s in await SqlSettingsRepository(session, app.state.box).everyone():
                who = Who(s.user_id, s.email)
                token = app.state.tokens.mint(who.user_id, who.email)
                try:
                    if scan:
                        await channels.rapport_actions.scan(who, token)
                    await channels.rapport_actions.tick(who, token)
                except Exception:  # noqa: BLE001
                    logging.getLogger(__name__).exception("rapport run failed for %s", s.user_id)
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def rapport_loop(app: FastAPI, minutes: int) -> None:
    n = 0
    while True:
        await asyncio.sleep(minutes * 60)
        try:
            await rapport_run(app, scan=n % max(1, 60 // minutes) == 0)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("the rapport run failed")
        n += 1


async def refresh_webhooks(app: FastAPI) -> None:
    """Bots connected before urgent-email alerts existed are told to send button presses too (best effort, once per start)."""
    if not app.state.settings.public_url.startswith("https://"):
        return
    try:
        async with app.state.session_factory() as session:
            from app.presentation.deps import build_services

            _, channels = build_services(app, session)
            await channels.resync_webhooks()
    except Exception:  # noqa: BLE001  a problem here must not keep the service from starting
        logging.getLogger(__name__).exception("could not refresh the Telegram webhooks")


async def _config_of(repo, user_id: str, workflow_id: str):
    w = await repo.get(user_id, workflow_id)
    return w.config if w else None


def create_app(settings: Settings | None = None, *, link_preview=None, mail_events=None, registry=None, llm_factory=None, decision_factory=None, data_factory=None, telegram=None, twilio=None, tokens=None, voice=None, caller=None, clock=None) -> FastAPI:
    """Application factory. Run with: uvicorn app.main:create_app --factory

    The keyword arguments swap in fakes for tests; in production they are the real thing.
    """
    settings = settings or get_settings()
    http = httpx.AsyncClient(timeout=settings.timeout_seconds)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = make_engine(settings.database_url)
        app.state.engine = engine
        app.state.session_factory = make_session_factory(engine)
        await start_listening(app)
        await start_watches(app)
        watching = asyncio.create_task(watch_loop(app, settings.mailwatch_minutes)) if settings.mailwatch_minutes > 0 else None
        rapport = asyncio.create_task(rapport_loop(app, settings.rapport_minutes)) if settings.rapport_minutes > 0 else None
        await start_evenings(app)
        await start_chittu(app)
        await start_flow_schedules(app)
        await start_reminders(app)
        await refresh_webhooks(app)
        yield
        for task in (watching, rapport):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        await app.state.reminders.close()
        await app.state.daily.close()
        await app.state.flowsched.close()
        await app.state.listeners.close()
        await app.state.schedules.close()
        await app.state.sweeps.close()
        await http.aclose()
        await engine.dispose()

    app = FastAPI(title="Stiamo Agent", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.box = SecretBox(settings.encryption_key)
    app.state.registry = registry or default_registry()
    # Its own sessions (the factory exists once the app starts), so a failed run is still kept.
    app.state.runs = SqlRunLog(lambda: app.state.session_factory())
    #: Ids of the agents being run right now (the service runs as one process, so this is shared by every request).
    app.state.running = set()
    #: Runs through a whole inbox that are going on in the background (see application/sweeps.py).
    app.state.sweeps = SweepManager()
    #: Agents that run every so many minutes (see application/schedules.py).
    app.state.schedules = ScheduleManager()
    #: The daily planner's evening run, once a day at the time each person chose (see application/daily.py).
    app.state.daily = DailyManager()
    app.state.flowsched = DailyManager()  # (one loop per workflow schedule, keyed user|agent|node)
    #: Reminders about calls not marked done, checked every minute (see application/reminders.py).
    app.state.reminders = ReminderManager()
    app.state.voice = voice or DeepgramVoice(http)
    app.state.caller = caller or CallMeBot(http)
    #: When a call about a workspace's priority mail was last placed (see application/alerts.py).
    app.state.alert_calls = {}
    #: What was sent to the phone and whether it arrived (kept a month).
    app.state.deliveries = SqlDeliveryLog(lambda: app.state.session_factory())
    #: A day's written digest for each person, workspace and period, so asking again doesn't ask the model again.
    app.state.insight_cache = {}
    #: The time, which a test can set.
    app.state.clock = clock or (lambda: datetime.now(UTC))
    #: Agents listening to their mailbox (see application/listeners.py).
    app.state.listeners = ListenerManager(mail_events or HttpMailEvents(http, settings.mail_url))
    app.state.llm_factory = llm_factory or (lambda provider, key: GeminiClient(key, http) if provider == "gemini" else OpenAiCompatibleClient(provider, key, http))
    app.state.decision_factory = decision_factory or (lambda key: JevClient(key, http))
    app.state.data_factory = data_factory or (lambda token: HttpDataGateway(http, token, settings.practice_url, settings.files_url, settings.drive_url, settings.mail_url, settings.calendar_url))
    app.state.telegram = telegram or HttpTelegramApi(http)
    #: What a link looks like when shared (see infrastructure/linkpreview.py).
    app.state.link_preview = link_preview or HttpLinkPreview(http)
    app.state.twilio = twilio or HttpTwilioApi(http)
    app.state.tokens = tokens or JwtAccessTokens(settings.token_settings())
    #: What each chat said recently, so a follow-up question makes sense. In memory: it resets when the service restarts.
    app.state.chat_memory = {}

    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
    install_error_handlers(app)
    app.include_router(agent.router)
    app.include_router(channels.router)
    app.include_router(usage.router)
    app.include_router(attention.router)
    app.include_router(news.router)
    app.include_router(dayplans.router)
    app.include_router(availability.router)
    app.include_router(proposals.router)
    app.include_router(stories.router)
    app.include_router(reminders.router)
    app.include_router(secrets.router)
    app.include_router(themes.router)
    app.include_router(alerts.router)
    app.include_router(mailwatch.router)
    app.include_router(queue_routes.router)
    app.include_router(botdesk.router)
    app.include_router(chittu_routes.router)
    app.include_router(day_routes.router)
    app.include_router(actionitems.router)
    app.include_router(rapport_routes.router)
    app.include_router(campaigns.router)
    app.include_router(campaigns.public)
    app.include_router(insights.router)
    app.include_router(deliveries.router)
    app.include_router(health.router)
    app.include_router(conversations.router)
    app.include_router(workflows.router)
    app.include_router(webhooks.router)

    @app.get("/health", tags=["ops"])
    async def liveness() -> dict[str, str]:
        return {"status": "ok"}

    return app

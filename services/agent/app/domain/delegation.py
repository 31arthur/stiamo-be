"""The orchestrator and the sub-agents it asks (Chittu, see docs/PLANNING_ORCHESTRATOR.md). Pure: no network, no framework.

Chittu owns the conversation and the day; it does the work by asking sub-agents, each with one job and its own tools. A message that is plainly about one thing goes straight
to that sub-agent (no orchestrator model call); one that spans several, or asks for a plan or a brief, goes to Chittu, which asks them together and answers once.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHITTU_ID = "chittu"
#: How many questions Chittu may put to the team in one turn, and how long each may take (seconds).
MAX_ASKS = 4
ASK_TIMEOUT = 120


@dataclass(frozen=True)
class SubAgent:
    #: The delegate tool Chittu sees, the agent it runs, how it is named to people, and what it is for (one sentence).
    tool: str
    agent_id: str
    name: str
    about: str
    #: The words people use when a message is about it.
    words: tuple[str, ...]


SUB_AGENTS: tuple[SubAgent, ...] = (
    SubAgent("ask_calendar", "calendar", "Calendar", "what is on a day, what is free, what clashes, upcoming events, hearings and meetings, and where the owner is.",
             ("agenda", "calendar", "schedule", "free time", "free slot", "busy", "clash", "what's on", "whats on", "upcoming", "this week", "coming up", "time zone", "timezone", "when is", "available")),
    SubAgent("ask_doer", "doer", "Doer", "the owner's tasks, calls, messages and follow-ups: find, finish, move, snooze, cancel, undo, what changed, add one.",
             ("task", "tasks", "to do", "todo", "call ", "calls", "follow-up", "followup", "follow up", "overdue", "due", "move", "reschedule", "undo", "done with", "mark", "who should i call", "add a task", "remind")),
    SubAgent("ask_inbox", "inbox", "Inbox", "mail that needs the owner, what a message says, the headlines, and what is waiting in Attention.",
             ("mail", "email", "emails", "inbox", "message from", "reply", "news", "headlines", "attention", "unread", "trash")),
    SubAgent("ask_matters", "cases", "Matters", "cases, hearings, orders and documents on the Drive, and getting ready for a hearing.",
             ("case", "cases", "hearing", "hearings", "court", "petition", "affidavit", "document", "documents", "drive", "order", "bench", "prepare me", "brief ")),
    SubAgent("ask_stories", "stories", "Stories", "the owner's stories, chapters, cast and what to write next.",
             ("story", "stories", "chapter", "chapters", "character", "cast", "plot", "ending", "cliffhanger", "writers' room", "hunch")),
    SubAgent("ask_people", "people", "People", "contacts, rapport plans, how a person is likely to take news, and what to say to whom.",
             ("contact", "contacts", "rapport", "how will", "take the news", "what should i say", "persona", "get to know", "relationship")),
)
BY_AGENT = {s.agent_id: s for s in SUB_AGENTS}

#: Words that make a message the whole day's business, whatever else it says: Chittu answers these, by asking.
WHOLE_DAY = ("plan my day", "plan tomorrow", "plan today", "plan the day", "my day", "brief me", "briefing", "good morning", "catch me up", "catch up", "what do i need to know", "summary of", "summarise", "summarize", "overview", "wrap up", "close the day")


def domains_of(message: str) -> list[str]:
    """The sub-agents a message is about, by the words in it, most mentions first. Empty when it names none."""
    text = f" {message.lower()} "
    hits = [(sum(1 for w in s.words if w in text), s.agent_id) for s in SUB_AGENTS]
    return [a for n, a in sorted((h for h in hits if h[0]), key=lambda h: -h[0])]


def plan_route(message: str, last: str | None, follow_up: bool) -> tuple[str, str]:
    """Who answers a message: ("chittu", why) or (a sub-agent's id, why). A short message that goes on from a sub-agent's answer stays with it; one about the whole day,
    or about two or more things, is Chittu's; one about a single thing goes straight to that sub-agent; one about nothing in particular is Chittu's to sort out."""
    text = message.lower()
    if last in BY_AGENT and follow_up:
        return last, "carrying on from the last answer"
    if any(w in text for w in WHOLE_DAY):
        return CHITTU_ID, "about the whole day"
    found = domains_of(message)
    if len(found) == 1:
        return found[0], f"about {BY_AGENT[found[0]].name.lower()}"
    if len(found) >= 2:
        top, second = (sum(1 for w in BY_AGENT[a].words if w in f" {text} ") for a in found[:2])
        if top >= 2 * second and top >= 2:  # one thing with a stray word of another
            return found[0], f"mostly about {BY_AGENT[found[0]].name.lower()}"
        return CHITTU_ID, "about more than one thing"
    return CHITTU_ID, "not clearly about one thing"


_NUMBERS = re.compile(r"\d+")


def grounded(answer: str, results: list[str]) -> list[str]:
    """Numbers in an answer that no sub-agent's result contains: what Chittu may have made up. (A check for the test set, not for the live answer.)"""
    seen = set(_NUMBERS.findall(" ".join(results)))
    return [n for n in _NUMBERS.findall(answer) if n not in seen]

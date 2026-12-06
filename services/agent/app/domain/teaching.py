"""Teaching a bot from what is taken off its desk. Pure: no network, no framework.

Taking a line off a desk asks one question: why. The answers are kept. When the same answer is given three times for the same sort of thing, the bot proposes a rule in
plain words; the owner reads it, edits it if they like, and approves or refuses it. An approved rule goes into the bot's instructions as a sentence (by code, the same
for any model), and a rule about a mail sender also stops that sender's alerts on that workspace's phone.
"""

from __future__ import annotations

from statistics import median
from typing import Any

#: What the owner can say when taking a line off a desk, and how it reads.
REASONS = {"not_here": "Not for this bot", "done": "Already done", "wrong_time": "Wrong time", "never": "Never ask me this"}
#: The same answer this many times, for the same sort of thing, proposes a rule. ("Never" proposes one at once: it is already a rule.)
REPEATS = 3
KIND_WORDS = {"proposal": "questions", "plan": "plans", "alert": "mail alerts", "walking": "items on the list", "delivery": "messages"}


def signature(kind: str, source: str, reason: str) -> str:
    return f"{reason}|{kind}|{source.strip().lower()[:120]}"


def rule_text(kind: str, source: str, title: str, reason: str) -> str:
    """The rule as a sentence the owner reads and can change. Written by code, not by a model, so it always says what it will do."""
    what = KIND_WORDS.get(kind, "things")
    who = f" from {source}" if source else ""
    if reason == "never":
        return f"Never raise {what}{who}." if kind == "alert" else f"Never bring up “{title}”." if title else f"Never raise {what}{who}."
    if reason == "not_here":
        return f"Leave {what}{who} to another bot; they don't belong here."
    if reason == "done":
        return f"Before raising {what}{who}, check they are not already done."
    if reason == "wrong_time":
        return f"Don't raise {what}{who} at this time of day; keep them for the morning."
    return f"Take care with {what}{who}."


def propose(feedback: list[dict[str, Any]], known: set[str], latest: dict[str, Any]) -> dict[str, Any] | None:
    """A rule to propose after `latest` was taken off a desk, or None. `feedback` is what this bot has been told lately (with `latest` in it), `known` the signatures
    that already have a rule (any status, so a refused rule is not proposed again)."""
    reason = latest["reason"]
    if reason not in REASONS:
        return None
    sig = signature(latest["kind"], latest["source"], reason)
    if sig in known:
        return None
    same = [f for f in feedback if signature(f["kind"], f["source"], f["reason"]) == sig]
    if reason != "never" and len(same) < REPEATS:
        return None
    mute = latest["kind"] == "alert" and reason == "never" and bool(latest.get("sender"))
    return {"text": rule_text(latest["kind"], latest["source"], latest["title"], reason), "kind": "mute_sender" if mute else "note", "params": {"sig": sig, "workspace": latest.get("workspace") or "", **({"sender": latest["sender"].strip().lower()} if mute else {}), "entryKind": latest["kind"]}, "evidence": len(same)}


def prompt_section(texts: list[str]) -> str:
    """What the bot is told about the owner's rules, as a block for its instructions. Empty when there are none."""
    if not texts:
        return ""
    return "Rules the owner has taught this bot. Follow them:\n" + "\n".join(f"- {t}" for t in texts[:20])


def minutes_between(pairs: list[tuple[Any, Any]]) -> int | None:
    """The middle time, in minutes, from asked to answered."""
    gaps = [(b - a).total_seconds() / 60 for a, b in pairs if a and b and b >= a]
    return round(median(gaps)) if gaps else None

"""The AI job of teaching a bot: wording the rule it proposes. Pure.

Code decides that a rule is due and what it is about (see domain/teaching.py). A model may only put it in the owner's kind of words, in one sentence, and code checks
the sentence still names what the rule is about, invents no number, and is no longer than a rule may be. Without a model, or when its answer doesn't hold up, the rule
keeps the sentence code wrote, which always says what it will do.
"""

from __future__ import annotations

import re
from typing import Any

from app.domain.aijobs import Checked, Job, Problem, short
from app.domain.teaching import KIND_WORDS, REASONS

MAX_RULE = 200
RULE_WORDING_SYSTEM = """You write one rule for an assistant bot, from what its owner kept taking off its desk. One sentence, in the imperative, plain and short ("Don't ...", "Leave ... to ...", "Check ... before ..."). It must say what the rule is about, using the names given. Use only facts given: never add a number, a date, a name or a time that isn't there.

The reasons mean: not_here = it doesn't belong on this bot; done = it was already done; wrong_time = it came at the wrong time; never = the owner never wants it.

Reply with one JSON object and nothing else: {"text": "..."}"""


def _about(i: dict[str, Any]) -> list[str]:
    """The words a rule must carry at least one of: where it came from, else what sort of thing it is."""
    words = re.findall(r"[a-z0-9&]{3,}", f"{i.get('source') or ''} {i.get('workspace') or ''}".lower()) or re.findall(r"[a-z]{4,}", KIND_WORDS.get(i["kind"], "things"))
    return words


def _render(i: dict[str, Any]) -> str:
    seen = "\n".join(f"- {t}" for t in i.get("titles", [])[:5]) or "- (none)"
    return f"Kind of thing: {KIND_WORDS.get(i['kind'], 'things')}\nFrom: {i.get('source') or 'various'}\nWorkspace: {i.get('workspace') or 'any'}\nReason given: {i['reason']} ({REASONS.get(i['reason'], '')})\nTimes it happened: {i['count']}\nLately taken off:\n{seen}"


def _check(out: dict[str, Any], i: dict[str, Any]) -> Checked:
    text = short(out.get("text"), MAX_RULE + 1)
    if not text or len(text) > MAX_RULE:
        raise Problem(f"Give one sentence of at most {MAX_RULE} characters.")
    if len(re.findall(r"[.!?](?:\s|$)", text)) > 1:
        raise Problem("Give one sentence, not several.")
    given = set(re.findall(r"\d+", _render(i)))
    invented = [n for n in re.findall(r"\d+", text) if n not in given]
    if invented:
        raise Problem(f"The rule has numbers that weren't given ({', '.join(invented)}). Use only the facts given.")
    if not any(w in text.lower() for w in _about(i)):
        raise Problem("Say what the rule is about, using the words given.")
    return Checked({"text": text})


RULE_WORDING = Job(
    name="rule_wording", version="1", purpose="Words the rule a bot proposes after you take the same thing off its desk again and again.",
    system=RULE_WORDING_SYSTEM,
    examples=(({"kind": "alert", "source": "Acme Sales", "workspace": "sb", "reason": "not_here", "count": 3, "titles": ["Quarterly offer", "Webinar invite", "Pricing update"]},
               {"text": "Leave mail alerts from Acme Sales to another bot; they don't belong here."}),),
    render=_render, check=_check, fallback=lambda i: {"text": None},
)

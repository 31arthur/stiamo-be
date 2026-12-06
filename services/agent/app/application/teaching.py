"""What the owner teaches a bot: why a line was taken off its desk, the rules that come of it, and how the bot is doing.

A rule is proposed by code from repeated answers (see domain/teaching.py), approved or refused by the owner, and only then used: it is added to the bot's instructions, and a rule
about a mail sender also stops that sender's alerts.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from stiamo_common.errors import NotFound, ValidationFailed

from app.application.ports import ProposalRepository
from app.application.services import Who
from app.domain.teaching import REASONS, prompt_section, minutes_between, propose
from app.infrastructure.db.teaching import SqlTeachingRepository

WINDOW = timedelta(days=30)


def _view(r: dict[str, Any]) -> dict[str, Any]:
    iso = lambda d: d.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if d else None  # noqa: E731
    return {"id": r["id"], "channelId": r["channelId"], "text": r["text"], "kind": r["kind"], "status": r["status"], "evidence": r["evidence"], "sender": r["params"].get("sender"), "createdAt": iso(r["createdAt"])}


class TeachingService:
    def __init__(self, repo: SqlTeachingRepository, proposals: ProposalRepository, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._repo, self._proposals, self._now = repo, proposals, now

    async def record(self, who: Who, channel_id: str, line: dict[str, Any], reason: str) -> dict[str, Any] | None:
        """Keeps why a line was taken off a desk. Returns the rule this proposes, if it proposes one."""
        if reason not in REASONS:
            raise ValidationFailed("The reason is one of: " + ", ".join(REASONS) + ".")
        now = self._now()
        await self._repo.add_feedback(who.user_id, channel_id, line["kind"], line["title"], line["source"], line.get("workspace") or "", reason, now)
        feedback = [{"kind": f["kind"], "source": f["source"], "reason": f["reason"], "title": f["title"]} for f in await self._repo.feedback_since(who.user_id, channel_id, now - WINDOW)]
        known = {r["params"].get("sig") for r in await self._repo.rules(who.user_id, channel_id)}
        found = propose(feedback, known, {**line, "reason": reason, "workspace": line.get("workspace") or ""})
        return _view(await self._repo.add_rule(who.user_id, channel_id, found, now)) if found else None

    async def rules(self, who: Who, channel_id: str) -> list[dict[str, Any]]:
        return [_view(r) for r in await self._repo.rules(who.user_id, channel_id, ("proposed", "approved"))]

    async def _mine(self, who: Who, channel_id: str, rule_id: str) -> dict[str, Any]:
        r = await self._repo.rule(who.user_id, rule_id)
        if r is None or r["channelId"] != channel_id:
            raise NotFound("No such rule.")
        return r

    async def approve(self, who: Who, channel_id: str, rule_id: str, text: str | None = None) -> dict[str, Any]:
        """The owner agrees, perhaps with their own words for it."""
        r = await self._mine(who, channel_id, rule_id)
        words = " ".join((text or r["text"]).split())
        if not words or len(words) > 300:
            raise ValidationFailed("A rule is a sentence of at most 300 characters.")
        r.update({"text": words, "status": "approved", "decidedAt": self._now()})
        await self._repo.save_rule(r)
        return _view(r)

    async def dismiss(self, who: Who, channel_id: str, rule_id: str) -> None:
        """Refused: it stays on record so it is not proposed again."""
        r = await self._mine(who, channel_id, rule_id)
        r.update({"status": "dismissed", "decidedAt": self._now()})
        await self._repo.save_rule(r)

    async def delete(self, who: Who, channel_id: str, rule_id: str) -> None:
        """A taught rule is forgotten. (The same thing may be proposed again if it keeps happening.)"""
        await self._mine(who, channel_id, rule_id)
        await self._repo.delete_rule(who.user_id, rule_id)

    async def proposed_counts(self, who: Who) -> dict[str, int]:
        return dict(Counter(r["channelId"] for r in await self._repo.rules(who.user_id, None, ("proposed",))))

    async def prompt(self, who: Who, channel_id: str) -> str:
        """The rules a bot has been taught, as a block for its instructions."""
        return prompt_section([r["text"] for r in await self._repo.rules(who.user_id, channel_id, ("approved",))])

    async def is_muted(self, who: Who, workspace: str, sender: str) -> bool:
        """Whether an approved rule stops alerts about this sender in this workspace."""
        who_ = (sender or "").strip().lower()
        return bool(who_) and any(r["params"].get("sender") == who_ and r["params"].get("workspace") in ("", workspace) for r in await self._repo.rules(who.user_id, None, ("approved",)) if r["kind"] == "mute_sender")

    async def scorecard(self, who: Who, channel_id: str) -> dict[str, Any]:
        """How a bot is doing over the last month: how often its questions were approved, how long you took to answer, what you took off its desk and why."""
        now = self._now()
        asked = await self._proposals.since(who.user_id, now - WINDOW, channel_id)
        approved = [p for p in asked if p.status == "applied"]
        dropped = [p for p in asked if p.status == "dropped"]
        stale = [p for p in asked if p.status == "pending" and now - p.created_at > timedelta(days=1)]
        answered = len(approved) + len(dropped)
        feedback = await self._repo.feedback_since(who.user_id, channel_id, now - WINDOW)
        by = Counter(f["reason"] for f in feedback)
        rules = await self._repo.rules(who.user_id, channel_id, ("proposed", "approved"))
        return {
            "days": 30, "asked": len(asked), "approved": len(approved), "dropped": len(dropped), "unanswered": len(stale),
            "approvalRate": round(len(approved) / answered, 2) if answered else None,
            "medianMinutes": minutes_between([(p.created_at, p.decided_at) for p in approved + dropped]),
            "removed": {"total": len(feedback), "byReason": {k: by.get(k, 0) for k in REASONS}},
            "rules": {"approved": sum(1 for r in rules if r["status"] == "approved"), "proposed": sum(1 for r in rules if r["status"] == "proposed")},
        }

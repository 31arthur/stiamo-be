"""Where what the owner told a bot is kept: why lines were taken off its desk, and the rules it was taught."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models import BotFeedbackModel, BotRuleModel


def _rule(r: BotRuleModel) -> dict[str, Any]:
    return {"id": r.id, "channelId": r.channel_id, "text": r.text, "kind": r.kind, "params": dict(r.params or {}), "status": r.status, "evidence": r.evidence, "createdAt": r.created_at, "decidedAt": r.decided_at}


class SqlTeachingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def add_feedback(self, user_id: str, channel_id: str, kind: str, title: str, source: str, workspace: str, reason: str, at: datetime) -> str:
        id_ = str(uuid.uuid4())
        self._s.add(BotFeedbackModel(id=id_, user_id=user_id, channel_id=channel_id, entry_kind=kind[:12], title=title[:200], source=source[:200], workspace=workspace[:16], reason=reason, at=at))
        await self._s.flush()
        return id_

    async def delete_feedback(self, user_id: str, feedback_id: str) -> None:
        await self._s.execute(delete(BotFeedbackModel).where(BotFeedbackModel.id == feedback_id, BotFeedbackModel.user_id == user_id))

    async def feedback_since(self, user_id: str, channel_id: str, since: datetime) -> list[dict[str, Any]]:
        q = select(BotFeedbackModel).where(BotFeedbackModel.user_id == user_id, BotFeedbackModel.channel_id == channel_id, BotFeedbackModel.at >= since).order_by(desc(BotFeedbackModel.at)).limit(500)
        return [{"kind": r.entry_kind, "title": r.title, "source": r.source, "workspace": r.workspace, "reason": r.reason, "at": r.at} for r in (await self._s.execute(q)).scalars()]

    async def rules(self, user_id: str, channel_id: str | None = None, statuses: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        q = select(BotRuleModel).where(BotRuleModel.user_id == user_id)
        if channel_id:
            q = q.where(BotRuleModel.channel_id == channel_id)
        if statuses:
            q = q.where(BotRuleModel.status.in_(statuses))
        return [_rule(r) for r in (await self._s.execute(q.order_by(BotRuleModel.created_at))).scalars()]

    async def rule(self, user_id: str, rule_id: str) -> dict[str, Any] | None:
        r = await self._s.get(BotRuleModel, rule_id)
        return _rule(r) if r and r.user_id == user_id else None

    async def add_rule(self, user_id: str, channel_id: str, row: dict[str, Any], now: datetime) -> dict[str, Any]:
        r = BotRuleModel(id=str(uuid.uuid4()), user_id=user_id, channel_id=channel_id, text=row["text"][:300], kind=row["kind"], params=row["params"], status="proposed", evidence=row.get("evidence", 0), created_at=now)
        self._s.add(r)
        await self._s.flush()
        return _rule(r)

    async def save_rule(self, row: dict[str, Any]) -> None:
        r = await self._s.get(BotRuleModel, row["id"])
        if r is not None:
            r.text, r.status, r.decided_at = row["text"][:300], row["status"], row.get("decidedAt")
            await self._s.flush()

    async def delete_rule(self, user_id: str, rule_id: str) -> None:
        await self._s.execute(delete(BotRuleModel).where(BotRuleModel.id == rule_id, BotRuleModel.user_id == user_id))

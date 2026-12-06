"""What a person waiting on a slow answer is told while it is made. Chittu asking the team takes a while; on Telegram the message says who is being asked at once ("⏳ Asking
Calendar and Inbox…") and becomes the answer when it comes. The turn does not know about Telegram: it tells whoever is watching (a context variable), if anyone is.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

log = logging.getLogger(__name__)


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


class Progress:
    """Collects who is being asked and says it with `show` (send, then change in place). Saying it never fails the turn."""

    def __init__(self, show: Callable[[str], Awaitable[None]]) -> None:
        self._show, self._names, self._lock = show, [], asyncio.Lock()

    async def asking(self, name: str) -> None:
        async with self._lock:
            if name in self._names:
                return
            self._names.append(name)
            try:
                await self._show(f"⏳ Asking {_and(self._names)}…")
            except Exception:  # noqa: BLE001  telling someone is never the reason their question fails
                log.info("could not say who is being asked")


_watching: ContextVar[Progress | None] = ContextVar("watching", default=None)


@contextmanager
def watching(progress: Progress) -> Iterator[Progress]:
    """While this runs, the sub-agents asked in the turn are told to `progress`."""
    token = _watching.set(progress)
    try:
        yield progress
    finally:
        _watching.reset(token)


async def asking(name: str) -> None:
    """Called when a sub-agent is asked: says so to whoever is watching."""
    progress = _watching.get()
    if progress is not None:
        await progress.asking(name)

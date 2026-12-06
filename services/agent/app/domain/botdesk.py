"""Which bot a thing belongs to, and what a bot's desk is made of. Pure: no network, no framework.

A bot is a Telegram channel with a scope (one workspace, or all of them) and a purpose in it (everything, mail alerts, the daily plan). Something about a workspace goes
to that workspace's bot for that purpose, else its everything-bot; with neither, to the general bots; never to another workspace's bot. Everything a bot holds is shown
on its desk in four groups: waiting on you, the walking list, scheduled, and failed.
"""

from __future__ import annotations

from typing import Any

#: The groups of a desk, in the order they are shown.
GROUPS = ("waiting", "walking", "scheduled", "failed")


def route(bots: list[dict[str, Any]], workspace: str | None, role: str) -> tuple[list[str], bool]:
    """The ids of the bots something about `workspace` for purpose `role` goes to, and whether they are that workspace's own. Each bot is {id, workspace, role}."""
    own = [b for b in bots if workspace and b.get("workspace") == workspace]
    chosen = [b for b in own if b.get("role") == role] or [b for b in own if b.get("role") == "assistant"]
    if chosen:
        return [b["id"] for b in chosen], True
    general = [b for b in bots if not b.get("workspace")]
    if general:
        return [b["id"] for b in general], False
    return [b["id"] for b in own], bool(own)


def entry(kind: str, id_: str, title: str, *, why: str = "", state: str = "", since: str | None = None, source: str = "", workspace: str | None = None, group: str = "waiting") -> dict[str, Any]:
    """One line on a desk."""
    return {"id": id_, "group": group, "kind": kind, "title": title[:200], "why": why[:200], "state": state, "since": since, "source": source, "workspace": workspace or ""}

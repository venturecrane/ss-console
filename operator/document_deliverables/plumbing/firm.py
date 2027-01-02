"""What a firm's workspace has set (``ops-machine/workspaces.json``), and what those settings let one request cost."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bin.lib import seat_names
from document_deliverables.coordinator import limit


def block(repo: Path, seat_app: str, name: str) -> dict[str, Any]:
    """One block of what this firm's workspace has set (workspaces.json); empty for a seat it does not name."""
    spaces = json.loads((repo / "operator/ops-machine/workspaces.json").read_text("utf-8"))["workspaces"].values()
    return next((w.get(name) or {} for w in spaces if w.get("seat_app") == seat_app), {})


def settings(repo: Path, seat_app: str) -> dict[str, Any]:
    """This firm's ``eight`` block, with the checkout and the seat its programs are started with."""
    return {**block(repo, seat_app, "eight"), "repo": str(repo), "seat_app": seat_app}


def request_limit(settings: dict[str, Any], raw: dict[str, Any]) -> float:
    """What this request may cost: the firm's one number, or a ready-made run's own where that is higher and, for a task,
    a field is as its ``limit_for`` says ({field: the values that count}) and none as its ``limit_not_for`` says: the
    largest, never a sum, and none for an agent's task on a matter its tools do not read. No agent can raise it."""
    most, on = limit.amount(settings.get("limit_usd", limit.REQUEST_LIMIT_USD)), raw.get("matter_id")
    can = [t for t in raw.get("tasks") or [] if t["envelope"] or not on or t["matter_id"] in (None, on)]
    for run in settings.get("ready_made") or []:
        if "limit_usd" in run:
            named, never = run["limit_for"], run.get("limit_not_for") or {}
            if any(is_named(r, named) and not is_named(r, never) for r in by_task({**raw, "tasks": can}).values()):
                most = max(most, limit.amount(run["limit_usd"]))
    return most


def by_task(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The request as each of its tasks alone would be, by the task's id. The row's document class is its first's."""
    env, first = raw.get("envelope") or {}, raw.get("document_class")
    tasks = raw.get("tasks") or [{"id": "", "work_kind": env.get("work_kind")}]
    return {t["id"]: {**raw, "envelope": {**env, "work_kind": t["work_kind"]}, "document_class": "" if n else first}
            for n, t in enumerate(tasks)}  # fmt: skip


def is_named(raw: dict[str, Any], named: dict[str, list[str]]) -> bool:
    """Whether the settings mean this request: one field of it holds one of the values named, {field: [values]}. A
    field is the row's own, or its envelope's when it says so (``envelope.<field>``, by today's name or the one before)."""
    held = raw.get("envelope") or {}
    has = raw | {f"envelope.{k}": v for k, v in (seat_names.said_before(held) | held).items()}
    return any(has.get(field) in values for field, values in named.items())

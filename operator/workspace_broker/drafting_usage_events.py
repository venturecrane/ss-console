"""What a billing cycle's events say beside its figures: the emails sent, whose yes is in force, and what waits.

The tables are ``drafting_usage_store``'s."""

from __future__ import annotations

from contextlib import closing
from typing import Any

from . import drafting_usage as rules
from . import drafting_usage_store as store
from .cycle_window import Window


def emails_sent(db: str, window: Window) -> list[tuple[str, float]]:
    """This cycle's emails, each with the amount in force it was sent at."""
    kinds = (rules.CAP_EMAIL, rules.WARNING_EMAIL)
    return [(e["what"], e["usd"]) for e in _of_cycle(db, window) if e["what"] in kinds]


def settle_email(db: str, window: Window, what: str, in_force: float, conversation_id: str) -> None:
    """The thread the email is in, known once it has gone."""
    with closing(store.connect(db)) as conn, conn:
        conn.execute(
            "UPDATE drafting_usage_events SET conversation_id = ? WHERE cycle_start = ? AND what = ? AND usd = ?",
            (conversation_id, window.start, what, in_force),
        )


def release_email(db: str, window: Window, what: str, in_force: float) -> None:
    """The claim of an email Graph refused given back, so it can be sent."""
    with closing(store.connect(db)) as conn, conn:
        conn.execute(
            "DELETE FROM drafting_usage_events WHERE cycle_start = ? AND what = ? AND usd = ?",
            (window.start, what, in_force),
        )


def newest_asked(db: str, window: Window) -> rules.Asked | None:
    """This cycle's newest cap email: its thread, and the amount its words asked for."""
    sent = [e for e in _of_cycle(db, window) if e["what"] == rules.CAP_EMAIL]
    return rules.Asked(sent[-1]["conversation_id"], sent[-1]["asked_usd"]) if sent else None


def approved_by(db: str, window: Window, in_force: float) -> str:
    """The address whose yes put the amount in force there, "" when it is the agreed amount."""
    said = (e["who"] for e in _of_cycle(db, window) if e["what"] == store.APPROVAL and e["usd"] == in_force)
    return next(said, "")


def _of_cycle(db: str, window: Window) -> list[Any]:
    with closing(store.connect(db)) as conn:
        return store.events(conn, window)


def last_report(db: str) -> str:
    """When the workspace last reported a cost, "" when it never has."""
    with closing(store.connect(db)) as conn:
        return conn.execute("SELECT MAX(reported_at) FROM drafting_usage_requests").fetchone()[0] or ""


def held(db: str) -> list[Any]:
    """The open requests that wait for the firm's yes."""
    with closing(store.connect(db)) as conn:
        return conn.execute("SELECT * FROM smd_owed WHERE hold_at != '' AND closed_at IS NULL").fetchall()

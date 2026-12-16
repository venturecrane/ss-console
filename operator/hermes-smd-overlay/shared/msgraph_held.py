"""Mail the poller is holding, or has set aside: who is told, and what is never run.

``shared/msgraph_poller.py`` holds an email the gateway has not taken and tries
it again every cycle. Three rules about a held email live here.

WHO IS TOLD. A held email is invisible to the people waiting on it: the request
index, and so the NO REPLY check, only knows an email the gateway has listed.
One still held after :data:`ALERT_AFTER_S`, and one set aside for good, each
become a ``no_reply`` request card (:func:`cards`), the alarm SMD is already
emailed (``shared/request_cards.py``; Sentry errors are not emailed,
``workers/fleet-alerts/src/mail-policy.ts``). The clock covers only mail the
gateway has not taken, so a gateway with a long queue of turns never trips it.

WHAT IS NEVER RUN (:func:`stop_reason`). Trying again is safe while the gateway
may hold the email already: it answers ``duplicate`` from its admission ledger.
What that ledger cannot know is an email somebody else has answered since, so a
held email is set aside, not run, when its reply or job is on the audit ledger,
when the NO REPLY check already owns it, or when an image older than this module
was holding it and it is past :data:`OLDER_IMAGE_AFTER` (nobody can say what was
done about it by hand since; a younger one was caught by the release itself).

MARKED AS HANDLED. ``python3 -m shared.msgraph_replay --handled <id>`` leaves a
``<sha16>.json.handled`` file beside the dead letters. The poller then counts the
email as seen and never forwards it, held or not.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger("hermes-smd-msgraph-poller")

#: A held email is alerted after this. The poller's cadence is 45 s, so this is
#: several failed tries, not one slow answer.
ALERT_AFTER_S = 300.0
#: An entry set aside stays in the state file this long: past the day a card is
#: retried for (``request_cards.RETRY_FOR``).
KEEP_SET_ASIDE_S = 2 * 86400.0

#: An email an older image was holding is run only if it is younger than this:
#: the NO REPLY check's own half hour, before which nobody is told to act on it.
OLDER_IMAGE_AFTER = timedelta(minutes=30)

OLDER_IMAGE = "held by an earlier version"
LEFT_MAILBOX = "left the mailbox before the Operator took it in"


class SetAside(Exception):
    """This email must not be forwarded. The text is the reason."""


def file_id(message_id: str) -> str:
    """The id a dead letter's file, and every alert, names an email by."""
    return hashlib.sha256(message_id.encode("utf-8")).hexdigest()[:16]


def handled_path(state_path: str, message_id_or_file_id: str) -> str:
    value = message_id_or_file_id
    is_file_id = len(value) == 16 and all(c in "0123456789abcdef" for c in value)
    name = value if is_file_id else file_id(value)
    return os.path.join(os.path.dirname(state_path), "dead-letter", f"{name}.json.handled")


def is_handled(state_path: str, message_id: str) -> bool:
    return os.path.exists(handled_path(state_path, message_id))


def sentry_note(
    message: str,
    level: str,
    *,
    tags: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Best-effort record for the triage agent (it is not emailed). Constant
    messages so events group; identifiers ride as digests only; the sentry_init
    throttle makes a 45s loop safe. Never raises."""
    try:
        import sentry_sdk

        with sentry_sdk.new_scope() as scope:
            scope.set_tag("component", "msgraph-poller")
            for key, value in (tags or {}).items():
                scope.set_tag(key, value)
            for key, value in (extra or {}).items():
                scope.set_extra(key, value)
            sentry_sdk.capture_message(message, level=level)
    except Exception:  # noqa: BLE001 — observability must never break polling
        logger.debug("msgraph poller: sentry note failed", exc_info=True)


def write_dead_letter(state_path: str, raw: Any, message_id: str, exc: Exception) -> bool:
    """Preserve the payload of an email that will not be forwarded again. False
    when the write itself failed (payload NOT preserved)."""
    digest = file_id(message_id or json.dumps(raw, sort_keys=True, default=str))
    path = os.path.join(os.path.dirname(state_path), "dead-letter", f"{digest}.json")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"reason": str(exc), "message_id": message_id, "raw": raw}, fh)
    except (OSError, TypeError, ValueError) as write_exc:
        logger.error(
            "msgraph poller: dead-letter write failed (%s) for item that failed with %s",
            write_exc,
            exc,
        )
        sentry_note(
            "msgraph poller: dead-letter write failed",
            "error",
            extra={"message_digest": digest[:8], "write_error": type(write_exc).__name__},
        )
        return False
    logger.error(
        "msgraph poller: an email will not be forwarded again (%s); payload preserved at %s. "
        "It may already have run: docs/runbooks/operator/msgraph-dead-letter.md",
        exc,
        path,
    )
    sentry_note(
        "msgraph poller: dead-letter written",
        "error",
        extra={"message_digest": digest[:8], "reason_class": type(exc).__name__},
    )
    return True


class HeldMail:
    """The held and set-aside emails, persisted inside the poller's state file."""

    def __init__(self, stored: Any = None) -> None:
        self.entries: dict[str, dict[str, Any]] = {
            str(k): dict(v)
            for k, v in (stored.items() if isinstance(stored, dict) else ())
            if isinstance(v, dict) and isinstance(v.get("since"), (int, float))
        }

    def hold(self, message_id: str, raw: Any, now: float) -> None:
        """One more failed try. The first one starts the clock."""
        if message_id not in self.entries:
            self.entries[message_id] = {"since": now, "reason": "", **_facts(raw)}

    def set_aside(self, message_id: str, raw: Any, reason: str, now: float) -> None:
        entry = self.entries.setdefault(message_id, {"since": now, **_facts(raw)})
        entry.update(reason=reason, at=now)

    def taken(self, message_id: str) -> None:
        self.entries.pop(message_id, None)

    def finish_clean_cycle(self, now: float) -> None:
        """Nothing is held any more: an email still listed as held was not in the
        mailbox's own list, so it can never be forwarded. Say so, once."""
        for entry in self.entries.values():
            if not entry.get("reason"):
                entry.update(reason=LEFT_MAILBOX, at=now)
        self.entries = {
            k: v for k, v in self.entries.items() if now - float(v["at"]) < KEEP_SET_ASIDE_S
        }


def _facts(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    sender = raw.get("from")
    address = sender.get("emailAddress") if isinstance(sender, dict) else None
    who = address.get("address") if isinstance(address, dict) else None
    return {
        "who": who if isinstance(who, str) else "",
        "subject": raw["subject"] if isinstance(raw.get("subject"), str) else "",
        "received": raw.get("receivedDateTime"),
    }


def stop_reason(
    raw: dict[str, Any], message_id: str, held: HeldMail, now: float, ledger: str | None
) -> str:
    """Why a held email must not be forwarded again, or "". ``ledger`` is the
    audit db's path. Raises ``OSError`` when a ledger that exists cannot be
    read: the email then stays held, and is alerted."""
    try:
        return _stop_reason(raw, message_id, held, now, ledger)
    except sqlite3.Error as exc:
        raise OSError(f"cannot tell whether a held email was answered ({exc})") from exc


def _stop_reason(
    raw: dict[str, Any], message_id: str, held: HeldMail, now: float, ledger: str | None
) -> str:
    from shared import request_answers, request_cards, request_index

    if message_id not in held.entries:
        received = request_cards._parse_ts(raw.get("receivedDateTime"))
        if received is None or now - received.timestamp() >= OLDER_IMAGE_AFTER.total_seconds():
            return OLDER_IMAGE

    internet_id = str(raw.get("internetMessageId") or "")
    listed = request_index.read_request(message_id, internet_id)
    if (
        listed
        and now - float(listed["received_at"]) >= request_cards.NO_REPLY_AFTER.total_seconds()
    ):
        return "listed, and past the time the no-reply check takes it"
    if not ledger or not os.path.exists(ledger):
        return ""
    horizon = datetime.fromtimestamp(now, tz=timezone.utc) - timedelta(days=2)
    since = horizon.isoformat()[:19]
    conn = sqlite3.connect(f"file:{ledger}?mode=ro", uri=True, timeout=5)
    try:
        sent, _held = request_answers.by_request(request_cards._reply_rows(conn, since))
        if message_id in sent or message_id in request_answers.broker_answered(conn, since):
            return "already answered"
        if request_cards._job_rows(conn, [r for r in (internet_id, message_id) if r], since):
            return "already has a job"
    finally:
        conn.close()
    return ""


def due_cards(done: set[str], now: datetime, state_path: str | None = None) -> list[dict]:
    """:func:`cards` for what the poller's state file holds now; none on a seat
    with no such file, or one that cannot be read (the poller pages that)."""
    from shared.msgraph_poller import default_state_path

    try:
        with open(state_path or default_state_path(), encoding="utf-8") as fh:
            stored = json.load(fh)
    except (OSError, ValueError):
        return []
    held = HeldMail(stored.get("held") if isinstance(stored, dict) else None)
    return cards(held.entries, done, now)


def cards(entries: dict[str, dict[str, Any]], done: set[str], now: datetime) -> list[dict]:
    """One ``no_reply`` card per email held past :data:`ALERT_AFTER_S`, and one per
    email set aside. Their keys are their own, so the email's ordinary NO REPLY
    card is still due if the gateway takes it later and nothing answers it."""
    from shared import no_reply_handover
    from shared import request_cards as rc

    out = []
    for message_id, entry in sorted(entries.items(), key=lambda e: float(e[1]["since"])):
        reason = str(entry.get("reason") or "")
        if not reason and now.timestamp() - float(entry["since"]) < ALERT_AFTER_S:
            continue
        vid = f"{'set-aside' if reason else 'held'}:{message_id}"
        if rc.card_key(vid, "no_reply") in done:
            continue
        since = datetime.fromtimestamp(float(entry["since"]), tz=timezone.utc)
        received = rc._parse_ts(entry.get("received")) or since
        said = (
            f"This email was set aside and will not be tried again: {reason}. "
            "It may already have run, so check before replaying it."
            if reason
            else "The Operator has not confirmed taking this email in. It is still trying."
        )
        base = {
            "received_at": rc._iso(received),
            "who": rc._clip(entry.get("who"), 160) or "(unknown sender)",
            "subject": rc._clip(entry.get("subject"), 200) or "(no subject)",
            "request_text": f"{said} Its id here is {file_id(message_id)}.",
        }
        out.append(no_reply_handover.card(vid, base, received, now, held=False))
    return out


__all__ = [
    "ALERT_AFTER_S",
    "HeldMail",
    "LEFT_MAILBOX",
    "OLDER_IMAGE",
    "OLDER_IMAGE_AFTER",
    "SetAside",
    "cards",
    "due_cards",
    "file_id",
    "handled_path",
    "is_handled",
    "sentry_note",
    "stop_reason",
    "write_dead_letter",
]

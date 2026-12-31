"""Mail the poller is holding, or has set aside: who is told, and what is never run.

``shared/msgraph_poller.py`` holds an email the gateway has not taken and tries
it again every cycle. Three rules about a held email live here.

WHO IS TOLD. A held email is invisible to the people waiting on it: the request
index, and so the NO REPLY check, only knows an email the gateway has listed. So
mail held for :data:`ALERT_AFTER_S` becomes a ``no_reply`` request card
(:func:`cards`), the alarm SMD is already emailed (``shared/request_cards.py``;
Sentry errors are not emailed, ``workers/fleet-alerts/src/mail-policy.ts``). One
card per outage, however many emails it holds, repeated at most once an hour
while it lasts; an email set aside for good gets its own. The clock covers only
mail the gateway has not taken, so a long queue of turns never trips it, and it
starts at the gateway's first answer after a boot, within :data:`BOOT_CEILING_S`.

WHAT IS NEVER RUN. Trying again is safe while the gateway may hold the email
already: it answers ``duplicate`` from its admission ledger. What that ledger
cannot know is an email somebody else has dealt with since. A held or listed one
whose reply or job is on the audit ledger, or that the NO REPLY check already
owns, is counted as seen and nobody is told (:func:`dealt_with`): nobody is
waiting on it. One an
image older than this module was holding past :data:`OLDER_IMAGE_AFTER` is set
aside (:func:`left_by_older_image`): nobody can say what was done about it by
hand. That can only be true at this version's first start, because from then on
every held email is in the state file with the time it was first held.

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
#: ... counted from the gateway's first answer since this process started, because
#: a boot takes minutes and says nothing is wrong, but never later than this after
#: the email was first held: a gateway that never comes up still alerts. The
#: slowest boot seen took 18 minutes to its first answer (2026-12-16).
BOOT_CEILING_S = 1200.0
#: One outage is said again at most this often while it lasts.
REPEAT_S = 3600.0
#: Ids one card lists.
MAX_IDS = 20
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
        doc = stored if isinstance(stored, dict) else {}
        entries = doc.get("entries")
        self.entries: dict[str, dict[str, Any]] = {
            str(k): dict(v)
            for k, v in (entries.items() if isinstance(entries, dict) else ())
            if isinstance(v, dict) and isinstance(v.get("since"), (int, float))
        }
        #: When the current outage began: the first email held since none was.
        self.outage: float | None = _number(doc.get("outage"))
        #: The gateway's first answer since the poller's process started.
        self.answered: float | None = _number(doc.get("answered"))

    def as_stored(self) -> dict[str, Any]:
        return {"entries": self.entries, "outage": self.outage, "answered": self.answered}

    def waiting(self) -> dict[str, dict[str, Any]]:
        return {k: v for k, v in self.entries.items() if not v.get("reason")}

    def hold(self, message_id: str, raw: Any, now: float) -> None:
        """One more failed try. The first one starts the clock."""
        if not self.waiting():
            self.outage = now
        if message_id not in self.entries:
            self.entries[message_id] = {"since": now, "reason": "", **_facts(raw)}

    def set_aside(self, message_id: str, raw: Any, reason: str, now: float) -> None:
        entry = self.entries.setdefault(message_id, {"since": now, **_facts(raw)})
        entry.update(reason=reason, at=now)

    def taken(self, message_id: str) -> None:
        self.entries.pop(message_id, None)

    def gateway_answered(self, now: float) -> None:
        self.answered = self.answered or now

    def finish_clean_cycle(self, now: float) -> None:
        """Nothing is held any more: an email still listed as held was not in the
        mailbox's own list, so it can never be forwarded. Say so, once."""
        for entry in self.waiting().values():
            entry.update(reason=LEFT_MAILBOX, at=now)
        self.entries = {
            k: v for k, v in self.entries.items() if now - float(v["at"]) < KEEP_SET_ASIDE_S
        }

    def alert_round(self, now: float) -> int | None:
        """Which hourly alert of the current outage is due, None before the first."""
        if self.outage is None or not self.waiting():
            return None
        ceiling = self.outage + BOOT_CEILING_S
        start = ceiling if self.answered is None else min(max(self.outage, self.answered), ceiling)
        over = now - start - (0 if start == ceiling else ALERT_AFTER_S)
        return int(over // REPEAT_S) if over >= 0 else None


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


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


def parse_iso(value: Any) -> datetime | None:
    """Graph ``receivedDateTime`` → aware datetime, or None when absent/unparseable.
    Fail open: a None here must always mean "treat the item as new enough"."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def raw_id(raw: Any) -> str:
    """The Graph id of a delta item, or "" for one that carries none."""
    return str(raw.get("id") or "") if isinstance(raw, dict) else ""


def left_by_older_image(raw: dict[str, Any], message_id: str, held: HeldMail, now: float) -> bool:
    """A failing email this module never recorded was held by an image before it."""
    from shared import request_cards

    if message_id in held.entries:
        return False
    received = request_cards._parse_ts(raw.get("receivedDateTime"))
    return received is None or now - received.timestamp() >= OLDER_IMAGE_AFTER.total_seconds()


def dealt_with(
    raw: dict[str, Any], message_id: str, *, failing: bool, now: float, ledger: str | None
) -> bool:
    """Somebody has answered this email, or is handling it: do not forward it.
    Asked before every forward, and only an email already listed, or held
    (``failing``), can be. ``ledger`` is the audit db's path. What cannot be read
    counts as no: the email is then tried again, and the gateway itself refuses a
    true duplicate."""
    from shared import no_reply_handover, request_answers, request_cards, request_index

    at = datetime.fromtimestamp(now, tz=timezone.utc)
    internet_id = str(raw.get("internetMessageId") or "")
    try:
        listed = request_index.read_request(message_id, internet_id)
        if listed and no_reply_handover.due(listed, at):
            return True  # the NO REPLY check's, handed over or about to be
        if not listed and not failing:
            return False
        if not ledger or not os.path.exists(ledger):
            return False
        since = (at - timedelta(days=2)).isoformat()[:19]
        conn = sqlite3.connect(f"file:{ledger}?mode=ro", uri=True, timeout=5)
        try:
            sent, _held = request_answers.by_request(request_answers.reply_rows(conn, since))
            refs = [r for r in (internet_id, message_id) if r]
            return (
                message_id in sent
                or message_id in request_answers.broker_answered(conn, since)
                or bool(request_cards._task_rows(conn, refs, since))
            )
        finally:
            conn.close()
    except sqlite3.Error as exc:
        logger.warning("msgraph poller: cannot tell whether an email was answered (%s)", exc)
        return False


def due_cards(done: set[str], now: datetime, state_path: str | None = None) -> list[dict]:
    """:func:`cards` for what the poller's state file holds now; none on a seat
    with no such file, or one that cannot be read (the poller pages that)."""
    from shared.msgraph_poller import default_state_path

    try:
        with open(state_path or default_state_path(), encoding="utf-8") as fh:
            stored = json.load(fh)
        held = HeldMail(stored.get("held") if isinstance(stored, dict) else None)
        return cards(held, done, now)
    except FileNotFoundError:
        return []
    except Exception:  # noqa: BLE001 - this alarm must not stop the other cards
        logger.error("msgraph poller: the held-mail alarm could not be read", exc_info=True)
        return []


def cards(held: HeldMail, done: set[str], now: datetime) -> list[dict]:
    """One ``no_reply`` card for the outage holding mail now, and one per email set
    aside. Their keys are their own, so an email's ordinary NO REPLY card is still
    due if the gateway takes it later and nothing answers it."""
    out = []
    alert_round = held.alert_round(now.timestamp())
    if alert_round is not None and held.outage is not None:
        out.append(_outage_card(held.waiting(), held.outage, alert_round, now))
    for message_id, entry in held.entries.items():
        if entry.get("reason"):
            said = (
                f"This email was set aside and will not be tried again: {entry['reason']}. "
                "It may already have run, so check before replaying it. "
                f"Its id here is {file_id(message_id)}."
            )
            out.append(_card(f"set-aside:{message_id}", entry, said, now))
    return [card for card in out if card["card_key"] not in done]


def _outage_card(
    waiting: dict[str, dict[str, Any]], began: float, alert_round: int, now: datetime
) -> dict:
    first = min(waiting.values(), key=lambda e: float(e["since"]))
    ids = [file_id(m) for m in waiting]
    more = f" and {len(ids) - MAX_IDS} more" if len(ids) > MAX_IDS else ""
    if len(ids) == 1:
        about, said = first, "The Operator has not confirmed taking this email in."
    else:
        about = {**first, "who": f"{len(ids)} emails", "subject": "Mail not taken in yet"}
        said = f"The Operator has not confirmed taking in {len(ids)} emails."
    said += f" It is still trying. Ids here: {', '.join(ids[:MAX_IDS])}{more}."
    return _card(f"held:{int(began)}:{alert_round}", about, said, now)


def _card(vid: str, entry: dict[str, Any], said: str, now: datetime) -> dict:
    from shared import no_reply_handover
    from shared import request_cards as rc

    since = datetime.fromtimestamp(float(entry["since"]), tz=timezone.utc)
    received = rc._parse_ts(entry.get("received")) or since
    base = {
        "received_at": rc._iso(received),
        "who": rc._clip(entry.get("who"), 160) or "(unknown sender)",
        "subject": rc._clip(entry.get("subject"), 200) or "(no subject)",
        "request_text": said,
    }
    return no_reply_handover.card({"vendor_message_id": vid}, base, received, now, held=False)


__all__ = [
    "ALERT_AFTER_S",
    "HeldMail",
    "LEFT_MAILBOX",
    "OLDER_IMAGE",
    "OLDER_IMAGE_AFTER",
    "SetAside",
    "cards",
    "dealt_with",
    "due_cards",
    "file_id",
    "handled_path",
    "is_handled",
    "left_by_older_image",
    "parse_iso",
    "raw_id",
    "sentry_note",
    "write_dead_letter",
]

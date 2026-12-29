"""A drafting ask naming none of the listed documents (2026-12-23).

On a seat whose ``handover_reasons`` holds ``request``, a Named Administrator's drafting ask that names none of the
seven documents (the model left the class out, or named another document) goes to the firm's workspace as a
hand-over row with class "", like any other request; every safeguard of the submit still runs first
(``drafting_verbs.DraftingVerbs._submit``). On a seat that does not, it is refused as it always was
(``envelope_invalid``: the model's to correct once, then owed).

A value that names a listed class in other spelling ("Memo", "deposition outline", the class's own label words) is
that class, judged under it (its switch included): :func:`listed_class`, the one reading of a class's name.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from . import handover, task_intake
from .audit_ledger import _iso_utc
from .drafting_ledger import CLASS_LABEL, DOCUMENT_CLASSES

logger = logging.getLogger(__name__)

#: A drafting ask naming none of the listed documents on a seat that hands requests over, whose hand-over row
#: could not be opened: SMD's (no seat job runs without a class).
UNHANDED = "class_unlisted_unhanded"


def _key(value: str) -> str:
    """A name as compared: case and outer spaces dropped, a leading article dropped, spaces and hyphens as ``_``."""
    return re.sub(r"[\s_-]+", "_", re.sub(r"^(a|an)\s+", "", value.strip().casefold()))


#: Every spelling of a listed class: its own name, and its label's words ("a memo"), keyed
#: the way :func:`_key` reads a value. Derived from the ledger's tables; no name is typed in here.
_NAMES = {_key(c): c for c in DOCUMENT_CLASSES} | {_key(label): c for c, label in CLASS_LABEL.items()}


def listed_class(value: Any) -> str:
    """The listed class ``value`` names, in any of its spellings; "" when it names none."""
    return _NAMES.get(_key(value), "") if isinstance(value, str) else ""


def unlisted(raw: Any) -> tuple[Any, bool]:
    """On a seat that hands requests over: ``raw`` with its class read (:func:`listed_class`), and whether a
    class-less ask ("") is admitted (a value naming none of the listed documents). Elsewhere ``raw`` as sent, and
    the envelope check answers it as before."""
    if not isinstance(raw, dict) or "document_class" not in raw or raw["document_class"] in DOCUMENT_CLASSES:
        return raw, False
    if handover.REQUEST not in handover.switched_on():
        return raw, False  # as before 2026-12-23, word for word
    if named := listed_class(raw["document_class"]):
        return {**raw, "document_class": named}, False
    return {**raw, "document_class": ""}, True


def unhanded(klass: str) -> bool:
    """Every safeguard passed for a class-less ask that is not being handed over (a seat that hands requests
    over whose row could not be opened, so task_intake runs the lane again; or a submit not the gateway's): no
    seat job runs without a class, so SMD owes it."""
    return klass == "" and not task_intake.handing()


#: The listed classes each email's drafting submit was refused for being switched off (``class_not_enabled``), on a
#: seat that hands requests over: a later class-less ask of the same email is handed over carrying them, so the
#: workspace does not draft a kind the firm has not switched on (task_intake ``hand``). Ids, class names and times
#: only, no client text; a mark older than :data:`KEEP_DAYS` is pruned at every write.
CREATE_CLASS_REFUSED_SQL = (
    "CREATE TABLE IF NOT EXISTS drafting_class_refusals (request_ref TEXT NOT NULL, document_class TEXT NOT NULL, "
    "at TEXT NOT NULL, PRIMARY KEY (request_ref, document_class))"
)
#: How long a mark is kept: past it an email is not resubmitted.
KEEP_DAYS = 30


def class_refused(db_path: str | None, request_ref: str, document_class: str) -> None:
    """Record that this email was refused ``document_class`` as switched off, pruning marks past :data:`KEEP_DAYS`.
    Never raises (an unwritten mark leaves the row without the line, never a refusal)."""
    if not (request_ref and db_path and document_class):
        return
    cutoff = (datetime.now(UTC) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            with conn:
                conn.execute(CREATE_CLASS_REFUSED_SQL)
                conn.execute("DELETE FROM drafting_class_refusals WHERE at < ?", (cutoff,))
                conn.execute(
                    "INSERT OR REPLACE INTO drafting_class_refusals VALUES (?, ?, ?)",
                    (request_ref, document_class, _iso_utc()),
                )
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("drafting_unlisted: the switched-off class mark could not be written")


def refused_classes(db_path: str | None, request_ref: str) -> list[str]:
    """The listed classes this email was refused as switched off, in order; [] when none or unreadable."""
    if not (request_ref and db_path):
        return []
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            rows = conn.execute(
                "SELECT document_class FROM drafting_class_refusals WHERE request_ref=? ORDER BY document_class",
                (request_ref,),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []  # no mark written on this seat yet: its table is not there
    return [str(r[0]) for r in rows if str(r[0]) in DOCUMENT_CLASSES]


def switched_off(db_path: str | None, envelope: dict[str, Any], enabled: Any) -> tuple[str, str] | None:
    """Why a listed class the firm has not switched on is refused, and the class; else None. A class-less ask
    ("", handed over) names no class to switch on and is never refused here: it is handed over carrying the
    classes this email was refused (:func:`refused_classes`)."""
    klass = envelope["document_class"]
    if not klass or klass in enabled:
        return None
    if handover.REQUEST in handover.switched_on():  # only where a class-less ask can follow; elsewhere as before
        class_refused(db_path, str(envelope["request_ref"]), klass)
    label = CLASS_LABEL[klass]
    return f"{label[0].upper()}{label[1:]} isn't switched on for your firm; nothing was queued", klass

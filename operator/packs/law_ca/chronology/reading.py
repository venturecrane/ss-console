"""One records run's answer as code takes it: values only, each tied to a file and page of the batch.

The run returns ``read.json`` (brief ``records``)::

    {"pages":   [{"file", "page", "patient": str|null, "birth_date": str|null}],
     "billing": [{"date", "code", "description", "amount", "file", "page"}]}

Code keeps what it can use: a page or a billed line outside the batch is not kept; a billed line whose amount
is not one amount (values.cents_of) is kept apart as ``unread_billing``, so the review notes name it rather than
the worksheet losing it in silence; anything else the answer holds is not read. Nothing is judged: whose a page
is is whose.py's.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.chronology import values
from packs.law_ca.chronology.pages import key


class ReadError(ValueError):
    """The batch's answer is not the shape the brief asks for."""


def as_list(value: Any) -> list[Any]:
    """A value that should be a list, as one: anything else is an empty list."""
    return value if isinstance(value, list) else []


def _cite(raw: Any, allowed: set[str]) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("file"), str) or type(raw.get("page")) is not int:
        return None
    return {"file": raw["file"], "page": raw["page"]} if key(raw["file"], raw["page"]) in allowed else None


def _pages(raw: Any, allowed: set[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for p in raw if isinstance(raw, list) else []:
        cite = _cite(p, allowed)
        if cite is None:
            continue
        name = p.get("patient")
        born = p.get("birth_date")
        out[key(cite["file"], cite["page"])] = {
            "patient": name.strip() if isinstance(name, str) and name.strip() else None,
            "birth_date": born.strip() if isinstance(born, str) and born.strip() else None,
        }
    return out


def _billing(n: int, raw: Any, allowed: set[str]) -> dict[str, Any] | None:
    cite = _cite(raw, allowed)
    if cite is None:
        return None
    cents = values.cents_of(raw.get("amount"))
    if cents is None:
        return {**cite, "unread": str(raw.get("amount") or "")}
    return {
        **cite,
        "date": values.date_of(raw.get("date")),
        "code": str(raw.get("code") or ""),
        "description": str(raw.get("description") or ""),
        "amount_cents": cents,
    }


def parse(n: int, answer: Any, planned: list[dict[str, Any]]) -> dict[str, Any]:
    """Batch ``n``'s answer, kept to the pages it was given."""
    if not isinstance(answer, dict) or not isinstance(answer.get("pages"), list):
        raise ReadError("read.json has no pages list")
    allowed = {key(p["file"], p["page"]) for p in planned}
    lines = [b for b in (_billing(n, r, allowed) for r in as_list(answer.get("billing"))) if b is not None]
    billing = [b for b in lines if "unread" not in b]
    unread = [b for b in lines if "unread" in b]
    return {"pages": _pages(answer.get("pages"), allowed), "billing": billing, "unread_billing": unread}

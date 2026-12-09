"""Which matter a records request is on, decided by code on the seat; and that matter's client, by name.

* :func:`resolve_number` (lifted from ``run.RecordsRun._matter_id``, which now calls it): a matter number
  against the firm's Open and Pending matters, exactly one or the job holds (``scope_unresolved``).
* :func:`from_email` (the firm's workspace route, 2026-12-09): the matter number the request email's OWN
  words name (its subject and the new text of its body, quoted history cut off), by
  ``records_contract.matters.named``. A number a model passed and the email lacks is never one the email
  names; none is ``no_matter``, two are ``one_matter``, one that is not open is ``not_open``. Each of those
  is a whole-request answer the reply gives in words (``records_contract.replies.WHOLE``).
* :func:`client_of`: the matter's client by name, read from the firm's system, for the line every reply
  starts with ("Matter 24-0417, client Dana Example."), so a reader sees at once whose file it is.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from .outcome import RecordsFailed, RecordsHold

#: The statuses a matter named by its number is resolved among.
MATTER_STATUSES = ("Open", "Pending")
#: The whole-request answers this module decides (``records_contract.replies.WHOLE``).
NO_MATTER, NOT_OPEN, ONE_MATTER = "no_matter", "not_open", "one_matter"


def _key(number: Any) -> str:
    return " ".join(str(number or "").split()).casefold()


def open_rows(client: Any) -> list[dict[str, Any]]:
    """The firm's Open and Pending matters (``arrivals.open_matters``). Raises when they cannot be read:
    could not look is never "no such matter"."""
    from ..arrivals import open_matters

    return open_matters(SimpleNamespace(client=client), MATTER_STATUSES)


def resolve_number(client: Any, number: str) -> str:
    """The one Open or Pending matter ``number`` names, its id lowercased; ``RecordsHold`` otherwise."""
    want = _key(number)
    try:
        rows = open_rows(client)
    except Exception as exc:  # could not look is never "no such matter": a failure, resumable
        raise RecordsFailed(f"unexpected: the matter could not be looked up ({type(exc).__name__})") from exc
    ids = {str(m["id"]) for m in rows if _key(m["number"]) == want}
    if len(ids) != 1:
        raise RecordsHold(
            "scope_unresolved: the matter number names " + ("no matter" if not ids else "more than one matter")
        )
    return str(next(iter(ids))).lower()


@dataclass(frozen=True)
class Named:
    """What the request email names: one open matter (``id``, ``number``), or a whole-request ``code``
    with the number it was about (``not_open``)."""

    code: str = ""
    id: str = ""
    number: str = ""


def from_email(subject: str, text: str, rows: list[dict[str, Any]]) -> Named:
    """The one matter the email's own words name, among the firm's open ``rows``, by code.

    Two open matters carrying one number cannot be told apart: ``ValueError`` (nothing is sent, SMD looks)."""
    from records_contract import matters

    named = matters.named(subject, text, [str(r.get("number") or "") for r in rows])
    if not named:
        return Named(code=NO_MATTER)
    if len(named) > 1:
        return Named(code=ONE_MATTER)
    ids = sorted({str(r["id"]).lower() for r in rows if _key(r.get("number")) == _key(named[0])})
    if not ids:
        return Named(code=NOT_OPEN, number=named[0])
    if len(ids) > 1:
        raise ValueError(f"matter number {named[0]} names {len(ids)} open matters; which one cannot be told")
    return Named(id=ids[0], number=named[0])


def _contact_name(rec: Any) -> str:
    rec = rec if isinstance(rec, dict) else {}
    person = rec.get("person") if isinstance(rec.get("person"), dict) else {}
    name = " ".join(str(person.get(k) or "").strip() for k in ("firstName", "lastName")).strip()
    company = rec.get("company") if isinstance(rec.get("company"), dict) else {}
    return " ".join(name.split()) or " ".join(str(company.get("name") or "").split())


def client_of(client: Any, matter_id: str) -> str:
    """The matter's client contacts by name, joined with "and" (as the contact cards hold them: a person's
    first and last name, a company's name); "" when the matter names none. Raises when it cannot be read."""
    rec = client.get(f"/matters/{matter_id}") or {}
    ids = [c for c in (rec.get("clientIds") or []) if isinstance(c, str) and c]
    names = [n for n in (_contact_name(client.get(f"/contacts/{cid}")) for cid in ids) if n]
    return " and ".join(dict.fromkeys(names))


__all__ = ["MATTER_STATUSES", "NOT_OPEN", "NO_MATTER", "ONE_MATTER", "Named", "client_of", "from_email",
           "open_rows", "resolve_number"]  # fmt: skip

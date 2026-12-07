"""One read batch's answer as code takes it: values only, each fact tied to a file and page of the batch.

The reader returns ``read.json``::

    {"pages":   [{"file", "page", "patient": str|null, "birth_date": str|null}],
     "entries": [{"id", "date", "provider", "gist", "cites": [{"file", "page"}],
                  "facts": [{"value", "file", "page"}]}],
     "merges":  [[id, id]],
     "billing": [{"date", "code", "description", "amount", "file", "page", "entry": id|null}]}

Code keeps what it can use and says why it dropped the rest: a cite to a page outside the batch, an entry
with no date it can read, a billing line with no amount. An entry's id is made unique across batches here
(``b<n>.<id>``). Nothing is judged: whose a page is and which merges stand are whose.py's.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.chronology import values
from packs.law_ca.chronology.pages import key

GIST_MAX = 2000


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


def _entry(n: int, raw: Any, allowed: set[str], dropped: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    eid = f"b{n}.{raw.get('id')}"
    when = values.date_of(raw.get("date"))
    cites_raw = as_list(raw.get("cites"))
    cites = [c for c in (_cite(c, allowed) for c in cites_raw) if c is not None]
    if when is None or not cites or len(cites) != len(cites_raw):
        dropped.append({"entry": eid, "code": "unreadable_entry" if when is None else "cite_outside_batch"})
        return None
    facts = []
    for f in as_list(raw.get("facts")):
        cite = _cite(f, allowed)
        if cite is not None and isinstance(f.get("value"), (str, int)) and not isinstance(f.get("value"), bool):
            facts.append({**cite, "value": str(f["value"])})
    gist = str(raw.get("gist") or "")[:GIST_MAX]
    provider = str(raw.get("provider") or "")
    return {"id": eid, "date": when, "provider": provider, "gist": gist, "cites": cites, "facts": facts}


def _billing(n: int, raw: Any, allowed: set[str]) -> dict[str, Any] | None:
    cite = _cite(raw, allowed)
    if cite is None:
        return None
    cents = values.cents_of(raw.get("amount"))
    if cents is None:
        cents = values.cents_of(raw.get("amount_cents"))
    if cents is None:
        return None
    entry = raw.get("entry")
    return {
        **cite,
        "date": values.date_of(raw.get("date")),
        "code": str(raw.get("code") or ""),
        "description": str(raw.get("description") or ""),
        "amount_cents": cents,
        "entry": f"b{n}.{entry}" if isinstance(entry, (str, int)) and not isinstance(entry, bool) else None,
    }


def parse(n: int, answer: Any, planned: list[dict[str, Any]]) -> dict[str, Any]:
    """Batch ``n``'s answer, kept to the pages it was given."""
    if not isinstance(answer, dict) or not isinstance(answer.get("entries"), list):
        raise ReadError("read.json has no entries list")
    allowed = {key(p["file"], p["page"]) for p in planned}
    dropped: list[dict[str, Any]] = []
    entries = [e for e in (_entry(n, r, allowed, dropped) for r in answer["entries"]) if e is not None]
    ids = [e["id"] for e in entries]
    if len(set(ids)) != len(ids):
        raise ReadError("two entries share an id")
    merges = []
    for pair in as_list(answer.get("merges")):
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, (str, int)) for x in pair):
            merges.append([f"b{n}.{pair[0]}", f"b{n}.{pair[1]}"])
    billing_raw = as_list(answer.get("billing"))
    billing = [b for b in (_billing(n, r, allowed) for r in billing_raw) if b is not None]
    return {
        "pages": _pages(answer.get("pages"), allowed),
        "entries": entries,
        "merges": merges,
        "billing": billing,
        "dropped": dropped,
    }

"""`discdetails`: the firm's own Smokeball Discovery Details screen, read-only, $0.

The firm keeps each case's discovery on a matter tab ("Discovery Details"): one
sub-tab per kind (Interrogatories, Document Production, Requests for Admission,
Depositions), each a list of rows. Smokeball's layout API returns them as flat
keys, ``Matter/DiscoveryDetails/<Tab>[n]/<Field>``, and only the fields entered.
The firm's spec (2026-12-03) makes this screen the FIRST source of a response
due date and of a deposition's transcript date (``discsets.py``, ``depos.py``).

The read is the one the negotiation lane's connector tool makes
(``smokeball_connector.layout_tools.get_matter_layouts``): ``GET
/matters/{id}/layouts``, then each item, parsed by the connector's own
``layout_shape.layout_values``. Nothing is ever written. It is resumable like
the calendar read (``courtdates.pull``): a matter already in
``data/discovery_details.json`` is not read again. A matter whose read raised is
left out and counted, and its values fall back to the papers. Every matter
failing (the API down) fails the run, resumable: a list built that way would
print "Not in file" where the firm's own screen has a date.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Callable

from .tools import dump

DETAILS_NAME = "discovery_details.json"
#: ``Matter/DiscoveryDetails/<Tab>[n]/<Field>``. The screen's sub-tab and field
#: names are compared with spaces and case removed (``_norm``).
_KEY = re.compile(r"^Matter/DiscoveryDetails/([^/\[]+)(?:\[(\d*)\])?/(.+)$")
INTERROGATORIES = "Interrogatories"
DOCUMENTS = "Document Production"
ADMISSIONS = "Requests for Admission"
DEPOSITIONS = "Depositions"
TABS = {
    "interrogatories": INTERROGATORIES,
    "documentproduction": DOCUMENTS,
    "requestsforadmission": ADMISSIONS,
    "depositions": DEPOSITIONS,
}
#: The source a value from this screen names.
SCREEN = "Discovery Details"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


_MDY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})$")
_WORDS = re.compile(r"^([A-Za-z]{3,})\.?\s+(\d{1,2}),?\s+(\d{4})$")


def to_iso(v: Any) -> str | None:
    """A date as the screen holds it (``2026-05-01T00:00:00``, ``5/1/2026``,
    ``5/1/26``, ``May 1, 2026``) in ISO form; None for anything else."""
    s = str(v or "").strip()
    try:
        return dt.date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        pass
    m = _MDY.match(s)
    try:
        if m:
            y = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
            return dt.date(y, int(m.group(1)), int(m.group(2))).isoformat()
        w = _WORDS.match(s)
        return (
            dt.datetime.strptime(f"{w.group(1)[:3]} {w.group(2)} {w.group(3)}", "%b %d %Y").date().isoformat()
            if w
            else None
        )
    except ValueError:
        return None


def rows(values: dict[str, Any]) -> list[dict[str, Any]]:
    """Every Discovery Details row in one layout item's values:
    ``{"tab": <label>, "index": n, <field, spaces and case removed>: value}``.
    A sub-tab the firm's screen does not have here is kept under its own name."""
    by: dict[tuple[str, int], dict[str, Any]] = {}
    for key, val in values.items():
        m = _KEY.match(str(key))
        if not m or val in (None, ""):
            continue
        tab = TABS.get(_norm(m.group(1)), m.group(1))
        r = by.setdefault((tab, int(m.group(2) or 0)), {"tab": tab, "index": int(m.group(2) or 0)})
        r[_norm(m.group(3))] = val
    return [by[k] for k in sorted(by)]


def _read_matter(get: Callable[..., Any], mid: str) -> list[dict[str, Any]]:
    from smokeball_connector.layout_shape import layout_values

    listing = get(f"/matters/{mid}/layouts")
    items = listing.get("value") if isinstance(listing, dict) else listing
    if not isinstance(items, list):
        raise ValueError(f"unrecognised layout list shape ({type(listing).__name__})")
    out: list[dict[str, Any]] = []
    for it in items:
        if isinstance(it, dict) and isinstance(it.get("id"), str):
            out += rows(layout_values(get(f"/matters/{mid}/layouts/{it['id']}")))
    return out


def pull(seat: Any, matter_ids: list[str], data: Path, log: Callable[[str], None]) -> dict[str, list[dict[str, Any]]]:
    """``{matter id: its Discovery Details rows}``. A seat that cannot list (an
    offline replay) reads nothing: every matter falls back to its papers."""
    from ..arrivals import ArrivalsError, getter

    path = data / DETAILS_NAME
    have: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    try:
        get = getter(seat) if seat is not None else None
    except Exception as exc:  # noqa: BLE001 - an offline replay's seat cannot list: the papers stand alone
        log(f"[discovery details] this seat cannot read the screens ({type(exc).__name__})")
        get = None
    todo = [mid for mid in matter_ids if mid not in have]
    if get is None or not todo:
        return have
    failed = 0
    for mid in todo:
        try:
            have[mid] = _read_matter(get, mid)
        except Exception as exc:  # noqa: BLE001 - counted; that matter's values fall back to the papers
            failed += 1
            log(f"[discovery details] a matter's screen read raised {type(exc).__name__}")
    dump(path, have)
    if failed == len(todo) and not any(mid in have for mid in matter_ids):
        raise ArrivalsError(f"the Discovery Details screens could not be read for any of {len(todo)} matters")
    return have

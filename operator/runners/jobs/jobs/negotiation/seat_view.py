"""What the negotiation watch reads on the seat, the same for both routes: a matter's Negotiation
Details tabs, the plaintiffs they belong to, and how a matter the watch has never seen is seeded.

Lifted from ``run.py`` (2026-12-08) when the watch moved onto the firm's workspace: the old route
(``run.NegotiationRun``) and the seat's commands for the workspace (``plan_by_workspace``,
``enter_by_workspace``) read the tabs and seed a matter through these, so there is one rule.
Read only: nothing here writes the firm's records or the lane's state.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

from . import decide, plan_budget, rows as rows_mod
from .select import select

SECTION = "Negotiation Details"


def bind_layout(seat: Any, design: str | None) -> Any:
    """The connector's layout tools, bound to the seat's client and the firm's authored negotiation
    design (a child cannot read the seat's customer.yaml, so the design rides the envelope)."""
    from smokeball_connector import layout_tools
    from smokeball_connector.layout_config import LayoutConfig

    client = seat.client
    layout_tools._client = lambda: client
    layout_tools.load_layout_config = lambda path=None: LayoutConfig(negotiation_design=design)
    return layout_tools


def plaintiff_names(seat: Any, mid: str, log: Callable[[str], None]) -> dict[int, str]:
    """{plaintiff index: name} from the matter's Plaintiff contacts. A tab carries no name of its own
    (the firm's data, 2026-10-10: a reader could not tell which plaintiff an offer named). A failed
    read names no one."""
    out: dict[int, str] = {}
    try:
        matter = seat.client.get(f"/matters/{mid}")
        for i, p in enumerate(((matter or {}).get("items") or {}).get("Plaintiff") or []):
            cid = ((p or {}).get("contact") or {}).get("id")
            if cid:
                c = seat.client.get(f"/contacts/{cid}") or {}
                person, org = c.get("person") or {}, c.get("company") or c.get("organisation") or {}
                first_last = (person.get("firstName"), person.get("lastName"))
                out[i] = " ".join(x for x in first_last if x) or str(org.get("name") or "")
    except Exception as exc:  # noqa: BLE001 - names help the reader; their absence never stops a matter
        log(f"negotiation: plaintiff names could not be read ({type(exc).__name__})")
    return out


def tabs(layout: Any, seat: Any, mid: str, log: Callable[[str], None]) -> list[dict[str, Any]]:
    """Every plaintiff's Negotiation Details tab on the matter: index, name, rows, summary. Raises
    when the tabs cannot be read (never "nothing there")."""
    got = layout.get_matter_layouts(mid, section=SECTION)
    if not isinstance(got, dict) or got.get("status") != "ok":
        raise RuntimeError("the matter's Negotiation Details could not be read")
    out = []
    names: dict[int, str] | None = None
    for item in got.get("items") or []:
        view = item.get("negotiation") or {}
        try:
            pidx = int(item.get("parent_index") or 0)
        except (TypeError, ValueError):
            pidx = 0
        name = str(item.get("description") or "")
        if not name:
            names = plaintiff_names(seat, mid, log) if names is None else names
            name = names.get(pidx, "")
        out.append(
            {"plaintiff_index": pidx, "name": name, "rows": view.get("rows") or [], "details": view.get("details")}
        )
    return out


def saved_on_or_after(f: dict[str, Any], cutoff: dt.datetime) -> bool:
    """Whether a file's ``dateCreated`` is at or after ``cutoff``. A file with no readable creation
    time is taken as older (seeded), never as a flood."""
    raw = str(f.get("created") or "").strip()
    if not raw:
        return False
    try:
        when = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when >= cutoff


def uncovered(read_tabs: Callable[[], list[dict[str, Any]]], log: Callable[[str], None]) -> bool:
    """True when no Negotiation Details tab on the matter holds an offer and the Operator may write
    one: what the file says about offers has never been entered. A failed read is NOT uncovered
    (never a flood)."""
    try:
        got = read_tabs()
    except Exception as exc:
        if plan_budget.spent(exc):
            raise  # the plan read's budget ran out: the next try looks again, never "nothing there"
        log(f"negotiation: a seeded matter's tabs could not be read ({type(exc).__name__})")
        return False
    if not got or not any(rows_mod.operator_kept(t) for t in got):
        return False
    return not any(r.get("offer_amount") or r.get("offer_date") for t in got for r in t["rows"])


def seed_split(
    files: list[dict[str, Any]], cutoff: dt.datetime | None, is_uncovered: Callable[[], bool]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """A matter the watch has never seen: (the files taken as handled, the earlier offer-named files
    whose offers are entered QUIETLY). Files saved before ``cutoff`` (all of them when it is
    unauthored) are what an earlier fill already read; files saved after it are new like any other.

    EXCEPT when the matter's Negotiation Details hold no offer at all (2026-10-12: a carrier's tender
    emailed a month before the first run was taken as handled and never entered). Then the earlier
    offer-named files are read too, and their offers entered quietly: written to the tab, never
    emailed as new (they are not new; the firm has had them)."""
    handled = [f for f in files if cutoff is None or not saved_on_or_after(f, cutoff)]
    early = [f for f in handled if select(f)]
    if not (early and is_uncovered()):
        return handled, []
    ids = {str(f["id"]) for f in early}
    return [f for f in handled if str(f["id"]) not in ids], early


#: The most other-side contacts read for one matter (a matter's roles name a handful).
MAX_CONTACTS = 24


def other_side(seat: Any, mid: str, firm: decide.Firm, log: Callable[[str], None]) -> decide.Other:
    """The matter's known other side, from its own contacts (the party of every role the matter marks as
    the other side, and that role's relationships: insurers, adjusters, defendants, their counsel): each
    contact's name and mail domain. The firm's own domains and public mailboxes are never the other side's.
    A read that fails knows nobody, so a figure of ours that needs a known addressee is surfaced, never
    entered (``decide``)."""
    from smokeball_connector import form_letter_facts as flf

    names: list[str] = []
    domains: set[str] = set()
    try:
        parties = flf.read_parties(seat.client, mid)
        ids: list[str] = []
        for role in parties.roles:
            if role.get("isOtherSide") is not True:
                continue
            for rec in [role, *(r for r in role.get("relationships") or [] if isinstance(r, dict))]:
                cid = flf._contact_of(rec)  # the connector's one reading of a role's contact id
                if cid and cid not in ids:
                    ids.append(cid)
        for cid in ids[:MAX_CONTACTS]:
            contact = flf.fetch_contact(seat.client, cid)
            name, email = flf.contact_name(contact), flf.contact_email(contact)
            if name and name not in names:
                names.append(name)
            if email:
                domains.add(email.rsplit("@", 1)[-1].strip().lower())
    except Exception as exc:  # noqa: BLE001 - who the other side is helps code admit; its absence never enters a row
        log(f"negotiation: a matter's other side could not be read ({type(exc).__name__})")
        return decide.Other()
    own = {d.lower() for d in firm.domains} | {d.lower() for d in firm.consumer_domains}
    return decide.Other(tuple(names), frozenset(d for d in domains if d and d not in own))


__all__ = [
    "SECTION",
    "other_side",
    "bind_layout",
    "plaintiff_names",
    "saved_on_or_after",
    "seed_split",
    "tabs",
    "uncovered",
]

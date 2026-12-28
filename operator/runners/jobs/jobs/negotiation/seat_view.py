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
from dataclasses import dataclass
from typing import Any

from . import plan_budget, rows as rows_mod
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


#: The most contacts read for one matter (a matter's roles name a handful).
MAX_CONTACTS = 24


@dataclass(frozen=True)
class Known:
    """What the seat knows of who and what a matter is about, for the readers only (``to_json``): they judge
    from it whether a document is about this matter and who the paying side is. Code decides nothing by it."""

    #: Each party or related contact but the client: "Sample Mutual (other side, Insurer)".
    parties: tuple[str, ...] = ()
    #: The claim numbers on the matter's insurance layout, either side's.
    claims: tuple[str, ...] = ()
    #: The dates of loss it records, ISO.
    losses: tuple[str, ...] = ()

    def to_json(self) -> dict[str, list[str]]:
        return {"parties": list(self.parties), "claims": list(self.claims), "losses": list(self.losses)}


def _contacts(parties: Any, contact_of: Callable[[dict[str, Any]], str | None]) -> dict[str, str]:
    """``{contact id: how it stands to the matter}``: the other side's roles and everyone related to either
    side (insurers, adjusters, counsel). The client is not one: the tabs name each plaintiff."""
    out: dict[str, str] = {}
    for role in parties.roles:
        side = "other side" if role.get("isOtherSide") is True else "our client's" if role.get("isClient") else ""
        if not side:
            continue
        related = [r for r in role.get("relationships") or [] if isinstance(r, dict)]
        for rec, own in [(role, True), *((r, False) for r in related)]:
            cid = contact_of(rec)
            if cid and not (own and side != "other side"):
                out.setdefault(cid, side if own else ", ".join(x for x in (side, str(rec.get("name") or "")) if x))
    return out


def known(seat: Any, mid: str, log: Callable[[str], None]) -> Known:
    """The matter's parties, claim numbers and dates of loss. A part that cannot be read is left out: the readers then have
    less to go by and say they cannot tell, which enters nothing."""
    from smokeball_connector import form_letter_facts as flf, matter_resolution

    names: list[str] = []
    facts: dict[str, list[str]] = {}
    try:
        found = _contacts(flf.read_parties(seat.client, mid), flf._contact_of)
        for cid, how in list(found.items())[:MAX_CONTACTS]:
            name = flf.contact_name(flf.fetch_contact(seat.client, cid))
            if name:
                names.append(f"{name} ({how})")
        facts = matter_resolution._layout_facts(seat.client, mid)
    except Exception as exc:
        if plan_budget.spent(exc):
            raise  # the plan read's budget ran out: the next try reads it, never "nobody known"
        log(f"negotiation: a matter's parties or claim numbers could not be read ({type(exc).__name__})")
    claims, losses = (
        tuple(dict.fromkeys(v for v in facts.get(k) or [] if v))
        for k in (matter_resolution.FACT_CLAIM, matter_resolution.FACT_LOSS)
    )
    return Known(tuple(dict.fromkeys(names)), claims, losses)


__all__ = [
    "SECTION",
    "Known",
    "known",
    "bind_layout",
    "plaintiff_names",
    "saved_on_or_after",
    "seed_split",
    "tabs",
    "uncovered",
]

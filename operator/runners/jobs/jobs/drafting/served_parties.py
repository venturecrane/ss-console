"""The finder's checks of what a read returned against the paper itself: the
set number and date (``check_common``) and the parties (``check_parties``,
``form_parties``). Split from ``served_find`` (2026-12-03, the module-size
ceiling) when the party checks moved onto the matter record (``party_lines``).

A party line is read against the record's parties, never by name grammar:
our clients only, the paper's; a client beside another party, held (one
response cannot answer for both); only the other side's, held as
``NAMED_OTHER`` (a job of nothing else had nothing served on our client:
``served_none``); anything else, held for SMD to check.
"""

from __future__ import annotations

from typing import Any

from . import served_formset as formset, served_holds as holds
from .party_lines import OURS, THEIRS, UNKNOWN, line_sides, names_client
from .served_docs import Doc
from .served_holds import Stop
from .served_page import _ASKING, _value, date_on_page, on_page, ours, set_numbers
from .served_slice import RESPONDING as _RESPONDING


def check_common(d: Doc, kind: str, v: dict[str, Any], took: dict[str, Any]) -> str:
    """Why a returned value is not on the page ("" when every value checks).
    The paper's own print settles what it can (``took``: what the read said):
    a set number on no SET line when the paper prints exactly one, on its
    first pages; a date served the paper does not print is dropped (the listed
    date stands in, as for a read that names none)."""
    if v["set_type"] != kind:
        return f"the read says {v['set_type']!r} and the title reads {kind!r}"
    if v["set_number"] is None and kind != "form_interrogatories":  # a text set's read named none
        printed = sorted(set(set_numbers(d.first)))
        if len(printed) != 1:
            return f"the read names no set number and the paper's first pages print {printed or 'none'}"
        took["set_number"], v["set_number"] = None, printed[0]
    sets_on_page = holds.page_sets(d) if kind != "form_interrogatories" else set(set_numbers(d.text))
    if v["set_number"] is not None and (kind != "form_interrogatories" or sets_on_page):
        if v["set_number"] not in sets_on_page:
            only = next(iter(sets_on_page)) if len(sets_on_page) == 1 else None
            if only is None or only not in {*set_numbers(d.first), *(n for _l, n in holds.set_lines(d.first))}:
                return f"set number {v['set_number']} is on no SET line of the paper"
            took["set_number"], v["set_number"] = v["set_number"], only
    if v["date_served"] is not None and not date_on_page(v["date_served"], d.text):
        took["date_served"], v["date_served"] = v["date_served"], None
    return ""


def answering(named: str, clients: list[str], our_role: str, others: list[str] | tuple[str, ...] = ()) -> str:
    """The responding party as our client: the name itself when it is ours, our
    one client for a bare role word the record confirms (``served_holds.confirm``); "" otherwise."""
    return named if ours(named, clients, others) else holds.confirm(named, clients, our_role)


def not_ours_reason(d: Doc, named: str, clients: list[str], others: list[str]) -> str:
    """Why a set whose responding party is not ours is held: ``NAMED_OTHER``
    only on positive evidence (the paper's printed RESPONDING line names the
    other side's parties and nothing else), else the plain check."""
    printed = _value(_RESPONDING, d.first)
    if printed and line_sides(printed, clients, others) == THEIRS:
        return holds.NAMED_OTHER
    return holds.generic_reason(named) or holds.NOT_OURS


def check_parties(
    d: Doc, v: dict[str, Any], clients: list[str], others: list[str], our_role: str = "",
    took: dict[str, Any] | None = None,
) -> tuple[str, str]:  # fmt: skip
    """(why a party does not check, the plain reason); ("", "") when both check.
    A party the read names off the page is the paper's own party line for that
    side when it prints one (``took``: what the read said); else held. The
    paper's RESPONDING line, when it prints one, decides whose the set is
    (``party_lines``): ours only when it names our clients and nothing else;
    our client beside anyone else, held for SMD; a line naming no client is not
    ours (``not_ours_reason``: ``NAMED_OTHER`` only when it names the record's
    other side and nothing else). A bare role word is the record's to confirm."""
    for k, line in (("propounding_party", _ASKING), ("responding_party", _RESPONDING)):
        printed = _value(line, d.first)
        if not on_page(v[k], d.text):
            if not printed:
                return f"{k} {v[k][:80]!r} is not on the paper", holds.CHECK
            # The asking line stands in only when it names a party the record knows
            # (a matter whose record names no other side has nothing to read it against).
            if k == "propounding_party" and others and line_sides(printed, clients, others) == UNKNOWN:
                return f"{k} {v[k][:80]!r} is not on the paper and the asking line {printed[:80]!r} names no party of the record", holds.CHECK  # fmt: skip
            (took if took is not None else {})[k], v[k] = v[k], printed
    printed = _value(_RESPONDING, d.first)
    if printed and names_client(printed, clients) and line_sides(printed, clients, others) != OURS:
        return f"the responding line {printed[:80]!r} names a party beside our client", holds.CHECK
    if not answering(v["responding_party"], clients, our_role, others):
        why = f"the responding party {v['responding_party'][:80]!r} is not our client on this matter"
        return why, not_ours_reason(d, v["responding_party"], clients, others)
    return "", ""


def form_parties(
    d: Doc, v: dict[str, Any], clients: list[str], other_side: list[str], peers: list[formset.Peer], our_role: str = ""
) -> tuple[str, str, str]:
    """A form set's (asking, answering, where the values came from): the form's
    own text when the value is on it. The read's responding party, when it
    names one, must be our client (a bare role word only as ``answering``
    confirms it; else held: never a default); one it leaves empty (the form's
    fill-ins are drawn, not text) is the one client the record names. An asking
    party not on the text comes from the text sets served with the form, else
    the record (``served_formset.asking``). A set our client propounded is
    dropped before this (``served_find.read_set``)."""
    named = v["responding_party"].strip()
    # A drawn form's responding party is the read's guess, not print: among two clients it picks none.
    guess = named and not on_page(named, d.text) and len(formset.distinct(clients)) > 1
    mine = "" if guess else answering(named, clients, our_role, other_side) if named else formset.answering(clients)
    if not mine:
        raise Stop("served_ambiguous", f"{d.name!r}: the read cannot establish our client as the responding party "
                   f"({named[:80]!r})", not_ours_reason(d, named, clients, other_side))  # fmt: skip
    asking = v["propounding_party"] if on_page(v["propounding_party"], d.text) else ""
    if asking:
        return asking, mine, "page" if on_page(named, d.text) else "record"
    try:
        mates = formset.filing(peers, [v["date_served"], d.listed])
        asking, src = formset.asking(v["propounding_party"].strip(), mates, other_side)
    except formset.Unresolved as exc:
        raise Stop("served_ambiguous", f"{d.name!r}: {exc}", holds.FORM) from None
    return asking, mine, src

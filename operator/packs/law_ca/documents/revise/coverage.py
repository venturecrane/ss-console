"""Every delivered set gets a decision from the reply: its changes, or why the request leaves it as it is.

A request about several sets ("make the same correction in all three") was answered on 2026-12-14 by a reply
that changed one set and said nothing of the other two; had the reply passed its other checks, code would have
filed an incomplete revision as finished. Code does not read from the request's phrases which sets it names
(review of #4655: any phrase list false-holds "the RFAs are fine" and false-passes "all three responses").
Instead the reply decides every set, and code and the checker hold it to that:

* SCOPE is every delivered set of this revision: each delivered document with numbered items. That is the
  sets the broker laid out (workspace_broker/drafting_revise_units.py): the request's thread's own sets,
  which include every set code pinned, and, when the request names kinds of paper, every filed set of those
  kinds on the matter from other requests' deliveries (``every_filed``, marked ``elsewhere``; the brief says
  which). A brief, a memo, the firm's note or an index of exhibits is never a set.
* The rule and the brief share one condition: any set in scope. A one-set delivery is briefed and decided
  like a three-set one.
* The propose run returns, beside its changes, ``sets_unchanged``: one entry for each set in scope it changes
  nothing in, ``{"file", "quote", "why"}``, the quote the request's own words that leave that set as it is
  (code checks they are the request's words, as it checks every change's quote).
* Code REFUSES a reply that leaves a set in scope with neither a change nor an entry, or gives one both, or
  names a file that is no set in scope (``revise_set_unchanged``; asked once more, then held, nothing filed).
* The CHECKER judges each entry against the request like a change (``rows``): a set the request asks
  something of that the reply left unchanged fails the check, and the job is held (``revise_check_failed``).
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.documents.revise import named

SET_UNCHANGED = "revise_set_unchanged"
STOPS = (SET_UNCHANGED,)
KEY = "sets_unchanged"
#: The kind a checker row for a set left as delivered carries; its id is past every change's.
KIND = "no_change"
ROW_BASE = 10_000
WHY_MAX = 600


class Uncovered(Exception):
    """A reply that does not decide every set in scope: ``why`` names what is missing or wrong."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def scope(docs: dict[str, Any]) -> list[str]:
    """The delivered sets of this revision: every delivered document with numbered items."""
    return sorted(f for f, u in docs.items() if u.items())


def entries(raw: Any, request: str, docs: dict[str, Any]) -> list[dict[str, str]]:
    """The reply's ``sets_unchanged`` in their closed form; raises Uncovered for one code will not take."""
    got = raw.get(KEY, []) if isinstance(raw, dict) else []
    if not isinstance(got, list):
        raise Uncovered(f'"{KEY}" is not a list')
    sets = set(scope(docs))
    out: list[dict[str, str]] = []
    for k, e in enumerate(got, 1):
        if not isinstance(e, dict):
            raise Uncovered(f"{KEY} entry {k} is not an object")
        file, quote, why = (str(e.get(x) or "").strip() for x in ("file", "quote", "why"))
        if file not in sets:
            raise Uncovered(f"{KEY} entry {k}: {file or 'no file'} is no delivered set of this revision")
        if not quote or not named.in_request(quote, request):
            raise Uncovered(f"{KEY} entry {k} ({file}): its quote is not the request's own words")
        if not why:
            raise Uncovered(f"{KEY} entry {k} ({file}): it says no reason")
        out.append({"file": file, "quote": quote, "why": " ".join(why.split())[:WHY_MAX]})
    return out


def decided(raw: Any, request: str, docs: dict[str, Any], changed: set[str]) -> list[dict[str, str]]:
    """The entries, once every set in scope has exactly one decision: a change, or an entry. Raises Uncovered."""
    got = entries(raw, request, docs)
    left = [e["file"] for e in got]
    twice = sorted({f for f in left if left.count(f) > 1} | (set(left) & changed))
    if twice:
        raise Uncovered(f"the reply both changes and leaves, or leaves twice: {'; '.join(twice)}")
    missing = [f for f in scope(docs) if f not in changed and f not in left]
    if missing:
        raise Uncovered(f"the reply neither changes nor says why the request leaves as it is: {'; '.join(missing)}")
    return got


def rows(kept: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Each set left as delivered as the checker reads it, beside the changes."""
    return [
        {"id": ROW_BASE + k, "file": e["file"], "target": "set", "part": "whole", "kind": KIND, "quote": e["quote"],
         "before": "the whole set, as delivered", "after": f"left as delivered, because: {e['why']}"}
        for k, e in enumerate(kept, 1)
    ]  # fmt: skip


def brief(docs: dict[str, Any], came: dict[str, dict[str, str]] | None = None) -> str:
    """What the propose run is told of the sets it must decide: every set in scope, the condition ``decided``
    holds it to (one condition for both: a one-set delivery whose change is to its index is told too). A set
    laid out from another request's delivery (``came``: exhibits.deliveries, ``elsewhere``) is marked so."""
    sets = scope(docs)
    if not sets:
        return ""
    came = came or {}
    other = " (filed for another request on the matter; laid out because the request names its kind of paper)"
    listed = "\n".join(f"- {f}{other if came.get(f, {}).get('elsewhere') else ''}" for f in sets)
    return (
        "\nThis revision holds these delivered sets:\n"
        f"{listed}\n"
        "Decide every one of them. A set you change has its changes. For each set you change nothing in, add to "
        f'changes.json a "{KEY}" list entry {{"file": "<the set\'s file name>", "quote": "<the request\'s own '
        'words that leave this set as it is, copied exactly>", "why": "<one plain sentence>"}. A set the request '
        "asks anything of is changed, never left: a reply that leaves a set without one or the other is refused."
    )


__all__ = ["KEY", "KIND", "SET_UNCHANGED", "STOPS", "Uncovered", "brief", "decided", "rows", "scope"]

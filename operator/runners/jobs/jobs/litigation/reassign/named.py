"""The cases a person named, found among the outgoing person's own cases (2026-12-28).

A case is named the way people name one: its number, or its client's name. A number matches when it is in what was
passed ("2305 (Lopez)"). A name matches a case when every word of it is in the case's title, or in the name of one of
the case's clients. A case to LEAVE that none matches is already met, since only their cases move, and one that several
match leaves them all: the list says which, and it waits for a yes. A case to KEEP TO is exactly one, or the run holds
and says so: a wrong one would move.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable

from ..outcome import LitigationFailed

#: How a spec names cases: the ones to leave, and the only ones to move.
HOW = LEAVE, KEEP_TO = "leave", "keep_to"
#: What the practice system answers for a record that is no longer there.
GONE = (404, 410)


def _words(text: Any) -> set[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c))
    return set(re.findall(r"[^\W_]+", re.sub(r"['’]s\b", "", plain.lower())))


def _by_number(case: str, stubs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    given = re.findall(r"[^\s,;()#]+", case.lower())
    return [s for s in stubs if s["number"].lower() in given]


def _hits(case: str, stubs: list[dict[str, Any]], labels: dict[str, list[set[str]]]) -> list[dict[str, Any]]:
    want = _words(case)
    return _by_number(case, stubs) or [s for s in stubs if want and any(want <= label for label in labels[s["id"]])]


def _add_clients(
    get: Callable[..., Any], stubs: list[dict[str, Any]], labels: dict[str, list[set[str]]], settled: bool
) -> list[str]:
    """Each case's clients' names, onto its label; the numbers of the cases with a client that could not be read. That
    is said on the list when the record is gone, or when every name already fits one case (``settled``); any other
    failure fails the run, because a name that looked like one match might be two."""
    from smokeball_connector.form_letter_facts import contact_name

    known: dict[str, set[str] | None] = {}
    unread = []
    for s in stubs:
        for cid in s["clients"]:
            if cid not in known:
                try:
                    contact = get(f"/contacts/{cid}")
                    known[cid] = _words(contact_name(contact) if isinstance(contact, dict) else "")
                except Exception as exc:
                    if not settled and getattr(exc, "status", None) not in GONE:
                        raise LitigationFailed(
                            f"read_incomplete: a client's name could not be read ({type(exc).__name__}); resumable"
                        ) from exc
                    known[cid] = None
        names = [known[c] for c in s["clients"]]
        labels[s["id"]] += [n for n in names if n is not None]
        if None in names:
            unread.append(s["number"])
    return unread


def resolve(
    get: Callable[..., Any], spec: dict[str, Any], stubs: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, int]], list[dict[str, Any]], list[str]]:
    """({"leave": {case id: which name}, "keep_to": ...}, the names that did not settle, the cases with a client that
    could not be read)."""
    asked = [(how, i, c["case"]) for how in HOW for i, c in enumerate(spec[how])]
    labels = {s["id"]: [_words(s["title"])] for s in stubs}
    unread: list[str] = []
    if not all(_by_number(case, stubs) for _, _, case in asked):
        unread = _add_clients(get, stubs, labels, all(len(_hits(c, stubs, labels)) == 1 for _, _, c in asked))
    found: dict[str, dict[str, int]] = {how: {} for how in HOW}
    unresolved = []
    for how, i, case in asked:
        hits = _hits(case, stubs, labels)
        if len(hits) == 1 or (hits and how == LEAVE):
            for s in hits:
                found[how].setdefault(s["id"], i)
        else:
            unresolved.append({"how": how, "index": i, "numbers": [s["number"] for s in hits]})
    return found, unresolved, unread


__all__ = ["HOW", "KEEP_TO", "LEAVE", "resolve"]

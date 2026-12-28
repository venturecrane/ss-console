"""The cases a person named, found among the outgoing person's own cases (2026-12-28).

A case is named the way people name one: its number, or its client's name. A number matches exactly. A name matches a
case when every word of it is in the case's title, or in the name of one of the case's clients. Exactly one match is
the case; none, or two and more, is not guessed at: the run holds, says which name it was and which cases it could be,
and nothing moves.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from ..outcome import LitigationFailed

#: How a spec names cases: the ones to leave, and the only ones to move.
HOW = ("leave", "keep_to")


def _words(text: Any) -> set[str]:
    return set(re.findall(r"[^\W_]+", re.sub(r"['’]s\b", "", str(text or "").lower())))


def _is_number(case: str, stubs: list[dict[str, Any]]) -> bool:
    return any(s["number"].lower() == case.lower() for s in stubs)


def _labels(get: Callable[..., Any], stubs: list[dict[str, Any]]) -> dict[str, list[set[str]]]:
    """Each case's title and its clients' names, as words. A client that cannot be read fails the run: a name that
    looked like one match might have been two."""
    from smokeball_connector.form_letter_facts import contact_name

    known: dict[str, set[str]] = {}
    out: dict[str, list[set[str]]] = {}
    for s in stubs:
        for cid in s["clients"]:
            if cid not in known:
                try:
                    contact = get(f"/contacts/{cid}")
                except Exception as exc:
                    raise LitigationFailed(
                        f"read_incomplete: a client's name could not be read ({type(exc).__name__}); resumable"
                    ) from exc
                known[cid] = _words(contact_name(contact) if isinstance(contact, dict) else "")
        out[s["id"]] = [_words(s["title"]), *(known[c] for c in s["clients"])]
    return out


def resolve(
    get: Callable[..., Any], spec: dict[str, Any], stubs: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, int]], list[dict[str, Any]]]:
    """({"leave": {case id: which name}, "keep_to": ...}, the names that are not exactly one case)."""
    asked = [(how, i, c["case"]) for how in HOW for i, c in enumerate(spec[how])]
    labels = _labels(get, stubs) if any(not _is_number(case, stubs) for _, _, case in asked) else {}
    found: dict[str, dict[str, int]] = {how: {} for how in HOW}
    unresolved = []
    for how, i, case in asked:
        hits = [s for s in stubs if s["number"].lower() == case.lower()]
        want = _words(case)
        if not hits and want:
            hits = [s for s in stubs if any(want <= label for label in labels[s["id"]])]
        if len(hits) == 1:
            found[how].setdefault(hits[0]["id"], i)
        else:
            unresolved.append({"how": how, "index": i, "numbers": [s["number"] for s in hits]})
    return found, unresolved


__all__ = ["HOW", "resolve"]

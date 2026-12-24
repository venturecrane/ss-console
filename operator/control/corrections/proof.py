"""Whether a kept correction reached the next document, and what about a line looks wrong. Ids only, never words.

A hold: an entry that was in force for the document when the request was taken and was not served to it, or a served
entry nobody answered. A flag never holds and never removes a line: it goes to triage, and a person decides.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from control.corrections import ACTIVE, Scope

MET, BROKEN, DOES_NOT_APPLY, NOT_VERIFIED = "met", "broken", "does_not_apply", "not_verified"
#: Not verified counts as answered: a line there was no money or no readable page to check never holds the work
#: (decisions.md, Checklist items 1 and 7).
ANSWERS = frozenset({MET, BROKEN, DOES_NOT_APPLY, NOT_VERIFIED})

NOT_SERVED, NOT_ANSWERED = "correction_not_served", "correction_not_answered"
NEVER_APPLIES, CONFLICT, MET_YET_REVISED = "line_never_applies", "lines_conflict", "met_yet_revised"


@dataclass(frozen=True)
class Kept:
    """An entry as the User Profile holds it now."""

    entry_id: str
    scope: Scope
    created_at: datetime  # when the profile took it, not when it was stated
    status: str = ACTIVE


@dataclass(frozen=True)
class Answered:
    """What was answered of each line served to one document."""

    answers: Mapping[str, str]  # entry id -> one of ANSWERS
    unable_both: tuple[tuple[str, str], ...] = field(default=())  # pairs answered as unable to both be met


@dataclass(frozen=True)
class Hold:
    code: str
    entry_ids: tuple[str, ...]


@dataclass(frozen=True)
class Flag:
    code: str
    entry_ids: tuple[str, ...]


def reaches(scope: Scope, document: Scope) -> bool:
    """Whether an entry of this scope is for the document (its signer, kind and matter)."""
    pairs = ((scope.person, document.person), (scope.kind, document.kind), (scope.matter, document.matter))
    return all(want is None or want == have for want, have in pairs)


def not_served(kept: Iterable[Kept], document: Scope, taken_at: datetime, served: Iterable[str]) -> tuple[Hold, ...]:
    given = set(served)
    missing = sorted(
        k.entry_id
        for k in kept
        if k.status == ACTIVE and k.created_at < taken_at and k.entry_id not in given and reaches(k.scope, document)
    )
    return (Hold(NOT_SERVED, tuple(missing)),) if missing else ()


def not_answered(served: Iterable[str], answers: Mapping[str, str]) -> tuple[Hold, ...]:
    missing = sorted({s for s in served if answers.get(s) not in ANSWERS})
    return (Hold(NOT_ANSWERED, tuple(missing)),) if missing else ()


def never_applies(documents: Sequence[Answered], n: int) -> tuple[Flag, ...]:
    """Each line answered "does not apply" on the last ``n`` documents it was served to. ``documents`` run oldest
    first; one a line was not served to is outside its scope and is passed over."""
    if n < 1:
        raise ValueError("n is at least 1")
    seen: dict[str, list[str]] = {}
    for document in documents:
        for entry_id, answer in document.answers.items():
            seen.setdefault(entry_id, []).append(answer)
    return tuple(
        Flag(NEVER_APPLIES, (e,))
        for e, got in sorted(seen.items())
        if len(got) >= n and set(got[-n:]) == {DOES_NOT_APPLY}
    )


def conflicts(document: Answered) -> tuple[Flag, ...]:
    """Each pair of served lines answered as unable to both be met, once, whichever way round it was said."""
    pairs = {(min(a, b), max(a, b)) for a, b in document.unable_both if a != b}
    return tuple(Flag(CONFLICT, p) for p in sorted(pairs) if set(p) <= set(document.answers))


def met_yet_revised(delivered: Answered, revised: Iterable[str]) -> tuple[Flag, ...]:
    """Each line answered met on the delivered document that its revision request is about. ``revised`` is the ids
    of the lines the request's points were read as being on."""
    return tuple(Flag(MET_YET_REVISED, (e,)) for e in sorted(set(revised)) if delivered.answers.get(e) == MET)


__all__ = [
    "Answered",
    "Flag",
    "Hold",
    "Kept",
    "conflicts",
    "met_yet_revised",
    "never_applies",
    "not_answered",
    "not_served",
    "reaches",
]

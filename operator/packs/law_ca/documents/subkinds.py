"""The kind of set a document is, and the firm's examples of the same kind: what both format checks compare with.

WHY (2026-12-10, the proof of #4523). The examples folder holds every example of a document kind, one or two
per set type (special interrogatories, requests for admission, requests for production), and the format
checks pooled them: one type's formatting passed in another, the writer copied from another type's example,
and the spacing and underline check took the majority across types, so a firm whose admissions differ from
its interrogatories had either kind held, or the job held before any spend on an even split. strict.py itself
is run per set type.

A document's kind of set is read from its own request labels, as the propounded check reads a made set
(propounded.made): a set or a response to one names its requests' kind. A memo, a brief, an outline or an
index of exhibits names none, and is compared with the examples that name none.
"""

from __future__ import annotations

from collections.abc import Iterable

from packs.law_ca.documents import code_checks, propounded
from packs.law_ca.documents.revise import named
from packs.law_ca.documents.revise import units as revise_units


def of(data: bytes) -> str | None:
    """The kind of set a Word file is: from its request labels as the propounded check reads a made set
    (propounded.made), else from its caption's title, read the way a revision reads it (revise/units.py
    finds the title among the caption's paragraphs; revise/named.set_type_of names its kind). None when
    neither says (a memo, a brief, an outline, an index of exhibits, a file code cannot read).

    WHY the title (2026-12-10, proof 4 of #4523): three of the firm's propounded sets label each request in a
    form the label reading does not know, so they were read as no kind of set and held to nothing; what a
    document is, its title says."""
    paras = code_checks.paragraphs(data)
    found = propounded.made(paras) if paras is not None else None
    if found is not None:
        return found.kind
    try:
        title = revise_units.read(data).caption("title")
    except ValueError:
        return None
    return named.set_type_in(" ".join(str(v) for v in title.parts.values())) if title is not None else None


def grouped(examples: Iterable[bytes]) -> dict[str | None, list[bytes]]:
    """The examples by their kind of set."""
    out: dict[str | None, list[bytes]] = {}
    for data in examples:
        out.setdefault(of(data), []).append(data)
    return out


def group_for(kind: str | None, groups: dict[str | None, list[bytes]]) -> tuple[str, str | None] | None:
    """(the tier, the group) of examples a document of ``kind`` is held to, by the falling order both routes
    take (operator_connector_sdk.library.pick): its own kind of set's, else those that name none, else one
    other kind's; None when the firm has none. The files are one attorney's tier already (the
    workspace lays out no other)."""
    import operator_connector_sdk.library.pick as pick  # pyright: ignore[reportMissingImports] - the jobs venv's

    tier, found = pick.chosen(list(groups), kind, None, lambda k: (k, None))
    return (str(tier), found[0]) if found else None


def same_kind(data: bytes, examples: list[bytes]) -> list[bytes]:
    """The examples of ``data``'s own kind of set, else those that name none (group_for), or every example when
    the firm has neither (the format check's reading before kinds; strict.py's rule leaves such a document to
    it, format_strict)."""
    groups = grouped(examples)
    at = group_for(of(data), groups)
    return groups[at[1]] if at is not None else examples


def asked(ask: str, examples: list[bytes]) -> list[list[bytes]]:
    """The groups of examples a job's documents will be compared with, from the kinds of set its request
    names (revise/named.named_set_types, the words a request uses for each): each named kind's examples, and
    every example together where a named kind has none. A request that names no kind of set (a memo, or
    "respond to the discovery served") may make any: every group."""
    groups = grouped(examples)
    kinds = named.named_set_types(ask)
    if not kinds:
        return list(groups.values())
    out = [groups[k] for k in sorted(kinds) if k in groups]
    return out + [examples] if any(k not in groups for k in kinds) else out

"""Whose examples, base and rules a client workspace's drafting task takes: the matter's attorney's.

WHY (2026-12-10). The firm's Document Library is a firm baseline with a variation for each attorney (the
Captain's design), and the first firm's documents differ by attorney in every kind of set it holds. The
workspace route laid out every example of the kind, every attorney's together, so its drafter and its format
checks read them all as one, and its rules were keyed on whoever sent the request: a paralegal asking about
an attorney's matter got the paralegal's rules, not the attorney's.

THE ATTORNEY (``decide``), as the seat's drafting kind decides it (tasks/drafting/library_pick.py
``matter_attorney_or_stop`` and the SDK's resolver): the matter's responsible attorney, read from the case
system the kind's own way (smokeball_connector.form_letter_facts.responsible_attorney), checked against the
firm's roster (caller.matter_attorney); unless the request names one of the firm's attorneys
(tasks/demand/terms.named_attorney, resolver.choose_signer). Someone the roster does not list as an attorney
holds the task (``attorney_not_rostered``), and a roster that cannot be read fails it for SMD
(``roster_unreadable``), before anything is spent, as on the kind of work. No roster installed: the matter's name,
unchecked. No attorney at all: the firm's own files and rules.

THE FILES (``choose``), by the one rule both routes take (operator_connector_sdk.library.pick): for each kind
of set the library holds, the attorney's own examples of it, else the firm's; the base the same way. What was
chosen, and from which tier, is written beside the examples (``CHOICE``) for the task's record and its brief;
the drafter, the format writer and both format checks read only the files chosen.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from packs.law_ca.documents.chosen import CHOICE

FROM_MATTER, FROM_REQUEST, NOBODY = "matter", "request", "none"


@dataclass(frozen=True)
class Whose:
    """The attorney a task's files and rules are chosen for, or the hold that stops it."""

    key: str | None = None  # the ledger's key for the attorney (caller.attorney_key), None for the firm
    name: str | None = None
    source: str = NOBODY  # FROM_MATTER, FROM_REQUEST or NOBODY
    hold: str | None = None  # attorney_not_rostered, roster_unreadable, or the resolver's refusal
    reason: str = ""

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def of(cls, raw: Any) -> Whose:
        raw = raw if isinstance(raw, dict) else {}
        return cls(
            **{k: raw.get(k) for k in ("key", "name", "hold") if raw.get(k)},
            source=str(raw.get("source") or NOBODY),
            reason=str(raw.get("reason") or ""),
        )


def decide(responsible: str | None, request: str, roster_json: bytes) -> Whose:
    """The attorney, from the matter's responsible attorney's name, the request's words and the seat's roster
    file (b"" when none is installed)."""
    from tasks.demand import terms  # pyright: ignore[reportMissingImports] - the task runner, stdlib only
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports] - the tasks venv's
    from operator_connector_sdk.library.caller import known_attorneys, matter_attorney  # pyright: ignore[reportMissingImports]
    from operator_connector_sdk.library.resolver import choose_signer  # pyright: ignore[reportMissingImports]

    roster = roster_mod.parse(roster_json.decode("utf-8", "replace")) if roster_json.strip() else None
    found = matter_attorney(responsible, responsible or "", roster)
    if found.hold:
        return Whose(hold=found.hold, reason=found.reason)
    named = None
    if roster is not None and roster.status == roster_mod.OK:
        named = terms.named_attorney(request, {p.name: [p.name] for p in roster.attorneys})
    signer, refused = choose_signer(found.attorney, named, known_attorneys(roster, []))
    if refused:
        return Whose(hold="attorney_refused", reason=refused)
    if signer is None:
        return Whose()
    return Whose(signer.key, signer.name, FROM_REQUEST if named else FROM_MATTER)


def by_set(entries: list[dict[str, Any]], whose: Whose) -> list[tuple[str | None, str | None, list[dict[str, Any]]]]:
    """For each kind of set among the library's files (``{"set_type", "attorney", ...}``): the kind, the tier and
    the files a task for it takes, the attorney's own, else the firm's (operator_connector_sdk.library.pick.chosen)."""
    from operator_connector_sdk.library import pick  # pyright: ignore[reportMissingImports] - the tasks venv's

    out: list[tuple[str | None, str | None, list[dict[str, Any]]]] = []
    for set_type in dict.fromkeys(e.get("set_type") for e in entries):
        tier, found = pick.chosen(entries, set_type, whose.key, lambda e: (e.get("set_type"), e.get("attorney")))
        out.append((set_type, tier, found))
    return out


def choose(entries: list[dict[str, Any]], whose: Whose) -> list[tuple[dict[str, Any], str]]:
    """Each library file a task takes, with its tier (:func:`by_set`)."""
    return [(e, str(tier)) for _set_type, tier, found in by_set(entries, whose) for e in found]


def write_choice(folder: Path, whose: Whose, files: dict[str, list[dict[str, Any]]]) -> None:
    """The record beside the examples: the attorney, and each file chosen (its name, kind of set and tier)."""
    record = {"attorney": whose.to_json(), **files}
    (folder / CHOICE).write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")


__all__ = ["CHOICE", "Whose", "by_set", "choose", "decide", "write_choice"]

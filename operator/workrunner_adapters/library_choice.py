"""Whose examples, base and rules a client workspace's drafting job takes: the attorney whose document it is.

WHY (2026-12-10). The firm's Document Library is a firm baseline with a variation for each attorney (the
Captain's design), and the first firm's documents differ by attorney in every kind of set it holds. The
workspace route laid out every example of the kind, every attorney's together, so its drafter and its format
checks read them all as one, and its rules were keyed on whoever sent the request: a paralegal asking about
an attorney's matter got the paralegal's rules, not the attorney's.

THE ATTORNEY (``decide``): whose document it is, so whose examples, base and rules, one person for all of them:

1. an attorney named as the signer: to this call (the lead's ``library --for``), or by the request. From someone who
   is not an attorney, the one attorney the request names (jobs/demand/terms.named_attorney); from an attorney, only
   one the request says signs (:func:`_said_to_sign`), since an attorney writing about a colleague's matter names the
   colleague too;
2. the sender, when the firm's roster lists that email address as an attorney's (2026-12-16: an attorney asked for a
   document on a colleague's matter and signs it, and was given the colleague's examples, who had none);
3. the matter's responsible attorney, read from the case system the drafting lane's own way
   (smokeball_connector.form_letter_facts.responsible_attorney): what a paralegal's request takes;
4. nobody: the firm's own files and rules.

Where the matter's attorney would be taken and the roster does not list them as one, the job is held
(``attorney_not_rostered``), and a roster that cannot be read fails it for SMD (``roster_unreadable``), before
anything is spent, as on the seat's lane. No roster installed: the matter's name, unchecked.

THE FILES (``choose``), by the one rule both routes take (operator_connector_sdk.library.pick): for each kind
of set the library holds, the attorney's own examples of it, else the firm's; the base the same way. What was
chosen, and from which tier, is written beside the examples (``CHOICE``) for the job's record and its brief;
the drafter, the format writer and both format checks read only the files chosen.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from packs.law_ca.documents.chosen import CHOICE

FROM_MATTER, FROM_REQUEST, FROM_SENDER, NOBODY = "matter", "request", "sender", "none"
ROSTER_UNREADABLE = "roster_unreadable"  # operator_connector_sdk.library.caller


@dataclass(frozen=True)
class Whose:
    """The attorney a job's files and rules are chosen for, or the hold that stops it."""

    key: str | None = None  # the ledger's key for the attorney (caller.attorney_key), None for the firm
    name: str | None = None
    source: str = NOBODY  # FROM_REQUEST, FROM_SENDER, FROM_MATTER or NOBODY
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


def _said_to_sign(request: str, names: list[str]) -> str | None:
    """The one of ``names`` (each a full name) the request says signs the document, or None: none, or more than one."""
    text = " ".join(re.sub(r"[^a-z0-9 ]", " ", request.lower()).split())
    found = []
    for name in names:
        n = re.escape(" ".join(re.sub(r"[^a-z0-9 ]", " ", name.lower()).split()))
        if " " in name.strip() and re.search(
            rf"\b(?:signing attorney|requesting attorney|(?<!not )signed by|signature of|signature block (?:of|for)) (?:is )?{n}\b"
            rf"|\b{n} (?:s signature|signs|(?:will|should|must|shall|can|to|is to|is|as)(?: be)?(?: the)? (?:sign|signing|signer))\b"
            rf"|\b(?:in|under) {n} s name\b",
            text,
        ):
            found.append(name)
    return found[0] if len(found) == 1 else None


def decide(responsible: str | None, request: str, roster_json: bytes, sender: str = "", signer: str = "") -> Whose:
    """Whose document it is (the module's order), from the matter's responsible attorney's name, the request's words,
    the seat's roster file (b"" when none is installed), the address the request came from, and the signer the caller
    names."""
    from jobs.demand import terms  # pyright: ignore[reportMissingImports] - the jobs runner, stdlib only
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports] - the jobs venv's
    from operator_connector_sdk.library.caller import known_attorneys, matter_attorney  # pyright: ignore[reportMissingImports]
    from operator_connector_sdk.library.resolver import choose_signer  # pyright: ignore[reportMissingImports]

    roster = roster_mod.parse(roster_json.decode("utf-8", "replace")) if roster_json.strip() else None
    found = matter_attorney(responsible, responsible or "", roster)
    if found.hold == ROSTER_UNREADABLE:
        return Whose(hold=found.hold, reason=found.reason)
    asker, named = None, signer.strip() or None
    if roster is not None and roster.status == roster_mod.OK:
        names, asker = [p.name for p in roster.attorneys], roster.by_email(sender)
        named = named or (
            _said_to_sign(request, names) if asker else terms.named_attorney(request, {n: [n] for n in names})
        )
    if named is not None:
        chosen, refused = choose_signer(None, named, known_attorneys(roster, []))
        if chosen is None:
            return Whose(hold="attorney_refused", reason=refused)
        return Whose(chosen.key, chosen.name, FROM_REQUEST)
    if asker is not None:
        return Whose(asker.key, asker.name, FROM_SENDER)
    if found.hold:
        return Whose(hold=found.hold, reason=found.reason)
    return Whose(found.attorney.key, found.attorney.name, FROM_MATTER) if found.attorney is not None else Whose()


#: Why each was chosen, as the lead and the job's record read it.
WHY = {
    FROM_REQUEST: "named as the signer",
    FROM_SENDER: "the attorney who sent the request",
    FROM_MATTER: "the matter's responsible attorney",
    NOBODY: "no attorney is named, sent it or is on the case",
}


def by_set(entries: list[dict[str, Any]], whose: Whose) -> list[tuple[str | None, str | None, list[dict[str, Any]]]]:
    """For each kind of set among the library's files (``{"set_type", "attorney", ...}``): the kind, the tier and
    the files a job for it takes, the attorney's own, else the firm's (operator_connector_sdk.library.pick.chosen)."""
    from operator_connector_sdk.library import pick  # pyright: ignore[reportMissingImports] - the jobs venv's

    out: list[tuple[str | None, str | None, list[dict[str, Any]]]] = []
    for set_type in dict.fromkeys(e.get("set_type") for e in entries):
        tier, found = pick.chosen(entries, set_type, whose.key, lambda e: (e.get("set_type"), e.get("attorney")))
        out.append((set_type, tier, found))
    return out


def choose(entries: list[dict[str, Any]], whose: Whose) -> list[tuple[dict[str, Any], str]]:
    """Each library file a job takes, with its tier (:func:`by_set`)."""
    return [(e, str(tier)) for _set_type, tier, found in by_set(entries, whose) for e in found]


def write_choice(folder: Path, whose: Whose, files: dict[str, list[dict[str, Any]]]) -> None:
    """The record beside the examples: the attorney, and each file chosen (its name, kind of set and tier)."""
    record = {"attorney": whose.to_json(), **files}
    (folder / CHOICE).write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")


__all__ = ["CHOICE", "WHY", "Whose", "by_set", "choose", "decide", "write_choice"]

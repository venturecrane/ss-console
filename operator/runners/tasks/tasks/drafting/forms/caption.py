"""The caption of a new set of form interrogatories, by code (2026-12-13).

* The attorney block (name, bar number, firm, street, city, state, zip, phone,
  fax, email) is copied from the firm's own stocked FILLED copies whose printed
  attorney name is the task's responsible attorney's (compared with case,
  spacing and full stops ignored), read through each copy's own layout. When
  several such copies differ, the block most of them print is taken; none, or
  a tie, holds as ``form_attorney_block_missing``.
* The county and the case number come from the route, already checked against
  the matter's own papers (``Checked``); a value missing or not checked holds as
  ``form_caption_unverified``, never typed blank or guessed.
* The asking party and the "attorney for" line are our client(s); the answering
  party is the order line's printed name; the short title is composed
  ``<first plaintiff> v. <first defendant>`` (", et al." when the route says
  there are more parties).
* The date and the signature line are never typed: the attorney signs and dates.

Pure code; a hold names roles, never a value.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from .catalog import fillable
from .stocked import Hold, SetRead, Stocked, read

ATTORNEY_ROLES = (
    "attorney_name", "bar_number", "firm_name", "street", "city", "state", "zip", "telephone", "fax", "email",
)  # fmt: skip
MISSING_ATTORNEY = "form_attorney_block_missing"
UNVERIFIED = "form_caption_unverified"
_NAME_NOISE = re.compile(r"[.,]")


@dataclass(frozen=True)
class Checked:
    """A value the route read from the matter's own papers, and whether it checked it there."""

    value: str
    verified: bool


@dataclass(frozen=True)
class CaptionInputs:
    attorney: str  # the responsible attorney's printed name
    county: Checked | None
    case_number: Checked | None
    clients: tuple[str, ...]  # our client(s), as the caption names them
    plaintiff: str  # the short title's first plaintiff
    first_defendant: str  # the short title's first defendant
    et_al: bool  # more parties than those two


#: A parenthesised aside on a name line (a bar number), and the "Esq." designation.
_ASIDE = re.compile(r"\([^)]*\)")
_ESQ = re.compile(r"\besq\b\.?", re.IGNORECASE)


def printed_name(value: str) -> str:
    """The attorney's name as a NAME field prints it: its first non-empty line,
    without a parenthesised aside or "Esq.". A firm can type the whole attorney
    block into the one field (name, firm, address on lines under it), and a
    block never equals a bare name (2026-12-14: copies refused as another
    attorney's)."""
    line = next((ln for ln in str(value or "").splitlines() if ln.strip()), "")
    return " ".join(_ESQ.sub(" ", _ASIDE.sub(" ", line)).split()).strip(" ,")


def same_attorney(field_value: str, attorney: str) -> bool:
    """Whether a copy's NAME field prints ``attorney`` (``printed_name``)."""
    return same_name(printed_name(field_value), attorney)


def same_name(a: str, b: str) -> bool:
    def norm(s: str) -> str:
        return " ".join(_NAME_NOISE.sub(" ", s).split()).casefold()

    return bool(norm(a)) and norm(a) == norm(b)


def attorney_block(stocked: Sequence[Stocked], attorney: str) -> dict[str, str] | Hold:
    """The attorney block the firm's own copies print for ``attorney``."""
    reads: list[SetRead] = [r for r in (read(s) for s in stocked) if r is not None and fillable(r.cat)]
    blocks = [
        tuple((role, r.values.get(role, "")) for role in ATTORNEY_ROLES)
        for r in reads
        if same_attorney(r.values.get("attorney_name", ""), attorney)
    ]
    if not blocks:
        return Hold(MISSING_ATTORNEY, roles=("attorney_name",))
    ranked = Counter(blocks).most_common()
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return Hold(MISSING_ATTORNEY, roles=ATTORNEY_ROLES)
    return dict(ranked[0][0])


def joined(names: Sequence[str]) -> str:
    names = [n.strip() for n in names if n.strip()]
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + ", and " + names[-1]


def caption(
    stocked: Sequence[Stocked], inputs: CaptionInputs, answering_party: str, set_number: str
) -> dict[str, str] | Hold:
    """Every typed caption value of a new set, by role, or the hold."""
    unverified = tuple(
        role
        for role, c in (("county", inputs.county), ("case_number", inputs.case_number))
        if c is None or not c.verified or not c.value.strip()
    )
    if unverified:
        return Hold(UNVERIFIED, roles=unverified)
    missing = tuple(
        role
        for role, v in (
            ("asking_party", joined(inputs.clients)),
            ("answering_party", answering_party),
            ("short_title", inputs.plaintiff),
            ("short_title", inputs.first_defendant),
            ("set_number", set_number),
        )
        if not v.strip()
    )
    if missing:
        return Hold(UNVERIFIED, roles=tuple(dict.fromkeys(missing)))
    block = attorney_block(stocked, inputs.attorney)
    if isinstance(block, Hold):
        return block
    assert inputs.county is not None and inputs.case_number is not None
    title = f"{inputs.plaintiff.strip()} v. {inputs.first_defendant.strip()}" + (", et al." if inputs.et_al else "")
    clients = joined(inputs.clients)
    values = {
        **block,
        "county": inputs.county.value.strip(),
        "case_number": inputs.case_number.value.strip(),
        "attorney_for": clients,
        "asking_party": clients,
        "answering_party": " ".join(answering_party.split()),
        "short_title": title,
        "set_number": set_number,
    }
    return {k: " ".join(v.split()) for k, v in values.items()}


__all__ = [
    "ATTORNEY_ROLES",
    "MISSING_ATTORNEY",
    "UNVERIFIED",
    "CaptionInputs",
    "Checked",
    "attorney_block",
    "caption",
    "joined",
    "same_name",
]

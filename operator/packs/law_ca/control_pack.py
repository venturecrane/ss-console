"""This pack as the control reaches it: every function of control/pack.py ``Pack``, each a call to what is there.

The one module of the pack that calls workrunner_adapters, where some of what it answers with still lives
(tests/test_pack_imports.py allows it here and nowhere else in the pack).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import person
from packs.law_ca.control_rules import rules
from packs.law_ca.discovery import companion as _companion
from packs.law_ca.documents.models import MODELS
from workrunner_adapters import attorney_marks as _am
from workrunner_adapters import exhibit_check as _ec
from workrunner_adapters import result_format, structure_question
from workrunner_adapters import verify_statements as _vs
from workrunner_adapters.exhibit_check import page_texts
from workrunner_adapters.result_cites import Saved
from workrunner_adapters.result_law import Law
from workrunner_adapters.result_sweep import paragraphs
from workrunner_adapters.verify_statements import page_keys as values
from workrunner_adapters.verify_tables import rows as table_rows


def models() -> Mapping[str, str]:
    return MODELS


# -- whose -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Attorneys:
    firm: _am.Firm
    owned: Mapping[_am.Mark, _am.Left]
    numbers: frozenset[str]

    def wrong(self, data: bytes) -> list[tuple[str, str, str]]:
        """Another attorney's number, address, phone or initials. A colleague's name alone may be meant (a copy
        line)."""
        places = _am.places(data)
        said, out = dict(places), []
        for other in self.firm.others:
            what, at = _am._of(self.firm, other, places, dict(self.owned))
            if set(what) - {"name"}:
                theirs = ", ".join(w for w in what if w != "name")
                why = f"This has another attorney's {theirs}. The signer's own go here."
                if not self.firm.who:
                    why = f"This has an attorney's {theirs}, and who signs is not settled. Settle it, and give theirs."
                out.append((str(other["name"]), said[at[0]], why))
        for what, at in _am._nobodys(self.firm, places, dict(self.owned)):
            out.append((what, said[at[0]], f"This {what} came with the example and is not known to be the signer's."))
        return out


def signers(home: Path) -> Attorneys | None:
    roster = _am._json(home / "library" / _am.PEOPLE)
    if not isinstance(roster, list):
        return None
    firm = _am.Firm(roster, _am.signer(home))
    laid = ((path, _am.places(path.read_bytes())) for path in sorted((home / "library").rglob("*.docx")))
    marks = (m for a in roster for m in [*a["marks"], *a["firm"]])
    return Attorneys(
        firm, _am._owned(firm, laid), frozenset(re.sub(r"[^0-9a-z]", "", str(m[1]).casefold()) for m in marks)
    )


def same_person(one: str, other: str) -> bool:
    name = person.name_of(other)
    return name is not None and person.name_match(one, [name]) == "full"


def _others(
    home: Path, entry: Mapping[str, Any], name: str, reply: str, pages: Sequence[str], read: Sequence[str]
) -> Iterator[tuple[int, str]]:
    by_record, wrong = _ec.of_record(dict(entry), name, reply)
    if wrong:
        yield 0, "patient_of_record gives that person's full name and why, and the reply names them in full."
    people = [*_ec.clients(home), *([by_record] if by_record else [])]
    if not people and any(_ec.printed(t, None)["patients"] for t in pages):
        raise LookupError("clients")
    # The pages kept as read are what clears a page of the client's own with another date on it.
    named, born, after = _ec._theirs(list(pages), list(read), people)
    for n in sorted(named):
        yield n, "This page is labelled as another person's. Take it out."
    for n in sorted(born):
        yield n, "This page bears a birth date that is not the client's. Take it out, or keep a reading of whose it is."
    for n in after:
        yield (
            n,
            "This page follows another person's page and names nobody. Take it out, or keep a reading of whose it is.",
        )


def others_pages(
    home: Path, entry: Mapping[str, Any], name: str, reply: str, pages: Sequence[str], read: Sequence[str]
) -> list[tuple[int, str]] | None:
    try:
        return list(_others(home, entry, name, reply, pages, read))
    except LookupError as err:
        if err.args == ("clients",):
            return None
        raise


# -- papers ----------------------------------------------------------------------------------------------------


def exhibit(built: Mapping[str, Any], sha256: str) -> bool:
    return built.get("exhibit") is True and bool(sha256) and built.get("sha256") == sha256


def companion(name: str) -> bool:
    return _companion.is_note(name)


def outline(data: bytes, mark: str) -> str:
    return structure_question.shown(structure_question.items(data, mark))


def _no_fetch(url: str) -> str:
    raise LookupError(url)


def reference(home: Path, url: str) -> str:
    return Law(home, _no_fetch).text(url) or ""


# -- of no trade: each should have a home that imports no pack ------------------------------------------------


def readings(home: Path) -> Callable[[bytes], list[str]]:
    return Saved(home, None).of_bytes


def pdf(data: bytes) -> bytes | None:
    made = result_format.pdf_of(data)
    if made is None:  # it keeps a failure for as long as the process runs
        result_format._PDFS.pop(result_format._sha(data), None)
    return made


lost_rows = result_format.lost_rows


def cited(said: str, claims: Sequence[Mapping[str, Any]]) -> list[tuple[str, int]]:
    return [(at.source, at.page) for at in _vs.claimed(_statement(said), claims)]


def misstated(said: str, everywhere: str, seed: float) -> list[str]:
    return _vs.plants(_statement(said), everywhere, seed)


def _statement(said: str) -> _vs.Statement:
    return _vs.Statement("", "body", 0, 1, said, "", True)


__all__ = [
    "cited",
    "companion",
    "exhibit",
    "lost_rows",
    "misstated",
    "models",
    "others_pages",
    "outline",
    "page_texts",
    "paragraphs",
    "pdf",
    "readings",
    "reference",
    "rules",
    "same_person",
    "signers",
    "table_rows",
    "values",
]

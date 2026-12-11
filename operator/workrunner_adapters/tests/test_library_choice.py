"""Whose examples, base and rules a workspace drafting job takes: the matter's attorney's (library_choice.py).

The Captain's design (2026-12-10): the Document Library is a firm baseline with a variation for each attorney,
and the first firm's documents differ by attorney in every kind of set. A paralegal asking about an attorney's
matter gets that attorney's examples and rules. Every name, file and rule here is invented.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import chosen, format_strict, job, reference
from packs.law_ca.tests.test_format_every_kind import _memo_ctx, _memo_job
from packs.law_ca.tests.test_format_kinds import _typed
from workrunner_adapters import library_choice as lc
from workrunner_adapters.seat_calls import RealSeat

ROSTER = json.dumps(
    {
        "schema_version": 1,
        "attorneys": [
            {"name": "Lee Park", "emails": ["lee@firm.example"]},
            {"name": "Ann Roe", "emails": ["ann@firm.example"]},
        ],
    }
).encode()
#: A paralegal's request about Lee Park's matter: it names no attorney.
PARALEGAL_ASK = "Please draft special interrogatories to the defendant on this one. Thanks, Pat"


# -- (1) the attorney: the matter's, or one the request names, checked against the roster ----------------------


def test_a_paralegals_request_takes_the_matters_attorney() -> None:
    assert lc.decide("Lee Park", PARALEGAL_ASK, ROSTER) == lc.Whose("lee park", "Lee Park", lc.FROM_MATTER)


def test_a_request_that_names_another_of_the_firms_attorneys_takes_that_attorney() -> None:
    ask = "Attorney: Ann Roe. Please draft special interrogatories."
    assert lc.decide("Lee Park", ask, ROSTER) == lc.Whose("ann roe", "Ann Roe", lc.FROM_REQUEST)


def test_an_attorney_the_roster_does_not_list_or_an_unreadable_roster_holds_the_job() -> None:
    assert lc.decide("Pat Para", PARALEGAL_ASK, ROSTER).hold == "attorney_not_rostered"
    assert lc.decide("Lee Park", PARALEGAL_ASK, b"{not json").hold == "roster_unreadable"


def test_no_roster_takes_the_matters_attorney_unchecked_and_no_attorney_takes_the_firms() -> None:
    assert lc.decide("Lee Park", PARALEGAL_ASK, b"") == lc.Whose("lee park", "Lee Park", lc.FROM_MATTER)
    assert lc.decide(None, PARALEGAL_ASK, ROSTER) == lc.Whose()


# -- (2) the files: each kind of set's own for the attorney, else the firm's -----------------------------------

UNDER, BOLD = '<w:rPr><w:u w:val="single"/></w:rPr>', "<w:rPr><w:b/></w:rPr>"
LEE_SROG = _typed("SPECIAL INTERROGATORY", 3, rpr=UNDER)  # Lee's headings underlined
FIRM_SROG = _typed("SPECIAL INTERROGATORY", 3, rpr=BOLD)  # the firm's bold
FIRM_RFA = _typed("REQUEST FOR ADMISSION", 3, rpr=BOLD)


def _entry(data: bytes, set_type: str | None, attorney: str | None) -> dict[str, Any]:
    return {"data": base64.b64encode(data).decode(), "set_type": set_type, "attorney": attorney}


ENTRIES = [
    _entry(FIRM_SROG, "special_interrogatories", None),
    _entry(LEE_SROG, "special_interrogatories", "lee park"),
    _entry(FIRM_RFA, "requests_for_admission", None),
]


def _files(whose: lc.Whose) -> list[tuple[bytes, str]]:
    return [(base64.b64decode(e["data"]), tier) for e, tier in lc.choose(ENTRIES, whose)]


def test_each_attorneys_draft_is_held_to_that_attorneys_own_examples() -> None:
    lee = _files(lc.Whose("lee park", "Lee Park", lc.FROM_MATTER))
    assert lee == [(LEE_SROG, "attorney"), (FIRM_RFA, "firm")]
    lee_draft = _typed("SPECIAL INTERROGATORY", 5, rpr=UNDER)
    lib = reference.References([d for d, _t in lee], held=True).of(lee_draft).lib
    assert lib is not None and format_strict.offenders(lee_draft, lib.ref)[0] == {}
    refs = reference.References([d for d, _t in lee], held=True)
    assert reference.findings([{"name": "S.docx"}], lambda _d: lee_draft, refs) == []


def test_an_attorney_with_none_of_their_own_takes_the_firm_baseline() -> None:
    ann = _files(lc.Whose("ann roe", "Ann Roe", lc.FROM_MATTER))
    assert ann == [(FIRM_SROG, "firm"), (FIRM_RFA, "firm")]
    lee_like = _typed("SPECIAL INTERROGATORY", 5, rpr=UNDER)  # Lee's look on Ann's matter: not the firm's
    lib = reference.References([d for d, _t in ann], held=True).of(lee_like).lib
    assert lib is not None and format_strict.offenders(lee_like, lib.ref)[0]


class _Seat(RealSeat):
    """RealSeat with the seat's answers read from memory, never over ssh."""

    def __init__(self, library: dict[str, Any], files: dict[str, bytes]) -> None:
        self.library, self.files = library, files

    def _root(self, argv: list[str], stdin: bytes = b"") -> Any:
        payload = ("@@SEAT@@" + json.dumps(self.library)).encode()
        return type("Done", (), {"stdout": payload, "returncode": 0})()

    def _read_file(self, path: str) -> bytes | None:
        return next((v for k, v in self.files.items() if path.endswith(k)), None)


def test_the_library_lays_out_only_the_attorneys_files_and_records_their_tier(tmp_path: Path) -> None:
    seat = _Seat({"ok": True, "base": [_entry(b"PK base", None, None)], "examples": ENTRIES}, {})
    (tmp_path / "b").mkdir()
    (tmp_path / "e").mkdir()
    whose = lc.Whose("lee park", "Lee Park", lc.FROM_MATTER).to_json()
    got = seat.op_library("discovery_set", str(tmp_path / "b"), str(tmp_path / "e"), whose)
    assert got == {"ok": True, "base": 1, "examples": 2}
    record = chosen.read(tmp_path / "e")
    assert [(f["set_type"], f["tier"]) for f in record["examples"]] == [
        ("special_interrogatories", "attorney"),
        ("requests_for_admission", "firm"),
    ]
    assert sorted(p.name for p in (tmp_path / "e").glob("*.docx")) == sorted(f["name"] for f in record["examples"])


# -- (3) the rules: the attorney's, never the requester's ------------------------------------------------------

WORDING = json.dumps(
    {
        "rules": [
            {
                "rule_id": "w1",
                "text": "Lee's own rule.",
                "wording": ["x"],
                "doc_kinds": ["discovery_set"],
                "attorney": "Lee Park",
            },
            {
                "rule_id": "w2",
                "text": "Ann's own rule.",
                "wording": ["x"],
                "doc_kinds": ["discovery_set"],
                "attorney": "Ann Roe",
            },
            {"rule_id": "w3", "text": "The firm's rule.", "wording": ["x"], "doc_kinds": ["discovery_set"]},
        ]
    }
).encode()


@pytest.mark.parametrize("requester", ["pat@firm.example", "ann@firm.example"])
def test_a_request_about_lees_matter_gets_lees_rules_whoever_sent_it(tmp_path: Path, requester: str) -> None:
    seat = _Seat({}, {"wording.json": WORDING, "layout.json": b"", "attorneys.json": ROSTER})
    whose = lc.Whose("lee park", "Lee Park", lc.FROM_MATTER).to_json()
    seat.op_rules("discovery_set", str(tmp_path / "rules.txt"), requester=requester, whose=whose)
    text = (tmp_path / "rules.txt").read_text()
    assert "Lee's own rule." in text and "The firm's rule." in text and "Ann's own rule." not in text


# -- (4) the brief names the attorney, and the job keeps the choice ----------------------------------------------


def test_the_brief_names_the_attorney_and_the_draft_step_keeps_the_choice(tmp_path: Path) -> None:
    from packs.law_ca.tests.test_format_every_kind import MEMO_KEPT

    ctx = _memo_ctx(tmp_path, MEMO_KEPT, MEMO_KEPT)
    record = {"attorney": lc.Whose("lee park", "Lee Park", lc.FROM_MATTER).to_json(), "examples": [], "base": []}
    (tmp_path / "examples" / chosen.CHOICE).write_text(json.dumps(record))
    j = _memo_job()
    drafted = j.run_step("draft", ctx)
    assert isinstance(drafted, job.Done) and drafted.result["examples_choice"] == record
    assert "Lee Park, the matter's responsible attorney" in ctx.brief_of["draft"]

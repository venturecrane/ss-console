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


LEE, ANN = "lee@firm.example", "ann@firm.example"


def test_an_attorney_who_writes_about_a_colleagues_matter_is_the_one_chosen() -> None:
    """FALSIFIER: take the matter's attorney and the sender, who signs, is given a colleague's examples and rules."""
    mine = lc.Whose("ann roe", "Ann Roe", lc.FROM_SENDER)
    assert lc.decide("Lee Park", "Please draft the responses.", ROSTER, " Ann@Firm.example ") == mine
    # Naming the colleague is not naming a signer, with or without the sender's own signature.
    for ask in ("Please draft the responses on Lee Park's matter.", "It is Lee Park's case.\n\nAnn Roe\nAttorney"):
        assert lc.decide("Lee Park", ask, ROSTER, ANN) == mine
    assert lc.decide(None, "Please draft it.", ROSTER, ANN) == mine  # no attorney on the case
    assert lc.decide("Pat Para", "Please draft it.", ROSTER, ANN) == mine  # nor one the roster lists: not whose it is


@pytest.mark.parametrize(
    "ask",
    [
        "Lee Park will sign this one. Thanks, Ann Roe",
        "Please prepare it for Lee Park's signature.\n\nAnn Roe",
        "Signing attorney: Lee Park",
        "To be signed by Lee Park, please.",
        "Lee Park is the signer.",
    ],
)
def test_a_signer_the_request_names_comes_before_the_attorney_who_sent_it(ask: str) -> None:
    assert lc.decide("Ann Roe", ask, ROSTER, ANN) == lc.Whose("lee park", "Lee Park", lc.FROM_REQUEST)


def test_two_said_to_sign_or_one_said_not_to_leaves_it_with_the_sender() -> None:
    for ask in ("Lee Park will sign or Ann Roe will sign.", "Not signed by Lee Park.", "Lee Park will not sign it."):
        assert lc.decide("Lee Park", ask, ROSTER, ANN).source == lc.FROM_SENDER


def test_a_paralegal_or_a_sender_the_roster_does_not_list_takes_the_matters_attorney() -> None:
    for sender in ("pat@firm.example", "someone@elsewhere.example", ""):
        got = lc.decide("Lee Park", PARALEGAL_ASK, ROSTER, sender)
        assert got == lc.Whose("lee park", "Lee Park", lc.FROM_MATTER)
    # A name typed in the address line is never the match: only the address the roster records.
    assert lc.decide("Lee Park", PARALEGAL_ASK, ROSTER, "Ann Roe").source == lc.FROM_MATTER
    assert lc.decide("Pat Para", PARALEGAL_ASK, ROSTER, "pat@firm.example").hold == "attorney_not_rostered"


def test_no_roster_takes_the_matters_attorney_whoever_sent_it() -> None:
    assert lc.decide("Lee Park", "Ann Roe will sign.", b"", ANN) == lc.Whose("lee park", "Lee Park", lc.FROM_MATTER)
    assert lc.decide("Lee Park", "x", b"{not json", ANN).hold == "roster_unreadable"


def test_a_signer_named_to_the_call_is_taken_when_the_roster_lists_them() -> None:
    assert lc.decide("Lee Park", "x", ROSTER, LEE, "ann roe") == lc.Whose("ann roe", "Ann Roe", lc.FROM_REQUEST)
    assert lc.decide("Lee Park", "x", ROSTER, LEE, "Nobody Here").hold == "attorney_refused"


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

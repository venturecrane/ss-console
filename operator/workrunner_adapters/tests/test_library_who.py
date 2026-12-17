"""Who the lead's examples and rules are chosen for (library_who.py): code picks from facts and tells the lead who else
is named; who signs is the lead's. And the drafting recipe's own choice, unchanged. Every name is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import library_who, seat_job
from workrunner_adapters.seat_calls import RealSeat

NAMES = ("Lee Park", "Ann Roe", "Sam Vale")
ROSTER = json.dumps(
    {"schema_version": 1, "attorneys": [{"name": n, "emails": [f"{n.split()[0].lower()}@firm.example"]} for n in NAMES]}
).encode()
ANN, PAT = "ann@firm.example", "pat@firm.example"


def _got(request: str, sender: str = ANN, signer: str = "", thread: str = "", responsible: str | None = "Lee Park",
         roster: bytes = ROSTER) -> tuple[str | None, str, list[str]]:  # fmt: skip
    got = library_who.decide(responsible, request, roster, sender, signer, thread)
    return got["whose"]["name"], got["whose"]["hold"] or got["whose"]["source"], got["also"]


@pytest.mark.parametrize(
    "words",
    [
        "Have Lee Park sign it.", "Signer: Lee Park", "Lee Park will sign this one.", "Lee Park to sign",
        "Please get this ready for Park to sign.", "This goes out under Lee Park.", "Ms. Park is signing.",
        "Put Lee Park on the signature block.", "LEE PARK signs.", "Signature: Lee  Park, Esq.",
        "Use the memo signed by Lee Park as the model.", "Replace Lee Park's signature block with mine.",
        "It is Lee Park's matter.", "Not for Lee Park's signature.",
    ],
)  # fmt: skip
def test_however_a_colleague_is_mentioned_the_sender_stays_chosen_and_the_lead_is_told(words: str) -> None:
    """FALSIFIER: read who signs from the phrasing, and "signed by Lee Park as the model" changes the signer."""
    assert _got(f"{words}\n\nThanks,\nAnn Roe") == ("Ann Roe", "sender", ["Lee Park"])
    lines = library_who.said(library_who.decide("Lee Park", words, ROSTER, ANN), False)
    assert lines == [
        "CHOSEN FOR Ann Roe: the attorney who sent the request",
        'ALSO NAMED: Lee Park. If one of them signs this document, ask again with --for "Lee Park".',
    ]


def test_an_attorney_named_only_in_a_quoted_or_earlier_email_is_told_to_the_lead_too() -> None:
    quoted = "Please do it.\n\nOn Monday Sam Vale wrote:\n> I can sign these."
    assert _got(quoted) == ("Ann Roe", "sender", ["Sam Vale"])
    assert _got("Please do it.", thread="From: sam@firm.example\n\nVale here.") == ("Ann Roe", "sender", ["Sam Vale"])


def test_the_senders_own_signature_an_address_or_a_word_like_a_surname_is_nobody_else() -> None:
    assert _got("Please do it.\n\nAnn Roe\nann@firm.example")[2] == []
    assert _got("Copy lee.park@firm.example and meet in the park, by the vale.")[2] == []


@pytest.mark.parametrize(
    ("words", "chosen"),
    [
        ("Please do it.", ("Lee Park", "matter", [])),
        ("Please do it for Ann Roe.", ("Ann Roe", "request", [])),
        ("Please do it for Ann Roe or Sam Vale.", ("Lee Park", "matter", ["Ann Roe", "Sam Vale"])),
    ],
)
def test_a_paralegal_takes_the_one_attorney_named_else_the_matters(words: str, chosen: tuple[Any, ...]) -> None:
    for sender in (PAT, "someone@elsewhere.example", ""):
        assert _got(words, sender) == chosen


@pytest.mark.parametrize("asked", ["Lee Park", "lee park", "Ms. Park", "Lee Park, Esq.", "Park", "Mr. Lee  Park Jr."])
def test_the_leads_name_is_taken_in_the_forms_people_write_it(asked: str) -> None:
    assert _got("x", signer=asked)[:2] == ("Lee Park", "lead")


def test_a_name_that_fits_none_or_two_lists_them_and_an_unreadable_roster_is_no_guess() -> None:
    two = ROSTER.replace(b"Ann Roe", b"Kim Park")
    for asked, roster in (("Nobody Here", ROSTER), ("Lee", ROSTER), ("Park", two)):
        got = library_who.decide("Lee Park", "x", roster, ANN, asked)
        assert got["whose"]["hold"] == library_who.NOT_ONE and len(got["roster"]) == 3 and not got["whose"]["key"]
    assert _got("x", signer="Lee Park", roster=b"{not json")[1] == "roster_unreadable"


def test_with_no_roster_the_leads_name_is_taken_and_else_the_matters() -> None:
    assert _got("x", signer="Ms. Park", roster=b"")[:2] == ("Lee Park", "lead")  # the matter's attorney's full name
    assert _got("x", signer="Ann Roe, Esq.", roster=b"")[:2] == ("Ann Roe", "lead")
    assert _got("Ann Roe will sign.", roster=b"") == ("Lee Park", "matter", [])


def test_a_matters_attorney_off_the_roster_holds_only_where_he_is_the_one_taken() -> None:
    assert _got("x", PAT, responsible="Pat Para")[1] == "attorney_not_rostered"
    assert _got("x", ANN, responsible="Pat Para")[:2] == ("Ann Roe", "sender")
    assert _got("x", PAT, responsible=None)[:2] == (None, "none")


# -- the drafting recipe: exactly main's choice -----------------------------------------------------------------


class _Recipe(RealSeat):
    """The live choice over a seat read from memory, each op recorded."""

    def __init__(self, responsible: str | None) -> None:
        self.responsible, self.asked = responsible, {}

    def _connector(self, script: str, *args: str, **_k: Any) -> dict[str, Any]:
        return {"ok": True, "responsible_attorney": self.responsible}

    def _read_file(self, path: str) -> bytes | None:
        return ROSTER if path.endswith("attorneys.json") else None

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked[op] = args
        return self.op_matter_attorney(**args) if op == "matter_attorney" else {"ok": True}


@pytest.mark.parametrize(
    ("responsible", "words", "chosen"),
    [
        ("Lee Park", "Please do it.", ("Lee Park", "matter")),  # an attorney wrote: main takes the matter's
        ("Lee Park", "Please do it.\n\nAnn Roe", ("Ann Roe", "request")),
        ("Lee Park", "For Sam Vale. Ann Roe", ("Lee Park", "matter")),
        ("Lee Park", "Signing attorney: Sam Vale\n\nAnn Roe", ("Sam Vale", "request")),
        (None, "Please do it.", (None, "none")),
    ],
)
def test_the_recipe_chooses_as_main_does_whoever_sent_the_request(
    tmp_path: Path, responsible: str | None, words: str, chosen: tuple[str | None, str]
) -> None:
    """FALSIFIER: give the recipe the sender, or the lead's layout, and a job main drafts well loses its examples."""
    seat = _Recipe(responsible)
    job = {"job_id": "J-1", "matter_id": "m-1", "document_class": "discovery_response", "request_text": words,
           "requester": ANN, "message_ref": "r"}  # fmt: skip
    seat_job.lay_out(seat, job, tmp_path / "inputs")
    assert seat.asked["matter_attorney"] == {"matter_id": "m-1", "request": words} and "lead_attorney" not in seat.asked
    whose = json.loads((tmp_path / "inputs" / seat_job.WHOSE).read_text())
    assert (whose["name"], whose["source"]) == chosen
    for op in ("library", "voice", "rules"):  # files, forms, voice and rules for that same person
        assert seat.asked[op]["whose"] == whose
    assert set(seat.asked["library"]) == {"kind", "base_dir", "examples_dir", "whose", "forms_dir"}
    assert "every" not in seat.asked["rules"]


FOUR = json.dumps(
    {"schema_version": 1, "attorneys": [{"name": n, "emails": [f"a{i}@firm.example"]}
     for i, n in enumerate(("Ann Roe", "Will Park", "Grant Vale", "Mark Lund"))]}
).encode()  # fmt: skip


@pytest.mark.parametrize(
    "words",
    ["Have Will sign it.", "Will can sign it.", "Signer: Will", "Hi Will,\nplease look", "Will's signature goes on it.",
     "This one is for Will, please.", "> Will signed the last one."],
)  # fmt: skip
def test_a_first_name_that_fits_one_attorney_is_told_to_the_lead(words: str) -> None:
    """FALSIFIER: read full names and surnames alone and "Have Will sign it" passes with nothing said."""
    assert _got(f"{words}\n\nAnn", "a0@firm.example", roster=FOUR) == ("Ann Roe", "sender", ["Will Park"])


@pytest.mark.parametrize(
    "words",
    ["Will you do this today?", "Please do it. Will you copy me?", "will it be ready? mark it and grant the extension",
     "Mark the exhibits.", "Grant them the week.", "See the Grant Deed.", "Will Johnson called.", "The Final Will is attached.",
     "Please do it. Will\nyou copy me?", "will@firm.example", "Ann"],
)  # fmt: skip
def test_a_word_that_is_also_a_first_name_is_not(words: str) -> None:
    """FALSIFIER: match the word wherever it is capitalised and every question that starts with it names somebody."""
    assert _got(f"{words}\n\nThanks,\nAnn", "a0@firm.example", roster=FOUR)[2] == []


def test_a_first_name_two_attorneys_have_names_neither() -> None:
    shared = FOUR.replace(b"Mark Lund", b"Will Lund")
    assert _got("Have Will sign it.", "a0@firm.example", roster=shared)[2] == []
    surname = FOUR.replace(b"Mark Lund", b"Sam Will")
    assert _got("Have Will sign it.", "a0@firm.example", roster=surname)[2] == ["Sam Will"]  # by the surname

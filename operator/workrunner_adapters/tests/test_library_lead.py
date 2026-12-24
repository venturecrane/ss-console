"""The firm's Document Library as ``row_tools library`` lays it out for the lead: each file once, what the signer and the
firm have none of named, and the other attorneys' examples of it apart (library_lead.py). Every name and file is
invented; no seat is reached."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from establish_intake.library_accept import EXAMPLE_KINDS, EXAMPLE_SET_TYPES
from workrunner_adapters import library_choice as lc
from workrunner_adapters import firm_rules, result_format, row_tools
from workrunner_adapters.seat_calls import RealSeat
from workrunner_adapters.tests import voice_fake

ROW = "01HRRRRRRRRRRRRRRRRRRRRRRR"
ANN = {"key": "ann roe", "name": "Ann Roe", "source": "matter"}
LEE = {"key": "lee park", "name": "Lee Park", "source": "matter"}
ROSTER = json.dumps(
    {
        "schema_version": 1,
        "attorneys": [
            {"name": "Lee Park", "emails": ["lee@firm.example"]},
            {"name": "Ann Roe", "emails": ["ann@firm.example"]},
        ],
    }
).encode()
FROG, RFA = "form_interrogatories", "requests_for_admission"
RFP, SROG = "requests_for_production", "special_interrogatories"


def _e(data: bytes, set_type: str | None, attorney: str | None) -> dict[str, Any]:
    return {"data": base64.b64encode(b"PK " + data).decode(), "set_type": set_type, "attorney": attorney}


class _Seat(RealSeat):
    """RealSeat's own library call, the seat's answer read from memory."""

    def __init__(self, whose: dict[str, Any], examples: list[dict[str, Any]], base: list[dict[str, Any]] | None = None,
                 kind: str = "discovery_response") -> None:  # fmt: skip
        self.whose, self.held, self.kind = whose, {"examples": examples, "base": base or []}, kind

    def _root(self, argv: list[str], stdin: bytes = b"") -> Any:
        mine = self.held if argv[-1] == self.kind else {"examples": [], "base": []}
        payload = {"ok": True, **mine, "kinds": [self.kind] if any(self.held.values()) else ["other_invented"]}
        return type("Done", (), {"stdout": ("@@SEAT@@" + json.dumps(payload)).encode(), "returncode": 0})()

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "handover_row":
            row = {"id": ROW, "matter_id": "m-1", "claimed_at": "2026-12-15T10:00:00Z", "document_class": self.kind}
            return {"ok": True, "row": row}
        if op == "lead_attorney":
            return {"ok": True, "whose": self.whose}
        if op == "rules":
            self.ruled = args["whose"]
            return {"ok": True}
        if op == "voice":
            return voice_fake.answer(args)
        return self.op_library(**args)


class _Firm(_Seat):
    """The same, with the choice made by the live code from the firm's roster, the matter's attorney and the request."""

    def __init__(
        self, responsible: str | None, examples: list[dict[str, Any]], kind: str = "discovery_response"
    ) -> None:
        super().__init__({}, examples, kind=kind)
        self.responsible = responsible

    def _connector(self, script: str, *args: str, **_k: Any) -> dict[str, Any]:
        return {"ok": True, "responsible_attorney": self.responsible}

    def _read_file(self, path: str) -> bytes | None:
        return ROSTER if path.endswith("attorneys.json") else None

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return self.op_lead_attorney(**args) if op == "lead_attorney" else super().__call__(op, args)


def _asks(tmp: Path, sender: str, words: str) -> None:
    folder = tmp / "workrunner" / ROW / "inputs" / "request"
    folder.mkdir(parents=True, exist_ok=True)
    said = f"From: {sender}\nReceived: 2026-12-15T09:00:00Z\nSubject: invented\n\n{words}\n"
    (folder / "request.txt").write_text(said)


def _run(
    tmp: Path, seat: _Seat, capsys: Any, signer: str = ""
) -> tuple[str, list[str], Path, dict[str, bytes], dict[str, bytes]]:
    """(the ending, the lines, the kind's folder, what examples/ holds, what others/ holds)."""
    home = tmp / "workrunner" / ROW
    home.mkdir(parents=True, exist_ok=True)
    (tmp / "inbox").mkdir(exist_ok=True)
    (tmp / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")
    capsys.readouterr()
    end = row_tools.run("library", seat, home, ROW, [], signer=signer)
    folder = home / "library" / seat.kind
    held = [{p.name: p.read_bytes() for p in (folder / sub).glob("*.docx")} for sub in ("examples", "others")]
    return end, capsys.readouterr().out.splitlines(), folder, held[0], held[1]


def _voice(folder: Path) -> list[str]:
    """The lines the lead is shown of the voice laid out beside the kind's examples (handed.told)."""
    return [f"VOICE {folder / 'examples' / 'voice.txt'}: write in it, and check the draft against it",
            *voice_fake.SAID.splitlines()]  # fmt: skip


def _choice(folder: Path) -> list[tuple[str, str, str]]:
    record = json.loads((folder / "examples" / lc.CHOICE).read_text())
    return [(f["name"], f["set_type"], f["tier"]) for f in record["examples"]]


#: The measured shape (2026-12-16): one form-interrogatories example, the firm's and one attorney's the same bytes, and
#: the three other kinds of set by two attorneys each.
SHAPE = [
    _e(b"frog", FROG, None), _e(b"frog", FROG, "lee park"),
    *(_e(f"{who} {t}".encode(), t, who) for t in (RFA, RFP, SROG) for who in ("lee park", "kit moss")),
]  # fmt: skip


def test_a_signer_with_no_example_gets_the_firms_once_and_every_other_attorneys_of_each_kind_he_lacks(
    tmp_path: Path, capsys
) -> None:
    """FALSIFIER: lay out pick.py's last tier for each kind of set and the one firm file comes four times, with
    nothing to say that another attorney has the right kind."""
    end, out, folder, examples, others = _run(tmp_path, _Seat(ANN, SHAPE), capsys)
    (name,) = examples
    assert examples[name] == b"PK frog" and end == "7"  # the one example and six others
    assert _choice(folder) == [
        (name, FROG, "firm"), (name, RFA, "other_set_type"), (name, RFP, "other_set_type"), (name, SROG, "other_set_type")
    ]  # fmt: skip
    assert sorted(others.values()) == sorted(
        f"PK {w} {t}".encode() for t in (RFA, RFP, SROG) for w in ("lee park", "kit moss")
    )
    assert [x for x in out if x.startswith("NO ")] == [
        "NO EXAMPLE of requests for admission by Ann Roe or the firm",
        "NO EXAMPLE of requests for production by Ann Roe or the firm",
        "NO EXAMPLE of special interrogatories by Ann Roe or the firm",
    ]
    told = [x for x in out if x.startswith("OTHER ATTORNEY'S EXAMPLE ")]
    assert len(told) == 6
    assert told[0] == (
        f"OTHER ATTORNEY'S EXAMPLE {folder}/others/example - requests for admission - lee park - 1.docx: requests for"
        " admission, by Lee Park; for content and structure only: format and voice follow Ann Roe's own or the firm's"
    )
    for line in told:  # each names a file that is there
        assert Path(line.split("EXAMPLE ", 1)[1].split(".docx", 1)[0] + ".docx").is_file()


def test_the_drafting_jobs_own_layout_is_as_it_was(tmp_path: Path) -> None:
    """FALSIFIER: change op_library for every caller and a seat job's inputs move under it."""
    for d in ("b", "e"):
        (tmp_path / d).mkdir()
    got = _Seat(ANN, SHAPE).op_library("discovery_response", str(tmp_path / "b"), str(tmp_path / "e"), ANN)
    assert got == {"ok": True, "base": 1, "examples": 4}
    assert len(list((tmp_path / "e").glob("*.docx"))) == 4


def test_the_same_bytes_under_two_attorneys_are_laid_out_once_and_name_both(tmp_path: Path, capsys) -> None:
    entries = [_e(b"one", RFA, "lee park"), _e(b"one", RFA, "kit moss"), _e(b"own", FROG, "ann roe")]
    _end, out, _folder, examples, others = _run(tmp_path, _Seat(ANN, entries), capsys)
    assert list(examples.values()) == [b"PK own"] and list(others.values()) == [b"PK one"]
    (line,) = [x for x in out if x.startswith("OTHER ATTORNEY'S")]
    assert "by Lee Park and Kit Moss;" in line


def test_the_signers_own_copy_of_the_firms_bytes_is_laid_out_as_the_signers(tmp_path: Path, capsys) -> None:
    """The firm's example stands in for a kind nobody near has, and the signer holds the same bytes as his own."""
    entries = [_e(b"x", RFA, "kit moss"), _e(b"same", FROG, None), _e(b"same", FROG, "lee park")]
    _end, _out, folder, examples, _others = _run(tmp_path, _Seat(LEE, entries), capsys)
    assert list(examples) == ["example - form interrogatories - lee park - 1.docx"]
    assert {(s, t) for _n, s, t in _choice(folder)} == {(RFA, "other_set_type"), (FROG, "attorney")}


def test_no_attorney_on_the_case_lays_out_every_file_once(tmp_path: Path, capsys) -> None:
    end, out, folder, examples, others = _run(tmp_path, _Seat({"key": None, "source": "none"}, SHAPE), capsys)
    assert len(examples) == 7 and others == {} and end == "7"
    assert len(_choice(folder)) == 8  # both who hold the one file
    assert not [x for x in out if x.startswith(("NO ", "OTHER"))]


#: Every kind the library takes an example of that names no kind of set, by the library writer's own list.
UNTYPED = [k for k in EXAMPLE_KINDS if k not in EXAMPLE_SET_TYPES]


@pytest.mark.parametrize("kind", UNTYPED)
def test_a_kind_with_no_set_types_held_only_by_another_attorney_is_shown_the_same_way(
    tmp_path: Path, capsys, kind: str
) -> None:
    """FALSIFIER: lay another attorney's document in examples/ as before and the format check holds the signer's to
    it; leave it out and the lead says the library has none."""
    seat = _Seat(ANN, [_e(b"memo", None, "lee park")], kind=kind)
    end, out, _folder, examples, others = _run(tmp_path, seat, capsys)
    words = kind.replace(".", " ").replace("_", " ")
    assert (end, examples, list(others.values())) == ("1", {}, [b"PK memo"])
    assert f"NO EXAMPLE of {words} by Ann Roe or the firm" in out
    assert len([x for x in out if x.startswith("OTHER ATTORNEY'S EXAMPLE ") and f": {words}, by Lee Park;" in x]) == 1
    assert not [x for x in out if x.startswith(("NO FINISHED EXAMPLE", "THE LIBRARY HOLDS"))]


def test_a_form_only_another_attorney_has_is_shown_too(tmp_path: Path, capsys) -> None:
    """FALSIFIER: look at examples alone and a kind held only as another attorney's form reads as not read at all."""
    seat = _Seat(ANN, [], base=[_e(b"form", None, "lee park")], kind="memo")
    end, out, _folder, examples, others = _run(tmp_path, seat, capsys)
    assert (end, examples, list(others.values())) == ("1", {}, [b"PK form"])
    assert "NO FORM of memo by Ann Roe or the firm" in out and "NO FINISHED EXAMPLE under memo" in out


def test_no_example_by_anyone_is_said_as_before(tmp_path: Path, capsys) -> None:
    end, out, folder, examples, others = _run(tmp_path, _Seat(ANN, []), capsys)
    assert end == "0 empty_slot" and examples == others == {}
    assert out == [
        "CHOSEN FOR Ann Roe: the matter's responsible attorney",
        "NOTHING LAID TO START FROM under discovery_response",  # document_start.py: the one line it adds
        *_voice(folder),
        "NO FINISHED EXAMPLE under discovery_response", "THE LIBRARY HOLDS other_invented"]  # fmt: skip


def test_a_signer_who_has_every_kind_gets_his_own_and_nothing_more_is_said(tmp_path: Path, capsys) -> None:
    mine = [_e(f"lee {t}".encode(), t, "lee park") for t in (FROG, RFA, RFP, SROG)]
    firm = [_e(b"base", None, None)]
    end, out, folder, examples, others = _run(tmp_path, _Seat(LEE, [*SHAPE[2:], *mine[:1]], base=firm), capsys)
    assert end == "5" and others == {} and len(examples) == 4
    assert {t for _n, _s, t in _choice(folder)} == {"attorney"}
    starts = [x for x in out if x.startswith("START FROM ")]  # document_start.py: one for each paper started from
    assert sorted(x.removeprefix("START FROM ").partition(" (")[0] for x in starts) == sorted(
        str(folder / "examples" / n) for n in examples
    )
    assert out == [
        "CHOSEN FOR Lee Park: the matter's responsible attorney",
        *starts,
        *(str(folder / "examples" / n) for n in sorted(examples)),  # the finished papers first
        f"BLANK FORM, only where there is no finished paper: {folder / 'base' / 'base - firm - 1.docx'}",
        *_voice(folder),  # the voice after the papers, for the same attorney
    ]


@pytest.mark.parametrize("laid_out_with_the_row", [False, True])
def test_the_format_check_never_takes_its_reference_from_another_attorneys_file(
    tmp_path: Path, capsys, laid_out_with_the_row: bool
) -> None:
    """The row's own inputs hold every attorney's. FALSIFIER: fall back to them when examples/ is empty and the other
    attorney's file is the reference all the same."""
    home = tmp_path / "workrunner" / ROW
    if laid_out_with_the_row:
        (home / "inputs" / "examples").mkdir(parents=True)
        (home / "inputs" / "examples" / "example - any set - lee park - 1.docx").write_bytes(b"PK memo")
    row = {"id": ROW, "document_class": "memo"}
    *_x, others = _run(tmp_path, _Seat(ANN, [_e(b"memo", None, "lee park")], kind="memo"), capsys)
    assert others and result_format.examples(home, row) == []
    assert result_format.examples(home, {"id": ROW}) == []  # a row that names no kind, by what was asked for
    *_x, examples, others = _run(tmp_path, _Seat(ANN, [*SHAPE, _e(b"own", RFA, "ann roe")]), capsys)
    read = result_format.examples(home, {"id": ROW, "document_class": "discovery_response"})
    assert others and sorted(p.name for p in read) == sorted(examples)


def test_an_earlier_calls_others_are_gone_once_the_signer_has_his_own(tmp_path: Path, capsys) -> None:
    entries = [_e(b"memo", None, "lee park")]
    assert _run(tmp_path, _Seat(ANN, entries, kind="memo"), capsys)[4]
    end, out, _folder, examples, others = _run(
        tmp_path, _Seat(ANN, [*entries, _e(b"ann", None, "ann roe")], kind="memo"), capsys
    )
    assert others == {} and list(examples.values()) == [b"PK ann"] and end == "1"
    assert not [x for x in out if x.startswith(("NO ", "OTHER"))]


@pytest.mark.parametrize(("kind", "set_type"), [(k, t) for k, ts in EXAMPLE_SET_TYPES.items() for t in ts])
def test_every_kind_of_set_the_library_accepts_is_named_when_only_another_attorney_has_it(
    tmp_path: Path, capsys, kind: str, set_type: str
) -> None:
    seat = _Seat(ANN, [_e(b"theirs", set_type, "lee park")], kind=kind)
    end, out, _folder, examples, others = _run(tmp_path, seat, capsys)
    assert (end, examples, list(others.values())) == ("1", {}, [b"PK theirs"])
    assert f"NO EXAMPLE of {set_type.replace('_', ' ')} by Ann Roe or the firm" in out


@pytest.mark.parametrize("kind", ["discovery_response", "memo", "demand_letter.litigation"])
def test_an_attorney_who_writes_about_a_colleagues_matter_gets_their_own_examples_and_rules(
    tmp_path: Path, capsys, kind: str
) -> None:
    """The scored case's shape. FALSIFIER: pick for the matter's attorney, who has none, and the sender's own examples
    are laid apart as somebody else's."""
    types = (FROG, RFA, RFP, SROG) if kind == "discovery_response" else (None,)
    seat = _Firm("Lee Park", [_e(f"ann {t}".encode(), t, "ann roe") for t in types], kind=kind)
    _asks(tmp_path, "ann@firm.example", "Please prepare this on Lee Park's matter.\n\nAnn Roe")
    _end, out, folder, examples, others = _run(tmp_path, seat, capsys)
    assert out[0] == "CHOSEN FOR Ann Roe: the attorney who sent the request"
    assert out[1] == 'ALSO NAMED: Lee Park. If one of them signs this document, ask again with --for "Lee Park".'
    assert len(examples) == len(types) and others == {} and not [x for x in out if x.startswith("NO ")]
    assert seat.ruled["name"] == "Ann Roe"  # the rules are the same person's
    assert json.loads((folder / "examples" / lc.CHOICE).read_text())["attorney"]["source"] == "sender"


def test_a_paralegals_request_is_chosen_for_the_matters_attorney(tmp_path: Path, capsys) -> None:
    _asks(tmp_path, "pat@firm.example", "Please prepare this.")
    seat = _Firm("Lee Park", SHAPE)
    out = _run(tmp_path, seat, capsys)[1]
    assert out[0] == "CHOSEN FOR Lee Park: the matter's responsible attorney" and seat.ruled["name"] == "Lee Park"


#: Ann has her own example of two kinds of set; the firm has one, and Lee has all four.
MIXED = [
    _e(b"ann rfa", RFA, "ann roe"), _e(b"ann frog", FROG, "ann roe"), _e(b"firm frog", FROG, None),
    *(_e(f"lee {t}".encode(), t, "lee park") for t in (FROG, RFA, RFP, SROG)),
]  # fmt: skip


@pytest.mark.parametrize(
    ("sender", "words", "why"),
    [
        ("ann@firm.example", "Please prepare the responses on Lee Park's matter.", "the attorney who sent the request"),
        ("pat@firm.example", "Please prepare the responses for Ann Roe.", "the one attorney the request names"),
    ],
)
def test_the_attorneys_own_is_used_where_it_exists_and_a_colleagues_only_for_the_rest(
    tmp_path: Path, capsys, sender: str, words: str, why: str
) -> None:
    """FALSIFIER: switch the whole set to whoever has every kind and the attorney's own two are not used."""
    _asks(tmp_path, sender, words)
    _end, out, folder, examples, others = _run(tmp_path, _Firm("Lee Park", MIXED), capsys)
    assert out[0] == f"CHOSEN FOR Ann Roe: {why}"
    tiers = {(s, t) for _n, s, t in _choice(folder)}
    assert {(RFA, "attorney"), (FROG, "attorney")} <= tiers and b"PK ann rfa" in examples.values()
    assert b"PK ann frog" in examples.values() and not [b for b in examples.values() if b.startswith(b"PK lee")]
    assert sorted(others.values()) == [f"PK lee {t}".encode() for t in (RFP, SROG)]
    told = [x for x in out if x.startswith("OTHER ATTORNEY'S EXAMPLE")]
    assert len(told) == 2 and all("by Lee Park;" in x and "follow Ann Roe's own" in x for x in told)


def test_the_lead_names_who_signs_and_a_name_that_fits_nobody_lists_the_attorneys(tmp_path: Path, capsys) -> None:
    _asks(tmp_path, "ann@firm.example", "Please prepare the responses.")
    _end, out, _folder, examples, _others = _run(tmp_path, _Firm("Ann Roe", MIXED), capsys, signer="Ms. Park")
    assert out[0] == "CHOSEN FOR Lee Park: named with --for"
    assert b"PK lee " + RFA.encode() in examples.values() and not [
        b for b in examples.values() if b.startswith(b"PK ann")
    ]
    end, out, *_rest = _run(tmp_path, _Firm("Ann Roe", MIXED), capsys, signer="Nobody Here")
    assert end == "signer_not_one_attorney"
    assert out == ["--for FITS NO ONE ATTORNEY; the firm's attorneys: Lee Park, Ann Roe"]


def test_a_revision_keeps_the_live_documents_signer_unless_the_lead_says(tmp_path: Path, capsys) -> None:
    """FALSIFIER: say nothing and a revision of a colleague's document is laid in the sender's format."""

    class Revised(_Firm):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            got = super().__call__(op, args)
            if op == "handover_row":
                got["row"]["delivered"] = [{"file_id": "f-1", "name": "Invented.docx"}]
            return got

    _asks(tmp_path, "ann@firm.example", "Please change the second response.")
    out = _run(tmp_path, Revised("Lee Park", MIXED), capsys)[1]
    assert out[1] == ("A REVISION: keep the signer of the live document; if that isn't Ann Roe, ask again with --for.")
    assert not [x for x in _run(tmp_path, _Firm("Lee Park", MIXED), capsys)[1] if x.startswith("A REVISION")]


@pytest.mark.parametrize("head", ["Ann Roe", "", None])
def test_a_from_line_with_no_address_falls_back_to_the_rows_recorded_sender(
    tmp_path: Path, capsys, head: str | None
) -> None:
    class Recorded(_Firm):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            got = super().__call__(op, args)
            if op == "handover_row":
                got["row"]["envelope"] = {"requested_by": "Ann Roe <ann@firm.example>"}
            return got

    if head is not None:
        _asks(tmp_path, head, "Please prepare the responses.")
    assert _run(tmp_path, Recorded("Lee Park", MIXED), capsys)[1][0].startswith("CHOSEN FOR Ann Roe: ")


def test_a_signer_with_examples_of_named_sets_is_not_told_he_lacks_one_that_names_none(tmp_path: Path, capsys) -> None:
    entries = [_e(b"ann", RFA, "ann roe"), _e(b"no set", None, "lee park")]
    _end, out, _folder, _examples, others = _run(tmp_path, _Seat(ANN, entries), capsys)
    assert not [x for x in out if x.startswith(("NO EXAMPLE", "OTHER ATTORNEY"))] and others == {}


def test_who_it_was_chosen_for_and_each_files_tier_are_in_the_jobs_record(tmp_path: Path, capsys) -> None:
    """FALSIFIER: leave it beside the examples alone and the next ``library`` call, or a cleared folder, loses it."""
    from workrunner_adapters import handover_staged

    _asks(tmp_path, "ann@firm.example", "Please prepare the responses.")
    _run(tmp_path, _Firm("Lee Park", MIXED), capsys)
    home = tmp_path / "workrunner" / ROW

    class Held:
        out, record, filings, inner = home / "staged", {"form": "answer", "files": []}, [], None

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            return {"ok": True}

    Held.out.mkdir()
    end = handover_staged.stage(Held(), home, ROW, "m-1", lambda *_a: "deliver_staged", lambda *_a: "no")  # type: ignore[arg-type]
    assert end == handover_staged.ENDING
    (kept,) = json.loads((home / "staged" / "staged.json").read_text())["library"]
    assert (kept["kind"], kept["chosen_for"], kept["why"]) == ("discovery_response", "Ann Roe", "sender")
    assert {f["tier"] for f in kept["examples"]} == {"attorney", "other_set_type"}
    assert [(f["set_type"], f["tier"], f["attorneys"]) for f in kept["others"]] == [
        (RFP, "other_attorney", ["lee park"]), (SROG, "other_attorney", ["lee park"])
    ]  # fmt: skip
    assert "library" not in json.loads((home / "staged" / "record.json").read_text())  # never sent to the seat


def _every_slot() -> list[tuple[str, str]]:
    """Every (name the lead may give, slot it stands for), from the maps ``named_slots`` itself reads."""
    from workrunner_adapters.handover_job import LANE_KINDS, named_slots
    from workrunner_adapters.seat_job import KIND_OF

    names = dict.fromkeys([*LANE_KINDS, *LANE_KINDS.values(), *KIND_OF, *KIND_OF.values()])
    out = [(n, slot) for n in names for slot, _sub in named_slots(n)[0]]
    return list(dict.fromkeys([*out, *((slot, slot) for _n, slot in out)]))


@pytest.mark.parametrize(("name", "slot"), _every_slot())
def test_the_rules_of_a_slot_are_the_ones_recorded_for_its_kind(tmp_path: Path, name: str, slot: str) -> None:
    """FALSIFIER: ask for the rules by the slot's name and a demand's lead is told the firm has recorded none."""
    kind = slot.split(".", 1)[0]
    rules = [{"rule_id": "w1", "text": "The kind's own rule.", "wording": ["x"], "doc_kinds": [kind]},
             {"rule_id": "w2", "text": "Another kind's rule.", "wording": ["x"], "doc_kinds": ["other_invented"]}]  # fmt: skip
    layout = [{"rule_id": "l1", "doc_classes": [kind], "compiled": [{"text": "The kind's layout."}], "prose": []},
              {"rule_id": "l2", "doc_classes": ["other_invented"], "compiled": [{"text": "Other layout."}], "prose": []}]  # fmt: skip
    asked: list[str] = []

    class Seat(_Firm):
        def _root(self, argv: list[str], stdin: bytes = b"") -> Any:
            asked.append(argv[-1])
            return super()._root(argv, stdin)

        def _read_file(self, path: str) -> bytes | None:
            stores = {"wording.json": rules, "layout.json": layout}
            held = next((v for k, v in stores.items() if path.endswith(k)), None)
            return json.dumps({"rules": held}).encode() if held is not None else super()._read_file(path)

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            return self.op_rules(**args) if op == "rules" else super().__call__(op, args)

    home = tmp_path / "workrunner" / ROW
    home.mkdir(parents=True)
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")
    row_tools.run("library", Seat("Lee Park", [_e(b"x", None, None)], kind=slot), home, ROW, [name])
    assert slot in asked  # the files are still looked up by the slot
    found = {p.read_text() for p in (home / "library").glob("*/rules.txt")}
    assert found
    for text in found:
        first, second = text.split(firm_rules.OTHER_KINDS)
        assert "The kind's own rule." in first and "The kind's layout." in first
        assert "Another kind's" not in first and "Other layout" not in first
        assert "(recorded for other_invented) Another kind's rule." in second


@pytest.mark.parametrize(
    ("slot", "reader"), [("demand_letter.pre_suit", "adjuster"), ("demand_letter.litigation", "opposing_counsel")]
)
def test_a_rule_for_one_reader_reaches_only_the_variant_written_for_them(
    tmp_path: Path, slot: str, reader: str
) -> None:
    rules = [{"rule_id": r, "text": f"For the {r}.", "wording": ["x"], "doc_kinds": ["demand_letter"], "reader": r}
             for r in ("adjuster", "opposing_counsel")]  # fmt: skip

    class Seat(_Firm):
        def _read_file(self, path: str) -> bytes | None:
            return json.dumps({"rules": rules}).encode() if path.endswith("wording.json") else b""

    got = Seat("Lee Park", []).op_rules(slot, str(tmp_path / "rules.txt"), whose=LEE)
    assert got["rules"] == 1 and f"For the {reader}." in (tmp_path / "rules.txt").read_text()


def test_a_kind_with_no_rules_and_a_rules_read_that_failed_are_each_said(tmp_path: Path, capsys) -> None:
    out = _run(tmp_path, _Rules(None), capsys)[1]
    assert "NO RULES recorded for memo; recorded: none" in out
    out = _run(tmp_path, _Rules(b"{not json"), capsys)[1]
    assert "THE RULES COULD NOT BE READ (wording and layout): ask again" in out
    assert not [x for x in out if x.startswith("NO RULES")]


class _Rules(_Firm):
    """The live rules read over two stores that are both ``held``."""

    def __init__(self, held: bytes | None) -> None:
        super().__init__("Lee Park", [_e(b"memo", None, "lee park")], kind="memo")
        self.stores = held

    def _read_file(self, path: str) -> bytes | None:
        return super()._read_file(path) if path.endswith("attorneys.json") else self.stores

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return self.op_rules(**args) if op == "rules" else super().__call__(op, args)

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
from workrunner_adapters import result_format, row_tools
from workrunner_adapters.seat_calls import RealSeat

ROW = "01HRRRRRRRRRRRRRRRRRRRRRRR"
ANN = {"key": "ann roe", "name": "Ann Roe", "source": "matter"}
LEE = {"key": "lee park", "name": "Lee Park", "source": "matter"}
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
        if op == "matter_attorney":
            return {"ok": True, "whose": self.whose}
        return {"ok": True} if op == "rules" else self.op_library(**args)


def _run(tmp: Path, seat: _Seat, capsys: Any) -> tuple[str, list[str], Path, dict[str, bytes], dict[str, bytes]]:
    """(the ending, the lines, the kind's folder, what examples/ holds, what others/ holds)."""
    home = tmp / "workrunner" / ROW
    home.mkdir(parents=True, exist_ok=True)
    (tmp / "inbox").mkdir(exist_ok=True)
    (tmp / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")
    capsys.readouterr()
    end = row_tools.run("library", seat, home, ROW, [])
    folder = home / "library" / seat.kind
    held = [{p.name: p.read_bytes() for p in (folder / sub).glob("*.docx")} for sub in ("examples", "others")]
    return end, capsys.readouterr().out.splitlines(), folder, held[0], held[1]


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
    assert examples[name] == b"PK frog" and end == "8"  # the base taken from it, the one example, six others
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
    assert len(examples) == 7 and others == {} and end == "8"
    assert len(_choice(folder)) == 8  # both who hold the one file
    assert not [x for x in out if x.startswith(("NO ", "OTHER"))]


#: Every kind the library takes an example of that names no kind of set, by the library's own list, and a demand's slot.
UNTYPED = [k for k in EXAMPLE_KINDS if k not in EXAMPLE_SET_TYPES] + ["demand_letter.litigation"]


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
    end, out, _folder, examples, others = _run(tmp_path, _Seat(ANN, []), capsys)
    assert end == "0 empty_slot" and examples == others == {}
    assert out == ["NO FINISHED EXAMPLE under discovery_response", "THE LIBRARY HOLDS other_invented"]


def test_a_signer_who_has_every_kind_gets_his_own_and_nothing_more_is_said(tmp_path: Path, capsys) -> None:
    mine = [_e(f"lee {t}".encode(), t, "lee park") for t in (FROG, RFA, RFP, SROG)]
    firm = [_e(b"base", None, None)]
    end, out, folder, examples, others = _run(tmp_path, _Seat(LEE, [*SHAPE[2:], *mine[:1]], base=firm), capsys)
    assert end == "5" and others == {} and len(examples) == 4
    assert {t for _n, _s, t in _choice(folder)} == {"attorney"}
    assert out == [
        str(folder / "base" / "base - firm - 1.docx"),
        *(str(folder / "examples" / n) for n in sorted(examples)),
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
    assert others == {} and list(examples.values()) == [b"PK ann"] and end == "2"
    assert not [x for x in out if x.startswith(("NO ", "OTHER"))]


@pytest.mark.parametrize(("kind", "set_type"), [(k, t) for k, ts in EXAMPLE_SET_TYPES.items() for t in ts])
def test_every_kind_of_set_the_library_accepts_is_named_when_only_another_attorney_has_it(
    tmp_path: Path, capsys, kind: str, set_type: str
) -> None:
    seat = _Seat(ANN, [_e(b"theirs", set_type, "lee park")], kind=kind)
    end, out, _folder, examples, others = _run(tmp_path, seat, capsys)
    assert (end, examples, list(others.values())) == ("1", {}, [b"PK theirs"])
    assert f"NO EXAMPLE of {set_type.replace('_', ' ')} by Ann Roe or the firm" in out

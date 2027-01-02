"""One named person's papers standing as the firm's own (firm_standard.py), through the lead's ``library`` and the
recipe route's. Every name and file is invented; no seat is reached."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import firm_standard, rehearse_seat
from document_deliverables.seat.calls.seat_calls import RealSeat
from document_deliverables.support.tests.test_library_lead import FROG, LEE, RFA, _choice, _e, _Firm, _run

DANA = "Dana Quill"
KEY = "dana quill"
SAYS = "FIRM STANDARD"


def _repo(tmp: Path, value: Any) -> Path:
    path = tmp / "repo" / "operator" / "ops-machine" / "workspaces.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    runner = {} if value is None else {firm_standard.SETTING: value}
    path.write_text(json.dumps({"workspaces": {"x": {"seat_app": "hermes-x", "workrunner": runner}}}))
    return tmp / "repo"


def _set(seat: Any, tmp: Path, value: Any) -> Any:
    seat.repo, seat.app = _repo(tmp, value), "hermes-x"
    return seat


def _lead(tmp: Path, capsys: Any, examples: list[dict[str, Any]], value: Any = DANA, signer: str = "Lee Park",
          kind: str = "memo", base: list[dict[str, Any]] | None = None) -> tuple[Any, ...]:  # fmt: skip
    seat = _Firm(signer, examples, kind=kind)
    seat.held["base"] = base or []
    return _run(tmp, _set(seat, tmp, value), capsys)


def _recipe(tmp: Path, examples: list[dict[str, Any]], value: Any = DANA, base: Any = ()) -> tuple[Any, list[bytes]]:
    """The recipe route's own layout for Lee: its answer, and the base it drafts from."""
    seat = _set(_Firm("Lee Park", examples, kind="memo"), tmp, value)
    seat.held["base"] = list(base)
    for sub in ("b", "e"):
        (tmp / sub).mkdir()
    got = seat.op_library("memo", str(tmp / "b"), str(tmp / "e"), LEE)
    return got, [p.read_bytes() for p in sorted((tmp / "b").glob("*.docx"))]


def _said(out: list[str]) -> list[str]:
    return [line for line in out if line.startswith(SAYS)]


def test_with_no_setting_the_answer_is_as_it_was(tmp_path: Path, capsys: Any) -> None:
    held = [_e(b"dana", None, KEY)]
    seat = _Firm("Lee Park", held, kind="memo")  # no checkout to read a setting from, as before there was one
    before = _run(tmp_path / "a", seat, capsys)
    record = (before[2] / "examples" / "choice.json").read_bytes()
    after = _lead(tmp_path / "b", capsys, held, None)
    assert (after[0], after[3], after[4]) == (before[0], before[3], before[4])
    assert [x.replace("/b/", "/a/") for x in after[1]] == before[1] and not _said(after[1])
    assert (after[2] / "examples" / "choice.json").read_bytes() == record and after[4] and not after[3]


def test_a_kind_neither_has_takes_the_named_persons_as_the_firm_standard(tmp_path: Path, capsys: Any) -> None:
    """FALSIFIER: leave it in others/ and the lead is told to take only its content."""
    end, out, folder, held, others = _lead(tmp_path, capsys, [_e(b"dana", None, KEY), _e(b"ann", None, "ann roe")])
    name = "example - any set - firm standard - 1.docx"
    assert end == "1" and held == {name: b"PK dana"} and others == {}
    assert _choice(folder) == [(name, None, "firm_any_set")]
    assert _said(out) == [
        "FIRM STANDARD of memo: from Dana Quill's paper; the caption, signature block and any personal details are "
        "Lee Park's, not Dana Quill's"
    ]
    assert not any(line.startswith(("NO EXAMPLE", "OTHER ATTORNEY")) for line in out)


@pytest.mark.parametrize("firm_set", [FROG, None])
def test_the_firms_own_paper_gets_no_stand_in(tmp_path: Path, capsys: Any, firm_set: str | None) -> None:
    held = [_e(b"dana", FROG, KEY), _e(b"firm", firm_set, None)]
    _end, out, _folder, laid, _others = _lead(tmp_path, capsys, held, kind="discovery_response")
    assert set(laid.values()) == {b"PK firm"} and not _said(out)


@pytest.mark.parametrize("own_set", [FROG, None])
def test_the_signers_own_paper_typed_or_not_wins_over_a_stand_in(
    tmp_path: Path, capsys: Any, own_set: str | None
) -> None:
    """FALSIFIER: add the stand-in whenever the firm has none, and pick.py takes it before the signer's untyped one."""
    held = [_e(b"dana", FROG, KEY), _e(b"dana any", None, KEY), _e(b"lee", own_set, "lee park")]
    _end, out, _folder, laid, _others = _lead(tmp_path, capsys, held, kind="discovery_response")
    assert set(laid.values()) == {b"PK lee"} and not _said(out)


def test_the_signers_own_blank_form_does_not_block_a_finished_stand_in(tmp_path: Path, capsys: Any) -> None:
    """FALSIFIER: count a form as the signer's own paper and the named person's goes back to others/."""
    form = _e(b"lee form", None, "lee park")
    _end, out, folder, laid, others = _lead(tmp_path, capsys, [_e(b"dana", None, KEY)], base=[form])
    assert laid == {"example - any set - firm standard - 1.docx": b"PK dana"} and others == {} and len(_said(out)) == 1
    assert [p.read_bytes() for p in (folder / "base").glob("*.docx")] == [b"PK lee form"]


def test_with_nobody_settled_to_sign_the_standards_files_are_named_and_none_moves(tmp_path: Path, capsys: Any) -> None:
    """FALSIFIER: name them by the attorney in the file's name, and the one Ann shares is missed."""
    held = [
        _e(b"shared", FROG, "ann roe"),
        _e(b"shared", FROG, KEY),
        _e(b"dana rfa", RFA, KEY),
        _e(b"ann", RFA, "ann roe"),
    ]

    def run(at: str, value: Any, more: list[dict[str, Any]]) -> tuple[list[str], dict[str, bytes]]:
        seat = _set(_Firm(None, [*held, *more], kind="discovery_response"), tmp_path / at, value)
        _end, out, _folder, laid, _others = _run(tmp_path / at, seat, capsys)
        return _said(out), laid

    said, laid = run("a", DANA, [])
    assert said == [
        "FIRM STANDARD of form interrogatories, requests for admission: from Dana Quill's paper, "
        "example - form interrogatories - ann roe - 1.docx, example - requests for admission - dana quill - 2.docx"
    ]
    assert run("b", None, []) == ([], laid)  # the same files under the same names, and nothing said
    said, _laid = run("c", DANA, [_e(b"firm", FROG, None)])  # the firm's own paper is the standard of its kind
    assert (
        len(said) == 1
        and said[0].startswith("FIRM STANDARD of requests for admission: from")
        and "ann roe" not in said[0]
    )
    assert run("d", DANA, [_e(b"firm", None, None)])[0] == []


def test_each_kind_of_set_is_judged_by_itself(tmp_path: Path, capsys: Any) -> None:
    held = [_e(b"dana frog", FROG, KEY), _e(b"dana rfa", RFA, KEY), _e(b"lee", FROG, "lee park")]
    _end, out, folder, _laid, others = _lead(tmp_path, capsys, held, kind="discovery_response")
    assert [(s, t) for _n, s, t in _choice(folder)] == [(FROG, "attorney"), (RFA, "firm")] and others == {}
    assert len(_said(out)) == 1 and "of requests for admission: from" in _said(out)[0]


def test_the_named_persons_own_request_lays_their_paper_once(tmp_path: Path, capsys: Any) -> None:
    held = [_e(b"lee", None, "lee park")]
    _end, out, _folder, laid, _others = _lead(tmp_path, capsys, held, "  lee   PARK ")
    assert laid == {"example - any set - lee park - 1.docx": b"PK lee"} and not _said(out)


def test_a_recipe_drafts_from_the_signers_own_paper_before_a_newer_stand_in(tmp_path: Path) -> None:
    own = {**_e(b"lee", FROG, "lee park"), "accepted_at": "2026-01-01"}
    theirs = {**_e(b"dana", RFA, KEY), "accepted_at": "2026-12-01"}
    got, base = _recipe(tmp_path, [own, theirs], base=[_e(b"dana form", None, KEY)])
    assert got["examples"] == 2 and base == [b"PK lee"]


def test_a_recipe_with_nothing_of_the_signers_takes_the_stand_ins(tmp_path: Path) -> None:
    got, base = _recipe(tmp_path, [_e(b"dana", None, KEY)], base=[_e(b"dana form", None, KEY)])
    assert (got["base"], got["examples"], base) == (1, 1, [b"PK dana form"])


@pytest.mark.parametrize("value", [[DANA], 7, "  ", False])
def test_a_setting_that_is_not_a_name_is_said_and_changes_nothing(tmp_path: Path, capsys: Any, value: Any) -> None:
    end, out, _folder, laid, others = _lead(tmp_path, capsys, [_e(b"dana", None, KEY)], value)
    assert end == "1" and laid == {} and len(others) == 1 and firm_standard.MALFORMED in out


def test_a_named_person_the_library_holds_nothing_of_is_said_and_holds_nothing(tmp_path: Path, capsys: Any) -> None:
    held = [_e(b"ann", None, "ann roe")]
    seat = _set(_Firm("Lee Park", held, kind="memo"), tmp_path, DANA)
    seat.held["attorneys"] = ["ann roe"]
    end, out, _folder, _laid, others = _run(tmp_path, seat, capsys)
    assert end == "1" and len(others) == 1
    assert _said(out) == ["FIRM STANDARD: Dana Quill is named for it and the library holds no paper of theirs"]
    seat.held["attorneys"] = ["ann roe", KEY]  # none of this kind only: others/ as before, and nothing said of it
    assert not _said(_run(tmp_path, seat, capsys)[1])


def test_a_rehearsal_takes_the_stand_in_cut_at_its_own_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The rehearsal's live reader (rehearse_asof.py), its own class, over the same setting."""
    repo = _repo(tmp_path, DANA)
    layout = repo / "operator" / "templates" / "_seat-layout.generated.sh"
    layout.parent.mkdir()
    layout.write_text("")
    held = [{**_e(b"then", None, KEY), "accepted_at": "2026-01-01T00:00:00Z"},
            {**_e(b"later", None, KEY), "accepted_at": "2026-12-01T00:00:00Z"}]  # fmt: skip
    answer = "@@SEAT@@" + json.dumps({"ok": True, "base": [], "examples": held, "attorneys": [KEY]})
    monkeypatch.setattr(RealSeat, "_root", lambda *_a, **_k: type("Done", (), {"stdout": answer.encode()})())
    live = rehearse_seat._live({"seat_app": "hermes-x", "as_of": "2026-06-01T00:00:00Z"}, repo, lambda _l: None)
    folders = {f"{sub}_dir": str(tmp_path / sub) for sub in ("base", "examples", "others")}
    for path in folders.values():
        Path(path).mkdir()
    got = live("library", {"kind": "memo", "whose": LEE, **folders})
    assert got["examples"] == 1 and got["standard"][0].startswith(f"{SAYS} of memo: from {DANA}'s paper")
    assert [p.read_bytes() for p in (tmp_path / "examples").glob("*.docx")] == [base64.b64decode(held[0]["data"])]

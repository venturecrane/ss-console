"""Papers of the firm's that somebody other than an attorney signs, kept as examples for the whole firm
(library_find.firm_checks, stock_reader_answer.reopen, stock_sample.firm_full, 2026-12-31). The firm, its seat and
its papers are invented (stock_world.py) and the reader is a fake: every name, id and word here is invented."""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the jobs venv's")
pytest.importorskip("tasks.firmbase.own_papers", reason="the task runner is the jobs venv's")

from document_deliverables.library.keeper import library_find as F
from document_deliverables.library.keeper import stock_keeper_state as S
from document_deliverables.library.keeper import stock_reader as R
from document_deliverables.library.keeper import stock_reader_answer as A
from document_deliverables.library.keeper import stock_sample as Z
from document_deliverables.support.tests import stock_world as W
from document_deliverables.support.tests.test_library_find import AVERY, LIEN, Seat, _stock
from document_deliverables.support.tests.test_library_find import world as world
from document_deliverables.support.tests.test_stock_reader import _answer, _caps

FIRM, CLERK, CLIENT = "Example Law Group, 1 Invented Way", "Robin Clerkwell", "Jordan Invented"
PROOF, PROOF_KEY = "Proof of Mailing", "proof_of_mailing"


@pytest.fixture(autouse=True)
def _spend_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "ops-state" / "library-reader-spend.jsonl"
    monkeypatch.setattr(R, "SPEND", path)
    return path


def _paper(world: W.World, fid: str, name: str, *lines: str, matter: str = "M05", **kw: Any) -> None:
    world.add(matter, fid, name, W.docx(list(lines)), "2026-09-20T00:00:00Z", **kw)


def _proof(world: W.World, fid: str, **kw: Any) -> None:
    _paper(
        world, fid, f"Proof {fid}.docx", FIRM, "PROOF OF MAILING", f"I mailed the papers listed, {fid}.", CLERK, **kw
    )


def _keep(kind: str, signed_by: str, signed_as: str, firm_line: str = FIRM, **over: Any) -> dict[str, Any]:
    return {"verdict": "keep", "kind": kind, "signed_by": signed_by, "signed_as": signed_as, "firm_line": firm_line,
            "why_code": "finished_paper", "new_kind_description": "An invented kind", **over}  # fmt: skip


def _pass(world: W.World, monkeypatch: pytest.MonkeyPatch, says: dict[str, dict[str, Any]]) -> tuple[str, list[str]]:
    """One reader pass whose fake model says ``says`` of each file and ``not`` of any other: (its line, files read)."""
    from document_deliverables.library.keeper import stock_keeper as K

    repo, wr, stock = (
        _caps(world, monkeypatch, {"first_fill_max_usd": 5}),
        world.root / "wr",
        _stock(world, monkeypatch),
    )
    # the keeper lists what this test added to the firm's file
    K.Keeper(stock, S.home(wr), log=lambda _m: None, now=lambda: time.time() + 3 * 86400).run()
    read: list[str] = []

    def launcher(argv: list[str], prompt: Path, out: Path) -> tuple[float | None, str]:
        ids = A.opaque(F.found(S.home(wr) / F.CANDIDATES))
        read.extend(ids.values())
        nope = {"verdict": "not", "kind": "letter", "why_code": "not_finished"}
        out.write_text(_answer([{"id": pid, **says.get(fid, nope)} for pid, fid in ids.items()]))
        return 0.4, ""

    return R.run(wr, "hermes-x", repo, Seat(world), stock, launcher, running=lambda: False), read


def _judged(world: W.World) -> dict[str, str]:
    st = R.state(S.home(world.root / "wr"), time.time()) or {}
    return {t.split("|")[0]: v["said"] for t, v in st["judged"].items()}


def _held(world: W.World, kind: str) -> list[tuple[str, Any]]:
    return [(e["file_id"], e.get("attorney")) for e in world.examples if e["kind"] == kind]


def test_a_finished_paper_staff_sign_is_kept_for_the_whole_firm(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a keep had to name a roster attorney, so a kind only staff sign was never held, however many
    finished ones the firm had, and the Operator had no example to make one from."""
    _proof(world, "PS1")
    said, read = _pass(world, monkeypatch, {"PS1": _keep(PROOF, "staff", CLERK)})
    assert said.startswith("STOCKREADER ran") and "PS1" in read
    assert _held(world, PROOF_KEY) == [("PS1", None)]  # the seat's own writer took it, as nobody's by name
    kept = json.loads((S.home(world.root / "wr") / F.KEPT).read_text())["PS1"]
    assert (kept["signed_by"], kept["attorney"], kept["firm_line"]) == ("staff", "", FIRM)


@pytest.mark.parametrize(
    ("name", "signed_by", "signer", "body"),
    [
        ("Declaration re Residence", "client", CLIENT, [f"I live at an invented address, sentence {i}." for i in range(60)]),
        ("Verification", "client", CLIENT, ["I have read the answers and they are true."]),
        ("Witness Statement", "witness", "Sam Invented-Witness", ["I saw the invented event."]),
    ],
)  # fmt: skip
def test_kinds_a_client_or_a_witness_signs_are_kept_too_long_or_short(
    world: W.World, monkeypatch: pytest.MonkeyPatch, name: str, signed_by: str, signer: str, body: list[str]
) -> None:
    """VARIATION: not the paper the fix was built from (one staff sign)."""
    _paper(world, "V1", f"{name}.docx", f"{AVERY}, Attorney for Plaintiff", name, *body, signer)
    _pass(world, monkeypatch, {"V1": _keep(name, signed_by, signer, f"{AVERY}, Attorney for Plaintiff")})
    assert _held(world, F.kind_key(name)) == [("V1", None)]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"firm_line": "Some Other Firm, 9 Elsewhere"}, "firm_line_not_in_paper"),  # nothing shows the firm made it
        ({"firm_line": CLERK}, "firm_line_not_in_paper"),  # the signer's line again is no second fact
        ({"signed_as": "Nobody Atall"}, "signed_as_not_in_paper"),
        ({"signed_as": "none"}, "signed_as_not_in_paper"),
    ],
)
def test_a_paper_whose_quoted_lines_do_not_hold_is_never_kept(
    world: W.World, monkeypatch: pytest.MonkeyPatch, change: dict[str, str], code: str
) -> None:
    _proof(world, "PS1")
    says = {**_keep(PROOF, "staff", CLERK), **change}
    assert F.firm_check(F.text_of(world.blobs["PS1"]), says["signed_as"], says["firm_line"]) == code
    read = _pass(world, monkeypatch, {"PS1": says})[1]
    assert "PS1" in read and _held(world, PROOF_KEY) == [] and "PS1" not in _judged(world)


def test_a_draft_the_other_sides_paper_and_one_the_operator_made_are_not_kept(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader's ``not`` stands for what it judges (a draft, a paper served on the firm); the Operator's own
    file is refused by code whatever the reader says; a kind an attorney signs by its own rule takes no other."""
    _proof(world, "DR1")
    _paper(world, "OS1", "Served Upon.docx", "Rival Example LLP", "PROOF OF MAILING", "Pat Rivalclerk")
    _proof(world, "BR1")
    nope = {"verdict": "not", "kind": PROOF, "new_kind_description": "An invented kind"}
    said = {"DR1": {**nope, "why_code": "not_finished"}, "OS1": {**nope, "why_code": "other_side"},
            "BR1": _keep("mediation_brief", "staff", CLERK)}  # fmt: skip
    before = len(world.examples)
    _pass(world, monkeypatch, said)
    assert len(world.examples) == before
    judged = _judged(world)
    assert judged["DR1"] == judged["OS1"] == "not" and "BR1" not in judged

    keeper, stock = S.home(world.root / "wr"), _stock(world, monkeypatch)
    ours = {"id": "N3", "matter_id": "M04", "sha256": "", "versionId": "v"}
    monkeypatch.setattr(F, "_the_file", lambda _k, _c: ("operator_upload", b""))
    assert F.firm_checks(stock, keeper, ours, PROOF_KEY, None, "staff", CLERK, FIRM) == "operator_upload"


def test_the_firm_holds_three_never_one_twice_and_then_the_kind_is_read_no_more(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    for n in range(9):  # enough matters that the name stays a common one once three are kept
        _proof(world, f"PS{n}", matter=f"M{n + 5:02d}", owner=f"U-{n}")
    says = {f"PS{n}": _keep(PROOF, "staff", CLERK) for n in range(9)}
    first = _pass(world, monkeypatch, says)[1]
    second = _pass(world, monkeypatch, says)[1]
    held = [fid for fid, _who in _held(world, PROOF_KEY)]
    assert len(held) == len(set(held)) == F.PER_ATTORNEY
    assert not set(first) & set(second)  # nothing settled is paid for again
    assert [f for f in first if f.startswith("PS")] and not [f for f in second if f.startswith("PS")]


def test_a_full_firm_slot_ends_the_search_for_every_owner_but_never_an_attorneys_kind() -> None:
    """FALSIFIER: the search was per owner, and a paper kept for the whole firm fills no owner's count, so each
    owner's twelve were read with the library already full."""
    rows = [{"id": f"P{n}", "name": f"Proof of Mailing {n}.docx", "matter_id": f"M{n}", "ownerId": f"U{n % 4}",
             "dateModified": f"2026-09-{n + 1:02d}T00:00:00Z", "versionId": "v"} for n in range(20)]  # fmt: skip

    def left(kind: str, held: Counter[str]) -> int:
        judged = {f"P{n}|v": {"said": f"kept {kind}", "kind": kind} for n in range(17, 20)}
        return len(Z.Sample(rows, judged).fill_plan({}, {kind: held}, {}))

    assert left(PROOF_KEY, Counter({"": 2})) > 0
    assert left(PROOF_KEY, Counter({"": 3})) == 0
    assert left(PROOF_KEY, Counter({"": 3, "an attorney": 1})) > 0  # attorneys sign it too: theirs are looked for
    assert left(F.registry_slots()[0], Counter({"": 3})) > 0


def test_a_kind_an_attorneys_own_is_held_of_takes_no_paper_of_nobodys(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    lien = {"verdict": "keep", "kind": LIEN, "attorney": AVERY, "signed_as": AVERY, "why_code": "finished_paper",
            "new_kind_description": "A notice of lien"}  # fmt: skip
    _pass(world, monkeypatch, {"N1": lien})
    keeper, stock = S.home(world.root / "wr"), _stock(world, monkeypatch)
    monkeypatch.setattr(F, "_the_file", lambda _k, _c: ("", W.docx([FIRM, CLERK])))
    got = F.firm_checks(stock, keeper, {"id": "X"}, F.kind_key(LIEN), None, "staff", CLERK, FIRM)
    assert got == F.HELD_BY_ATTORNEY


# ---- what was said under the earlier rules ----------------------------------------------------------------------


def _old_state(world: W.World, why: str, spent: float = 1.0) -> Path:
    keeper = S.home(world.root / "wr")
    not_ = {"said": "not", "kind": PROOF_KEY, "signature": "", "at": 1}
    S.write_json(keeper / R.STATE, {
        "lifetime_usd": spent, "judged": {"PS1|v1": not_, "PS2|v1": not_, "N1|v1": {**not_, "kind": "letter"}},
        "no_example": {PROOF_KEY: {"files": ["PS1|v1", "PS2|v1"], "reasons": ["service_form"]}},
        "first_fill_done": {"why": why, "at": 1},
    })  # fmt: skip
    return keeper


def test_only_the_papers_a_kind_was_left_out_for_are_read_again_and_once(world: W.World) -> None:
    keeper = _old_state(world, "nothing_left")
    for _again in range(2):
        R._update(keeper, time.time(), A.reopen)
        st = R.state(keeper, time.time()) or {}
        assert set(st["judged"]) == {"N1|v1"} and st["no_example"] == {} and "first_fill_done" not in st
        assert st["lifetime_usd"] == pytest.approx(1.0)  # no money is given back
    A.verdict(keeper, {"id": "Q1", "matter_id": "M1", "sha256": "", "versionId": "v1"}, "not", "bank_printout",
              "theirs", "A bank's printout", True)  # fmt: skip
    R._update(keeper, time.time(), A.reopen)
    st = R.state(keeper, time.time()) or {}
    assert "Q1|v1" in st["judged"] and "bank_printout" in st["no_example"]  # said under these rules: it stands


def test_a_fill_that_ended_on_its_money_stays_ended_and_one_that_ran_out_of_files_goes_on(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _proof(world, "PS1")
    _old_state(world, "capped", 5.0)
    says = {"PS1": _keep(PROOF, "staff", CLERK)}
    assert _pass(world, monkeypatch, says) == ("STOCKREADER first_fill_done capped 5.00", [])
    _old_state(world, "nothing_left")
    line, read = _pass(world, monkeypatch, says)
    assert line.startswith("STOCKREADER ran") and "PS1" in read and _held(world, PROOF_KEY) == [("PS1", None)]


def test_a_keeper_whose_spend_record_is_gone_still_launches_nothing(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: taking the old verdicts back first left no sign the reader had run, and the lost spend read as 0."""
    keeper = _old_state(world, "nothing_left", 0.0)
    st = json.loads((keeper / R.STATE).read_text())
    st["judged"].pop("N1|v1")
    S.write_json(keeper / R.STATE, st)
    for _again in range(2):
        assert _pass(world, monkeypatch, {}) == ("STOCKREADER spend_record_missing", [])

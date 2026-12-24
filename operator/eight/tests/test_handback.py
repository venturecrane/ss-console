"""What the Worker's hand-back does past the document itself: none made, a number in the reply, a preference stated, and
a run left going. The stand-ins are test_eight.py's; every value is invented."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import handover_from_worker, matter_copies, result_check, row_recipe, side_run
from workrunner_adapters.tests import test_result_preferences as stated

from eight.coordinator import Coordinator
from eight.record import Place
from eight.tests import test_eight as stand

place = stand.place  # the fixture
BACK = {"form": "new_document", "message": "Paper.txt is saved.",
        "files": [{"path": "WORK/Paper.txt", "name": "Paper.txt", "folder_name": "Invented"}]}  # fmt: skip
SENT_BACK = [["Took it out.", 1], ["Good.\nVERDICT: RIGHT", 1]]


def hands_back(place: Place, *results: dict[str, Any]) -> None:
    """The Worker's nth run hands back the nth result, and the last one from then on."""
    shim = place.home.parent / "claude"
    said = shim.read_text()
    work = place.home / "work" / "x" / f"handover-{stand.ROW}"
    (place.home.parent / "results").write_text(json.dumps(results).replace("WORK", str(work)))
    took = """    rs = json.loads((t / "results").read_text())
    done = t / "handed"
    k = len(done.read_text()) if done.exists() else 0
    done.write_text("x" * (k + 1))
    (work / "result.json").write_text(json.dumps(rs[min(k, len(rs) - 1)]))
print("""
    assert said.count("\nprint(") == 1
    shim.write_text(said.replace("\nprint(", "\n" + took, 1))


def told(place: Place) -> str:
    (task,) = (place.home / "inbox").glob(f"pending-*-{stand.ROW}-person.md")
    return task.read_text()


@pytest.mark.parametrize(("results", "runs"), [([{**BACK, "files": []}], 2), ([BACK, {**BACK, "files": []}], 4)])
def test_a_document_the_worker_could_not_make_is_smds_at_once(
    place: Place, tmp_path: Path, results: list[dict[str, Any]], runs: int
) -> None:
    """At its first run and at its fix: no Checker is asked about it, and nothing of it reaches the client."""
    hands_back(place, *results)
    seat = stand.Seat()
    assert stand.go(place, seat) == "person:not_made"
    assert len(stand.asked(tmp_path)) == runs and not seat.saved and not seat.replies
    assert "could not make the document" in told(place)


def test_an_answer_with_no_document_is_still_sent(place: Place) -> None:
    hands_back(place, {"form": "answer", "message": "It was signed on the 3rd.", "files": []})
    seat = stand.Seat()
    assert stand.go(place, seat) == "filed" and seat.replies == ["It was signed on the 3rd."] and not seat.saved


@pytest.mark.parametrize("mended", [True, False])
def test_what_the_save_refuses_goes_back_once_then_is_smds(place: Place, tmp_path: Path, mended: bool) -> None:
    word = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    for n in range(6):
        number = "withheld" if mended and n == 5 else "219-09-9999"
        said = f"<w:body><w:p><w:r><w:t>Her number is {number}.</w:t></w:r></w:p></w:body>"
        with zipfile.ZipFile(tmp_path / f"made{n}.docx", "w") as made:
            made.writestr("word/document.xml", f"<w:document {word}>{said}</w:document>")
    agent = (tmp_path / "claude").read_text().replace("Paper.txt", "Paper.docx")
    copied = '(work / "Paper.docx").write_bytes((t / f"made{n}.docx").read_bytes())'
    (tmp_path / "claude").write_text(agent.replace('(work / "Paper.docx").write_text(f"draft {n}")', copied))
    stand.script(tmp_path, [*stand.GOOD, *SENT_BACK])
    seat, ending = stand.Seat(), "filed" if mended else "person:check_failed"
    assert stand.go(place, seat) == ending and ending in stand.closed(place)
    assert len(seat.saved) == len(seat.replies) == int(mended) and len(stand.asked(tmp_path)) == 7
    assert "WRONG: not saved, ssn_in_file Paper.docx: A full" in stand.asked(tmp_path)[5][1]
    assert mended or ("The save refused: ssn_in_file.\n" in told(place) and "219-09" not in told(place))


@pytest.mark.parametrize("mended", [True, False])
def test_a_social_security_number_in_the_reply_is_found_before_anything_is_saved(
    place: Place, tmp_path: Path, mended: bool
) -> None:
    bad = {**BACK, "message": "Paper.txt is saved. Her number is 219-09-9999."}
    hands_back(place, bad, bad, BACK if mended else bad)
    stand.script(tmp_path, [*stand.GOOD, *SENT_BACK])
    seat = stand.Seat()
    assert stand.go(place, seat) == ("filed" if mended else "person:check_failed")
    assert len(seat.saved) == len(seat.replies) == int(mended)
    assert "WRONG: not saved, ssn_in_message: Your message" in stand.asked(tmp_path)[5][1]
    assert mended or "The save refused: ssn_in_message." in told(place)


@pytest.mark.parametrize("theirs", [True, False])
def test_a_lasting_preference_the_signer_stated_is_kept_once_the_reply_has_gone(place: Place, theirs: bool) -> None:
    """The seat is asked only after the delivery, and only for a sentence the requester really wrote."""
    request = place.home / "workrunner" / stand.ROW / "inputs" / "request"
    request.mkdir(parents=True)
    text = f"Please write it. {stated.SAYS if theirs else 'Thanks.'}"
    (request / "request.txt").write_text(f"From: {stated.ME}\nReceived: 2031-03-04T09:00:00Z\nSubject: One\n\n{text}")
    hands_back(place, {**BACK, "preferences": [{"quote": stated.SAYS, "kind": stated.KIND, "about": "wording"}]})
    kept: list[dict[str, Any]] = []

    class Keeps(stand.Seat):
        def answer(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "attorney_of":
                return {"ok": True, "attorney": stated.SIGNER if args["email"] == stated.ME else ""}
            if op == "handover_prefer":
                assert self.replies
                kept.append(args)
                return {"ok": True, "accepted": True}
            return super().answer(op, args)

    assert stand.go(place, Keeps()) == "filed"
    want = {"owed_id": stand.ROW, "quote": stated.SAYS, "kind": stated.KIND, "signer": stated.SIGNER}
    assert kept == ([{**want, "about": "wording"}] if theirs else [])


def test_only_a_ready_made_run_is_waited_for(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole-file reading goes on beside the next step; the ready-made run's document is what the work needs."""
    slept: list[float] = []
    holds = [("prepare", "prepare-1"), (row_recipe.KIND, "recipe-1"), (row_recipe.KIND, "recipe-1")]
    monkeypatch.setattr(side_run, "holder", lambda _home: holds.pop(0) if holds else None)
    rec = stand.Record(place, stand.ROW)
    assert rec.take()
    assert Coordinator(rec, stand.Seat(), sleep=slept.append).run() == "filed" and len(slept) == 2
    rec.drop()


@pytest.mark.parametrize("changes", [False, True])
def test_a_refusal_after_a_new_email_is_fixed_by_the_plan_that_stands(
    place: Place, tmp_path: Path, changes: bool
) -> None:
    """The Lead's NO CHANGE is no plan: the Worker is given the one it wrote before."""
    bad = {**BACK, "message": "Paper.txt is saved. Her number is 219-09-9999."}
    hands_back(place, *([BACK, BACK, bad, BACK] if changes else [BACK]))
    redo = [["2. Use the new date.\nLEAD: PLAN", 1], ["Done.", 1], ["Good.\nVERDICT: RIGHT", 1]]
    stand.script(tmp_path, [*stand.GOOD, *(redo if changes else [["A thanks.\nLEAD: NO CHANGE", 1]]), *SENT_BACK])
    seat = stand.Seat()
    seat.mail = stand.MAIL[:1]
    if not changes:  # the new email is found, then the reply is refused once
        hands_back_late(place, tmp_path, bad)
    assert stand.go(place, seat) == "filed"
    fix = stand.asked(tmp_path)[-2][1]
    assert ("2. Use the new date." in fix, "1. Write it." in fix, "NO CHANGE" in fix) == (changes, not changes, False)


def hands_back_late(place: Place, tmp_path: Path, bad: dict[str, Any]) -> None:
    """The second look leaves a hand-back the save refuses, as one changed by hand between the two would be."""
    shim = tmp_path / "claude"
    (tmp_path / "late").write_text(
        json.dumps(bad).replace("WORK", str(place.home / "work/x" / f"handover-{stand.ROW}"))
    )
    late = f"""if n == 5:
    (t / "home/work/x/handover-{stand.ROW}/result.json").write_text((t / "late").read_text())
print("""
    shim.write_text(shim.read_text().replace("\nprint(", "\n" + late, 1))


@pytest.mark.parametrize("code", [matter_copies.UNCHANGED, *matter_copies.CUT_ENDS])
def test_a_filing_cut_short_is_never_sent_back_as_not_saved(tmp_path: Path, code: str) -> None:
    def left(*codes: str) -> str:
        found = [{"code": c, "fixable": True} for c in codes]
        (tmp_path / result_check.CHECK_JSON).write_text(json.dumps({"ok": False, "findings": found}))
        return handover_from_worker.sent_back(tmp_path, handover_from_worker.CHECK_FAILED)

    assert left("ssn_in_file").startswith("WRONG: not saved") and left("ssn_in_file", code) == ""
    assert handover_from_worker.refused(tmp_path) == f" The save refused: {', '.join(sorted(['ssn_in_file', code]))}."
    (tmp_path / handover_from_worker.RESTAGE).write_text("{}")  # part of it may be saved, whatever is refused now
    assert left("ssn_in_file") == ""


def test_every_agent_is_told_nobody_resumes_it_and_the_worker_how_to_hand_back(place: Place, tmp_path: Path) -> None:
    assert stand.go(place, stand.Seat()) == "filed"
    given = [" ".join(a[1].split()) for a in stand.asked(tmp_path)]
    rule = ("Nobody resumes you. Where a tool's line says to end, to be resumed, to give an OUTCOME or READY TO FILE, or "
            "to run `check`, do not: wait and ask the tool again, or hand back.")  # fmt: skip
    assert len(given) == 5 and all(rule in g for g in given)
    for n in (1, 3):
        assert "Work you could not make is new_document with no files, never answer." in given[n]
        assert '"preferences": [{"quote": ' in given[n]

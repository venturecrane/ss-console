"""What was changed in a paper of ours since we delivered it: listed at the fetch, and never guessed at. The tool is the
real one, over the fake seat. Every name, value and paper is invented."""

from __future__ import annotations

import io
import json
import os
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from records_contract import case_words, changed_since

from document_deliverables.delivery import save
from document_deliverables import tool
from document_deliverables.matter_file import files
from document_deliverables.plumbing import REQUEST_DIR
from document_deliverables.support import result_preferences
from document_deliverables.tests.plumbing.fake_seat import MATTER, ROW, sha
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own

__all__ = ["own"]  # the fixture
BEFORE, BETWEEN = "01HYYYYYYYYYYYYYYYYYYYYYY1", "01HYYYYYYYYYYYYYYYYYYYYYY2"
OPENS, MIDDLE, CLOSES = "The kiln was fired on a Tuesday.", "Every tile was counted twice.", "Payment is due in May."
SHORTER = "Every tile was counted."
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def paper(*paragraphs: str, by: str = "", marks: str = "", made: str = "") -> bytes:
    """``by``: who the file says saved it last; ``made``: who made it; ``marks``: whose tracked change it carries."""
    body = "".join(p if p.startswith("<w:p>") else f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
        said = f"<dc:creator>{made}</dc:creator>" * bool(made) + f"<cp:lastModifiedBy>{by}</cp:lastModifiedBy>" * bool(
            by
        )
        if said:
            z.writestr("docProps/core.xml", f"<cp:coreProperties>{said}</cp:coreProperties>")
        if marks:
            z.writestr("word/comments.xml", f"<w:comments {W}><w:comment w:author='{marks}'/></w:comments>")
    return out.getvalue()


OURS, THEIRS = paper(OPENS, MIDDLE, CLOSES), paper(OPENS, SHORTER, CLOSES)


def delivered_by(own: Stand, row: str, fid: str, ours: bytes, said: bytes | None = None, at: int = 1000) -> None:
    """The home of an earlier request that saved ``ours`` as the file; ``said``: what its record says was there after."""
    home = own.row_home.parent / row
    record = home / "saves/record-sent.json"
    for path in (home / "staged/filed/1 Note.docx", record):
        path.parent.mkdir(parents=True, exist_ok=True)
    (home / "staged/filed/1 Note.docx").write_bytes(ours)
    record.write_text(json.dumps({"files": [{"file_id": fid, "sha256": sha(said or ours)}]}))
    os.utime(record, (at, at))


def told(own: Stand, fid: str, *versions: bytes) -> None:
    """What the seat says was delivered on this work, the newest first, laid with the request."""
    each = {"role": "draft", "file_id": fid, "name": "Note.docx"}
    delivered = [{**each, "size": len(data), "sha256": sha(data)} for data in versions]
    own.seat.rows[ROW]["delivered"] = delivered
    assert run(own, "thread")[0]


def run(own: Stand, verb: str, *rest: str) -> tuple[bool, str]:
    said: list[str] = []
    done = tool.run(verb, own.seat, own.row_home, [*rest], said.append)
    return done, "\n".join(said)


def becomes(own: Stand, fid: str, data: bytes) -> None:
    own.seat.matters[MATTER]["files"][fid]["data"] = data


@pytest.fixture
def ours_changed(own: Stand) -> str:
    """The id of a paper we delivered, which somebody at the client has changed since."""
    fid = own.seat.add_file("Note.docx", THEIRS)
    delivered_by(own, BEFORE, fid, OURS)
    told(own, fid, OURS)
    return fid


def lists(own: Stand) -> list[str]:
    return sorted(p.name for p in (own.row_home / changed_since.FOLDER).glob("*"))


def nothing(own: Stand, fid: str) -> bool:
    """The fetch did what it always did, and said and wrote nothing more."""
    done, said = run(own, "fetch", fid)
    alone = files.said_of(*files._words(own.row_home, at := files.fetched(own.row_home, fid)))
    return done and said == f"{at}{alone}" and lists(own) == []


def test_it_looks_where_the_system_keeps_things() -> None:
    """Its places are written out in it (records_contract imports nothing of ours): moved here, they move there."""
    assert (changed_since.SENT, changed_since.AS_FETCHED) == (save.SENT, files.AS_FETCHED)
    assert changed_since.DROPPED == result_preferences.DROPPED and changed_since.BY.startswith(f"{REQUEST_DIR}/")
    assert changed_since.FOLDER.startswith(f"{REQUEST_DIR}/")
    home = Path("h")
    assert home / changed_since.PLAN == home / save.PLAN
    assert home / changed_since.WENT.format(3) == save.receipt(home, "file-3")


# -- the fetch ---------------------------------------------------------------------------------------------------------


def test_what_the_client_changed_is_listed_and_said_without_its_words(own: Stand, ours_changed: str) -> None:
    done, said = run(own, "fetch", ours_changed)
    at = changed_since.path(own.row_home, ours_changed)
    assert done and f"CHANGED SINCE WE DELIVERED IT: {ours_changed}." in said and str(at) in said
    listed = ["1 of its 3 paragraphs were changed", f"CHANGED, body 2: {MIDDLE}", f"  NOW: {SHORTER}"]
    assert at.read_text().splitlines() == listed
    assert MIDDLE not in said and SHORTER not in said, "the client's words go into files alone"


def test_an_unchanged_paper_of_ours_is_fetched_as_it_always_was(own: Stand) -> None:
    fid = own.seat.add_file("Note.docx", OURS)
    delivered_by(own, BEFORE, fid, OURS)
    told(own, fid, OURS)
    assert nothing(own, fid)


def test_our_own_later_version_is_no_change_of_theirs(own: Stand) -> None:
    """FALSIFIER: take any delivery of the file, and what we changed ourselves is read as the client's."""
    fid = own.seat.add_file("Note.docx", THEIRS)
    delivered_by(own, BEFORE, fid, OURS, at=1000)
    delivered_by(own, BETWEEN, fid, THEIRS, at=2000)
    told(own, fid, THEIRS)
    assert nothing(own, fid), "the newest stands"
    told(own, fid, OURS)
    assert nothing(own, fid), "delivered after the seat told this request what it had"


def test_a_change_to_our_later_version_is_told_from_that_version(own: Stand) -> None:
    fid = own.seat.add_file("Note.docx", paper(OPENS, SHORTER, "Payment is due in June."))
    delivered_by(own, BEFORE, fid, OURS, at=1000)
    delivered_by(own, BETWEEN, fid, THEIRS, at=2000)
    told(own, fid, THEIRS)
    run(own, "fetch", fid)
    text = changed_since.path(own.row_home, fid).read_text()
    assert "June" in text and MIDDLE not in text


def test_our_later_version_is_ours_though_the_seat_told_this_request_of_the_first(own: Stand) -> None:
    """A request of ours beside this one. The person's change is told from our last copy, not the first."""
    now = paper(OPENS, SHORTER, "Payment is due in June.")
    fid = own.seat.add_file("Note.docx", now)
    delivered_by(own, BEFORE, fid, OURS, at=1000)
    delivered_by(own, BETWEEN, fid, THEIRS, at=2000)
    told(own, fid, OURS)
    run(own, "fetch", fid)
    text = changed_since.path(own.row_home, fid).read_text()
    assert text.splitlines()[1:] == [f"CHANGED, body 3: {CLOSES}", "  NOW: Payment is due in June."]


def test_a_file_the_seat_names_twice_is_ours_at_either(own: Stand) -> None:
    fid = own.seat.add_file("Note.docx", OURS)
    delivered_by(own, BETWEEN, fid, THEIRS)
    told(own, fid, THEIRS, OURS)
    assert nothing(own, fid), "our first again, though the request that saved it is gone from here"


@pytest.mark.parametrize("where", ["staged/filed/1 Note.docx", "anything/1/filed/Note.docx"])
def test_a_copy_of_ours_no_record_names_is_still_ours(own: Stand, ours_changed: str, where: str) -> None:
    """Any request's copy, a ready-made run's too. FALSIFIER: go by the records alone."""
    copy = own.row_home.parent / BETWEEN / where
    copy.parent.mkdir(parents=True)
    copy.write_bytes(THEIRS)
    assert nothing(own, ours_changed)


@pytest.mark.parametrize("went", [True, False], ids=["sent", "not sent"])
def test_a_version_of_ours_saved_and_not_answered_yet_is_never_read_as_theirs(own: Stand, went: bool) -> None:
    """Somebody changed that version since: with no word that it was delivered, nothing is said. One never sent is none."""
    fid = own.seat.add_file("Note.docx", paper(OPENS, SHORTER, "Payment is due in June."))
    delivered_by(own, BEFORE, fid, OURS)
    told(own, fid, OURS)
    home = own.row_home.parent / BETWEEN
    save.keep(home / "staged/filed/1 Note.docx", THEIRS)
    save.keep(home / save.PLAN, {"files": [{"file_id": "", "sha256": "0"}, {"file_id": fid, "sha256": sha(THEIRS)}]})
    save.keep(save.receipt(home, f"file-{int(went)}"), {})
    if went:
        assert nothing(own, fid)
    else:
        run(own, "fetch", fid)
        assert lists(own) == [f"{fid}.txt"]


def test_a_paper_a_ready_made_run_made_is_told_from_the_copy_it_left(own: Stand) -> None:
    """Its bytes are the ones delivered, and stand only where the run left them."""
    fid = own.seat.add_file("Note.docx", THEIRS)
    delivered_by(own, BEFORE, fid, OURS)
    home = own.row_home.parent / BEFORE
    (home / "anything/1/filed").mkdir(parents=True)
    (home / "staged/filed/1 Note.docx").rename(home / "anything/1/filed/Note.docx")
    told(own, fid, OURS)
    run(own, "fetch", fid)
    assert f"CHANGED, body 2: {MIDDLE}" in changed_since.path(own.row_home, fid).read_text()


def test_another_requests_record_that_cannot_be_read_may_be_of_a_later_copy_of_ours(
    own: Stand, ours_changed: str
) -> None:
    record = own.row_home.parent / BETWEEN / save.SENT
    record.parent.mkdir(parents=True)
    record.write_text("{")
    assert nothing(own, ours_changed)


def test_a_correction_smd_recorded_is_nobodys_change(own: Stand) -> None:
    """The seat's record holds the corrected bytes; after a later change there is no copy of those here to go by."""
    fid = own.seat.add_file("Note.docx", THEIRS)
    delivered_by(own, BEFORE, fid, OURS)
    told(own, fid, THEIRS)
    assert nothing(own, fid)
    becomes(own, fid, paper(OPENS, CLOSES))
    assert nothing(own, fid)
    told(own, fid, THEIRS, OURS)
    assert nothing(own, fid), "nor told from the copy before the correction"


def test_one_changed_between_our_save_and_our_look_at_it_is_not_guessed_at(own: Stand) -> None:
    """The record says their bytes and the copy kept is ours (save.py ``as_they_are``)."""
    fid = own.seat.add_file("Note.docx", paper(OPENS, CLOSES))
    delivered_by(own, BEFORE, fid, OURS, said=THEIRS)
    told(own, fid, THEIRS)
    assert nothing(own, fid)
    told(own, fid, OURS)
    assert nothing(own, fid), "nor told from an older copy"


def test_with_the_earlier_requests_home_gone_nothing_is_listed(own: Stand) -> None:
    fid = own.seat.add_file("Note.docx", THEIRS)
    told(own, fid, OURS)
    assert nothing(own, fid)


def test_a_file_we_never_delivered_is_never_compared(own: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    fid, other = own.seat.add_file("Note.docx", THEIRS), own.seat.add_file("Theirs.docx", OURS)
    delivered_by(own, BEFORE, fid, OURS)
    told(own, other, OURS)
    asked: list[Any] = []
    monkeypatch.setattr(changed_since, "compared", lambda *a: asked.append(a))
    assert nothing(own, fid) and asked == []


def test_two_fetches_are_one_list_and_it_is_of_the_copy_there_now(own: Stand, ours_changed: str) -> None:
    _done, said = run(own, "fetch", ours_changed, ours_changed)
    first = changed_since.path(own.row_home, ours_changed).read_text()
    run(own, "fetch", ours_changed)
    assert said.count("CHANGED SINCE") == 1 and lists(own) == [f"{ours_changed}.txt"]
    assert changed_since.path(own.row_home, ours_changed).read_text() == first
    becomes(own, ours_changed, OURS)
    assert nothing(own, ours_changed), "put back as it was: the old list goes"


def test_a_compare_that_breaks_costs_the_fetch_nothing(
    own: Stand, ours_changed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []

    def breaks(*a: Any) -> None:
        asked.append(a)
        raise RuntimeError("no")

    monkeypatch.setattr(changed_since, "compared", breaks)
    assert nothing(own, ours_changed) and len(asked) == 1


def test_a_correction_recorded_after_the_request_was_laid_is_nobodys_change(own: Stand, ours_changed: str) -> None:
    """FALSIFIER: go by the ``delivered.json`` laid with the request, which still names what stood before it."""
    corrected = {"size": len(THEIRS), "sha256": sha(THEIRS)}
    own.seat.rows[ROW]["delivered"] = [{**own.seat.rows[ROW]["delivered"][0], **corrected}]
    assert sha(OURS) in (own.row_home / REQUEST_DIR / "delivered.json").read_text()
    assert nothing(own, ours_changed)
    becomes(own, ours_changed, paper(OPENS, CLOSES))
    assert nothing(own, ours_changed), "changed after the correction: there is no copy of that here to go by"


@pytest.mark.parametrize("said", [None, [], 7, [3], [{"sha256": 1}]])
def test_what_the_seat_says_was_delivered_in_no_shape_we_know_stops_nothing(
    own: Stand, ours_changed: str, said: Any
) -> None:
    assert run(own, "fetch", ours_changed)[0]
    heard: list[str] = []
    row = {"delivered": said}
    assert changed_since.note(True, own.row_home, [ours_changed], row, heard.append) is True
    assert heard == [] and lists(own) == [], "nor is the list of an earlier fetch left standing"


def test_a_file_that_did_not_come_is_still_said_to_be_missing(own: Stand, ours_changed: str) -> None:
    done, said = run(own, "fetch", ours_changed, "file-none")
    assert not done and "NOT FETCHED file-none" in said and "CHANGED SINCE" in said


@pytest.mark.parametrize("now", [b"%PDF-1.7 words", paper()], ids=["no Word file", "no words"])
def test_what_has_no_words_to_put_side_by_side_is_not_listed(own: Stand, ours_changed: str, now: bytes) -> None:
    becomes(own, ours_changed, now)
    assert nothing(own, ours_changed)


def test_a_changed_copy_that_unpacks_past_the_limit_is_never_unpacked(
    own: Stand, ours_changed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control is every other test here: the same copy, under the limit, is listed."""
    monkeypatch.setattr(case_words, "MOST_BYTES", 100)
    monkeypatch.setattr(changed_since, "compared", lambda *_: pytest.fail("it was unpacked"))
    assert run(own, "fetch", ours_changed)[0] and lists(own) == []


def test_a_change_the_paper_carries_as_tracked_is_listed_as_a_reader_sees_it(own: Stand, ours_changed: str) -> None:
    words = "<w:r><w:t>{}</w:t></w:r>".format
    gone = '<w:del w:id="1"><w:r><w:delText> twice</w:delText></w:r></w:del>'
    tracked = (
        f'<w:p>{words("Every tile was counted")}{gone}<w:ins w:id="2">{words(" by hand")}</w:ins>{words(".")}</w:p>'
    )
    becomes(own, ours_changed, paper(OPENS, tracked, CLOSES))
    run(own, "fetch", ours_changed)
    text = changed_since.path(own.row_home, ours_changed).read_text()
    assert text.splitlines()[1:] == [f"CHANGED, body 2: {MIDDLE}", "  NOW: Every tile was counted by hand."]


def test_a_delivery_that_names_no_person_is_listed_all_the_same(own: Stand, ours_changed: str) -> None:
    """Whose the paper is decides nothing here: no lesson is taken from a change, by the code or by the page."""
    assert not {"person", "attorney"} & {*own.seat.rows[ROW]["delivered"][0]}
    run(own, "fetch", ours_changed)
    assert lists(own) == [f"{ours_changed}.txt"]


# -- what a change teaches ---------------------------------------------------------------------------------------------

LINE = f"CHANGED, body 2: {MIDDLE}"
LESSON = {"how": "learned", "rule": "Say what was counted, never how often.", "about": "wording"}


def lesson(fid: str, *lines: str) -> dict[str, Any]:
    return {**LESSON, "evidence": [{"kind": "edit", "file": fid, "changed": [*lines]}]}


def taught(
    own: Stand,
    fid: str,
    *rules: dict[str, Any],
    fetched: bool = True,
    smds: tuple[int, ...] = (),
    answer: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """What the seat is given once the whole request has run and its Worker listed ``rules``. ``smds``: which of them
    SMD is told were not kept, 0 for the learning itself. ``answer``: the seat's, when it is not that it holds it."""
    given: list[dict[str, Any]] = []

    def op(**rule: Any) -> dict[str, Any]:
        assert len(own.replies()) == 1, "after the reply"
        given.append(rule)
        return answer or {"ok": True, "accepted": True, "held": "ab12cd34"}

    def works() -> None:
        assert not fetched or run(own, "fetch", fid)[0]
        own.back("answer", "It is noted.", rules=[*rules])

    own.patch.setattr(own.seat, "_op_handover_rule", op)
    own.does["worker"] = works
    assert own.go() == "filed" and own.replies() == ["It is noted."]
    assert not (own.row_home / "inputs").exists(), "what was laid with the request goes all the same"
    at = own.row_home / "preferences-dropped.json"
    told_smd = json.loads(at.read_text()) if at.exists() else []
    assert told_smd == [{"answer": n, "code": "not_kept"} for n in smds], "nobody is told of a lesson that is none"
    return given


@pytest.mark.parametrize("quoted", [LINE, SHORTER, f"{LINE} NOW:  {SHORTER}"], ids=["its line", "a part", "both lines"])
def test_a_change_is_given_with_its_lines_its_request_and_who_made_it(
    own: Stand, ours_changed: str, quoted: str
) -> None:
    becomes(own, ours_changed, paper(OPENS, SHORTER, CLOSES, by="Avery Quill &amp; Co", marks="Pat Lowe"))
    [given] = taught(own, ours_changed, lesson(ours_changed, quoted))
    [seen] = given["evidence"]
    assert seen["changed"] == [f"{LINE}  NOW: {SHORTER}"] and seen["by"] == ["Avery Quill & Co", "Pat Lowe"]
    assert (seen["file"], seen["request"], given["proof"], given["after_reply"]) == (ours_changed, ROW, [], True)


def test_a_file_that_does_not_say_who_saved_it_names_nobody(own: Stand, ours_changed: str) -> None:
    """The seat takes nothing from it. FALSIFIER: name the marks alone, and whoever saved it is not asked about."""
    becomes(own, ours_changed, paper(OPENS, SHORTER, CLOSES, marks="Pat Lowe"))
    [given] = taught(own, ours_changed, lesson(ours_changed, LINE))
    assert given["evidence"][0]["by"] == []


@pytest.mark.parametrize(
    "lines", [[], ["Every tile was painted."], ["..."]], ids=["none", "not in the list", "no words"]
)
def test_a_lesson_from_lines_the_list_does_not_hold_is_given_to_nobody(own: Stand, ours_changed: str, lines) -> None:
    assert taught(own, ours_changed, lesson(ours_changed, *lines)) == []


def test_our_own_later_version_teaches_nothing(own: Stand) -> None:
    fid = own.seat.add_file("Note.docx", THEIRS)
    delivered_by(own, BEFORE, fid, OURS, at=1000)
    delivered_by(own, BETWEEN, fid, THEIRS, at=2000)
    told(own, fid, THEIRS, OURS)
    assert taught(own, fid, lesson(fid, LINE)) == []


def test_a_paper_nobody_fetched_teaches_nothing(own: Stand, ours_changed: str) -> None:
    assert taught(own, ours_changed, lesson(ours_changed, LINE), fetched=False) == []


def test_something_asked_for_is_given_with_the_request_it_was_asked_on(own: Stand, ours_changed: str) -> None:
    said = {**LESSON, "message_id": "M-1", "proof": ["Add an index."], "evidence": [{"kind": "asked"}]}
    [given] = taught(own, ours_changed, said)
    assert given["evidence"] == [{"kind": "asked", "request": ROW}] and given["proof"] == said["proof"]


@pytest.mark.parametrize("extra", [{"kinds": ["complaint"]}, {"message_id": "M-1"}, {"whose": "Avery Quill"}])
def test_a_change_says_no_kind_no_person_and_no_email(own: Stand, ours_changed: str, extra: dict[str, Any]) -> None:
    """A seat of the release before asks nobody who changed the paper, and refuses one that names no kind."""
    [given] = taught(own, ours_changed, {**lesson(ours_changed, LINE), **extra})
    assert not {"kinds", "whose", "message_id"} & {k for k, v in given.items() if v}


def test_a_correction_in_words_keeps_what_it_says_of_itself(own: Stand, ours_changed: str) -> None:
    said = {**lesson(ours_changed, LINE), "kinds": ["complaint"], "message_id": "M-1", "proof": ["Shorter."]}
    said["evidence"] = [{"kind": "said"}, *said["evidence"]]
    [given] = taught(own, ours_changed, said)
    assert (given["kinds"], given["message_id"]) == (["complaint"], "M-1")


def test_a_correction_in_words_is_given_without_the_ask_beside_it(own: Stand, ours_changed: str) -> None:
    """A seat of the release before refuses the whole item for the ask, and loses a correction it keeps today."""
    words = {"message_id": "M-1", "proof": ["Add an index."], "kinds": ["complaint"]}
    said = {"kind": "said", "file": ours_changed}
    [given] = taught(own, ours_changed, {**LESSON, **words, "evidence": [{"kind": "asked"}, said]})
    assert given["evidence"] == [said]


#: What the seat of 9eea002bd and the one of 0cd262953 answer each sort: theirs, word for word, and both the same.
NO_KIND = "it names no kind of document the firm's rules can be kept for"
NEITHER = "the evidence is neither something said in this email nor a change to a named document"


@pytest.mark.parametrize(
    ("seen", "reason", "to_smd"),
    [("edit", NO_KIND, True), ("asked", NEITHER, False)],
    ids=["a change to our paper", "something asked for"],
)
def test_an_older_seats_no_ends_the_request_as_ever_and_is_nobodys_to_look_at(
    own: Stand, ours_changed: str, seen: str, reason: str, to_smd: bool
) -> None:
    """``taught`` holds the rest: one reply, filed, and SMD told of nothing. Asked once: a no is an answer."""
    asked = {**LESSON, "message_id": "M-1", "proof": ["Add an index."], "evidence": [{"kind": "asked"}]}
    no = {"ok": True, "accepted": False, "reason": reason, "technical": False, "to_smd": to_smd}
    rule = lesson(ours_changed, LINE) if seen == "edit" else asked
    assert len(taught(own, ours_changed, rule, answer=no)) == 1


@pytest.mark.parametrize(
    ("made", "ours", "by"),
    [
        ("Opposing Counsel", "", ["Opposing Counsel", "Pat Lowe"]),
        ("Opposing Counsel", "Avery Quill", ["Opposing Counsel", "Pat Lowe"]),
        ("An Old Template", "An Old Template", ["Pat Lowe"]),
        ("", "", ["Pat Lowe"]),
    ],
    ids=["not on ours", "another on ours", "ours says so too", "nobody"],
)
def test_who_made_the_file_counts_unless_our_copy_says_the_same(
    own: Stand, made: str, ours: str, by: list[str]
) -> None:
    """The other side's clean version, in their own Word file, saved over ours by the client's staff."""
    before = paper(OPENS, MIDDLE, CLOSES, made=ours)
    fid = own.seat.add_file("Note.docx", paper(OPENS, SHORTER, CLOSES, by="Pat Lowe", made=made))
    delivered_by(own, BEFORE, fid, before)
    told(own, fid, before)
    [given] = taught(own, fid, lesson(fid, LINE))
    assert given["evidence"][0]["by"] == by


@pytest.mark.parametrize("kind", [" edit", "edit\n"])
def test_a_change_is_one_however_its_kind_is_spaced(own: Stand, ours_changed: str, kind: str) -> None:
    """FALSIFIER: compare it as written, and the seat takes the Worker's own word for who changed it."""
    seen = {"kind": kind, "file": ours_changed, "changed": ["Every tile was painted."], "by": ["Avery Quill"]}
    assert taught(own, ours_changed, {**LESSON, "evidence": [seen]}) == []


def test_ten_lessons_of_a_request_are_given_and_every_stated_rule(own: Stand, ours_changed: str) -> None:
    asks = {**LESSON, "message_id": "M-1", "proof": ["Add it."], "evidence": [{"kind": "asked"}]}
    rules = [{**asks, "rule": f"Lesson {n}."} for n in range(12)]
    stated = {**asks, "how": "stated", "rule": "Date first."}
    given = [g["rule"] for g in taught(own, ours_changed, *rules, stated)]
    assert given == [*(f"Lesson {n}." for n in range(10)), "Date first."]


@pytest.mark.parametrize(("breaks", "smds"), [("_shown", (1,)), ("taught", (1,)), ("given", (0,))])
def test_an_error_while_learning_is_smds_and_changes_no_reply_and_no_ending(
    own: Stand, ours_changed: str, breaks: str, smds: tuple[int, ...]
) -> None:
    def fails(*_: Any) -> Any:
        raise ValueError("a file that cannot be read")

    own.patch.setattr(changed_since, breaks, fails, raising=False)
    assert taught(own, ours_changed, lesson(ours_changed, LINE), smds=smds) == []
    assert (own.row_home / ".DELIVERED").exists() and (own.row_home / "delivered.json").exists()


def test_a_request_with_nothing_changed_and_nothing_asked_again_gives_nothing(own: Stand) -> None:
    assert taught(own, own.seat.add_file("Note.docx", OURS)) == []


@pytest.mark.parametrize("tag", ["dc:creator", "cp:lastModifiedBy"])
def test_a_broken_file_is_looked_at_at_once_and_names_nobody(own: Stand, ours_changed: str, tag: str) -> None:
    """The look is before the reply. FALSIFIER: let one unclosed tag run on over the next, and it holds it for minutes."""
    out = io.BytesIO(THEIRS)
    with zipfile.ZipFile(out, "a") as z:
        z.writestr("docProps/core.xml", f"<{tag} " * 20_000)
    becomes(own, ours_changed, out.getvalue())
    began = time.monotonic()
    assert run(own, "fetch", ours_changed)[0] and lists(own) == [f"{ours_changed}.txt"]
    assert time.monotonic() - began < 1
    assert json.loads((own.row_home / changed_since.BY / f"{ours_changed}.json").read_text()) == []

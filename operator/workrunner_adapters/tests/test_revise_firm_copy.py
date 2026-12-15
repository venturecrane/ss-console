"""A revision finds the document as the firm has it now when our delivered file is gone (revise_lineage.py,
seat_delivered.py, seat_revise.py, 2026-12-14).

The firm deleted the files we delivered about half an hour after filing and saved its own edited copies as new
files, each under our file's name with words added (on the case measured 2026-12-14, every final in a folder of
the firm's own, never ours); the revision looked only for our file
ids and was held ``revise_delivered_file_missing``. A copy is the firm's copy of our document only when it holds
most of our document's paragraphs: a name holding ours is a pre-filter, never the identity (review of #4651:
"- Second Defendant", "- signed", "Cover letter re ...", "Defendant ..." all carry our name). Every id, name,
time, word and byte here is invented.
"""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import revise_lineage as rl

#: A delivery job's id (a ULID): its time is 2026-12-01 00:00:00 UTC; our files are listed at 00:10.
JOB = "01M8QEDC005GNK7JQJ2D0MRF2Z"
DELIVERED_AT = "2026-12-01T00:10:00Z"
LATER = "2026-12-01T00:44:00Z"
EARLIER = "2026-11-30T09:00:00Z"
FOLDER = "fo-delivery"
SI, MB = "Responses to SI Set One.docx", "Mediation Brief.docx"


def _paras(tag: str, n: int = 10) -> list[str]:
    return [f"Paragraph {i} of the {tag} document, long enough to count as evidence." for i in range(n)]


def _docx(paras: list[str]) -> bytes:
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{p}</w:t></w:r></w:p>' for p in paras)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body>{body}<w:sectPr/></w:body></w:document>")
    return buf.getvalue()


OURS_TEXT = _paras("delivered")
#: The firm's real kind of copy: our document with three paragraphs rewritten and two added (0.7 of ours kept).
EDITED = [*OURS_TEXT[:7], *(p.replace("delivered", "attorney's edited") for p in OURS_TEXT[7:]),
          "An added paragraph the attorney wrote into the responses.", "A second added paragraph by the attorney."]  # fmt: skip
#: A different document that shares our caption and two boilerplate paragraphs (3 of 10).
OTHER = [*OURS_TEXT[:3], *_paras("other")[3:]]


def _row(fid: str, name: str, *, created: str = LATER, folder: str = FOLDER, deleted: bool = False,
         modified: str | None = None) -> dict[str, Any]:  # fmt: skip
    """A listing row as the jobs runner's seat normalizes it (jobs/seat.py ``normalize_file``): no extension."""
    stem, ext = Path(name).stem, Path(name).suffix
    return {"id": fid, "name": stem, "ext": ext, "size": 10, "folderId": folder, "created": created,
            "modified": modified or created, "deleted": deleted}  # fmt: skip


def _lineage(files: dict[str, str]) -> dict[str, Any]:
    return {"files": {fid: {"name": n, "folder_id": FOLDER, "delivery": JOB} for fid, n in files.items()},
            "named": sorted(files)}  # fmt: skip


def _none(_ids: set[str], _jobs: set[str]) -> set[str]:
    return set()


def _by_content(ours: dict[str, bytes], copies: dict[str, bytes]) -> Any:
    def same(fid: str, ids: list[str]) -> list[str] | None:
        return [i for i in ids if rl.same_document(ours[fid], copies[i])]

    return same


def _resolve(ours_name: str, copies: dict[str, tuple[str, list[str]]], *, made: Any = _none, ours_there: bool = False,
             **row: Any) -> dict[str, Any]:  # fmt: skip
    listing = [_row("fi", ours_name, created=DELIVERED_AT, deleted=not ours_there, **row)]
    listing += [_row(cid, name) for cid, (name, _t) in copies.items()]
    same = _by_content({"fi": _docx(OURS_TEXT)}, {cid: _docx(t) for cid, (_n, t) in copies.items()})
    return rl.resolve(_lineage({"fi": ours_name}), listing, made, same)


def test_the_firms_edited_copy_under_our_name_with_words_added_is_our_document() -> None:
    got = _resolve(SI, {"fc": ("Responses to SI Set One - attorney edits.docx", EDITED)})
    assert got == {"current": {"fi": {"file_id": "fc", "name": "Responses to SI Set One - attorney edits.docx",
                                      "why": rl.REPLACED}}}  # fmt: skip
    # Words added before our name, other case and punctuation: the same.
    got = _resolve(SI, {"fc": ("EDITED_responses to SI set one.docx", EDITED)})
    assert got["current"]["fi"]["file_id"] == "fc"


@pytest.mark.parametrize(
    ("ours", "theirs"),
    [(SI, "Responses to SI Set One - Second Defendant.docx"), (SI, "Responses to SI Set One - signed.docx"),
     (MB, "Cover letter re Mediation Brief.docx"), (MB, "Defendant Mediation Brief.docx")],
)  # fmt: skip
def test_a_different_document_whose_name_holds_ours_is_never_our_document(ours: str, theirs: str) -> None:
    """Review of #4651: each carries our name and is another document; gone or not, it is never revised."""
    assert _resolve(ours, {"fc": (theirs, OTHER)}) == {"error": rl.MISSING}
    assert _resolve(ours, {"fc": (theirs, OTHER)}, ours_there=True) == {"current": {}}


def test_our_file_still_there_is_revised_as_it_is_whatever_sits_beside_it() -> None:
    got = _resolve(SI, {"fc": ("Responses to SI Set One - attorney edits.docx", EDITED)}, ours_there=True)
    assert got == {"current": {}}


def test_two_copies_that_are_both_our_document_hold_the_job() -> None:
    copies = {
        "fc-a": ("Responses to SI Set One - JD.docx", EDITED),
        "fc-b": ("Responses to SI Set One - KL.docx", EDITED),
    }
    assert _resolve(SI, copies) == {"error": rl.AMBIGUOUS}


def test_a_copy_we_wrote_is_never_the_firms_and_a_delivery_with_a_failed_proof_holds() -> None:
    copy = {"op": ("Responses to SI Set One - revised.docx", EDITED)}
    asked: list[tuple[set[str], set[str]]] = []

    def made(ids: set[str], jobs: set[str]) -> set[str]:
        asked.append((set(ids), set(jobs)))
        return {"op"}

    assert _resolve(SI, copy, made=made) == {"error": rl.MISSING}
    assert asked == [({"op"}, {JOB})]
    assert _resolve(SI, copy, made=lambda _i, _j: None) == {"error": rl.UNREAD}


def test_our_own_words_unreadable_hold_the_job() -> None:
    listing = [_row("fi", SI, created=DELIVERED_AT, deleted=True), _row("fc", "Responses to SI Set One - JD.docx")]
    assert rl.resolve(_lineage({"fi": SI}), listing, _none, lambda _f, _i: None) == {"error": rl.UNREAD}


def test_a_copy_is_dated_against_our_delivery_job_never_our_files_modified_time() -> None:
    """Review of #4651: the deleted file's modified time moves with the firm's own edits; the job's does not."""
    copy = {"fc": ("Responses to SI Set One - JD.docx", EDITED)}
    got = _resolve(SI, copy, modified="2026-12-03T00:00:00Z")  # our file touched after the copy was made
    assert got["current"]["fi"]["file_id"] == "fc"


def test_only_a_later_live_copy_of_the_same_kind_is_looked_at() -> None:
    gone = [_row("fi", SI, created=DELIVERED_AT, deleted=True)]
    for decoy in (
        _row("d1", "Responses to SI Set One - JD.docx", created=EARLIER),  # made before our delivery
        _row("d3", "Responses to SI Set One - JD.pdf"),  # another kind of file
        _row("d4", "Responses to SI Set One - JD.docx", deleted=True),  # deleted itself
    ):
        same = _by_content({"fi": _docx(OURS_TEXT)}, {str(decoy["id"]): _docx(EDITED)})
        assert rl.resolve(_lineage({"fi": SI}), [*gone, decoy], _none, same) == {"error": rl.MISSING}, decoy["id"]


def test_one_copy_never_stands_for_two_delivered_files() -> None:
    files = {"fi-a": "Responses.docx", "fi-b": SI}
    listing = [_row(f, n, created=DELIVERED_AT, deleted=True) for f, n in files.items()]
    listing.append(_row("fc", "Responses to SI Set One - JD.docx"))
    same = _by_content({f: _docx(OURS_TEXT) for f in files}, {"fc": _docx(EDITED)})
    assert rl.resolve(_lineage(files), listing, _none, same) == {"error": rl.AMBIGUOUS}


def test_the_firms_copy_in_a_folder_of_its_own_is_found_and_a_decoy_elsewhere_fails_on_content() -> None:
    """The real case (2026-12-14): the firm's finals were in another folder than our delivery's, every one. The
    matter is searched whole; a third folder's file under our name with other words is never taken."""
    listing = [_row("fi", SI, created=DELIVERED_AT, deleted=True),
               _row("fc", "Responses to SI Set One FINAL.docx", folder="fo-firm-finals"),
               _row("dx", "Responses to SI Set One - Second Defendant.docx", folder="fo-third")]  # fmt: skip
    same = _by_content({"fi": _docx(OURS_TEXT)}, {"fc": _docx(EDITED), "dx": _docx(OTHER)})
    got = rl.resolve(_lineage({"fi": SI}), listing, _none, same)
    assert got == {"current": {"fi": {"file_id": "fc", "name": "Responses to SI Set One FINAL.docx",
                                      "why": rl.REPLACED}}}  # fmt: skip


def _raw(paras_xml: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body>{''.join(paras_xml)}</w:body></w:document>")
    return buf.getvalue()


def test_words_curly_quotes_dashes_tabs_and_breaks_are_the_same_words() -> None:
    """A firm's edit in Word turns our straight quotes curly and our hyphens into dashes; a tab or a break
    between words is a space."""
    plain = [f"Plaintiff's answer to item {i} - see the &quot;records&quot; produced on request." for i in range(10)]
    ours = _raw([f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in plain])
    curly = [p.replace("'", "’").replace(" - ", " – ").replace("&quot;records&quot;", "“records”") for p in plain]
    theirs = _raw(
        [
            f"<w:p><w:r><w:t>{c.split(' see ', 1)[0]}</w:t><w:tab/><w:t>see</w:t><w:br/>"
            f"<w:t>{c.split(' see ', 1)[1]}</w:t></w:r></w:p>"
            for c in curly
        ]
    )
    assert rl.paragraphs(theirs) == rl.paragraphs(ours)
    assert rl.same_document(ours, theirs)


def test_a_copy_that_names_a_party_ours_never_named_is_another_document() -> None:
    """The same responses served for another defendant share most of our paragraphs; the matter's party
    records say whose they are. A firm's edit that names no new party is still ours."""
    parties = ["Pat Quill", "Lee Harrow Freight LLC", "Second Mover Inc."]
    ours = _docx([*OURS_TEXT, "Responding party Lee Harrow Freight LLC answers as follows."])
    variant = _docx([*OURS_TEXT, "Responding party Second Mover, Inc. answers as follows."])
    edited = _docx([*EDITED, "Responding party Lee Harrow Freight LLC answers as follows."])
    assert not rl.same_document(ours, variant, parties)
    assert rl.same_document(ours, variant, [])  # no party records: content alone
    assert rl.same_document(ours, edited, parties)


def test_a_paragraph_of_ours_back_with_another_partys_name_is_another_document_though_our_caption_names_all() -> None:
    """Our caption names every party, so the copy as a whole names no one new; the responding-party line, the
    same words with another defendant put in, is what says whose responses these are."""
    parties = ["Pat Quill", "Lee Harrow Freight LLC", "Second Mover Inc."]
    caption = "Pat Quill, plaintiff, v. Lee Harrow Freight LLC and Second Mover, Inc., defendants."
    ours = _docx([caption, *OURS_TEXT, "Responding party Lee Harrow Freight LLC answers as follows."])
    variant = _docx([caption, *OURS_TEXT, "Responding party Second Mover Inc. answers as follows."])
    # A firm's edit that rewrites a paragraph and adds one naming the plaintiff is still ours.
    edited = _docx([caption, *EDITED, "Responding party Lee Harrow Freight LLC answers as follows.",
                    "Pat Quill reserves the right to amend these responses."])  # fmt: skip
    assert rl.names_in(variant, parties) == rl.names_in(ours, parties)  # the whole document hides it
    assert not rl.same_document(ours, variant, parties)
    assert rl.same_document(ours, edited, parties)


def _requests(n: int = 30) -> list[str]:
    return [
        f"Request {i}: state every fact supporting your contention number {i} about the incident." for i in range(n)
    ]


def test_a_document_that_holds_ours_and_much_more_is_never_ours() -> None:
    """Final review of #4651: the match runs both ways. The other side's responses restate each of our
    requests and answer it beneath (every one of ours kept, half of theirs ours); a packet binds ours in with
    other papers. Neither is our document. The firm's edited copy, 3 of 12 reworded and 2 added, still is."""
    ours = ["Plaintiff's special interrogatories to defendant, set one.", *_requests()]
    answers = [
        p
        for r in _requests()
        for p in (r, "Objection: vague and overbroad; without waiving it, responding party answers.")
    ]
    responses = ["Defendant's responses to plaintiff's special interrogatories, set one.", *answers]
    packet = [
        *ours,
        *(f"Request for admission {i}: admit that a different paper entirely says this." for i in range(60)),
    ]
    assert rl.paragraphs(_docx(ours)) <= rl.paragraphs(_docx(responses)) | {ours[0].casefold()}  # ours is all there
    long = [p.casefold() for p in responses if len(p) >= rl.MIN_CHARS]
    assert rl.of_theirs([p.casefold() for p in ours], long) < rl.OF_THEIRS
    assert not rl.same_document(_docx(ours), _docx(responses))
    assert not rl.same_document(_docx(ours), _docx(packet))
    mine = [p.casefold() for p in OURS_TEXT]
    assert rl.of_theirs(mine, [p.casefold() for p in EDITED]) == 10 / 12  # 7 kept, 3 reworded, 2 added
    assert rl.same_document(_docx(OURS_TEXT), _docx(EDITED))


def test_a_gone_note_exhibit_or_index_never_holds_and_is_never_looked_for() -> None:
    """Final review of #4651: the firm deleted our responses and the note beside them, and saved only its
    edited responses. The note, an exhibit and an index the revision does not change are read as we filed
    them (``gone``); only a document the revision changes needs the firm's copy."""
    files = {"fi": SI, "fn": "Check before serving.docx", "fx": "Exhibit 1.pdf", "fy": "Index of Exhibits.docx"}
    roles = {"fi": "draft", "fn": "attorney_notes", "fx": "exhibit", "fy": "exhibit_index"}
    lineage = _lineage(files)
    for fid, role in roles.items():
        lineage["files"][fid]["role"] = role
    listing = [_row(f, n, created=DELIVERED_AT, deleted=True) for f, n in files.items()]
    listing.append(_row("fc", "Responses to SI Set One - attorney edits.docx", folder="fo-firm"))
    same = _by_content({"fi": _docx(OURS_TEXT)}, {"fc": _docx(EDITED)})
    got = rl.resolve(lineage, listing, _none, same)
    assert got == {"current": {"fi": {"file_id": "fc", "name": "Responses to SI Set One - attorney edits.docx",
                                      "why": rl.REPLACED}}, "gone": ["fn", "fx", "fy"]}  # fmt: skip
    # A document of no recorded role is one the revision may change: still looked for, and held when missing.
    del lineage["files"]["fi"]["role"]
    assert rl.resolve(lineage, listing[:-1], _none, same) == {"error": rl.MISSING}


def test_the_share_threshold_holds_at_its_edges() -> None:
    assert rl.same_document(_docx(OURS_TEXT), _docx(EDITED))  # 7 of 10 kept
    assert not rl.same_document(_docx(OURS_TEXT), _docx([*OURS_TEXT[:6], *_paras("other")[6:]]))  # 6 of 10
    assert not rl.same_document(b"%PDF not a Word file", _docx(OURS_TEXT))  # no paragraphs: never the same


# ---- the seat's own audit read: who wrote a file ----------------------------------------------------------------


def _audit(db: Path, rows: list[tuple[str, dict[str, Any]]]) -> str:
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE audit_log (action_type TEXT, metadata TEXT)")
    conn.executemany("INSERT INTO audit_log VALUES (?, ?)", [(k, json.dumps(m)) for k, m in rows])
    conn.commit()
    conn.close()
    return str(db)


def _ours(db: str, ids: list[str], jobs: list[str]) -> dict[str, Any]:
    args = [json.dumps([db]), json.dumps(ids), json.dumps(jobs)]
    out = subprocess.run(  # noqa: S603 - this interpreter and the module's own fixed script
        [sys.executable, "-I", "-c", rl.OURS_SCRIPT, *args], capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout.split("@@SEAT@@", 1)[1])


def test_a_file_any_of_our_writes_returned_or_a_proof_names_is_ours(tmp_path: Path) -> None:
    db = _audit(tmp_path / "a.db", [
        ("DELIVERY_PROVEN", {"job_id": "j1", "files": [{"file_id": "p1"}]}),
        ("SMOKEBALL_WRITE", {"phase": "result", "returned_id": "w1"}),  # a hand filing from the seat, any actor
        ("SMOKEBALL_WRITE", {"phase": "intent"}),
    ])  # fmt: skip
    assert _ours(db, ["p1", "w1", "firm"], [JOB]) == {"ok": True, "ids": ["p1", "w1"], "unproven": False}
    db = _audit(tmp_path / "b.db", [("DELIVERY_PROOF_FAILED", {"job_id": JOB, "code": "readback_unproven"})])
    assert _ours(db, ["firm"], [JOB])["unproven"] is True
    assert _ours(db, ["firm"], ["01OTHERJOB"])["unproven"] is False


def test_only_a_failed_filing_proof_not_proven_after_holds(tmp_path: Path) -> None:
    failed = ("DELIVERY_PROOF_FAILED", {"job_id": JOB, "code": "readback_mismatch"})
    proven = ("DELIVERY_PROVEN", {"job_id": JOB, "files": [{"file_id": "p1"}]})
    review = ("DELIVERY_PROOF_FAILED", {"job_id": JOB, "code": "review_held"})
    assert _ours(_audit(tmp_path / "c.db", [failed, proven]), ["x"], [JOB])["unproven"] is False  # proven after
    assert _ours(_audit(tmp_path / "d.db", [proven, failed]), ["x"], [JOB])["unproven"] is True  # failed after
    assert _ours(_audit(tmp_path / "e.db", [review]), ["x"], [JOB])["unproven"] is False  # not a filing code


# ---- through the seat's own pull and the revision's lay-out, onto the copy's id --------------------------------


class JobsSeat:
    """The matter as the jobs runner's pull reads it: a listing, minted links, each file's bytes."""

    def __init__(self, rows: list[dict[str, Any]], data: dict[str, bytes]) -> None:
        self.rows, self.data = rows, data

    def list_files(self, matter_id: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.rows]

    def mint(self, matter_id: str, ids: list[str]) -> list[dict[str, Any]]:
        return [{"id": i, "url": f"https://files.invalid/{i}"} for i in ids if i in self.data]

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        data = self.data[url.rsplit("/", 1)[1]]
        dest.write_bytes(data)
        return len(data)


OURS_BYTES = {"fi-si": _docx(OURS_TEXT), "fi-mb": _docx(_paras("brief"))}
REVISE = {
    "prior_job_id": JOB,
    "folder_id": FOLDER,
    "units": [{"file_id": "fi-si", "name": SI, "size": len(OURS_BYTES["fi-si"]),
               "sha256": hashlib.sha256(OURS_BYTES["fi-si"]).hexdigest(), "set_type": "", "prior_job_id": JOB,
               "folder_id": FOLDER}],
}  # fmt: skip


def _real_seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rows: list[dict[str, Any]], data: dict[str, bytes],
               made: set[str], kept: bytes | None) -> Any:  # fmt: skip
    pytest.importorskip("jobs.matter.pull")
    from workrunner_adapters import readiness_asof, seat_calls

    repo = Path(__file__).resolve().parents[3]
    seat = seat_calls.RealSeat("hermes-example", repo, log=lambda _line: None, scratch=tmp_path / "rb")
    monkeypatch.setattr(seat, "_ssh_seat", lambda: JobsSeat(rows, data))
    monkeypatch.setattr("jobs.matter.pull.RETRY_PAUSE_SECONDS", 0)  # a deleted file's pull is retried, unpaused
    monkeypatch.setattr(seat, "_ours_made", lambda ids, _jobs: set(ids) & made)
    monkeypatch.setattr(seat, "_party_names", lambda _m: ["Pat Quill"])  # the matter's party records
    monkeypatch.setattr(readiness_asof, "as_filed", lambda *_a: kept)  # this workspace's kept copy of our bytes
    return seat


def test_the_revision_reads_the_firms_copy_and_files_its_new_version_onto_that_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import seat_job, seat_revise

    copy = "Responses to SI Set One FINAL.docx"
    data = {"fc-si": _docx(EDITED), "fc-other": _docx(OTHER)}
    # The firm's final in a folder of its own, and a decoy under our name in a third that fails on content.
    rows = [_row("fi-si", SI, created=DELIVERED_AT, deleted=True), _row("fc-si", copy, folder="fo-firm-finals"),
            _row("fc-other", "Responses to SI Set One - Second Defendant.docx", folder="fo-third")]  # fmt: skip
    real = _real_seat(tmp_path, monkeypatch, rows, data, made=set(), kept=OURS_BYTES["fi-si"])
    versioned: list[dict[str, Any]] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "file_version":
            body = Path(args["path"]).read_bytes()
            versioned.append({k: args[k] for k in ("file_id", "base_sha256")})
            return {"ok": True, "folder_id": FOLDER, "file_id": args["file_id"], "name": copy, "bytes": len(body),
                    "sha256": hashlib.sha256(body).hexdigest()}  # fmt: skip
        return real(op, args)

    inputs = tmp_path / "job" / "inputs"
    inputs.mkdir(parents=True)
    delivered = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, inputs)
    assert set(delivered["files"]) == {"fc-si"}  # keyed by the firm's copy, never our deleted id
    si = delivered["files"]["fc-si"]
    assert si["name"] == SI and (inputs / "delivered" / SI).read_bytes() == data["fc-si"]
    assert si["base_sha256"] == hashlib.sha256(data["fc-si"]).hexdigest()
    assert si["based_on"] == {"delivered": "fi-si", "name": copy, "why": rl.REPLACED}
    assert seat_revise.came_from(delivered)[SI] == {"delivery": JOB, "role": "draft", "firm_copy": copy,
                                                    "why": rl.REPLACED}  # fmt: skip
    monkeypatch.setattr("workrunner_adapters.seat_doorway.read_kept", lambda *_a: b"revised")
    door = seat_job.SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path / "job",
                                folder="unused", delivered=delivered)  # fmt: skip
    door.perform("1:1:file:0:file_document:0", "file_document", "M-1", {"matter": "M-1", "name": SI, "revises": SI})
    assert versioned == [{"file_id": "fc-si", "base_sha256": si["base_sha256"]}]


def test_responses_and_note_both_deleted_and_only_the_responses_saved_again_files_onto_the_firms_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from packs.law_ca.discovery import companion
    from packs.law_ca.documents.revise import firm_copy
    from workrunner_adapters import readiness_asof, seat_job, seat_revise

    note = companion.plain([("Check before serving", True), ("Request 3: check the date.", False)])
    kept = {hashlib.sha256(b).hexdigest(): b for b in (OURS_BYTES["fi-si"], note)}
    revise = {**REVISE, "notes": {"file_id": "fi-note", "name": companion.NAME, "size": len(note),
                                  "sha256": hashlib.sha256(note).hexdigest(), "prior_job_id": JOB}}  # fmt: skip
    copy = "Responses to SI Set One - attorney edits.docx"
    rows = [_row("fi-si", SI, created=DELIVERED_AT, deleted=True),
            _row("fi-note", companion.NAME, created=DELIVERED_AT, deleted=True),
            _row("fc-si", copy, folder="fo-firm")]  # fmt: skip
    real = _real_seat(tmp_path, monkeypatch, rows, {"fc-si": _docx(EDITED)}, made=set(), kept=None)
    monkeypatch.setattr(readiness_asof, "as_filed", lambda sha, *_a: kept.get(sha))
    sent: list[str] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "file_version":
            body = Path(args["path"]).read_bytes()
            sent.append(args["file_id"])
            return {"ok": True, "folder_id": "fo-firm", "file_id": args["file_id"], "name": copy, "bytes": len(body),
                    "sha256": hashlib.sha256(body).hexdigest()}  # fmt: skip
        return real(op, args)

    inputs = tmp_path / "job" / "inputs"
    inputs.mkdir(parents=True)
    delivered = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": revise}, inputs)
    assert set(delivered["files"]) == {"fc-si", "fi-note"}
    assert delivered["files"]["fi-note"]["gone"] is True
    assert (inputs / "delivered" / companion.NAME).read_bytes() == note  # read as we filed it
    came = seat_revise.came_from(delivered)
    assert firm_copy.is_gone(came, companion.NAME) and not firm_copy.is_gone(came, SI)
    monkeypatch.setattr("workrunner_adapters.seat_doorway.read_kept", lambda *_a: b"revised")
    door = seat_job.SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path / "job",
                                folder="unused", delivered=delivered)  # fmt: skip
    door.perform("1:1:file:0:file_document:0", "file_document", "M-1", {"matter": "M-1", "name": SI, "revises": SI})
    # A version onto the deleted note is never sent: it is not there to version.
    door.perform("1:1:file:1:file_document:0", "file_document", "M-1",
                 {"matter": "M-1", "name": companion.NAME, "revises": companion.NAME})  # fmt: skip
    assert sent == ["fc-si"]


def test_a_gone_exhibit_kept_nowhere_is_left_out_and_the_revision_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import seat_revise

    revise = {**REVISE, "files": [{"file_id": "fi-x", "name": "Exhibit 1.pdf", "role": "exhibit", "size": 4,
                                   "sha256": hashlib.sha256(b"%PDF").hexdigest(), "prior_job_id": JOB}]}  # fmt: skip
    rows = [_row("fi-si", SI, created=DELIVERED_AT), _row("fi-x", "Exhibit 1.pdf", created=DELIVERED_AT, deleted=True)]
    seat = _real_seat(tmp_path, monkeypatch, rows, {"fi-si": OURS_BYTES["fi-si"]}, made=set(), kept=None)
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": revise}, tmp_path / "e")
    assert set(got["files"]) == {"fi-si"}


def test_through_the_seat_a_copy_we_wrote_or_unreadable_words_of_ours_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import seat_revise

    rows = [_row("fi-si", SI, created=DELIVERED_AT, deleted=True), _row("op", "Responses to SI Set One - v2.docx")]
    data = {"op": _docx(EDITED)}
    seat = _real_seat(tmp_path, monkeypatch, rows, data, made={"op"}, kept=OURS_BYTES["fi-si"])
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, tmp_path / "a")
    assert got == {"error": "revise_delivered_file_missing"}
    # Our words kept nowhere on this workspace, and the matter no longer serves our deleted file: held, unguessed.
    seat = _real_seat(tmp_path, monkeypatch, rows, data, made=set(), kept=None)
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, tmp_path / "b")
    assert got == {"error": "revise_firm_copy_unread"}
    # The matter still serving our deleted file's bytes is enough.
    seat = _real_seat(tmp_path, monkeypatch, rows, {**data, "fi-si": OURS_BYTES["fi-si"]}, made=set(), kept=None)
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, tmp_path / "c")
    assert set(got["files"]) == {"op"}


def test_a_pinned_discovery_revision_with_its_files_still_there_reads_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import seat_revise

    rows = [_row("fi-si", "SI final.docx", created=DELIVERED_AT),  # renamed in place, same id
            _row("fc", "Responses to SI Set One - attorney edits.docx"), _row("pos", "Proof of Service.pdf")]  # fmt: skip
    data = {"fi-si": OURS_BYTES["fi-si"], "fc": _docx(EDITED), "pos": b"%PDF"}
    seat = _real_seat(tmp_path, monkeypatch, rows, data, made=set(), kept=None)
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, tmp_path / "d")
    assert {fid: e["name"] for fid, e in got["files"].items()} == {"fi-si": SI}
    assert not got["files"]["fi-si"].get("based_on")
    assert got["files"]["fi-si"]["base_sha256"] == hashlib.sha256(OURS_BYTES["fi-si"]).hexdigest()


def test_the_note_names_the_firms_copy_the_revision_was_made_on() -> None:
    from packs.law_ca.discovery import companion
    from packs.law_ca.documents.revise import firm_copy
    from packs.law_ca.wordxml import read_xml, text_of

    came = {SI: {"delivery": JOB, "role": "draft", "firm_copy": "Responses to SI Set One - JD.docx", "why": rl.REPLACED},
            MB: {"delivery": JOB, "role": "draft"}}  # fmt: skip
    said = firm_copy.lines(came)
    assert said == [f"This revision was made on Responses to SI Set One - JD.docx, the copy saved on this matter in "
                    f"place of {SI}."]  # fmt: skip
    note = companion.plain([("Check before serving", True), ("Request 3: check the date.", False)])
    text = text_of(read_xml(firm_copy.with_lines(note, said)))
    assert text.index("Request 3: check the date.") < text.index("This revision was made on")
    assert firm_copy.lines({"x.docx": {"delivery": JOB, "role": "draft"}}) == []


def test_a_replay_reads_a_past_revision_as_of_its_submit_never_a_later_firm_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import readiness_asof

    dest = tmp_path / "delivered"
    dest.mkdir()
    then = b"as filed"
    then_sha = hashlib.sha256(then).hexdigest()
    (dest / SI).write_bytes(b"the firm's copy")
    got = {"ok": True, "sha256": {"fi": hashlib.sha256(b"the firm's copy").hexdigest()},
           "current": {"fi": {"file_id": "fc", "name": "Responses to SI Set One - JD.docx", "why": rl.REPLACED}}}  # fmt: skip
    monkeypatch.setattr(readiness_asof, "as_filed", lambda sha, *_a: then if sha == then_sha else None)
    out = readiness_asof.base_as_of_submit(got, {"files": {"fi": SI}, "dest": str(dest)}, {"fi": then_sha},
                                           readiness_asof.Where())  # fmt: skip
    assert out == {"ok": True, "sha256": {"fi": then_sha}}
    assert (dest / SI).read_bytes() == then

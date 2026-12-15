"""A revision finds the document as the firm has it now when our delivered file is gone or superseded
(revise_lineage.py, seat_revise.py, 2026-12-14).

The firm deleted the files we delivered about half an hour after filing and saved its own edited copies as new
files in the same folder, each under our file's name with words added; the revision looked only for our file
ids and was held ``revise_delivered_file_missing``. Every id, name, time and byte here is invented.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import revise_lineage as rl

#: A delivery job's id (a ULID): its time is 2026-12-01 00:00:00 UTC, and our files are listed at 00:10.
JOB = "01M8QEDC005GNK7JQJ2D0MRF2Z"
DELIVERED_AT = "2026-12-01T00:10:00Z"
LATER = "2026-12-01T00:44:00Z"
EARLIER = "2026-11-30T09:00:00Z"
FOLDER = "fo-delivery"
OURS = {"fi-si": "Responses SI 1.docx", "fi-rfa": "Responses RFA 1.docx"}


def _row(fid: str, name: str, *, created: str = LATER, folder: str = FOLDER, deleted: bool = False) -> dict[str, Any]:
    """A listing row as the jobs runner's seat normalizes it (jobs/seat.py ``normalize_file``): no extension."""
    stem, ext = Path(name).stem, Path(name).suffix
    return {"id": fid, "name": stem, "ext": ext, "size": 10, "folderId": folder, "created": created,
            "modified": created, "deleted": deleted}  # fmt: skip


def _ours(*, deleted: bool) -> list[dict[str, Any]]:
    return [_row(fid, name, created=DELIVERED_AT, deleted=deleted) for fid, name in OURS.items()]


def _lineage(files: dict[str, str] = OURS) -> dict[str, Any]:
    return {"files": {fid: {"name": n, "folder_id": FOLDER, "delivery": JOB} for fid, n in files.items()},
            "named": sorted(files)}  # fmt: skip


def _none(_ids: set[str]) -> set[str]:
    return set()


def test_each_deleted_file_is_found_in_the_firms_suffixed_copy() -> None:
    listing = [*_ours(deleted=True), _row("fc-si", "Responses SI 1 - attorney edits.docx"),
               _row("fc-rfa", "RESPONSES_RFA_1 (rev).docx")]  # fmt: skip
    got = rl.resolve(_lineage(), listing, _none)
    assert got == {"current": {
        "fi-si": {"file_id": "fc-si", "name": "Responses SI 1 - attorney edits.docx", "why": rl.REPLACED},
        "fi-rfa": {"file_id": "fc-rfa", "name": "RESPONSES_RFA_1 (rev).docx", "why": rl.REPLACED},
    }}  # fmt: skip


def test_a_file_gone_from_the_listing_altogether_is_dated_by_its_delivery_job() -> None:
    listing = [_row("fc-si", "Edited Responses SI 1.docx"), _row("fc-rfa", "Responses RFA 1 v2.docx")]
    lineage = _lineage()
    got = rl.resolve(lineage, listing, _none)
    assert {k: v["file_id"] for k, v in got["current"].items()} == {"fi-si": "fc-si", "fi-rfa": "fc-rfa"}


def test_two_candidate_copies_of_a_gone_file_hold_the_job() -> None:
    listing = [*_ours(deleted=True), _row("fc-si", "Responses SI 1 - JD.docx"), _row("fc-si2", "Responses SI 1 - KL.docx"),
               _row("fc-rfa", "Responses RFA 1 - JD.docx")]  # fmt: skip
    assert rl.resolve(_lineage(), listing, _none) == {"error": rl.AMBIGUOUS}


def test_a_copy_the_operator_made_is_never_the_firms() -> None:
    listing = [*_ours(deleted=True), _row("op-si", "Responses SI 1 - revised.docx"),
               _row("fc-rfa", "Responses RFA 1 - JD.docx")]  # fmt: skip
    asked: list[set[str]] = []

    def made(ids: set[str]) -> set[str]:
        asked.append(set(ids))
        return {"op-si"}

    assert rl.resolve(_lineage(), listing, made) == {"error": rl.MISSING}
    assert asked == [{"op-si", "fc-rfa"}]
    # And a file a delivery of this revision names is never a candidate, whatever it is called.
    named = {**_lineage(), "named": [*OURS, "fi-other"]}
    listing = [*_ours(deleted=True), _row("fi-other", "Responses SI 1 exhibit.docx"),
               _row("fc-rfa", "Responses RFA 1 - JD.docx")]  # fmt: skip
    assert rl.resolve(named, listing, _none) == {"error": rl.MISSING}


def test_who_made_a_copy_unread_is_never_guessed() -> None:
    listing = [
        *_ours(deleted=True),
        _row("fc-si", "Responses SI 1 - JD.docx"),
        _row("fc-rfa", "Responses RFA 1 x.docx"),
    ]
    assert rl.resolve(_lineage(), listing, lambda _ids: None) == {"error": rl.UNREAD}


def test_only_a_later_copy_of_the_same_kind_in_the_same_folder_with_our_name_as_whole_words() -> None:
    gone = [_row("fi-si", "Responses SI 1.docx", created=DELIVERED_AT, deleted=True)]
    lineage = _lineage({"fi-si": "Responses SI 1.docx"})
    for decoy in (
        _row("d1", "Responses SI 1 - JD.docx", created=EARLIER),  # made before our delivery
        _row("d2", "Responses SI 1 - JD.docx", folder="fo-other"),  # another folder
        _row("d3", "Responses SI 1 - JD.pdf"),  # another kind of file: no new version of it can be filed
        _row("d4", "Responses SI 10.docx"),  # another set: "1" is not "10"
        _row("d5", "Responses SI 1 - JD.docx", deleted=True),  # deleted itself
    ):
        assert rl.resolve(lineage, [*gone, decoy], _none) == {"error": rl.MISSING}, decoy["id"]


def test_a_file_renamed_in_place_keeps_its_id_and_is_read_as_today() -> None:
    renamed = [_row("fi-si", "SI responses FINAL.docx", created=DELIVERED_AT)]
    assert rl.resolve(_lineage({"fi-si": "Responses SI 1.docx"}), renamed, _none) == {"current": {}}


def test_a_newer_firm_copy_beside_ours_is_used_only_when_it_is_the_one() -> None:
    lineage = _lineage({"fi-si": "Responses SI 1.docx"})
    ours = [_row("fi-si", "Responses SI 1.docx", created=DELIVERED_AT)]
    one = rl.resolve(lineage, [*ours, _row("fc-si", "Responses SI 1 (JD).docx")], _none)
    assert one == {"current": {"fi-si": {"file_id": "fc-si", "name": "Responses SI 1 (JD).docx", "why": rl.NEWER}}}
    two = [*ours, _row("fc-a", "Responses SI 1 (JD).docx"), _row("fc-b", "Responses SI 1 (KL).docx")]
    assert rl.resolve(lineage, two, _none) == {"current": {}}  # ours, as before


def test_one_copy_never_stands_for_two_delivered_files() -> None:
    files = {"fi-a": "Responses.docx", "fi-b": "Responses SI 1.docx"}
    listing = [_row(f, n, created=DELIVERED_AT, deleted=True) for f, n in files.items()]
    listing.append(_row("fc", "Responses SI 1 - JD.docx"))
    assert rl.resolve(_lineage(files), listing, _none) == {"error": rl.AMBIGUOUS}


# ---- through the seat's own pull and the revision's lay-out, onto the copy's id --------------------------------


def _docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml", f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
        )
    return buf.getvalue()


class JobsSeat:
    """The matter as the jobs runner's pull reads it: a listing, minted links, each file's bytes."""

    def __init__(self, rows: list[dict[str, Any]], data: dict[str, bytes]) -> None:
        self.rows, self.data = rows, data

    def list_files(self, matter_id: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.rows]

    def mint(self, matter_id: str, ids: list[str]) -> list[dict[str, Any]]:
        return [{"id": i, "url": f"https://files.invalid/{i}"} for i in ids]

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        data = self.data[url.rsplit("/", 1)[1]]
        dest.write_bytes(data)
        return len(data)


def _real_seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, jobs_seat: JobsSeat, made: set[str]) -> Any:
    pytest.importorskip("jobs.matter.pull")
    from workrunner_adapters import seat_calls

    repo = Path(__file__).resolve().parents[3]
    seat = seat_calls.RealSeat("hermes-example", repo, log=lambda _line: None, scratch=tmp_path / "rb")
    monkeypatch.setattr(seat, "_ssh_seat", lambda: jobs_seat)
    monkeypatch.setattr(seat, "_operator_filed", lambda ids: set(ids) & made)
    return seat


REVISE = {
    "prior_job_id": JOB,
    "folder_id": FOLDER,
    "units": [{"file_id": fid, "name": name, "size": 9, "sha256": "s", "set_type": "", "prior_job_id": JOB,
               "folder_id": FOLDER} for fid, name in OURS.items()],
}  # fmt: skip


def test_the_revision_reads_the_firms_copy_and_files_its_new_version_onto_that_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import seat_job, seat_revise

    copies = {"fc-si": "Responses SI 1 - attorney edits.docx", "fc-rfa": "Responses RFA 1 - attorney edits.docx"}
    data = {fid: _docx(f"the firm's own words in {fid}") for fid in copies}
    rows = [*_ours(deleted=True), *(_row(fid, name) for fid, name in copies.items())]
    real = _real_seat(tmp_path, monkeypatch, JobsSeat(rows, data), made=set())
    versioned: list[dict[str, Any]] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "file_version":
            body = Path(args["path"]).read_bytes()
            versioned.append({k: args[k] for k in ("file_id", "base_sha256")})
            return {"ok": True, "folder_id": FOLDER, "file_id": args["file_id"], "name": copies[args["file_id"]],
                    "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}  # fmt: skip
        return real(op, args)

    inputs = tmp_path / "job" / "inputs"
    inputs.mkdir(parents=True)
    delivered = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, inputs)
    assert set(delivered["files"]) == {"fc-si", "fc-rfa"}  # keyed by the firm's copies, never our deleted ids
    si = delivered["files"]["fc-si"]
    assert si["name"] == "Responses SI 1.docx"  # laid out under the name the drafter knows it by
    assert si["base_sha256"] == hashlib.sha256(data["fc-si"]).hexdigest()
    assert (inputs / "delivered" / "Responses SI 1.docx").read_bytes() == data["fc-si"]
    assert si["based_on"] == {"delivered": "fi-si", "name": copies["fc-si"], "why": rl.REPLACED}
    assert seat_revise.came_from(delivered)["Responses SI 1.docx"] == {
        "delivery": JOB, "role": "draft", "firm_copy": copies["fc-si"], "why": rl.REPLACED}  # fmt: skip

    monkeypatch.setattr("workrunner_adapters.seat_doorway.read_kept", lambda *_a: b"revised")
    door = seat_job.SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path / "job",
                                folder="unused", delivered=delivered)  # fmt: skip
    payload = {"matter": "M-1", "name": "Responses SI 1.docx", "revises": "Responses SI 1.docx"}
    door.perform("1:1:file:0:file_document:0", "file_document", "M-1", payload)
    assert versioned == [{"file_id": "fc-si", "base_sha256": si["base_sha256"]}]


def test_through_the_seat_two_copies_hold_and_an_operator_copy_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import seat_revise

    two = [*_ours(deleted=True), _row("fc-1", "Responses SI 1 - a.docx"), _row("fc-2", "Responses SI 1 - b.docx"),
           _row("fc-rfa", "Responses RFA 1 - a.docx")]  # fmt: skip
    seat = _real_seat(tmp_path, monkeypatch, JobsSeat(two, {}), made=set())
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, tmp_path / "a")
    assert got == {"error": "revise_firm_copy_ambiguous"}
    mine = [*_ours(deleted=True), _row("op-si", "Responses SI 1 - a.docx"), _row("fc-rfa", "Responses RFA 1 - a.docx")]
    seat = _real_seat(tmp_path, monkeypatch, JobsSeat(mine, {}), made={"op-si"})
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, tmp_path / "b")
    assert got == {"error": "revise_delivered_file_missing"}


def test_through_the_seat_a_file_renamed_in_place_is_read_by_its_own_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import seat_revise

    data = {fid: _docx(fid) for fid in OURS}
    rows = [
        _row("fi-si", "SI final.docx", created=DELIVERED_AT),
        _row("fi-rfa", "RFA final.docx", created=DELIVERED_AT),
    ]
    seat = _real_seat(tmp_path, monkeypatch, JobsSeat(rows, data), made=set())
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, tmp_path / "c")
    assert set(got["files"]) == set(OURS) and not any(e.get("based_on") for e in got["files"].values())
    assert got["files"]["fi-si"]["base_sha256"] == hashlib.sha256(data["fi-si"]).hexdigest()


def test_the_note_names_the_firms_copy_the_revision_was_made_on() -> None:
    from packs.law_ca.discovery import companion
    from packs.law_ca.documents.revise import firm_copy
    from packs.law_ca.wordxml import read_xml, text_of

    came = {"Responses SI 1.docx": {"delivery": JOB, "role": "draft", "firm_copy": "Responses SI 1 - JD.docx",
                                    "why": rl.NEWER},
            "Responses RFA 1.docx": {"delivery": JOB, "role": "draft"}}  # fmt: skip
    said = firm_copy.lines(came)
    assert said == ["This revision was made on Responses SI 1 - JD.docx, the newer copy of Responses SI 1.docx "
                    "saved in this folder."]  # fmt: skip
    note = companion.plain([("Check before serving", True), ("Request 3: check the date.", False)])
    text = text_of(read_xml(firm_copy.with_lines(note, said)))
    assert text.index("Request 3: check the date.") < text.index("This revision was made on")
    assert firm_copy.lines({"x.docx": {"delivery": JOB, "role": "draft"}}) == []


def test_a_pinned_discovery_revision_with_its_files_still_there_reads_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import seat_revise

    data = {fid: _docx(fid) for fid in OURS}
    rows = [*_ours(deleted=False), _row("fc-pos", "Proof of Service.pdf"), _row("fc-x", "Letter to counsel.docx")]
    seat = _real_seat(tmp_path, monkeypatch, JobsSeat(rows, data), made=set())
    got = seat_revise.lay_out_delivered(seat, {"matter_id": "m-1", "revise": REVISE}, tmp_path / "d")
    assert {fid: e["name"] for fid, e in got["files"].items()} == OURS
    assert not any(e.get("based_on") for e in got["files"].values())


def test_a_replay_reads_a_past_revision_as_of_its_submit_never_a_later_firm_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import readiness_asof

    dest = tmp_path / "delivered"
    dest.mkdir()
    then = b"as filed"
    then_sha = hashlib.sha256(then).hexdigest()
    (dest / "Responses SI 1.docx").write_bytes(b"the firm's copy")
    got = {"ok": True, "sha256": {"fi-si": hashlib.sha256(b"the firm's copy").hexdigest()},
           "current": {"fi-si": {"file_id": "fc-si", "name": "Responses SI 1 - JD.docx", "why": rl.REPLACED}}}  # fmt: skip
    monkeypatch.setattr(readiness_asof, "as_filed", lambda sha, *_a: then if sha == then_sha else None)
    args = {"files": {"fi-si": "Responses SI 1.docx"}, "dest": str(dest)}
    out = readiness_asof.base_as_of_submit(got, args, {"fi-si": then_sha}, readiness_asof.Where())
    assert out == {"ok": True, "sha256": {"fi-si": then_sha}}
    assert (dest / "Responses SI 1.docx").read_bytes() == then

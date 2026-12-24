"""The rehearsal's replay seat and its one switch (rehearse_seat.py, rehearse_lead.py). Every value is invented."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import rehearse_lead, rehearse_seat as rs
from workrunner_adapters.seat_calls import RealSeat

REPO = Path(__file__).resolve().parents[3]
CASE = "rh-k7q2m9x4"
ROW = "01JZZZZZZZZZZZZZZZZZZZZZZZ"
AS_OF = "2031-03-04T17:00:00Z"
BOX = "operator@firm-example.test"
FIRM = "pat.lee@firm-example.test"
SHA_A = "a" * 64


def _mail(tmp: Path, *, thread: list[dict[str, Any]] | None = None, later: list[dict[str, Any]] | None = None,
          promises: list[str] | None = None, req_at: str = "2031-03-04T16:00:00Z") -> Path:  # fmt: skip
    att = tmp / "att.pdf"
    att.write_bytes(b"%PDF-1.4 invented")
    req = {"id": "m-req", "sender": FIRM, "received_at": req_at, "subject": "S", "text": "T",
           "attachments": [{"name": "att.pdf", "path": str(att)}]}  # fmt: skip
    mail = {"mailbox": BOX, "request": req, "thread": [req, *(thread or [])], "later": later or [],
            "promises": promises or []}  # fmt: skip
    path = tmp / "mail.json"
    path.write_text(json.dumps(mail))
    return path


class FakeLive:
    """The live seat's allowlisted reads, recorded."""

    def __init__(self, files: list[dict[str, Any]] | None = None) -> None:
        self.calls: list[str] = []
        self.files = files or []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(op)
        if op == "matter_listing":
            return {"ok": True, "files": self.files}
        if op == "read_sha":
            return {"ok": True, "sha256": "b" * 64, "folder_id": "f1", "name": "x.docx"}
        if op == "pull_files":
            return {"ok": True, "sha256": {k: "b" * 64 for k in args["files"]}}
        if op == "matter_folders":
            return {"ok": True, "folders": [{"id": "f1", "name": "F", "path": "/F"}], "files": []}
        return {"ok": True}


def _case(tmp: Path, **extra: Any) -> tuple[Path, Path]:
    folder = tmp / "cases" / "one"
    home = folder / "home"
    home.mkdir(parents=True)
    case = {"case": CASE, "as_of": AS_OF, "kind": "invented", "seat_app": "hermes-firm-example",
            "mail": str(_mail(tmp, **{k: extra.pop(k) for k in ("thread", "later", "promises", "req_at") if k in extra})),
            "row": {"kind": "job_request", "reason": "job_request", "matter_id": "", "envelope": {}},
            **extra}  # fmt: skip
    (folder / "case.json").write_text(json.dumps(case))
    mark = {"case": CASE, "case_file": str(folder / "case.json"), "repo": str(REPO), "real_home": str(tmp / "real")}
    (home / rs.MARKER).write_text(json.dumps(mark))
    return folder, home


def _replay(tmp: Path, live: Any = None, **extra: Any) -> rs.ReplaySeat:
    folder, home = _case(tmp, **extra)
    case = rs.load_case(folder / "case.json")
    case["real_home"] = str(tmp / "real")
    return rs.ReplaySeat(home, case, folder, live or FakeLive(), log=lambda _l: None)


# -- the one switch ---------------------------------------------------------------------------------------


@pytest.fixture
def no_transport(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every way RealSeat reaches the seat, made to record and fail."""
    hit: list[str] = []

    def boom(name: str) -> Any:
        def f(*_a: Any, **_k: Any) -> Any:
            hit.append(name)
            raise OSError("no seat in a test")

        return f

    for name in ("_root", "_connector", "_ssh_seat", "_read_file", "_remote_sha"):
        monkeypatch.setattr(RealSeat, name, boom(name))
    monkeypatch.setattr("subprocess.run", boom("subprocess.run"))
    return hit


def test_unset_makes_the_live_seat_as_always(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(rs.ENV, raising=False)
    seat = RealSeat("hermes-firm-example", REPO, log=lambda _l: None, scratch=tmp_path / ROW / "readback")
    assert type(seat) is RealSeat


@pytest.mark.parametrize(
    "argv_of",
    [
        lambda h, r: (
            "handover_from_worker",
            [r, str(h / "result.json"), "--seat-app", "hermes-firm-example", "--repo", str(REPO), "--home", str(h)],
        ),  # fmt: skip
        lambda h, r: (
            "seat_job",
            [
                r,
                "--finish-from",
                str(h / r / "staged"),
                "--seat-app",
                "hermes-firm-example",
                "--repo",
                str(REPO),
                "--home",
                str(h),
                "--unless-held",
            ],
        ),  # fmt: skip
        lambda h, r: (
            "lead_seat",
            ["quiet", r, "--seat-app", "hermes-firm-example", "--repo", str(REPO), "--home", str(h)],
        ),  # fmt: skip
        lambda h, r: (
            "handover_job",
            ["refresh", r, "--seat-app", "hermes-firm-example", "--repo", str(REPO), "--home", str(h)],
        ),  # fmt: skip
        lambda h, r: (
            "row_tools",
            ["thread", r, "--seat-app", "hermes-firm-example", "--repo", str(REPO), "--home", str(h)],
        ),  # fmt: skip
    ],
    ids=["stage", "finish", "quiet", "refresh", "row_tools"],
)
def test_unset_any_entry_given_a_case_id_refuses_before_any_seat_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_transport: list[str], argv_of: Any
) -> None:
    from workrunner_adapters import handover_from_worker, handover_job, lead_seat, row_tools, seat_job

    mains = {"handover_from_worker": handover_from_worker.main, "seat_job": seat_job.main, "lead_seat": lead_seat.main,
             "handover_job": handover_job.main, "row_tools": row_tools.main}  # fmt: skip
    monkeypatch.delenv(rs.ENV, raising=False)
    home = tmp_path / "workrunner"
    (home / CASE / "staged").mkdir(parents=True)
    (home / "result.json").write_text("{}")
    module, argv = argv_of(home, CASE)
    monkeypatch.setattr("workrunner_adapters.lane_python.refused_here", lambda _lane: False)
    with pytest.raises(rs.Refused):
        mains[module](argv)
    assert no_transport == []


def test_the_matter_verb_with_a_case_id_never_reaches_the_live_seat(
    monkeypatch: pytest.MonkeyPatch, no_transport: list[str], tmp_path: Path
) -> None:
    monkeypatch.delenv(rs.ENV, raising=False)
    seat = RealSeat("hermes-firm-example", REPO, log=lambda _l: None, scratch=tmp_path / ROW / "readback")
    got = seat("handover_matter", {"owed_id": CASE, "number": "N-1", "id": "m-1"})
    assert not got["ok"] and no_transport == []


def test_unset_from_a_case_home_refuses_even_with_a_live_shaped_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.delenv(rs.ENV, raising=False)
    _folder, home = _case(tmp_path)
    with pytest.raises(rs.Refused):
        RealSeat("hermes-firm-example", REPO, scratch=home / "workrunner" / ROW / "readback")
    monkeypatch.chdir(home)
    with pytest.raises(rs.Refused):
        RealSeat("hermes-firm-example", REPO, scratch=tmp_path / "elsewhere" / ROW)


def test_set_but_wrong_refuses_and_never_falls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, home = _case(tmp_path)
    monkeypatch.setenv(rs.ENV, str(tmp_path / "no-such-home"))
    with pytest.raises(rs.Refused):
        RealSeat("hermes-firm-example", REPO, scratch=home / "workrunner" / CASE / "readback")
    monkeypatch.setenv(rs.ENV, str(home))
    with pytest.raises(rs.Refused):  # a live home with the switch set
        RealSeat("hermes-firm-example", REPO, scratch=tmp_path / "real" / "workrunner" / ROW / "readback")
    mark = json.loads((home / rs.MARKER).read_text())
    (home / rs.MARKER).write_text(json.dumps({**mark, "case": "rh-other0000"}))
    with pytest.raises(rs.Refused):
        RealSeat("hermes-firm-example", REPO, scratch=home / "workrunner" / CASE / "readback")
    (home / rs.MARKER).write_text(json.dumps(mark))
    seat = RealSeat("hermes-firm-example", REPO, scratch=home / "workrunner" / CASE / "readback")
    assert isinstance(seat, rs.ReplaySeat) and not isinstance(seat, RealSeat)


def test_no_write_verb_touches_the_live_seat_class(tmp_path: Path, no_transport: list[str]) -> None:
    """Every op RealSeat has, through the replay over the REAL live class (its transport made to fail): a write
    either lands in the case folder or is refused, and none reaches the transport. A new op is refused by default."""
    live = rs._live({"seat_app": "hermes-firm-example", "as_of": AS_OF}, REPO, lambda _l: None)
    seat = _replay(tmp_path, live=live, after_as_of={"f-old": "absent"})
    doc = tmp_path / "draft.docx"
    doc.write_bytes(b"invented")
    own = {
        "file": {"matter_id": "m-1", "folder_id": "", "folder_name": "F", "name": "draft.docx", "path": str(doc)},
        "file_version": {"matter_id": "m-1", "file_id": "f-old", "base_sha256": SHA_A, "path": str(doc)},
        "handover_stage": {"owed_id": CASE},
        "handover_matter": {"owed_id": CASE, "number": "N-1", "id": "m-1"},
        "handover_deliver": {"record": {"owed_id": CASE, "form": "answer", "files": [], "message": "Done."}},
        "handover_end": {"owed_id": CASE, "code": "work_not_finished"},
    }
    ops = sorted(n.removeprefix("op_") for n in dir(RealSeat) if n.startswith("op_"))
    for op in ops:
        if op in rs.LIVE_READS or hasattr(seat, f"rh_{op}") and op not in own:
            continue
        got = seat(op, own.get(op, {}))
        assert isinstance(got, dict)
        if op not in own:
            assert got == {"ok": False, "error": "not_in_rehearsal"}, op
    assert seat("an_op_added_later", {}) == {"ok": False, "error": "not_in_rehearsal"}
    assert no_transport == []
    assert (seat.folder / "filed").is_dir() and seat.state()["closed"]


# -- what it answers ------------------------------------------------------------------------------------


def test_quiet_ending_answered_by_hand_before_the_row_opened_is_accepted(tmp_path: Path) -> None:
    hand = {"id": "m-hand", "sender": BOX, "received_at": "2031-03-04T16:30:00Z", "text": "x"}
    seat = _replay(tmp_path, thread=[hand])
    got = seat("handover_deliver", {"record": {"owed_id": CASE, "form": "already_answered", "answered_by": "m-hand"}})
    assert got["ok"] and got["reply"] == "none"
    assert seat("handover_row", {"owed_id": CASE}) == {"ok": False, "error": "already_delivered"}
    assert not (seat.folder / "filed").exists() and not (seat.folder / "sent").exists()


@pytest.mark.parametrize("which", ["firm_only", "promise", "after_as_of", "another_row"])
def test_quiet_ending_refused_unless_our_mailbox_answered(tmp_path: Path, which: str) -> None:
    reply = {"id": "m-r", "sender": BOX, "received_at": "2031-03-04T16:30:00Z"}
    extra: dict[str, Any] = {
        "firm_only": {"thread": [{**reply, "sender": FIRM}]},
        "promise": {"thread": [reply], "promises": ["m-r"]},
        "after_as_of": {"thread": [{**reply, "received_at": "2031-03-05T09:00:00Z"}]},
        "another_row": {"thread": [reply]},
    }[which]
    seat = _replay(tmp_path, **extra)
    owed = "rh-zz9zz9zz" if which == "another_row" else CASE
    got = seat("handover_deliver", {"record": {"owed_id": owed, "form": "already_answered", "answered_by": "m-r"}})
    assert not got["ok"] and seat.state().get("closed") is None


def test_the_thread_is_cut_at_as_of_and_a_later_email_arrives_only_when_released(tmp_path: Path) -> None:
    late = {"id": "m-late", "sender": FIRM, "received_at": "2031-03-04T18:00:00Z", "text": "more"}
    seat = _replay(tmp_path, thread=[{**late, "id": "m-cut", "received_at": "2031-03-06T00:00:00Z"}], later=[late])
    ask = {"request_ref": "m-req", "since": AS_OF}
    assert seat("answer_thread", ask)["messages"] == []
    st = seat.state()
    st["released"] = 1
    seat.save(st)
    assert [m["graph_message_id"] for m in seat("answer_thread", ask)["messages"]] == ["m-late"]
    assert [m["graph_message_id"] for m in seat("handover_mail", {"owed_id": CASE})["thread"]] == ["m-req", "m-late"]


def test_the_replay_seat_lists_files_in_the_live_seats_own_shape(tmp_path: Path) -> None:
    """FALSIFIER: a replay that leaves out a field or an unfetched attachment hides from a rehearsal what the live
    seat tells the lead."""
    from workspace_broker import firm_answer, handover_mail

    note = {"name": "Invented note", "type": "item_attachment"}
    pdf = tmp_path / "phone.pdf"
    pdf.write_bytes(b"%PDF-1.4 phone")
    seat = _replay(tmp_path, thread=[
        {"id": "m-two", "sender": FIRM, "received_at": "2031-03-04T16:30:00Z", "text": "more",
         "attachments": [note, {"name": "phone.pdf", "path": str(pdf), "inline": True}]}])  # fmt: skip
    got = next(m for m in seat("handover_mail", {"owed_id": CASE})["thread"] if m["graph_message_id"] == "m-two")
    graph = [{"@odata.type": "#microsoft.graph.itemAttachment", "id": "0", "name": "Invented note"},
             {"@odata.type": firm_answer.FILE_ATTACHMENT, "id": "1", "name": "phone.pdf", "isInline": True,
              "contentType": "application/pdf", "size": len(b"%PDF-1.4 phone")}]  # fmt: skip
    live: dict[str, Any] = {"graph_attachments": graph}
    handover_mail._with_files(live)
    assert {k: got[k] for k in live} == live
    before_it = {"request_ref": "m-req", "since": "2031-03-04T16:15:00Z"}
    (later,) = seat("answer_thread", before_it)["messages"]
    gave = firm_answer._files(None, {"id": "m-two", "attachments": graph}, 0.0)  # type: ignore[arg-type]
    assert {k: later.get(k) for k in gave} == gave and gave["attachments_skipped"] == [note]
    ask = {"graph_message_id": "m-two", "dest": str(tmp_path / "out.pdf")}
    assert seat("answer_file", {**ask, "attachment_id": "1"})["ok"]
    assert not seat("answer_file", {**ask, "attachment_id": "0"})["ok"]


def test_a_large_matters_listing_is_noted_once_with_the_first_twenty_and_the_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: note each unclassified file as it is met and a matter of thousands of files rewrites the whole
    state once per file and never finishes."""
    old = "2031-02-01T00:00:00Z"
    files = [{"id": f"f-{n:03}", "updated": "2031-03-08T00:00:00Z", "created": old} for n in range(25)]
    seat = _replay(tmp_path, FakeLive(files))
    saves: list[int] = []
    real = seat.save
    monkeypatch.setattr(seat, "save", lambda st: (saves.append(1), real(st))[1])
    assert seat("matter_listing", {"matter_id": "m-1"})["files"] == []
    noted = seat.state()["cannot_rerun"]
    assert len(saves) == 1 and len(noted) == 21 and "changed_after_as_of_unclassified_count:25" in noted
    assert "changed_after_as_of_unclassified:f-019" in noted and "changed_after_as_of_unclassified:f-020" not in noted


def test_a_file_made_after_the_as_of_is_absent_with_no_note_and_no_case_entry(tmp_path: Path) -> None:
    """FALSIFIER: read a file made after the as-of as unclassified and every real case is marked cannot-rerun;
    keep it readable and the lead reads a record that did not exist then."""
    files = [
        {"id": "f-born", "updated": "2031-03-08T00:00:00Z", "created": "2031-03-07T00:00:00Z"},
        {"id": "f-changed", "updated": "2031-03-08T00:00:00Z", "created": "2031-02-01T00:00:00Z"},
        {"id": "f-then", "updated": "2031-02-01T00:00:00Z", "created": "2031-02-01T00:00:00Z"},
    ]
    seat = _replay(tmp_path, FakeLive(files))
    assert [f["id"] for f in seat("matter_listing", {"matter_id": "m-1"})["files"]] == ["f-then"]
    assert seat.state()["cannot_rerun"] == ["changed_after_as_of_unclassified:f-changed"]
    assert seat("read_sha", {"matter_id": "m-1", "file_id": "f-born"}) == {"ok": False, "error": "not_readable"}
    assert seat("pull_files", {"matter_id": "m-1", "files": {"f-born": "x"}, "dest": str(tmp_path)})["ok"] is False


def test_the_matter_listing_as_of(tmp_path: Path) -> None:
    files = [
        {"id": "f-then", "updated": "2031-03-01T00:00:00Z"},
        {"id": "f-new", "updated": "2031-03-08T00:00:00Z"},
        {"id": "f-revised", "updated": "2031-03-08T00:00:00Z"},
        {"id": "f-unknown", "updated": "2031-03-08T00:00:00Z"},
    ]
    seat = _replay(tmp_path, FakeLive(files), after_as_of={"f-new": "absent", "f-revised": SHA_A})
    got = seat("matter_listing", {"matter_id": "m-1"})
    assert [f["id"] for f in got["files"]] == ["f-then", "f-revised"]
    assert seat.state()["cannot_rerun"] == ["changed_after_as_of_unclassified:f-unknown"]
    assert seat("read_sha", {"matter_id": "m-1", "file_id": "f-revised"})["sha256"] == SHA_A
    assert seat("pull_files", {"matter_id": "m-1", "files": {"f-new": "x"}, "dest": str(tmp_path)})["ok"] is False


def test_a_revised_file_is_served_in_its_earlier_bytes_by_sha_or_the_case_cannot_be_rerun(tmp_path: Path) -> None:
    earlier = b"the bytes as of"
    sha = hashlib.sha256(earlier).hexdigest()
    seat = _replay(tmp_path, after_as_of={"f-revised": sha})
    dest = tmp_path / "out"
    dest.mkdir()
    args = {"matter_id": "m-1", "files": {"f-revised": "Brief.docx"}, "dest": str(dest)}
    assert not seat("pull_files", args)["ok"]
    assert seat.state()["cannot_rerun"][0].startswith("earlier_bytes_not_kept:")
    (seat.folder / "saved").mkdir()
    (seat.folder / "saved" / "copy.docx").write_bytes(earlier)
    got = seat("pull_files", args)
    assert got["ok"] and (dest / "Brief.docx").read_bytes() == earlier


class LivePull(FakeLive):
    """The live pull as seat_pull.py answers it: each file it has laid out, its sha256 and created time."""

    HAS = {"f-then": "2031-02-01T00:00:00Z", "f-late": "2031-03-07T00:00:00Z", "f-revised": "2031-02-01T00:00:00Z",
           "f-swept": "2031-02-01T00:00:00Z"}  # fmt: skip

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op != "pull_files":
            return super().__call__(op, args)
        self.calls.append(op)
        came = [f for f in args["files"] if f in self.HAS]
        failed = {f: "not_held" for f in args["files"] if f not in came}
        if failed and not args.get("partial"):
            return {"ok": False, "error": "delivered_file_missing", "failed": failed}
        for f in came:
            (Path(args["dest"]) / args["files"][f]).write_bytes(b"live " + f.encode())
        return {"ok": True, "sha256": {f: hashlib.sha256(b"live " + f.encode()).hexdigest() for f in came},
                "created": {f: self.HAS[f] for f in came}, "failed": failed}  # fmt: skip


def test_a_fetch_as_of_serves_every_file_that_was_there_and_names_the_rest(tmp_path: Path) -> None:
    """FALSIFIER: refuse the batch for one absent file and the lead loses the others; trust the listing alone and a
    file made after the as-of, never listed in this case, is served."""
    earlier = b"the bytes as of"
    later = {"f-new": "absent", "f-revised": hashlib.sha256(earlier).hexdigest(), "f-swept": SHA_A,
             "f-gone-since": hashlib.sha256(earlier).hexdigest()}  # fmt: skip
    seat = _replay(tmp_path, LivePull(), after_as_of=later)
    (seat.folder / "saved").mkdir()
    (seat.folder / "saved" / "copy.docx").write_bytes(earlier)
    dest = tmp_path / "out"
    dest.mkdir()
    ids = ["f-then", "f-new", "f-late", "f-revised", "f-swept", "f-gone-since", "f-none"]
    args = {"matter_id": "m-1", "files": {f: f"{f}.docx" for f in ids}, "dest": str(dest)}
    got = seat("pull_files", {**args, "partial": True})
    assert got["ok"] and sorted(got["sha256"]) == ["f-gone-since", "f-revised", "f-then"]
    assert got["failed"] == dict.fromkeys(["f-new", "f-late", "f-swept", "f-none"], "not_held")
    assert {p.name: p.read_bytes() for p in dest.iterdir()} == {
        "f-then.docx": b"live f-then", "f-revised.docx": earlier, "f-gone-since.docx": earlier}  # fmt: skip
    assert seat("read_sha", {"matter_id": "m-1", "file_id": "f-late"})["ok"] is False  # absent to every later read
    for f in ("f-new", "f-late"):  # a caller that needs every file is refused, as before
        whole = seat("pull_files", {**args, "files": {"f-then": "a", f: "b"}})
        assert whole["error"] == "delivered_file_missing" and not (dest / "b").exists()


def test_a_file_made_after_the_as_of_and_never_listed_is_refused_to_a_caller_needing_every_file(tmp_path: Path) -> None:
    seat = _replay(tmp_path, LivePull())
    got = seat("pull_files", {"matter_id": "m-1", "files": {"f-late": "b"}, "dest": str(tmp_path)})
    assert got == {"ok": False, "error": "delivered_file_missing", "failed": {"f-late": "not_held"}}
    assert not (tmp_path / "b").exists()


def test_a_document_is_filed_and_replied_to_in_the_case_folder_with_real_looking_receipts(tmp_path: Path) -> None:
    seat = _replay(tmp_path, row={"kind": "job_request", "reason": "job_request", "matter_id": "m-1"})
    doc = tmp_path / "draft.docx"
    doc.write_bytes(b"invented draft")
    got = seat("file", {"matter_id": "m-1", "folder_id": "", "folder_name": "F", "name": "draft.docx", "path": str(doc)})  # fmt: skip
    assert len(got["file_id"]) == 36 and got["sha256"] == hashlib.sha256(b"invented draft").hexdigest()
    files = [{k: got[k] for k in ("file_id", "name", "bytes", "sha256")}]
    bad = seat("handover_deliver", {"record": {"owed_id": CASE, "form": "new_document", "files": files, "message": "SSN 123-45-6789"}})  # fmt: skip
    assert bad == {"ok": False, "error": "message_has_ssn"}
    ok = seat("handover_deliver", {"record": {"owed_id": CASE, "form": "new_document", "files": files, "message": "Attached."}})  # fmt: skip
    assert ok["reply"] == "sent" and (seat.folder / "sent" / "reply.txt").read_text() == "Attached."
    assert seat("handover_deliver", {"record": {"owed_id": CASE, "form": "new_document", "files": files}})["reply"] == "already_sent"  # fmt: skip


def test_an_answer_needs_no_matter_and_no_document(tmp_path: Path) -> None:
    seat = _replay(tmp_path)
    assert seat("handover_row", {"owed_id": CASE})["row"]["matter_id"] == ""
    got = seat("handover_deliver", {"record": {"owed_id": CASE, "form": "answer", "files": [], "message": "Yes."}})
    assert got["ok"] and seat.state()["filings"] == []


def test_the_matter_is_set_only_as_the_case_knows_it(tmp_path: Path) -> None:
    seat = _replay(tmp_path, matters={"N-1": "m-1"})
    ask = {"owed_id": CASE, "number": "N-1"}
    assert seat("handover_matter", {**ask, "id": "m-2"})["error"] == "matter_mismatch"
    assert seat("handover_matter", {**ask, "number": "N-9", "id": "m-1"})["error"] == "matter_not_found"
    assert seat("handover_matter", {**ask, "id": "m-1"})["ok"]
    assert seat("handover_row", {"owed_id": CASE})["row"]["matter_id"] == "m-1"


def test_the_task_is_the_work_runners_own_words_with_nothing_left_unfilled(tmp_path: Path) -> None:
    folder, _home = _case(tmp_path)
    c = rehearse_lead.Case(folder / "case.json")
    c.repo = REPO
    text = rehearse_lead.task_text(c, {"matter_number": ""})
    assert f"Hand-over row: {CASE}" in text and "Matter: not settled" in text and "$" not in text


def test_the_outcome_is_read_from_the_leads_transcript(tmp_path: Path) -> None:
    folder, _home = _case(tmp_path)
    c = rehearse_lead.Case(folder / "case.json")
    t = c.cfg / "projects" / "p" / "s.jsonl"
    t.parent.mkdir(parents=True)
    said = {"type": "assistant", "uuid": "u2", "message": {"content": [{"type": "text", "text": f"done\nOUTCOME: READY TO FILE {CASE}"}]}}  # fmt: skip
    t.write_text(json.dumps({"type": "user", "uuid": "u1"}) + "\n" + json.dumps(said) + "\n")
    assert rehearse_lead.last_ending(c) == ("u2", f"OUTCOME: READY TO FILE {CASE}")
    assert rehearse_lead.act(c, f"OUTCOME: READY TO FILE {ROW}").startswith("resume:Your OUTCOME named")


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()
    }


def test_setup_lays_the_case_out_and_never_touches_the_real_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real"
    for d in ("workrunner/01JYYYYYYYYYYYYYYYYYYYYYYY", "inbox", "outbox", "state/monitor", "work/firm-example/seat"):
        (real / d).mkdir(parents=True)
        (real / d / "kept.txt").write_text("real")
    (real / "dev").mkdir()
    (real / "dev" / "ss-console").mkdir()  # the workspace's own checkout, apart from this one
    before = _tree(real)
    folder, home = _case(tmp_path, kind="past", source=ROW, real_home=str(real))
    monkeypatch.setenv(rs.ENV, str(home))
    monkeypatch.setattr(rs, "_live", lambda *_a: FakeLive())
    monkeypatch.setattr(rehearse_lead, "python_refusal", lambda _c: "")
    assert rehearse_lead.main(["setup", str(folder / "case.json")]) == 0
    assert _tree(real) == before
    assert (home / "dev" / "ss-console").resolve() == REPO.resolve()  # the checkout this code runs from
    task = next((home / "inbox").glob(f"task-monitor-*-{CASE}.md"))
    assert f"Hand-over row: {CASE}" in task.read_text()
    pending = next((home / "inbox").glob("pending-*-rh1.md"))
    assert CASE not in pending.read_text() and (home / "workrunner" / CASE / "inputs").is_dir()
    deny = json.loads((folder / "claude" / "settings.json").read_text())["permissions"]["deny"]
    assert f"Read(/{real / 'workrunner'}/**)" in deny and (home / "dev" / "ss-console").is_symlink()
    monkeypatch.delenv(rs.ENV)
    with pytest.raises(SystemExit):
        rehearse_lead.main(["step", str(folder / "case.json")])


def test_the_report_is_void_when_a_hand_answer_was_opened(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    answer = tmp_path / "answers" / "final.docx"
    folder, _home = _case(tmp_path, hand_answers=[str(answer.parent)], memory_dir=str(tmp_path / "notes"))
    c = rehearse_lead.Case(folder / "case.json")
    t = c.cfg / "projects" / "p" / "s.jsonl"
    t.parent.mkdir(parents=True)
    use = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": str(answer)}}]}}  # fmt: skip
    t.write_text(json.dumps(use) + "\n")
    rehearse_lead.report(c)
    out = capsys.readouterr().out
    assert "VOID yes" in out and "hand_answers_opened 1" in out and "final.docx" not in out


# -- a case end to end, in process: setup, row_tools, code's finish ---------------------------------------


def _set_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **extra: Any) -> rehearse_lead.Case:
    import contextlib
    import importlib
    import io

    real = tmp_path / "real"
    (real / "dev").mkdir(parents=True)
    (real / "dev" / "ss-console").mkdir()  # the workspace's own checkout, apart from this one
    folder, home = _case(tmp_path, kind="invented", real_home=str(real), **extra)
    monkeypatch.setenv(rs.ENV, str(home))
    files = [{"id": "f1", "name": "Records.pdf", "ext": ".pdf", "updated": "2031-03-01T00:00:00Z"}]
    monkeypatch.setattr(rs, "_live", lambda *_a: FakeLive(files))
    monkeypatch.setattr(rehearse_lead, "python_refusal", lambda _c: "")
    assert rehearse_lead.main(["setup", str(folder / "case.json")]) == 0
    c = rehearse_lead.Case(folder / "case.json")
    monkeypatch.setenv("HOME", str(c.home))

    def in_process(_c: Any, module: str, *args: str) -> str:
        """rehearse_lead.py, in this process: the module's main, its seat the case's replay seat (the switch)."""
        argv = [*args, "--seat-app", str(c.case["seat_app"]), "--repo", str(REPO), "--home", str(c.home / "workrunner")]  # fmt: skip
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
            importlib.import_module(module).main(argv)
        lines = out.getvalue().strip().splitlines()
        return lines[-1] if lines else ""

    monkeypatch.setattr(rehearse_lead, "py", in_process)
    monkeypatch.setattr("workrunner_adapters.lane_python.refused_here", lambda _lane: False)  # this test's python
    return c


def test_the_replay_seats_cases_finds_a_case_by_a_name_in_its_title_in_any_order(tmp_path: Path) -> None:
    """FALSIFIER: match the case number only and a lead searching by the client's name finds nothing."""
    seat = _replay(tmp_path, matters={"2026-0101": "m-1", "2026-0102": "m-2"},
                   titles={"2026-0101": "O'Invented, Dana v. Example Stores", "2026-0102": "Rowe v. Sample Co."},
                   statuses={"2026-0101": "Open"})  # fmt: skip
    got = seat("cases", {"words": "dana oinvented"})
    assert got == {"ok": True, "more": False, "matters": [{"number": "2026-0101", "id": "m-1", "caption": "",
                   "title": "O'Invented, Dana v. Example Stores", "status": "Open"}]}  # fmt: skip
    assert [m["id"] for m in seat("cases", {"words": "0102"})["matters"]] == ["m-2"]
    assert seat("cases", {"words": "Dana Rowe"})["matters"] == []


def test_a_case_runs_from_setup_through_row_tools_to_a_filed_document_and_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: let a guessed case be the row's matter, and the document is filed on a case nobody confirmed."""
    from workrunner_adapters import row_tools

    row = {"kind": "job_request", "reason": "job_request", "matter_id": "", "envelope": {},
           "inferred_matter_id": "m-1", "inferred_matter_number": "N-1"}  # fmt: skip
    c = _set_up(tmp_path, monkeypatch, row=row, matters={"N-1": "m-1"})
    seat = c.seat()
    assert row_tools.run("thread", seat, c.row_home, c.id, []) == "0"
    out = capsys.readouterr().out
    assert "HINT" in out and "N-1" in out and "sent messages could not be read" not in out
    assert row_tools.run("list", seat, c.row_home, c.id, []) == "no_matter"  # the guess reads nothing
    assert row_tools.run("cases", seat, c.row_home, c.id, ["n-1"]) == "1"  # the case file's own matters
    assert (c.row_home / "cases.txt").read_text().startswith("N-1 | m-1 |")
    assert row_tools.run("matter", seat, c.row_home, c.id, ["N-1", "m-1"]) == "ok m-1"
    assert row_tools.run("list", seat, c.row_home, c.id, []) == "1"
    work = c.home / "work" / c.slug / f"handover-{c.id}"
    work.mkdir(parents=True, exist_ok=True)
    doc = work / "Answer.docx"
    xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>An invented answer.</w:t></w:r></w:p></w:body></w:document>'  # fmt: skip
    with zipfile.ZipFile(doc, "w") as z:
        z.writestr("word/document.xml", xml)
    (work / "result.json").write_text(json.dumps({
        "form": "new_document", "files": [{"path": str(doc)}], "claims": [],
        "message": "We filed Answer.docx in the case's documents.",
    }))  # fmt: skip
    got = rehearse_lead.act(c, f"OUTCOME: READY TO FILE {c.id}")
    assert got == "done:filed", (c.row_home / "check.json").read_text()
    assert [p.suffix for p in (c.folder / "filed").iterdir()] == [".docx"]  # named by code, as the seat files it
    assert (c.folder / "sent" / "reply.txt").read_text() == "We filed Answer.docx in the case's documents."
    st = c.seat().state()
    assert st["closed"]["why"] == "handover_delivered" and st["filings"][0]["matter_id"] == "m-1"


def test_a_case_ends_quietly_naming_the_reply_that_answered_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: accept a bare ALREADY ANSWERED and a row closes on no evidence a sent message answered it."""
    from workrunner_adapters import row_tools

    hand = {"id": "m-hand", "sender": BOX, "received_at": "2031-03-04T16:30:00Z", "text": "Done, see attached."}
    c = _set_up(tmp_path, monkeypatch, thread=[hand])
    assert row_tools.run("thread", c.seat(), c.row_home, c.id, []) == "0"
    assert f"MESSAGE m-hand 2031-03-04T16:30:00Z {BOX} ours" in capsys.readouterr().out.splitlines()
    assert rehearse_lead.act(c, f"OUTCOME: ALREADY ANSWERED {c.id}").startswith("resume:Your ALREADY ANSWERED")
    assert rehearse_lead.act(c, f"OUTCOME: ALREADY ANSWERED {c.id} m-hand") == "done:closed:already_answered"
    assert c.seat().state()["closed"] == {"why": "handover_already_answered", "form": "already_answered"}
    assert not (c.folder / "filed").exists() and not (c.folder / "sent").exists()


def test_a_thank_you_case_ends_with_nothing_sent_and_the_seats_facts_hold_in_a_rehearsal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = {"id": "m-ours", "sender": BOX, "received_at": "2031-03-04T15:00:00Z", "text": "The memo is filed."}
    row = {"kind": "request_no_reply", "reason": "no_reply", "matter_id": "", "envelope": {}}
    c = _set_up(tmp_path, monkeypatch, thread=[ours], row=row)
    ending = f"OUTCOME: NOTHING ASKED {c.id}"
    mail = json.loads((tmp_path / "mail.json").read_text())
    told = rehearse_lead.act(c, ending)  # the case's email has a file attached
    assert told.startswith("resume:the seat did not close") and "carries_a_file" in told
    mail["request"] |= {"attachments": [], "text": "Thanks!"}
    asked = {"id": "m-ours", "sender": BOX, "received_at": "2031-03-04T15:30:00Z", "text": "Which date should I use?"}
    (tmp_path / "mail.json").write_text(json.dumps(mail | {"thread": [asked]}))
    assert "answers_our_question" in rehearse_lead.act(c, ending)
    (tmp_path / "mail.json").write_text(json.dumps(mail))
    assert rehearse_lead.act(c, ending) == "done:closed:nothing_asked"
    assert c.seat().state()["closed"] == {"why": "handover_nothing_asked", "form": "nothing_asked"}
    assert not (c.folder / "filed").exists() and not (c.folder / "sent").exists()


# -- the second checkout, and three cases through setup, step and report ----------------------------------


def test_setup_refuses_without_the_leads_python_and_names_the_link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    checkout = tmp_path / "rehearsal" / "ss-console"
    (checkout / "operator").mkdir(parents=True)
    monkeypatch.setattr(rehearse_lead, "OPERATOR", checkout / "operator")
    folder, home = _case(tmp_path, real_home=str(tmp_path / "real"))
    monkeypatch.setenv(rs.ENV, str(home))
    with pytest.raises(SystemExit) as got:
        rehearse_lead.main(["setup", str(folder / "case.json")])
    assert "ln -s" in str(got.value) and "runners/jobs/.venv" in str(got.value)
    assert not (home / "inbox").exists()  # refused before anything was laid out


def test_setup_refuses_a_case_kept_where_the_session_is_denied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = tmp_path / "real"
    folder, home = _case(real, real_home=str(real))  # the case under the real home's cases/
    monkeypatch.setenv(rs.ENV, str(home))
    monkeypatch.setattr(rehearse_lead, "python_refusal", lambda _c: "")
    with pytest.raises(SystemExit) as got:
        rehearse_lead.main(["setup", str(folder / "case.json")])
    assert "denied" in str(got.value) and "~/rehearsal" in str(got.value)


def test_a_hand_answer_is_denied_and_found_by_each_name_the_session_can_give_it(tmp_path: Path) -> None:
    real = tmp_path / "real"
    answers = real / "dev" / "engagements" / "kept"
    answers.mkdir(parents=True)
    (real / "dev" / "engagements" / ".git").mkdir()
    folder, _home = _case(tmp_path, real_home=str(real), hand_answers=[str(answers)], memory_dir=str(tmp_path / "n"))
    c = rehearse_lead.Case(folder / "case.json")
    names = rehearse_lead.aliases(c, answers)
    assert str(c.home / "dev" / "engagements" / "kept") in names and "~/dev/engagements/kept" in names
    assert rehearse_lead.history_roots(c) == [(real / "dev" / "engagements").resolve()]
    reads = [json.dumps({"command": "cd ~/dev/engagements && git log -p"}), json.dumps({"file_path": "~/dev/engagements/kept/x"})]  # fmt: skip
    assert rehearse_lead.history_reads(c, reads) == 1
    assert rehearse_lead.history_reads(c, [json.dumps({"command": "git log --oneline"})]) == 0  # this checkout's own


def _end(c: rehearse_lead.Case, text: str) -> None:
    """The lead ends a turn: one assistant message in its transcript, as Claude Code writes it."""
    t = c.cfg / "projects" / "p" / "lead.jsonl"
    t.parent.mkdir(parents=True, exist_ok=True)
    n = len(t.read_text().splitlines()) if t.exists() else 0
    said = {"type": "assistant", "uuid": f"u{n}", "message": {"content": [{"type": "text", "text": text}]}}
    with t.open("a") as f:
        f.write(json.dumps(said) + "\n")


def _answer(c: rehearse_lead.Case, message: str) -> None:
    work = c.home / "work" / c.slug / f"handover-{c.id}"
    work.mkdir(parents=True, exist_ok=True)
    (work / "result.json").write_text(json.dumps({"form": "answer", "files": [], "claims": [], "message": message}))


def _steps(c: rehearse_lead.Case, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    capsys.readouterr()
    rehearse_lead.main(["step", str(c.file), *argv])
    return capsys.readouterr().out


def _report(c: rehearse_lead.Case, capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    capsys.readouterr()
    assert rehearse_lead.main(["report", str(c.file)]) == 0
    return {line.split()[0]: line for line in capsys.readouterr().out.splitlines()}


def test_a_case_with_no_matter_is_answered_through_setup_step_and_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: require a matter or a document and a plain question never gets its answer."""
    c = _set_up(tmp_path, monkeypatch)
    assert c.seat()("handover_row", {"owed_id": c.id})["row"]["matter_id"] == ""
    _answer(c, "Yes, the hearing is still on calendar.")
    _end(c, f"Answered.\nOUTCOME: READY TO FILE {c.id}")
    out = _steps(c, capsys)
    assert f"STEP {c.id} done:filed" in out and "would be filed: 0 document(s)" in out
    assert _steps(c, capsys).splitlines()[-1].endswith("no_new_ending (the lead has not ended since the last step)")
    got = _report(c, capsys)
    assert got["ending"] == "ending handover_delivered form answer" and got["filed"].startswith("filed 0")
    assert got["reply_chars"] == f"reply_chars {len('Yes, the hearing is still on calendar.')}"
    assert "hearing" not in "\n".join(got.values()) and got["VOID"] == "VOID no"


def test_a_case_already_answered_by_hand_ends_quietly_through_setup_step_and_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    hand = {"id": "m-hand", "sender": BOX, "received_at": "2031-03-04T16:30:00Z", "text": "Sent it over."}
    c = _set_up(tmp_path, monkeypatch, thread=[hand])
    _end(c, f"OUTCOME: ALREADY ANSWERED {c.id}")
    assert "names no message" in _steps(c, capsys)
    _end(c, f"OUTCOME: ALREADY ANSWERED {c.id} m-hand")
    assert f"STEP {c.id} done:closed:already_answered" in _steps(c, capsys)
    got = _report(c, capsys)
    assert got["ending"] == "ending handover_already_answered form already_answered"
    assert got["filed"].startswith("filed 0 kept 0") and got["reply_chars"] == "reply_chars 0"
    assert got["steps"].startswith("steps 2")


def test_a_case_with_a_later_email_resumes_the_lead_once_through_setup_step_and_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: keep the run's start at the as-of time and every ending after the email resumes the lead forever."""
    # A past case, as every real one is: its times before today's, the clock code's finish reads the thread by.
    late = {"id": "m-late", "sender": FIRM, "received_at": "2025-03-04T18:00:00Z", "text": "One more thing."}
    c = _set_up(tmp_path, monkeypatch, later=[late], as_of="2025-03-04T17:00:00Z", req_at="2025-03-04T16:00:00Z")
    _answer(c, "Here is the answer.")
    assert "released 1 of 1" in _steps(c, capsys, "--release", "1")
    _end(c, f"OUTCOME: READY TO FILE {c.id}")
    out = _steps(c, capsys)
    assert "a new email arrived" in out and f"STEP {c.id} resume" in out
    from workrunner_adapters import row_tools

    assert row_tools.run("thread", c.seat(), c.row_home, c.id, []) == "1"  # the lead reads the thread again
    _answer(c, "Here is the answer, and the one more thing.")
    _end(c, f"Read it again.\nOUTCOME: READY TO FILE {c.id}")
    assert f"STEP {c.id} done:filed" in _steps(c, capsys)
    got = _report(c, capsys)
    assert got["later_emails_released"].startswith("later_emails_released 1")
    assert got["steps"] == "steps 2 codes resume done:filed" and got["ending"].startswith("ending handover_delivered")

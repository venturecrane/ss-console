"""A file too large for the seat's own route, sent from the workspace's disk (seat_upload.py): the switch at the
connector's own read limit, the success only on a read-back by id, the URL kept out of every record, a begin cut
short completed as the same file, and the already-filed check by id on both routes. Every value is invented."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import finish_from
from document_deliverables.seat.calls import seat_calls, seat_scripts, seat_upload

REPO = Path(__file__).resolve().parents[4]
LIMIT = seat_upload.read_limit(REPO)
SIG = "invented-signature-0000"


def _in_f(seat: Any) -> Any:
    """``seat``, on a matter whose folder "F" is read first (matter_folders.py ``target``)."""

    def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
        return (
            {"ok": True, "folders": [{"id": "fo", "path": "/F"}], "files": []}
            if op == "matter_folders"
            else seat(op, args)
        )

    return call


class Killed(BaseException):
    """The uploader dying between the begin and the PUT: nothing in the seat driver catches it."""


class Vendor:
    """The practice system as the seat's connector sees it: files by id, each with a folder, name, version, bytes."""

    def __init__(self) -> None:
        self.files: dict[str, dict[str, Any]] = {}
        self.ends: list[tuple[Any, Any]] = []
        self.calls: list[str] = []
        self.args: list[str] = []
        self.docs: dict[str, bytes] = {}

    def connector(self, script: str, *args: str) -> dict[str, Any]:
        self.args += list(args)
        if script == seat_scripts.BEGIN_FILE_SCRIPT:
            self.calls.append("begin_file")
            mid, folder, _folder_name, name, sha = args
            fid = f"f-{len(self.files) + 1}"
            self.files[fid] = {"folder": folder or "fo-new", "name": name, "version": "v0", "data": b""}
            return {"ok": True, "folder_id": self.files[fid]["folder"], "file_id": fid,
                    "url": f"https://up.invalid/{fid}?sig={SIG}", "write": {"write_id": f"w-{fid}", "sha": sha}}  # fmt: skip
        if script == seat_scripts.BEGIN_VERSION_SCRIPT:
            self.calls.append("begin_version")
            _mid, fid, version, folder, name, sha = args
            f = self.files[fid]
            if (f["version"], f["folder"], f["name"]) != (version, folder, name):
                return {"ok": False, "error": "SmokeballWriteError"}
            return {"ok": True, "url": f"https://up.invalid/{fid}?sig={SIG}", "write": {"write_id": f"wv-{fid}"}}
        if script == seat_scripts.META_SCRIPT:
            f = self.files[args[1]]
            return {"ok": True, "version": f["version"], "folder_id": f["folder"], "name": f["name"], "deleted": False}
        if script == seat_scripts.END_SCRIPT:
            self.ends.append((json.loads(args[0]), json.loads(args[1])))
            return {"ok": True}
        self.calls.append("seat_route")  # FILE_SCRIPT: the bytes went through the seat's own route
        mid, folder, _folder_name, _spool, name = args
        self.files[f"f-{len(self.files) + 1}"] = {"folder": folder or "fo-new", "name": name, "version": "v1",
                                                  "data": self.docs[name]}  # fmt: skip
        return {"ok": True, "folder_id": folder or "fo-new"}

    def put(self, url: str, path: Path, size: int) -> None:
        fid = url.split("/")[-1].split("?")[0]
        self.files[fid]["data"] = path.read_bytes()
        self.files[fid]["version"] = "v" + str(int(self.files[fid]["version"][1:]) + 1)

    def sha(self, _mid: str, fid: str) -> str | None:
        f = self.files.get(fid)
        return hashlib.sha256(f["data"]).hexdigest() if f and f["data"] else None


@pytest.fixture
def seat(monkeypatch: pytest.MonkeyPatch) -> tuple[seat_calls.RealSeat, Vendor, list[str]]:
    readback = types.ModuleType("tasks.proof.readback")
    readback.READBACK_TRIES, readback.READBACK_PAUSE_SECONDS = 3, 0  # type: ignore[attr-defined]
    import tasks.proof

    monkeypatch.setitem(sys.modules, "tasks.proof.readback", readback)
    monkeypatch.setattr(tasks.proof, "readback", readback, raising=False)
    lines: list[str] = []
    s = seat_calls.RealSeat("hermes-example", REPO, log=lines.append)
    v = Vendor()
    monkeypatch.setattr(s, "_connector", v.connector)
    monkeypatch.setattr(s, "_remote_sha", v.sha)
    monkeypatch.setattr(seat_upload, "put_presigned", v.put)
    monkeypatch.setattr(s, "_root", lambda argv, stdin=b"": subprocess.CompletedProcess(argv, 0, b"", b""))

    def read_back(mid: str, folder: str, name: str, sha: str, size: int, tries: int = 0) -> dict[str, Any]:
        for fid, f in v.files.items():
            if (f["folder"], f["name"]) == (folder, name) and s._remote_sha(mid, fid) == sha:  # as the seat serves it
                return {"ok": True, "folder_id": folder, "file_id": fid, "name": name, "bytes": size, "sha256": sha}
        return {"ok": False, "error": "not_read_back", "folder_id": folder}

    monkeypatch.setattr(s, "_read_back", read_back)
    return s, v, lines


def _doc(tmp_path: Path, size: int, v: Vendor | None = None) -> Path:
    doc = tmp_path / "filed" / "Exhibit A.pdf"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_bytes(b"%" * size)
    if v is not None:
        v.docs[doc.name] = doc.read_bytes()
    return doc


def _file(s: seat_calls.RealSeat, doc: Path, begun: Path, folder: str = "fo-1") -> dict[str, Any]:
    return s("file", {"matter_id": "m-1", "folder_id": folder, "folder_name": "Invented Folder",
                      "name": doc.name, "path": str(doc), "begun": str(begun)})  # fmt: skip


def test_the_switch_is_the_connectors_own_read_limit() -> None:
    """FALSIFIER: a number typed here instead, and a change to the connector's limit is not followed."""
    try:
        from smokeball_connector.client import _MAX_DOWNLOAD_BYTES
    except ImportError:  # the substrate venv has no connector: the source is the one truth either way
        pytest.skip("the connector is not installed in this venv")
    assert LIMIT == _MAX_DOWNLOAD_BYTES


def test_a_file_at_the_limit_goes_by_the_seat_and_one_over_from_this_disk(seat, tmp_path: Path) -> None:
    s, v, _ = seat
    s.scratch = tmp_path / "scratch"
    assert _file(s, _doc(tmp_path, LIMIT, v), tmp_path / "b1.json")["ok"]
    assert v.calls == ["seat_route"]
    v.calls.clear()
    got = _file(s, _doc(tmp_path / "big", LIMIT + 1), tmp_path / "b2.json")
    assert got["ok"] and v.calls == ["begin_file"] and got["sha256"] == v.sha("m-1", got["file_id"])
    assert v.ends == [({"write_id": f"w-{got['file_id']}", "sha": got["sha256"]}, None)]


def test_killed_between_begin_and_put_then_retried_gives_one_file_with_the_right_bytes(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, v, _ = seat
    doc, begun = _doc(tmp_path, LIMIT + 7), tmp_path / "finish-begun" / "0.json"

    def killed(*_a: Any) -> None:
        raise Killed

    send = seat_upload.UploadOps._send
    monkeypatch.setattr(seat_upload.UploadOps, "_send", killed)  # the begin recorded, no PUT started
    with pytest.raises(Killed):
        _file(s, doc, begun)
    assert len(v.files) == 1 and v.files["f-1"]["data"] == b"" and json.loads(begun.read_text())["file_id"] == "f-1"
    monkeypatch.setattr(seat_upload.UploadOps, "_send", send)
    got = _file(s, doc, begun)
    assert got["ok"] and got["file_id"] == "f-1"
    assert len(v.files) == 1 and v.files["f-1"]["data"] == doc.read_bytes()
    assert v.calls == ["begin_file", "begin_version"]  # the same file completed, never a second begun
    assert [e[1] for e in v.ends] == ["not_uploaded", None]  # the cut short begin ended, the completion landed
    assert not begun.exists()


def test_a_put_that_landed_and_lost_its_end_is_ended_on_the_retry_and_sent_once(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, v, _ = seat
    doc, begun = _doc(tmp_path, LIMIT + 3), tmp_path / "begun.json"

    def landed_then_killed(url: str, path: Path, size: int) -> None:
        v.put(url, path, size)
        raise Killed

    monkeypatch.setattr(seat_upload, "put_presigned", landed_then_killed)
    with pytest.raises(Killed):
        _file(s, doc, begun)
    got = _file(s, doc, begun)
    assert got["ok"] and got["file_id"] == "f-1" and v.files["f-1"]["version"] == "v1" and v.calls == ["begin_file"]


def _landed_then_killed(v: Vendor, monkeypatch: pytest.MonkeyPatch) -> None:
    def put(url: str, path: Path, size: int) -> None:
        v.put(url, path, size)
        raise Killed  # after the bytes landed, before the read-back and the end

    monkeypatch.setattr(seat_upload, "put_presigned", put)


def test_a_retry_over_an_edit_saved_since_ends_changed_and_never_sends_our_bytes_on_top(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a retry that sends a version whenever the file is not ours puts the draft over the firm's edit."""
    s, v, _ = seat
    doc, begun = _doc(tmp_path, LIMIT + 5), tmp_path / "finish-begun" / "0.json"
    _landed_then_killed(v, monkeypatch)
    with pytest.raises(Killed):
        _file(s, doc, begun)
    v.files["f-1"] |= {"data": b"an edit saved on the new file", "version": "v2"}
    monkeypatch.setattr(seat_upload, "put_presigned", v.put)
    got = _file(s, doc, begun)
    assert got == {"ok": False, "error": "begun_file_changed", "folder_id": "fo-1"}
    assert v.files["f-1"]["data"] == b"an edit saved on the new file" and v.calls == ["begin_file"]
    assert [e[1] for e in v.ends] == ["begun_file_changed"]


def test_a_retry_that_cannot_read_the_bytes_yet_waits_and_ends_nothing_then_completes_once(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bytes landed and the practice system serves them late: the retry's reads find nothing, so it waits
    (never ``not_uploaded``, never a second PUT), and a later try, reading them, ends it a success, one version."""
    s, v, _ = seat
    doc, begun = _doc(tmp_path, LIMIT + 9), tmp_path / "finish-begun" / "0.json"
    _landed_then_killed(v, monkeypatch)
    with pytest.raises(Killed):
        _file(s, doc, begun)
    served = {"late": True}
    monkeypatch.setattr(s, "_remote_sha", lambda m, f: None if served["late"] else v.sha(m, f))
    monkeypatch.setattr(seat_upload, "put_presigned", v.put)
    assert _file(s, doc, begun) == {"ok": False, "error": seat_upload.UPLOAD_PENDING, "folder_id": "fo-1"}
    assert v.ends == [] and v.calls == ["begin_file"] and begun.exists()
    served["late"] = False
    got = _file(s, doc, begun)
    assert got["ok"] and got["file_id"] == "f-1" and v.files["f-1"]["version"] == "v1" and v.calls == ["begin_file"]
    assert [e[1] for e in v.ends] == [None] and not begun.exists()


def test_a_read_that_lags_once_within_the_tries_completes_on_the_same_retry(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, v, _ = seat
    doc, begun = _doc(tmp_path, LIMIT + 2), tmp_path / "finish-begun" / "0.json"
    _landed_then_killed(v, monkeypatch)
    with pytest.raises(Killed):
        _file(s, doc, begun)
    lag = {"n": 1}

    def late(m: str, f: str) -> str | None:
        lag["n"] -= 1
        return None if lag["n"] >= 0 else v.sha(m, f)

    monkeypatch.setattr(s, "_remote_sha", late)
    got = _file(s, doc, begun)
    assert got["ok"] and v.calls == ["begin_file"] and v.files["f-1"]["version"] == "v1"


@pytest.mark.parametrize("why", ["put_ConnectError", "put_ConnectTimeout", "put_http_403"])
def test_a_put_that_stored_nothing_is_sent_again_on_the_next_try_as_the_same_file(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    """FALSIFIER: a connect error marked as sent answers ``upload_pending`` for ever and the document never files."""
    s, v, _ = seat
    doc, begun = _doc(tmp_path, LIMIT + 4), tmp_path / "finish-begun" / "0.json"

    def never_stored(*_a: Any) -> None:
        raise RuntimeError(why)

    monkeypatch.setattr(seat_upload, "put_presigned", never_stored)
    assert _file(s, doc, begun)["error"] == seat_upload.UPLOAD_PENDING  # the next tick, never a help
    assert "sent_at" not in json.loads(begun.read_text())
    monkeypatch.setattr(seat_upload, "put_presigned", v.put)
    got = _file(s, doc, begun)
    assert got["ok"] and got["file_id"] == "f-1" and v.calls == ["begin_file", "begin_version"]
    assert v.files["f-1"]["data"] == doc.read_bytes() and len(v.files) == 1


def test_a_connect_failure_is_named_as_one_by_the_put(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    real = httpx.Client
    monkeypatch.setattr(httpx, "put", lambda url, **kw: real(transport=httpx.MockTransport(unreachable)).put(url, **kw))
    with pytest.raises(RuntimeError) as got:
        seat_upload.put_presigned(f"https://up.invalid/f-1?sig={SIG}", _doc(tmp_path, 8), 8)
    assert str(got.value).startswith(seat_upload._NOTHING_STORED)


def _clock(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    at = {"now": 1_000_000.0}
    monkeypatch.setattr(seat_upload, "_now", lambda: at["now"])
    return at


def test_a_kill_mid_upload_that_stored_nothing_is_filed_after_the_wait_as_the_same_file(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, v, _ = seat
    at = _clock(monkeypatch)
    doc, begun = _doc(tmp_path, LIMIT + 6), tmp_path / "finish-begun" / "0.json"

    def killed(*_a: Any) -> None:
        raise Killed  # mid-upload: it went out, and none of it was stored

    monkeypatch.setattr(seat_upload, "put_presigned", killed)
    with pytest.raises(Killed):
        _file(s, doc, begun)
    monkeypatch.setattr(seat_upload, "put_presigned", v.put)
    at["now"] += seat_upload.RESEND_AFTER_S - 1
    assert _file(s, doc, begun)["error"] == seat_upload.UPLOAD_PENDING and v.calls == ["begin_file"]
    at["now"] += 2
    got = _file(s, doc, begun)
    assert got["ok"] and got["file_id"] == "f-1" and v.calls == ["begin_file", "begin_version"]
    assert len(v.files) == 1 and v.files["f-1"]["data"] == doc.read_bytes()
    assert [e[1] for e in v.ends] == ["not_read_back", None] and not begun.exists()


def test_a_resend_after_the_wait_still_reads_first_and_never_covers_an_edit(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, v, _ = seat
    at = _clock(monkeypatch)
    doc, begun = _doc(tmp_path, LIMIT + 6), tmp_path / "finish-begun" / "0.json"
    reads = {"n": 0}
    real = v.sha

    def edit_lands_late(m: str, f: str) -> str | None:  # nothing through the retry's reads, then the firm's edit
        reads["n"] += 1
        return None if reads["n"] <= 4 else real(m, f)

    monkeypatch.setattr(seat_upload, "put_presigned", lambda *_a: (_ for _ in ()).throw(Killed()))
    with pytest.raises(Killed):
        _file(s, doc, begun)
    at["now"] += seat_upload.RESEND_AFTER_S + 1
    v.files["f-1"] |= {"data": b"an edit saved on the new file", "version": "v1"}
    monkeypatch.setattr(s, "_remote_sha", edit_lands_late)
    monkeypatch.setattr(seat_upload, "put_presigned", v.put)
    reads["n"] = 1  # the by-id reads of the retry (3 tries) see nothing; the read just before sending sees it
    got = _file(s, doc, begun)
    assert got["error"] == "begun_file_changed" and v.files["f-1"]["data"] == b"an edit saved on the new file"
    assert v.calls == ["begin_file"]


def test_a_file_never_readable_after_two_sends_and_their_waits_ends_with_the_code(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a wait with no end leaves the thread's later emails behind it for ever."""
    s, v, _ = seat
    at = _clock(monkeypatch)
    monkeypatch.setattr(s, "_remote_sha", lambda _m, _f: None)
    doc, begun = _doc(tmp_path, LIMIT + 1), tmp_path / "finish-begun" / "0.json"
    assert _file(s, doc, begun)["error"] == seat_upload.UPLOAD_PENDING  # sent once, read back nothing
    at["now"] += seat_upload.RESEND_AFTER_S + 1
    assert _file(s, doc, begun)["error"] == seat_upload.UPLOAD_PENDING  # sent once more, the same file
    assert v.calls == ["begin_file", "begin_version"]
    at["now"] += seat_upload.RESEND_AFTER_S - 1
    assert _file(s, doc, begun)["error"] == seat_upload.UPLOAD_PENDING  # the same wait after the second send
    at["now"] += 2
    got = _file(s, doc, begun)
    assert got == {"ok": False, "error": seat_upload.NEVER_READ, "folder_id": "fo-1"}
    assert v.calls == ["begin_file", "begin_version"] and len(v.files) == 1
    home, out = tmp_path / "home", tmp_path / "out"
    (out / "filed").mkdir(parents=True)
    (out / "filed" / "a.pdf").write_bytes(b"%")
    m = {"matter_id": "m-1", "filings": [{"kind": "new", "name": "a.pdf", "kept": "a.pdf", "sha256": "s",
                                          "bytes": 1, "folder_name": "F", "dry_file_id": "dry-1"}]}  # fmt: skip
    home.mkdir()
    end = finish_from.file_all(_in_f(lambda _op, _a: got), home, out, m, lambda _f: "F")
    assert end == "help_filing_unproven"  # back to the lead, never another wait


def test_the_end_is_a_success_only_once_the_file_reads_back_at_our_bytes(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, v, _ = seat
    monkeypatch.setattr(s, "_remote_sha", lambda _m, _f: "0" * 64)
    begun = tmp_path / "begun.json"
    got = _file(s, _doc(tmp_path, LIMIT + 1), begun)
    assert got == {"ok": False, "error": seat_upload.UPLOAD_PENDING, "folder_id": "fo-1"}
    assert v.ends[-1][1] == "not_read_back" and json.loads(begun.read_text())["write"] is None


def test_the_upload_url_is_in_no_log_answer_argument_or_record(seat, tmp_path: Path) -> None:
    s, v, lines = seat
    begun = tmp_path / "begun.json"
    got = _file(s, _doc(tmp_path, LIMIT + 1), begun)
    assert got["ok"]
    on_record = json.dumps([lines, got, v.args, v.ends]) + (begun.read_text() if begun.exists() else "")
    assert SIG not in on_record


def test_an_older_seat_keeps_its_own_route(seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s, v, _ = seat
    real = v.connector
    monkeypatch.setattr(s, "_connector", lambda script, *a: {"ok": False, "error": "seat_older"}
                        if script == seat_scripts.BEGIN_FILE_SCRIPT else real(script, *a))  # fmt: skip
    assert _file(s, _doc(tmp_path, LIMIT + 1, v), tmp_path / "b.json")["ok"] and v.calls == ["seat_route"]


def test_a_large_file_already_filed_is_found_by_id_and_never_sent_again(seat, tmp_path: Path) -> None:
    """The seat's own check downloaded through the capped client and answered "no" above the limit."""
    s, v, _ = seat
    doc = _doc(tmp_path, LIMIT + 1)
    first = _file(s, doc, tmp_path / "b1.json")
    again = _file(s, doc, tmp_path / "b2.json")
    assert again == {**first, "bytes": again["bytes"]} and v.calls == ["begin_file"] and len(v.files) == 1


def test_a_large_version_goes_from_this_disk_and_one_already_there_is_not_sent(seat, tmp_path: Path) -> None:
    s, v, _ = seat
    v.files["f-9"] = {"folder": "fo-1", "name": "Exhibit A.pdf", "version": "v4", "data": b"base"}
    base = hashlib.sha256(b"base").hexdigest()
    doc = _doc(tmp_path, LIMIT + 1)
    ask = {"matter_id": "m-1", "file_id": "f-9", "base_sha256": base, "path": str(doc)}
    got = s("file_version", ask)
    assert got["ok"] and got["sha256"] == v.sha("m-1", "f-9") and v.calls == ["begin_version"]
    assert s("file_version", ask)["ok"] and v.calls == ["begin_version"]  # read back by id: the same version


def test_the_seat_scripts_no_longer_check_by_the_capped_download() -> None:
    """FALSIFIER for "a second check beside it": the seat's own capped check is gone from both routes."""
    assert "download_file" not in seat_scripts.FILE_SCRIPT
    assert "download_file" not in seat_scripts.VERSION_SCRIPT


def test_a_finish_completes_a_new_file_whose_begin_was_recorded_and_hands_one_without(tmp_path: Path) -> None:
    home, out = tmp_path / "home", tmp_path / "out"
    (out / "filed").mkdir(parents=True)
    (out / "filed" / "a.pdf").write_bytes(b"%")
    m = {"matter_id": "m-1", "filings": [{"kind": "new", "name": "a.pdf", "kept": "a.pdf", "sha256": "s",
                                          "bytes": 1, "folder_name": "F", "dry_file_id": "dry-1"}]}  # fmt: skip
    home.mkdir()
    (home / finish_from.FINISH_FILED).write_text(json.dumps({"0": {"in_flight": True}}))
    asked: list[dict[str, Any]] = []

    def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "file":
            asked.append(args)
        return {"ok": True, "folder_id": "fo", "file_id": "f-1", "name": "a.pdf", "bytes": 1, "sha256": "s"}

    assert finish_from.file_all(_in_f(call), home, out, m, lambda _f: "F") == "help_filing_cut_short" and not asked
    begun = home / finish_from.BEGUN / "0.json"
    begun.parent.mkdir()
    begun.write_text("{}")
    got = finish_from.file_all(_in_f(call), home, out, m, lambda _f: "F")
    assert isinstance(got, list) and got[0]["file_id"] == "f-1" and asked[0]["begun"] == str(begun)


def test_a_finish_whose_filing_cannot_be_read_yet_waits_with_it_still_in_flight(tmp_path: Path) -> None:
    home, out = tmp_path / "home", tmp_path / "out"
    (out / "filed").mkdir(parents=True)
    (out / "filed" / "a.pdf").write_bytes(b"%")
    m = {"matter_id": "m-1", "filings": [{"kind": "new", "name": "a.pdf", "kept": "a.pdf", "sha256": "s",
                                          "bytes": 1, "folder_name": "F", "dry_file_id": "dry-1"}]}  # fmt: skip
    home.mkdir()
    wait = {"ok": False, "error": seat_upload.UPLOAD_PENDING, "folder_id": "fo"}
    assert finish_from.file_all(_in_f(lambda _op, _a: wait), home, out, m, lambda _f: "F") == finish_from.UPLOAD_WAIT
    assert json.loads((home / finish_from.FINISH_FILED).read_text())["0"]["in_flight"]


def test_the_put_streams_the_file_with_its_length_and_an_empty_content_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The presigned PUT is signed without a content type and takes no chunked body; a failure names no URL."""
    import httpx

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200 if len(sent) == 1 else 403)

    real = httpx.Client
    monkeypatch.setattr(httpx, "put", lambda url, **kw: real(transport=httpx.MockTransport(handler)).put(url, **kw))
    doc = _doc(tmp_path, 4096)
    seat_upload.put_presigned(f"https://up.invalid/f-1?sig={SIG}", doc, 4096)
    got = sent[0]
    assert got.headers["content-type"] == "" and got.headers["content-length"] == "4096"
    assert "transfer-encoding" not in got.headers and got.read() == doc.read_bytes()
    with pytest.raises(RuntimeError) as refused:
        seat_upload.put_presigned(f"https://up.invalid/f-1?sig={SIG}", doc, 4096)
    assert SIG not in str(refused.value) and str(refused.value) == "put_http_403"
    with pytest.raises(ValueError, match="not_https"):
        seat_upload.put_presigned(f"http://up.invalid/f-1?sig={SIG}", doc, 4096)


# -- every wait on a begun upload has a bound and a stated ending ------------------------------------------------


def _finish(tmp_path: Path, answer: dict[str, Any]) -> str | list[dict[str, Any]]:
    home, out = tmp_path / "home", tmp_path / "out"
    (out / "filed").mkdir(parents=True, exist_ok=True)
    (out / "filed" / "a.pdf").write_bytes(b"%")
    m = {"matter_id": "m-1", "filings": [{"kind": "new", "name": "a.pdf", "kept": "a.pdf", "sha256": "s",
                                          "bytes": 1, "folder_name": "F", "dry_file_id": "dry-1"}]}  # fmt: skip
    home.mkdir(exist_ok=True)
    return finish_from.file_all(
        _in_f(lambda op, _a: answer if op == "file" else {"ok": False}), home, out, m, lambda _f: "F"
    )


def test_a_store_that_refuses_twice_ends_the_filing_never_waits_on(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: read a refusal as pending and a fresh upload goes out every tick, for ever."""
    s, _v, _ = seat
    doc, begun = _doc(tmp_path, LIMIT + 4), tmp_path / "finish-begun" / "0.json"

    def refused(*_a: Any) -> None:
        raise RuntimeError("put_http_403")

    monkeypatch.setattr(seat_upload, "put_presigned", refused)
    assert _file(s, doc, begun)["error"] == seat_upload.UPLOAD_PENDING  # once: the next tick tries the same file
    got = _file(s, doc, begun)
    assert got["error"] == seat_upload.UPLOAD_REFUSED  # SENDS refusals: ended
    assert _finish(tmp_path, got) == "help_filing_unproven"  # the row's own cut-short ending, never another wait


def test_a_begun_file_the_firm_removed_is_begun_fresh_once_then_ends(seat, tmp_path: Path) -> None:
    """FALSIFIER: wait on a begun file gone and the document never files; begin fresh every time and a firm that
    keeps removing it gets a new placeholder every tick."""
    s, v, _ = seat
    doc, begun = _doc(tmp_path, LIMIT + 3), tmp_path / "finish-begun" / "0.json"
    begun.parent.mkdir(parents=True)
    v.files["f-1"] = {"folder": "fo-elsewhere", "name": doc.name, "version": "v0", "data": b""}  # moved by the firm
    begun.write_text(json.dumps({"file_id": "f-1", "folder_id": "fo-1", "write": None, "sha256": _sha(doc)}))
    got = _file(s, doc, begun)
    assert got["ok"] and got["file_id"] == "f-2" and v.files["f-2"]["data"] == doc.read_bytes()  # one fresh begin
    v.files["f-3"] = {"folder": "fo-elsewhere", "name": doc.name, "version": "v0", "data": b""}
    begun.write_text(json.dumps({"file_id": "f-3", "folder_id": "fo-1", "write": None, "sha256": _sha(doc),
                                 seat_upload.FRESH: True}))  # fmt: skip
    got = _file(s, doc, begun)
    assert got["error"] == seat_upload.GONE and len(v.files) == 3  # gone again: no second fresh begin
    assert _finish(tmp_path, got) == "help_filing_unproven"


def _sha(doc: Path) -> str:
    return hashlib.sha256(doc.read_bytes()).hexdigest()


def _meta_fails(s: seat_calls.RealSeat, v: Vendor, monkeypatch: pytest.MonkeyPatch, listed: bool | None) -> None:
    def connector(script: str, *args: str) -> dict[str, Any]:
        return (
            {"ok": False, "error": "timeout_expired"}
            if script == seat_scripts.META_SCRIPT
            else v.connector(script, *args)
        )

    monkeypatch.setattr(s, "_connector", connector)
    monkeypatch.setattr(s, "_listed", lambda _m, _f: listed)


def _begun_unread(tmp_path: Path, v: Vendor) -> tuple[Path, Path]:
    doc, begun = _doc(tmp_path, LIMIT + 3), tmp_path / "finish-begun" / "0.json"
    begun.parent.mkdir(parents=True)
    v.files["f-1"] = {"folder": "fo-1", "name": doc.name, "version": "v0", "data": b""}
    begun.write_text(json.dumps({"file_id": "f-1", "folder_id": "fo-1", "write": None, "sha256": _sha(doc)}))
    return doc, begun


@pytest.mark.parametrize("listed", [True, None])
def test_a_begun_files_record_that_fails_to_read_is_pending_to_the_bound_never_gone(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listed: bool | None
) -> None:
    """FALSIFIER: read a failed record read as gone and a fresh begin leaves a second copy beside the upload still
    settling; never bound it and the document waits for ever."""
    s, v, _ = seat
    at = _clock(monkeypatch)
    doc, begun = _begun_unread(tmp_path, v)
    _meta_fails(s, v, monkeypatch, listed)
    assert _file(s, doc, begun)["error"] == seat_upload.UPLOAD_PENDING
    at["now"] += seat_upload.SENDS * seat_upload.RESEND_AFTER_S - 1
    assert _file(s, doc, begun)["error"] == seat_upload.UPLOAD_PENDING
    assert v.calls == [] and len(v.files) == 1  # no fresh begin
    at["now"] += 2
    got = _file(s, doc, begun)
    assert got["error"] == seat_upload.NEVER_READ and len(v.files) == 1
    assert _finish(tmp_path, got) == "help_filing_unproven"


def test_a_begun_file_the_listing_shows_is_gone_is_begun_fresh(
    seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gone is a listing that was read and lacks the file. FALSIFIER: never trust the listing and a file the firm
    deleted holds the document to the bound."""
    s, v, _ = seat
    doc, begun = _begun_unread(tmp_path, v)
    _meta_fails(s, v, monkeypatch, False)
    got = _file(s, doc, begun)
    assert got["ok"] and got["file_id"] == "f-2" and v.calls == ["begin_file"]

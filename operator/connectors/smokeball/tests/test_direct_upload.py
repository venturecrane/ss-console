"""An upload in two halves (``begin_add_file`` / ``begin_add_file_version``, then ``end_upload``): the seat mints the
presigned URL and records the intent, the bytes go from wherever the caller holds them, and the outcome lands on the
intent's own ``write_id``, from this process or another. ``add_file`` and ``add_file_version`` are those same halves.
Real client, a fake Smokeball and a fake broker socket (test_write_record's); every id is invented."""

from __future__ import annotations

import hashlib
from typing import Any

import httpx
import pytest

from smokeball_connector import write_record as wr
from smokeball_connector.client import SmokeballClient, SmokeballWriteError
from smokeball_connector.uploads import PendingUpload
from test_write_record import _Broker, _clean_env  # noqa: F401 - the shared off-a-seat fixture (autouse) and broker

MID = "0d3fffa2-03aa-4cf5-8e8c-2f77cb3c9d46"
URL = "https://s3.test/up?X-Amz-Signature=invented-signature"
SHA = hashlib.sha256(b"BIGBYTES").hexdigest()
META = {"id": "f-9", "versionId": "v-1", "isDeleted": False, "folder": {"id": "fold-1"}, "name": "Brief",
        "fileExtension": ".docx"}  # fmt: skip


def _client(sent: list[httpx.Request]) -> SmokeballClient:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.method == "POST":
            return httpx.Response(202, json={"fileId": "f-9", "uploadUrl": URL})
        if request.url.path.endswith("/upload"):
            return httpx.Response(200, json={"fileId": "f-9", "uploadUrl": URL})
        if request.method == "GET":
            return httpx.Response(200, json=META)
        return httpx.Response(200)

    client = SmokeballClient.__new__(SmokeballClient)
    client.api_host = "https://api.test"
    client._account_id = None
    client._api_key = "k"
    client._token = "t"
    client._token_deadline = float("inf")
    client._http = httpx.Client(transport=httpx.MockTransport(handler))
    return client


@pytest.fixture
def broker(monkeypatch) -> _Broker:
    b = _Broker()
    monkeypatch.setenv(wr.SOCKET_ENV, b.path)
    monkeypatch.setenv(wr.ACTOR_ENV, "seat-probe:invented@laptop")
    return b


def _puts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r["method"] == "PUT"]


def test_a_begun_upload_is_ended_from_another_process_on_its_own_write_id(broker) -> None:
    """FALSIFIER: begin a second WriteRecord at the end and the pair splits across two write ids."""
    sent: list[httpx.Request] = []
    pending = _client(sent).begin_add_file(MID, "Exhibit", SHA, folder_id="fold-1")
    assert (pending.file_id, pending.url) == ("f-9", URL)
    assert [r["phase"] for r in _puts(broker.rows)] == ["intent"]  # the intent before any byte
    assert not any(r.method == "PUT" for r in sent)  # the seat sent no bytes: the caller does
    carried = dict(pending.write)  # what crosses to the later process
    assert _client([]).end_upload(carried) == {"ok": True}
    intent, result = _puts(broker.rows)
    assert intent["write_id"] == result["write_id"] and result["phase"] == "result"
    assert intent["body_sha256"] == SHA and result["returned_id"] == "f-9" and result["status"] == 200


def test_a_begin_with_no_end_reads_as_an_unknown_outcome(broker) -> None:
    """The uploader died: the intent stands alone, as any write whose answer was lost."""
    _client([]).begin_add_file(MID, "Exhibit", SHA, folder_id="fold-1")
    assert [r["phase"] for r in _puts(broker.rows)] == ["intent"]


def test_a_failed_upload_is_ended_with_its_error(broker) -> None:
    pending = _client([]).begin_add_file(MID, "Exhibit", SHA)
    _client([]).end_upload(pending.write, error="SmokeballWriteError")
    result = _puts(broker.rows)[-1]
    assert result["status"] is None and result["error"] == "SmokeballWriteError" and result["returned_id"] is None


def test_the_upload_url_is_never_in_a_repr_or_the_audit_rows(broker) -> None:
    """The URL is a credential: a pending upload printed or logged shows none of it."""
    pending = _client([]).begin_add_file(MID, "Exhibit", SHA)
    _client([]).end_upload(pending.write)
    assert "invented-signature" not in repr(pending)
    assert all("invented-signature" not in str(r) for r in broker.rows)
    assert "invented-signature" not in str(pending.write)


def test_a_version_begin_compares_and_stops_before_minting(broker) -> None:
    sent: list[httpx.Request] = []
    with pytest.raises(SmokeballWriteError, match="nothing sent"):
        _client(sent).begin_add_file_version(MID, "f-9", SHA, expected_version="v-0")
    assert not any(r.url.path.endswith("/upload") for r in sent) and _puts(broker.rows) == []
    pending = _client([]).begin_add_file_version(MID, "f-9", SHA, expected_version="v-1", expected_name="Brief.docx")
    assert isinstance(pending, PendingUpload) and pending.version_before == "v-1"
    assert [r["phase"] for r in _puts(broker.rows)] == ["intent"]


@pytest.mark.parametrize("version", [False, True], ids=["new_file", "new_version"])
def test_the_whole_upload_is_the_same_two_halves(broker, version) -> None:
    """add_file and add_file_version keep their rows and answers: intent, PUT, result, one write id."""
    sent: list[httpx.Request] = []
    c = _client(sent)
    if version:
        got = c.add_file_version(MID, "f-9", b"BIGBYTES", expected_version="v-1")
        assert got == {"fileId": "f-9", "matterId": MID, "versionBefore": "v-1", "uploaded": True}
    else:
        got = c.add_file(MID, "Exhibit", b"BIGBYTES", folder_id="fold-1")
        assert got == {"fileId": "f-9", "matterId": MID, "fileName": "Exhibit", "uploaded": True}
    intent, result = _puts(broker.rows)
    assert intent["write_id"] == result["write_id"] and intent["body_sha256"] == SHA
    assert [r.content for r in sent if r.method == "PUT"] == [b"BIGBYTES"]


def test_a_proof_run_begins_nothing(broker, monkeypatch) -> None:
    monkeypatch.setenv(wr.PROOF_RUN_ENV, "1")
    sent: list[httpx.Request] = []
    with pytest.raises(wr.ProofRunWriteRefused):
        _client(sent).begin_add_file(MID, "Exhibit", SHA)
    assert sent == [] and broker.rows == []


def test_an_empty_error_is_a_failure_never_a_success(broker) -> None:
    """``str(TimeoutError())`` is "": only ``None`` is a success. FALSIFIER: test the error's truth and a timed-out
    upload is recorded as filed."""
    pending = _client([]).begin_add_file(MID, "Exhibit", SHA)
    _client([]).end_upload(pending.write, error=str(TimeoutError()))
    result = _puts(broker.rows)[-1]
    assert result["status"] is None and result["error"] == "unknown_error" and result["returned_id"] is None


@pytest.mark.parametrize(
    "bad",
    [None, "x", {}, {"write_id": "nope"}, "extra_key", "no_write_id", "not_an_upload_path", "error_carried"],
)
def test_a_missing_or_malformed_state_is_a_clear_failure_and_records_nothing(broker, bad) -> None:
    pending = _client([]).begin_add_file(MID, "Exhibit", SHA)
    good = dict(pending.write)
    state = (
        {
            "extra_key": {**good, "returned_id": "f-OTHER"},
            "no_write_id": {k: v for k, v in good.items() if k != "write_id"},
            "not_an_upload_path": {**good, "path": "/matters/m/tasks"},
            "error_carried": {**good, "error": "stale"},
        }.get(bad, bad)
        if isinstance(bad, str) and bad != "x"
        else bad
    )
    before = len(broker.rows)
    assert _client([]).end_upload(state) == {"ok": False, "error": "bad_state"}
    assert len(broker.rows) == before


def test_the_ending_process_names_its_own_writer(broker, monkeypatch) -> None:
    """The broker takes "operator" only from a child of the gateway: an end from another process records its own
    writer, never the one the state might carry; with none named it fails, visibly."""
    pending = _client([]).begin_add_file(MID, "Exhibit", SHA)
    monkeypatch.setenv(wr.ACTOR_ENV, "seat-probe:invented-workspace")
    assert _client([]).end_upload({**pending.write, "actor": "operator"}) == {"ok": True}
    assert _puts(broker.rows)[-1]["actor"] == "seat-probe:invented-workspace"
    monkeypatch.delenv(wr.ACTOR_ENV)
    assert _client([]).end_upload(pending.write) == {"ok": False, "error": "no_writer"}


def test_a_result_row_the_broker_refuses_is_reported_not_only_printed(broker) -> None:
    pending = _client([]).begin_add_file(MID, "Exhibit", SHA)
    broker.ok = False
    assert _client([]).end_upload(pending.write) == {"ok": False, "error": "not_recorded"}


def test_a_new_file_answer_with_no_id_returns_none(broker) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json={"uploadUrl": URL}) if request.method == "POST" else httpx.Response(200)

    c = _client([])
    c._http = httpx.Client(transport=httpx.MockTransport(handler))
    assert c.add_file(MID, "Exhibit", b"BIGBYTES")["fileId"] is None
    assert _puts(broker.rows)[-1]["returned_id"] is None


def test_a_proof_run_version_whose_compare_stops_keeps_mains_refusal(broker, monkeypatch) -> None:
    """drafting/revise/versions.py decides on "nothing sent": the compare's own error and words come first."""
    monkeypatch.setenv(wr.PROOF_RUN_ENV, "1")
    with pytest.raises(SmokeballWriteError, match="nothing sent"):
        _client([]).add_file_version(MID, "f-9", b"BIGBYTES", expected_version="v-0")
    sent: list[httpx.Request] = []
    with pytest.raises(wr.ProofRunWriteRefused):
        _client(sent).begin_add_file_version(MID, "f-9", SHA, expected_version="v-1")
    assert not any(r.url.path.endswith("/upload") for r in sent)  # refused before anything is minted

"""The seat sends the records the firm's workspace chose (``records/send_by_workspace``).

The record carries values only; the seat re-lists the matter, fetches each file
by id, checks it against what the workspace read, cuts it, spools it once,
writes the one review row, and approves it only where the review hold allows it
today. A dry run writes nothing; a confirm with the dry run's digest writes once,
and its repeat writes nothing. Every name and word here is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from jobs import workspace_take
from jobs.records import send_by_workspace as S
from jobs.records.workspace_job import BINDING
from jobs.records_lane import RecordsLane
from records_contract import replies, review_row as rr
from records_testkit import JOB, MATTER, FakeSmokeball, pdf
from test_records_lane import FakeBroker, _lane, _rows, _submit, seat  # noqa: F401 - pytest fixture used by name

REQUEST = (
    "Please send the police report and the ER records, pages 2-3 of the discovery responses, "
    "the MRI report, the dashcam video, and the bill for 24-200. Also send the police report to adjuster@carrier.test."
)
OTHER_MATTER = "99999999-2222-3333-4444-555555555555"


class LedgerBroker(FakeBroker):
    """The fake broker, keeping each job's row as the records ledger would move it."""

    def _request(self, req: dict[str, Any]) -> dict[str, Any]:
        out = super()._request(req)
        if req["action"] == "records_job_record":
            row = self.rows.setdefault(req["job_id"], {})
            delivery = req.get("delivery") or {}
            if req.get("state"):
                row["state"] = req["state"]
            elif delivery.get("review_id") and req.get("verdict"):
                row.update(state="review", review_id=delivery["review_id"])
            elif delivery.get("status") == "sent":
                row["state"] = "delivered"
            if req.get("reason") is not None:
                row["reason"] = req["reason"]
        return out


@pytest.fixture
def setup(tmp_path: Path, seat: dict[str, Path]):
    return _setup(tmp_path, seat, take=True)


@pytest.fixture
def waiting(tmp_path: Path, seat: dict[str, Path]):
    """The job still waiting in the queue, never taken (a hold-and-check run reads it so)."""
    return _setup(tmp_path, seat, take=False)


def _setup(tmp_path: Path, seat: dict[str, Path], *, take: bool) -> tuple[Any, ...]:
    lane, _old, _ = _lane(tmp_path, seat)
    client = LedgerBroker([])
    lane.broker.client = client
    _submit(lane, client, request_text=REQUEST)
    if take:
        workspace_take.take(lane, JOB, by=S.WORKRUNNER, b=BINDING)
    sb = FakeSmokeball()
    files = {
        "police": sb.add(1, "Police Report.pdf", pdf(6)),
        "er": sb.add(2, "ER Records - Mercy.pdf", pdf(4)),
        "disc": sb.add(3, "Discovery Responses.pdf", pdf(12)),
        "mri1": sb.add(4, "MRI report lumbar.pdf", pdf(2)),
        "mri2": sb.add(5, "MRI report cervical.pdf", pdf(2)),
        "notes": sb.add(6, "Attorney notes the ER records.pdf", pdf(1)),
    }
    return lane, client, sb, files


def _f(sb: FakeSmokeball, fid: str, pages: str | None = None) -> dict[str, Any]:
    data = sb.blobs[f"https://s3/{fid}"]
    return {
        "file_id": fid,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        **({"pages": pages} if pages else {}),
    }


def _record(sb: FakeSmokeball, files: dict[str, str], *items: dict[str, Any]) -> dict[str, Any]:
    if not items:
        items = (
            {"n": 1, "asked": "the police report", "reason": "found", "files": [_f(sb, files["police"])]},
            {"n": 2, "asked": "the ER records", "reason": "found", "files": [_f(sb, files["er"])]},
            {"n": 3, "asked": "pages 2-3 of the discovery responses", "reason": "found",
             "files": [_f(sb, files["disc"], "2-3")]},
        )  # fmt: skip
    return {"job_id": JOB, "matter_id": MATTER, "items": list(items)}


def _run(lane: RecordsLane, sb: FakeSmokeball, rec: dict[str, Any], capsys, **kw: Any) -> tuple[int, dict[str, Any]]:
    args = {"dry_run": False, "confirm": None, "by": S.WORKRUNNER, **kw}
    code = S.run(lane, JOB, rec, client=sb, **args)
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _send(lane: RecordsLane, sb: FakeSmokeball, rec: dict[str, Any], capsys) -> tuple[int, dict[str, Any]]:
    code, dry = _run(lane, sb, rec, capsys, dry_run=True)
    assert code == S.DONE, dry
    return _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])


def test_a_dry_run_prints_the_reply_and_its_digest_and_writes_nothing(setup, seat, capsys) -> None:
    lane, client, sb, files = setup
    before = len(client.records)
    code, out = _run(lane, sb, _record(sb, files), capsys, dry_run=True)
    assert code == S.DONE and out["dry_run"] and out["verdict"] == "delivered" and not out["smd_reviews_first"]
    assert out["reply_text"] == (
        "Attached: Police Report.pdf (6 pages); ER Records - Mercy.pdf (4 pages); "
        "Discovery Responses pp. 2-3.pdf (2 pages)."
    )
    assert [i["outcome"] for i in out["items"]] == ["attached"] * 3 and out["replies"] == 1
    assert client.spool == {} and _rows(seat) == [] and len(client.records) == before
    jd = lane.job_dir(JOB)
    assert not (jd / "data").exists() and not [p for p in jd.iterdir() if p.name.startswith("records-send-")]
    assert lane._daemon_state(JOB)["state"] == S.WORKRUNNER


def test_a_confirm_writes_one_row_approved_and_its_repeat_writes_nothing(setup, seat, capsys) -> None:
    lane, client, sb, files = setup
    rec = _record(sb, files)
    code, out = _send(lane, sb, rec, capsys)
    assert code == S.DONE and out["ok"]
    (row,) = _rows(seat)
    assert row["to"] == "pat.lane@example-firm.test" and row["message_id"] == "AAMkAGraphMessageId0001"
    assert row["reason"] == "" and [f["name"] for f in row["batches"][0]] == [
        "Police Report.pdf", "ER Records - Mercy.pdf", "Discovery Responses pp. 2-3.pdf",
    ]  # fmt: skip
    assert (seat["decisions"] / f"{row['id']}.{row['digest']}.approve").is_file()
    assert client.rows[JOB]["state"] == "review" and len(client.spool) == 3
    st = lane._daemon_state(JOB)
    assert st["state"] == "review" and st["review_watch"]["id"] == row["id"]
    assert not (lane.queue / f"{JOB}.json").exists()  # the take's queued copy is set aside
    spool, records = dict(client.spool), len(client.records)
    code, again = _run(lane, sb, rec, capsys, confirm=out["digest"], plan_seen=out["plan"])
    assert code == S.DONE and again["already"] and client.spool == spool and len(client.records) == records
    assert len(_rows(seat)) == 1


def test_review_first_still_holds_the_row_for_smd(setup, seat, capsys) -> None:
    lane, client, sb, files = setup
    seat["customer"].write_text(
        yaml.safe_dump({"matter_file_delivery": {"recipients": ["@x.test"], "review_first": 3}})
    )
    code, out = _send(lane, sb, _record(sb, files), capsys)
    assert code == S.DONE and out["smd_reviews_first"]
    (row,) = _rows(seat)
    assert not seat["decisions"].exists() or not list(seat["decisions"].iterdir())
    assert "decision" not in client.records[-1]["delivery"]


def test_a_record_about_another_person_is_held_for_smd_and_fetches_nothing(setup, seat, capsys) -> None:
    lane, client, sb, files = setup
    item = {"n": 1, "asked": "the police report", "reason": "found", "files": [_f(sb, files["police"])],
            "for_another_person": True}  # fmt: skip
    code, out = _send(lane, sb, _record(sb, files, item), capsys)
    assert code == S.DONE and out["verdict"] == "held" and out["reply_text"] == "SMD is finishing this request."
    (row,) = _rows(seat)
    assert row["reason"].startswith("for_another_person:") and row["batches"] == []
    assert not seat["decisions"].exists() or not list(seat["decisions"].iterdir())
    assert sb.downloads == [] and client.spool == {} and client.alerts == ["gate_held"]


def test_what_is_not_sent_is_said_in_code_words(setup, capsys) -> None:
    lane, _client, sb, files = setup
    rec = _record(
        sb,
        files,
        {"n": 1, "asked": "the MRI report", "reason": "ambiguous", "candidates": [files["mri1"], files["mri2"]]},
        {"n": 2, "asked": "the dashcam video", "reason": "not_found"},
        {"n": 3, "asked": "the bill for 24-200", "reason": "other_matter"},
        {"n": 4, "asked": "the police report", "reason": "other_recipient", "files": [_f(sb, files["police"])]},
    )
    code, out = _run(lane, sb, rec, capsys, dry_run=True)
    assert code == S.DONE
    assert out["reply_text"].split("\n\n") == [
        "Attached: Police Report.pdf (6 pages).",
        "More than one document could be the MRI report: MRI report lumbar.pdf; "
        "MRI report cervical.pdf. Reply with the one you want.",
        "Not found in the matter's file: the dashcam video.",
        "I send from one matter per request; ask again for the bill for 24-200.",
        replies.OTHER_RECIPIENT,
    ]


def test_too_large_and_too_many_attach_nothing_and_name_the_files(setup, capsys, monkeypatch) -> None:
    from records_contract import limits

    lane, _client, sb, files = setup
    big = {"n": 1, "asked": "the police report", "reason": "found", "files": [_f(sb, files["police"])]}
    real = limits.MAX_FILE_BYTES
    monkeypatch.setattr(limits, "MAX_FILE_BYTES", 10)
    code, out = _run(lane, sb, _record(sb, files, big), capsys, dry_run=True)
    assert code == S.DONE and out["items"][0]["outcome"] == "too_large"
    assert out["reply_text"] == "Police Report.pdf is too large to email whole; tell me which pages."
    monkeypatch.setattr(limits, "MAX_FILE_BYTES", real)
    fetched = list(sb.downloads)
    many = [sb.add(10 + i, f"Clinic record {i}.pdf", pdf(1)) for i in range(10)]
    item = {"n": 1, "asked": "the ER records", "reason": "found", "files": [_f(sb, f) for f in many]}
    code, out = _run(lane, sb, _record(sb, files, item), capsys, dry_run=True)
    assert code == S.DONE and out["items"][0]["outcome"] == "too_many" and out["items"][0]["attached"] == []
    assert out["reply_text"].startswith(
        "10 documents could be the ER records: Clinic record 0.pdf; Clinic record 1.pdf;"
    )
    assert sb.downloads == fetched  # listed, never fetched


def test_more_than_one_request_carries_attaches_nothing(setup, capsys) -> None:
    lane, _client, sb, files = setup
    extra = [sb.add(20 + i, f"Bill {i}.pdf", pdf(1)) for i in range(5)]
    rec = _record(
        sb,
        files,
        {"n": 1, "asked": "the ER records", "reason": "found", "files": [_f(sb, f) for f in extra]},
        {"n": 2, "asked": "the police report", "reason": "found", "files": [_f(sb, f) for f in extra[:3]] +
         [_f(sb, files["police"]), _f(sb, files["er"])]},
    )  # fmt: skip
    code, out = _run(lane, sb, rec, capsys, dry_run=True)
    assert code == S.DONE and [i["outcome"] for i in out["items"]] == ["over_limit", "over_limit"]
    assert out["reply_text"].startswith("The documents asked for come to 10 files, more than one request can carry")


@pytest.mark.parametrize(
    "change,code",
    [
        ("changed", S.CHANGED),
        ("not_listed", S.CHANGED),
        ("other_matter_file", S.REFUSED),
        ("internal", S.REFUSED),
        ("not_their_words", S.REFUSED),
        ("pages_past_end", S.REFUSED),
        ("wrong_matter", S.REFUSED),
    ],
)
def test_the_seat_refuses_what_it_cannot_send(setup, seat, capsys, change: str, code: int) -> None:
    lane, client, sb, files = setup
    item: dict[str, Any] = {"n": 1, "asked": "the police report", "reason": "found", "files": [_f(sb, files["police"])]}
    rec = _record(sb, files, item)
    if change == "changed":
        sb.blobs[f"https://s3/{files['police']}"] = pdf(7)
    elif change == "not_listed":
        item["files"][0]["file_id"] = "77777777-aaaa-bbbb-cccc-dddddddddddd"
    elif change == "other_matter_file":
        sb.meta[files["police"]]["matter"] = {"href": f"/matters/{OTHER_MATTER}"}
    elif change == "internal":
        item.update(asked="the ER records", files=[_f(sb, files["notes"])])
    elif change == "not_their_words":
        item["asked"] = "the accident report"
    elif change == "pages_past_end":
        item["files"][0]["pages"] = "5-9"
    elif change == "wrong_matter":
        rec["matter_id"] = OTHER_MATTER
    got, out = _run(lane, sb, rec, capsys, dry_run=True)
    assert got == code and not out.get("ok", False)
    assert client.spool == {} and _rows(seat) == []


def test_a_confirm_cut_short_finishes_on_its_repeat_with_one_row_and_one_spool_each(setup, seat, capsys) -> None:
    lane, client, sb, files = setup
    rec = _record(sb, files)
    code, dry = _run(lane, sb, rec, capsys, dry_run=True)
    client.record_errors = ["the socket closed"]
    code, out = _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])
    assert code == S.PARTWAY and len(_rows(seat)) == 1
    spool = dict(client.spool)
    downloads = list(sb.downloads)
    code, out = _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])
    assert code == S.DONE and out["ok"] and client.spool == spool and sb.downloads == downloads
    assert len(_rows(seat)) == 1 and client.rows[JOB]["state"] == "review"
    other = _record(sb, files, {"n": 1, "asked": "the police report", "reason": "not_found"})
    assert _run(lane, sb, other, capsys, dry_run=True)[0] == S.REFUSED  # one reply per job, ever


def test_a_send_cut_short_can_be_neither_released_nor_ended_and_its_confirm_finishes_it(setup, seat, capsys) -> None:
    """FALSIFIER: let release or end pass a send cut short after its row was written and approved,
    and a second take sends the records again, or the job ends failed while its row still sends."""
    from jobs.hand_delivery import Refused

    lane, client, sb, files = setup
    rec = _record(sb, files)
    _code, dry = _run(lane, sb, rec, capsys, dry_run=True)
    client.record_errors = ["the socket closed"]
    assert _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])[0] == S.PARTWAY
    (row,) = _rows(seat)
    assert (seat["decisions"] / f"{row['id']}.{row['digest']}.approve").is_file()
    for act in (
        lambda: workspace_take.release(lane, JOB, by=S.WORKRUNNER, b=BINDING),
        lambda: workspace_take.end(lane, JOB, by=S.WORKRUNNER, code="could_not", b=BINDING),
    ):
        with pytest.raises(Refused, match="repeat the same --confirm"):
            act()
    assert (lane.job_dir(JOB) / "data" / "cuts").is_dir() and client.rows[JOB]["state"] == "running"
    assert _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])[0] == S.DONE
    assert len(_rows(seat)) == 1 and client.rows[JOB]["state"] == "review"


def test_a_job_with_no_send_under_way_is_released_and_ended_as_before(setup) -> None:
    lane, client, _sb, _files = setup
    workspace_take.release(lane, JOB, by=S.WORKRUNNER, b=BINDING)
    assert client.rows[JOB]["state"] == "queued" and (lane.queue / f"{JOB}.json").is_file()


def test_a_wrong_digest_or_no_take_is_refused(setup, seat, capsys) -> None:
    lane, client, sb, files = setup
    rec = _record(sb, files)
    assert _run(lane, sb, rec, capsys, confirm="0" * 16, plan_seen="0" * 16)[0] == S.REFUSED
    assert _rows(seat) == [] and client.spool == {}
    assert _run(lane, sb, rec, capsys, dry_run=True, by="smd")[0] == S.REFUSED
    lane._write_state(JOB, state="queued_elsewhere")
    assert _run(lane, sb, rec, capsys, dry_run=True)[0] == S.REFUSED


def test_the_lanes_watch_delivers_it_and_the_matters_bytes_go(setup, seat, capsys) -> None:
    lane, client, sb, files = setup
    code, _out = _send(lane, sb, _record(sb, files), capsys)
    data = lane.job_dir(JOB) / "data"
    assert code == S.DONE and (data / "files").is_dir() and (data / "cuts").is_dir()
    (row,) = _rows(seat)
    rr.write_row({**row, "status": rr.STATUS_SENT}, seat["review"])
    lane.check_review_watches()
    assert lane._daemon_state(JOB)["state"] == "delivered" and client.rows[JOB]["state"] == "delivered"
    assert client.proven == [JOB]
    assert not (data / "files").exists() and not (data / "cuts").exists()


def test_only_a_delivered_ending_removes_the_fetched_files_and_cuts(tmp_path: Path, seat) -> None:
    """A failed or stopped job may be resumed, and its run keeps every stage it finished
    (``resume.py``), its cuts among them: those endings leave the bytes to the wipe."""
    lane, _client, _ = _lane(tmp_path, seat)
    data = lane.job_dir(JOB) / "data"
    for name in ("files", "cuts", "locate"):
        (data / name).mkdir(parents=True)
        (data / name / "x.pdf").write_bytes(b"%PDF-")
    for state in ("review", "failed", "stopped_by_smd"):
        lane._write_state(JOB, state=state)
        assert (data / "files").is_dir() and (data / "cuts").is_dir(), state
    lane._write_state(JOB, state="delivered")
    assert not (data / "files").exists() and not (data / "cuts").exists() and (data / "locate").is_dir()


#: A records child that keeps its cut stage across a resume, as ``records/run.py`` does: the first
#: run cuts and then fails; the resumed run finds its cut stage done, cuts nothing, and delivers.
RESUMING = r"""
import hashlib, json, pathlib, sys
data = pathlib.Path(sys.argv[1]) / "data"
state = data / "state.json"
done = json.loads(state.read_text()) if state.is_file() else {}
blob = b"%PDF-1.4 a cut " + b"x" * 3000
cut = {"n": 1, "k": 1, "file_id": "00000001-aaaa-bbbb-cccc-dddddddddddd", "pages": "1-4", "page_count": 4,
       "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob), "name": "Clinic pp. 1-4.pdf", "path": "cuts/1-1.pdf"}
if not done.get("cut"):
    (data / "cuts").mkdir(parents=True, exist_ok=True)
    (data / "cuts" / "1-1.pdf").write_bytes(blob)
    (data / "cuts.json").write_text(json.dumps([cut]))
    state.write_text(json.dumps({"cut": "done"}))
    v = {"verdict": "failed", "stage": "facts", "reason": "unexpected: the reply could not be composed", "cents": 0}
else:
    (data / "facts.json").write_text(json.dumps({"reply_text": "Attached: Clinic pp. 1-4.pdf (4 pages).", "reply_html": "<p>x</p>", "items": []}))
    proof = {"readback": "confirmed", "files": [{k: cut[k] for k in ("name", "file_id", "size", "sha256")}],
             "review": "code_only", "review_cents": 0, "review_model": ""}
    v = {"verdict": "delivered", "stage": "verdict", "cents": 0, "items": [{"n": 1, "outcome": "attached", "files": 1}],
         "cuts": [cut], "proof": proof}
(pathlib.Path(sys.argv[1]) / "verdict.json").write_text(json.dumps(v))
print(json.dumps(v))
"""


def test_a_job_resumed_after_its_cut_stage_delivers_its_cuts(tmp_path: Path, seat) -> None:
    """FALSIFIER: remove the cuts when the job fails and the resumed run, which skips the cut
    stage it finished, cannot spool them: the job defers every tick and never replies."""
    import sys

    lane, client, _ = _lane(tmp_path, seat)
    script = tmp_path / "resuming.py"
    script.write_text(RESUMING)
    lane.runner_cmd = [sys.executable, str(script)]
    _submit(lane, client)
    assert lane.tick() == "failed"
    (lane.queue / f".resume-{JOB}.json").write_text(json.dumps({"job_id": JOB, "reason": "fixed the inputs"}))
    assert lane.tick() == "review"
    (row,) = _rows(seat)
    assert len(row["batches"][0]) == 1 and row["batches"][0][0]["handle"] in client.spool


def test_an_item_whose_only_matches_are_internal_papers_sends_nothing_and_says_so(setup, capsys) -> None:
    lane, _client, sb, files = setup
    internal = {"n": 1, "asked": "the ER records", "reason": "internal"}
    code, out = _run(lane, sb, _record(sb, files, internal), capsys, dry_run=True)
    assert code == S.DONE and out["items"][0]["outcome"] == "internal" and out["items"][0]["attached"] == []
    assert out["reply_text"] == replies.internal_line("the ER records") and sb.downloads == []
    attaching = {**internal, "reason": "found", "files": [_f(sb, files["notes"])]}
    assert _run(lane, sb, _record(sb, files, attaching), capsys, dry_run=True)[0] == S.REFUSED
    with_files = {**internal, "files": [_f(sb, files["notes"])]}
    assert _run(lane, sb, _record(sb, files, with_files), capsys, dry_run=True)[0] == S.REFUSED


def test_resolve_matter_reads_the_envelopes_matter_as_the_send_does(monkeypatch) -> None:
    from jobs import arrivals

    from jobs.hand_delivery import Refused

    assert S.resolve_matter({"matter_id": MATTER.upper()}, None) == MATTER
    rows = [{"id": MATTER, "number": "24-118"}, {"id": OTHER_MATTER, "number": "24-200"}]
    monkeypatch.setattr(arrivals, "open_matters", lambda _run, _statuses: rows)
    assert S.resolve_matter({"matter_id": "24-118"}, object()) == MATTER
    for env in ({"matter_id": "24-999"}, {}, {"matter_id": "not a matter!"}):
        with pytest.raises(Refused):
            S.resolve_matter(env, object())
    monkeypatch.setattr(arrivals, "open_matters", lambda _run, _statuses: [*rows, {"id": MATTER, "number": "24-200"}])
    with pytest.raises(Refused):
        S.resolve_matter({"matter_id": "24-200"}, object())  # a number naming two matters names none


def test_a_file_the_preparation_refuses_is_named_in_the_reply_never_dropped(setup, capsys, monkeypatch) -> None:
    """An encrypted or active PDF: the connector's one preparation path refuses it; the
    reply still names it (``replies.REFUSED['could_not']``), and nothing of it is attached."""
    from smokeball_connector import matter_files as mf

    lane, _client, sb, files = setup

    def refuse(_source: Path, _span: Any) -> Any:
        raise mf.StageRefused("the PDF is encrypted")

    monkeypatch.setattr(mf, "prepare_local", refuse)
    item = {"n": 1, "asked": "the police report", "reason": "found", "files": [_f(sb, files["police"])]}
    code, out = _run(lane, sb, _record(sb, files, item), capsys, dry_run=True)
    assert code == S.DONE and out["items"][0]["outcome"] == "could_not" and out["items"][0]["attached"] == []
    assert "Police Report.pdf" in out["reply_text"]


def test_a_dry_run_of_a_waiting_job_needs_no_take_and_its_confirm_still_does(waiting, seat, capsys) -> None:
    """FALSIFIER: gate the dry run on the take and a hold-and-check run, which never takes the job, is refused."""
    lane, client, sb, files = waiting
    rec = _record(sb, files)
    code, out = _run(lane, sb, rec, capsys, dry_run=True)
    assert code == S.DONE and out["verdict"] == "delivered", out
    assert client.spool == {} and _rows(seat) == [] and (lane.queue / f"{JOB}.json").is_file()
    assert not lane.job_dir(JOB).exists() and not [p for p in lane.run_dir.iterdir() if ".records-send-" in p.name]
    assert (
        _run(lane, sb, rec, capsys, confirm=out["digest"], plan_seen=out["plan"])[0] == S.REFUSED
    )  # the confirm keeps the take's gate
    assert client.spool == {} and _rows(seat) == []


def test_a_dry_run_of_a_job_the_seats_own_route_claimed_is_refused(waiting, capsys) -> None:
    lane, _client, sb, files = waiting
    lane.job_dir(JOB).mkdir(parents=True)
    lane._write_state(JOB, claimed=True, state="running")
    assert _run(lane, sb, _record(sb, files), capsys, dry_run=True)[0] == S.REFUSED


def test_a_file_past_the_fetch_limit_is_named_too_large_without_a_sha256_and_never_fetched(setup, capsys) -> None:
    """The workspace cannot pull a file past the fetch limit, so it has no sha256 for it: the seat
    measures the file ITSELF and names it with the too-large sentence; the job does not hold."""
    from records_contract.limits import MAX_SOURCE_BYTES

    lane, _client, sb, files = setup
    big = sb.add(30, "Hospital chart.pdf", pdf(1))
    sb.meta[big]["sizeBytes"] = MAX_SOURCE_BYTES + 1
    item = {"n": 1, "asked": "the ER records", "reason": "found", "files": [{"file_id": big}]}
    code, out = _run(lane, sb, _record(sb, files, item), capsys, dry_run=True)
    assert code == S.DONE and out["items"][0]["outcome"] == "too_large_source"
    assert out["reply_text"] == replies.too_large_source_line({"name": "Hospital chart.pdf", "folder": ""})
    assert big not in sb.downloads


def test_the_seat_measures_the_size_itself_never_the_records(setup, capsys) -> None:
    from records_contract.limits import MAX_SOURCE_BYTES

    lane, _client, sb, files = setup
    # No sha256 and the seat measures it under the limit: the workspace should have read it. Refused.
    unread = {"n": 1, "asked": "the police report", "reason": "found", "files": [{"file_id": files["police"]}]}
    assert _run(lane, sb, _record(sb, files, unread), capsys, dry_run=True)[0] == S.REFUSED
    # A size given without a sha256 is refused outright: a size is never taken from the record alone.
    sized = {**unread, "files": [{"file_id": files["police"], "size": MAX_SOURCE_BYTES + 1}]}
    assert _run(lane, sb, _record(sb, files, sized), capsys, dry_run=True)[0] == S.REFUSED
    # A sha256 and a small size, while the matter's own record says the file is past the limit: never fetched.
    sb.meta[files["police"]]["sizeBytes"] = MAX_SOURCE_BYTES + 1
    read = {**unread, "files": [_f(sb, files["police"])]}
    code, out = _run(lane, sb, _record(sb, files, read), capsys, dry_run=True)
    assert code == S.DONE and out["items"][0]["outcome"] == "too_large_source" and sb.downloads == []

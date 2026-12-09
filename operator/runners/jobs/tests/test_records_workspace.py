"""The records kind on the firm's workspace, the seat's side: the take and its release edge, the read-only plan,
and the writer that checks every file again and sends the reply once, to the person who asked and nobody else.

Each check's test was seen failing with the check switched off. Made-up matters, files and words only
(``records_ws_kit``).
"""

from __future__ import annotations

import hashlib
import json

import pytest

from records_ws_kit import ASKER, CLIENT, M1, MSG, NUMBER, Seat, pdf, two

from jobs.records import deliver, send_files, send_plan, workspace_job as wj
from jobs.workspace_write import CHANGED, DONE, PARTWAY, REFUSED
from records_contract import review_row as rr

ASK = f"Matter {NUMBER}: please send the Police Report and the Vale Declaration. Thanks"


def _seat(tmp_path, monkeypatch, **kw) -> Seat:
    seat = Seat(tmp_path, monkeypatch, **kw)
    seat.sb.file(1, "Police Report.pdf", pdf(6))
    seat.sb.file(2, "Jordan Vale Declaration with exhibits.pdf", pdf(4))
    seat.sb.file(3, "Attorney Notes re Police Report.pdf", pdf(2))
    return seat


def _ready(seat: Seat, capsys, text: str = ASK, **kw) -> tuple[str, dict]:
    job = seat.submit(text, **kw)
    seat.take(job)
    return job, seat.plan(job, capsys)


def _fid(n: int) -> str:
    return f"{n:08d}-aaaa-bbbb-cccc-dddddddddddd"


def _both(seat: Seat, capsys, text: str = ASK) -> tuple[str, dict, dict]:
    """A request for two files, each named by both reads."""
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["the Police Report", "the Vale Declaration"], two(n1=[_fid(1)], n2=[_fid(2)]))
    return job, plan, rec


# ---- the take and the ledger's release edge ---------------------------------------------------------------


def test_a_taken_request_goes_back_to_waiting_and_the_old_route_cannot_use_the_edge(tmp_path, monkeypatch):
    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(ASK)
    seat.take(job)
    assert seat.row(job)["state"] == "running" and seat.row(job)["reason"].startswith("workrunner")
    wj.release(seat.lane, job, by="workrunner")
    assert seat.row(job)["state"] == "queued" and seat.row(job)["reason"].startswith("lane_unproven: ")
    assert seat.client.audit_types()[-1] == "RECORDS_JOB_RELEASED"
    seat.ledger.record(job, {"state": "running", "reason": "claimed by the seat's own route"})
    with pytest.raises(ValueError, match="illegal transition running -> queued"):
        seat.ledger.record(job, {"state": "queued", "reason": "lane_unproven: matter-records"})


def test_the_take_its_progress_and_its_end_get_audit_rows_of_their_own(tmp_path, monkeypatch):
    """Paused at the wall: the workspace notes progress, and work_failed ends it with its cost; a run
    record rides the take and the end to their audit rows."""
    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(ASK)
    seat.take(job)
    wj.progress(seat.lane, job, by="workrunner", marker="find", cents=12)
    wj.end(seat.lane, job, by="workrunner", code="work_failed", cents=30)
    assert seat.client.audit_types() == ["RECORDS_JOB_RUNNING", "RECORDS_JOB_PROGRESS", "RECORDS_JOB_PROGRESS",
                                             "RECORDS_JOB_FAILED"]  # fmt: skip
    rows = [json.loads(r["metadata"]) for r in seat.client.audit]
    assert rows[0]["run"]["event"] == "start" and rows[-1]["run"]["event"] == "stop"
    assert seat.row(job)["state"] == "failed" and seat.row(job)["cents"] == 30 and seat.rows() == []


def test_stopped_by_smd_ends_a_taken_request_and_nothing_goes(tmp_path, monkeypatch):
    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(ASK)
    seat.take(job)
    wj.end(seat.lane, job, by="workrunner", code="stopped_by_smd")
    assert seat.row(job)["reason"].startswith("stopped_by_smd:") and not (seat.queue / f"{job}.json").exists()
    assert seat.rows() == []


# ---- the plan reads and writes nothing --------------------------------------------------------------------


def test_the_plan_names_the_one_matter_its_client_and_its_files_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(ASK)
    plan = seat.plan(job, capsys)  # a waiting request: read before any take
    assert plan["matter"] == {"id": M1, "number": NUMBER, "client": CLIENT}
    assert [r["name"] for r in plan["index"]][:1] == ["Attorney Notes re Police Report.pdf"]
    assert plan["request"] == ASK and plan["internal_words"] == [] and seat.row(job)["state"] == "queued"


@pytest.mark.parametrize(
    ("text", "subject", "extra", "whole"),
    [
        ("Please send the police report.", "", {}, "no_matter"),
        # A number the turn passed that the email's own words lack is never one the email names.
        ("Please send the police report.", "", {"matter_id": NUMBER}, "no_matter"),
        (f"Send the police report on {NUMBER} and the one on 24-0999.", "", {}, "one_matter"),
        ("Send the police report.", "Matter 23-1111", {}, "not_open"),
    ],
    ids=["no-number", "model-number-not-in-email", "two-numbers", "not-open"],
)
def test_the_plan_answers_a_whole_request_by_code(tmp_path, monkeypatch, capsys, text, subject, extra, whole):
    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(text, subject=subject, **extra)
    plan = seat.plan(job, capsys)
    assert plan["whole"] == whole and "index" not in plan


def test_the_matter_number_in_the_subject_counts(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    plan = seat.plan(seat.submit("Please send the police report.", subject=f"Records, {NUMBER}"), capsys)
    assert plan["matter"]["id"] == M1


# ---- the endings ---------------------------------------------------------------------------------------


def test_sent_all_one_row_to_the_asker_with_the_files_and_code_words(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, out = seat.send(job, rec, capsys)
    assert code == DONE, out
    (row,) = seat.rows()
    assert row["to"] == ASKER and row["message_id"] == MSG and row["session_id"] == f"records:{job}"
    assert row["text"].splitlines()[0] == f"Matter {NUMBER}, client {CLIENT}."
    assert "Attached: Police Report.pdf (6 pages); Jordan Vale Declaration with exhibits.pdf (4 pages)." in row["text"]
    sent = [f for b in row["batches"] for f in b]
    assert [f["sha256"] for f in sent] == [r["sha256"] for r in rec["attach"]]  # whole PDFs go as the matter holds them
    assert seat.decisions_written() == [f"{row['id']}.{row['digest']}.approve"]
    assert seat.row(job)["state"] == "review" and not (seat.queue / f"{job}.json").exists()
    seat.swept()
    assert seat.row(job)["state"] == "delivered" and seat.client.alerts == []


def test_sent_in_part_says_each_item_not_sent(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    text = f"Matter {NUMBER}: the Police Report and the hospital bill please"
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["the Police Report", "the hospital bill"], two(n1=[_fid(1)], n2=[]))
    code, out = seat.send(job, rec, capsys)
    assert code == DONE, out
    (row,) = seat.rows()
    assert "Not found in the matter's file: the hospital bill." in row["text"]
    assert [i["outcome"] for i in out["items"]] == ["attached", "not_found"]
    seat.swept()
    assert seat.row(job)["state"] == "delivered"


def test_answered_with_no_file_proves_nothing_to_file(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, plan = _ready(seat, capsys, f"Matter {NUMBER}: the hospital bill please")
    rec = seat.record(job, plan, ["the hospital bill"], two(n1=[]))
    code, out = seat.send(job, rec, capsys)
    assert code == DONE and out["attachments"] == 0
    (row,) = seat.rows()
    assert row["batches"] == [] and "Not found" in row["text"]
    seat.swept()
    assert seat.row(job)["state"] == "delivered" and seat.client.alerts == []


def test_a_whole_request_could_not_is_answered_and_ends_failed_with_its_code_paging_nobody(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch)
    job, plan = _ready(seat, capsys, "Please send the police report.")
    code, out = seat.send(job, {"job": job, "matter": None, "whole": "no_matter", "items": [], "attach": []}, capsys)
    assert code == DONE and out["verdict"] == "held", out
    (row,) = seat.rows()
    assert row["text"] == "I could not find a matter number in your request; send it again with the matter number."
    assert seat.decisions_written() == [f"{row['id']}.{row['digest']}.approve"]
    seat.swept()
    got = seat.row(job)
    assert got["state"] == "failed" and got["reason"].startswith("no_matter:") and seat.client.alerts == []


def test_the_brokers_refusal_of_the_send_fails_the_job_and_pages(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    assert seat.send(job, rec, capsys)[0] == DONE
    seat.swept(rr.STATUS_FAILED)
    assert seat.row(job)["state"] == "failed" and seat.client.alerts == ["reply_unproven"]


def test_review_first_still_left_writes_no_decision(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, review_first=10)
    job, _plan, rec = _both(seat, capsys)
    assert seat.send(job, rec, capsys)[0] == DONE
    assert len(seat.rows()) == 1 and seat.decisions_written() == []


# ---- once ---------------------------------------------------------------------------------------------


def test_killed_between_spool_and_row_sends_once(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, dry = seat.dry(job, rec, capsys)
    real = deliver.row
    calls = {"n": 0}

    def killed(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("the Machine stopped between the spool and the row")
        return real(*a, **k)

    monkeypatch.setattr(deliver, "row", killed)
    assert seat.send(job, rec, capsys, dry=dry)[0] == PARTWAY and seat.client.puts == 2 and seat.rows() == []
    with pytest.raises(wj.Refused, match="run its confirm again"):
        wj.release(seat.lane, job, by="workrunner")
    code, out = seat.send(job, rec, capsys, dry=dry)
    assert code == DONE, out
    assert seat.client.puts == 2 and len(seat.rows()) == 1


def test_a_send_cut_short_is_finished_from_its_saved_plan_whatever_record_comes_with_the_confirm(
    tmp_path, monkeypatch, capsys
):
    """Review item 8 (2026-12-09): a crash after the first write stranded the job unless the identical record
    was sent again. The saved, fully vetted plan is now finished keyed by the job alone: a dry run prints its
    digests, and the confirm repeating them sends exactly the saved plan, once. FALSIFIER: refuse any record
    but the one that began the write."""
    seat = _seat(tmp_path, monkeypatch)
    job, plan, rec = _both(seat, capsys)
    code, dry = seat.dry(job, rec, capsys)
    real, calls = deliver.row, {"n": 0}

    def killed(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("the Machine stopped between the spool and the row")
        return real(*a, **k)

    monkeypatch.setattr(deliver, "row", killed)
    assert seat.send(job, rec, capsys, dry=dry)[0] == PARTWAY and seat.rows() == []
    restaged = seat.record(job, plan, ["the Police Report"], two(n1=[_fid(1)]))
    code, again = seat.dry(job, restaged, capsys)
    assert code == DONE and again["finishing"] is True
    assert (again["digest"], again["plan"]) == (dry["digest"], dry["plan"])
    code, out = seat.send(job, restaged, capsys, dry=again)
    assert code == DONE, out
    (row,) = seat.rows()
    assert len([f for b in row["batches"] for f in b]) == 2 and seat.client.puts == 2


def test_an_identical_rerun_sends_nothing_and_another_record_is_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, plan, rec = _both(seat, capsys)
    code, dry = seat.dry(job, rec, capsys)
    assert seat.send(job, rec, capsys, dry=dry)[0] == DONE
    code, out = seat.send(job, rec, capsys, dry=dry)
    assert code == DONE and out.get("already") is True and len(seat.rows()) == 1 and seat.client.puts == 2
    other = seat.record(job, plan, ["the Police Report"], two(n1=[_fid(1)]))
    code, out = seat.dry(job, other, capsys)
    assert code == REFUSED and "one record per job" in out["refused"]


def test_a_dry_run_needs_no_take_and_a_confirm_without_one_is_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(ASK)
    plan = seat.plan(job, capsys)
    rec = seat.record(job, plan, ["the Police Report"], two(n1=[_fid(1)]))
    code, dry = seat.dry(job, rec, capsys)
    assert code == DONE and dry["attachments"] == 1
    code, out = seat.send(job, rec, capsys, dry=dry)
    assert code == REFUSED and "is not taken by workrunner" in out["refused"] and seat.rows() == []


# ---- the recipient ---------------------------------------------------------------------------------------


def test_an_outsider_copied_or_named_is_left_off(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    text = f"{ASK} Please also send them to adjuster@carrier.example."
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["the Police Report"], two(n1=[_fid(1)]))
    assert seat.send(job, rec, capsys)[0] == DONE
    (row,) = seat.rows()
    assert row["to"] == ASKER and "carrier.example" not in json.dumps(row)


def test_an_asker_off_the_staff_list_now_gets_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    seat.write_yaml(staff=("someone.else@example-firm.test",))
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "not the firm's staff" in out["refused"] and seat.rows() == []


def test_staff_needs_both_lists_and_no_outside_type():
    doc = {"matter_file_delivery": {"recipients": ["@example-firm.test"]}, "scope": {"inbound_allow_from": []}}
    assert not send_plan.staff(doc, ASKER)
    doc["scope"]["inbound_allow_from"] = ["@example-firm.test"]
    assert send_plan.staff(doc, ASKER)
    doc["scope"]["outbound_roster"] = [{"address": ASKER, "class": "opposing_counsel"}]
    assert not send_plan.staff(doc, ASKER)


# ---- the matter and the files ------------------------------------------------------------------------------


def test_a_file_id_from_another_matter_is_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    rec["items"][0]["files"][0]["id"] = rec["attach"][0]["id"] = "77777777-aaaa-bbbb-cccc-dddddddddddd"
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and f"is not on matter {NUMBER}" in out["refused"] and seat.rows() == []


def test_a_listed_file_whose_own_record_names_another_matter_is_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    seat.sb.meta[_fid(1)]["matter"] = {"href": "/matters/99999999-2222-3333-4444-555555555555"}
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "does not name this matter" in out["refused"] and seat.rows() == []


def test_a_file_changed_since_the_read_exits_changed_every_time_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    seat.sb.change(_fid(1), pdf(7))
    for _ in range(2):  # a file changed twice: the workspace's second read is its call (needs_smd)
        code, out = seat.send(job, rec, capsys)
        assert code == CHANGED and out["changed"] is True
    assert seat.rows() == [] and seat.client.puts == 0


def test_the_records_matter_must_be_the_one_the_email_names(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, out = seat.send(job, {**rec, "matter": "24-0999"}, capsys)
    assert code == REFUSED and "the one the request's own words name" in out["refused"]


def test_a_whole_answer_the_seat_does_not_read_is_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, out = seat.send(job, {"job": job, "matter": None, "whole": "no_matter", "items": [], "attach": []}, capsys)
    assert code == REFUSED and seat.rows() == []


def test_words_that_are_not_the_requests_own_are_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    rec["items"][0]["asked"] = "every file on the matter"
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "not the request's own words" in out["refused"]


def test_an_internal_paper_the_words_do_not_name_is_never_attached(tmp_path, monkeypatch, capsys):
    """ "The Police Report" must never pull the attorney notes about it, whatever a record says."""
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    sha = hashlib.sha256(seat.sb.blobs[f"https://s3/{_fid(3)}"]).hexdigest()
    rec["items"][0]["files"] = [{"id": _fid(3), "sha256": sha}]
    rec["attach"][0] = {"id": _fid(3), "sha256": sha}
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "internal paper" in out["refused"] and seat.rows() == []


def test_pages_are_cut_only_where_the_words_state_them(tmp_path, monkeypatch, capsys):
    """Review item 2 (2026-12-09): the record carries no pages; the seat reads them from the item's own
    words. FALSIFIER: take the pages from the record and a record naming none sends the whole file."""
    seat = _seat(tmp_path, monkeypatch)
    text = f"Matter {NUMBER}: pages 2-3 of the Police Report"
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["pages 2-3 of the Police Report"], two(n1=[_fid(1)]))
    assert "pages" not in rec["attach"][0] and "pages" not in rec["items"][0]["files"][0]
    code, out = seat.send(job, rec, capsys)
    assert code == DONE, out
    (row,) = seat.rows()
    (f,) = [f for b in row["batches"] for f in b]
    assert f["name"] == "Police Report pp. 2-3.pdf" and f["page_count"] == 2 and f["pages"] == "2-3"
    job2 = seat.submit(ASK, ref="AAMkAGraphMessageIdRecords0002")
    seat.take(job2)
    rec2 = seat.record(job2, seat.plan(job2, capsys), ["the Police Report"], two(n1=[_fid(1)]))
    code, out = seat.send(job2, rec2, capsys)
    assert code == DONE, out
    (f,) = [f for r in seat.rows() if r["session_id"] == f"records:{job2}" for b in r["batches"] for f in b]
    assert f["name"] == "Police Report.pdf" and f["page_count"] == 6 and f["pages"] == ""


def test_pp_without_a_period_cuts_the_pages_not_the_whole_file(tmp_path, monkeypatch, capsys):
    """Review of #4493, fault 2, its probe: "please send pp 3-4 of the Police Report" sent all 6 pages."""
    seat = _seat(tmp_path, monkeypatch)
    text = f"Matter {NUMBER}: please send pp 3-4 of the Police Report"
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["pp 3-4 of the Police Report"], two(n1=[_fid(1)]))
    code, out = seat.send(job, rec, capsys)
    assert code == DONE, out
    (row,) = seat.rows()
    (f,) = [f for b in row["batches"] for f in b]
    assert f["pages"] == "3-4" and f["page_count"] == 2


def test_a_record_that_names_pages_is_refused(tmp_path, monkeypatch, capsys):
    """Review item 2: asked "pp. 3-11", a record saying 40-60 sent 40-60; now a record carries no pages."""
    seat = _seat(tmp_path, monkeypatch)
    text = f"Matter {NUMBER}: pages 2-3 of the Police Report"
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["pages 2-3 of the Police Report"], two(n1=[_fid(1)]))
    rec["items"][0]["files"][0]["pages"] = rec["attach"][0]["pages"] = "4-6"
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "exactly" in out["refused"] and seat.rows() == []


def test_a_file_the_words_name_whole_goes_whole_though_its_name_carries_pages(tmp_path, monkeypatch, capsys):
    """Review item 2: the whole-name exception (``picks._whole_named``) holds on the seat too."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.file(4, "Responses pp. 2-3.pdf", pdf(5))
    text = f"Matter {NUMBER}: the Responses pp. 2-3 please"
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["the Responses pp. 2-3"], two(n1=[_fid(4)]))
    code, out = seat.send(job, rec, capsys)
    assert code == DONE, out
    (row,) = seat.rows()
    (f,) = [f for b in row["batches"] for f in b]
    assert f["page_count"] == 5 and f["pages"] == ""


def test_stated_pages_on_more_than_one_file_are_refused(tmp_path, monkeypatch, capsys):
    """Review item 2: "stated pages with more than one file" stays ambiguous; the seat refuses a record
    that attaches two files to one item whose words state pages."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.file(4, "Police Report supplement.pdf", pdf(5))
    text = f"Matter {NUMBER}: pages 1-2 of the police reports"
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["pages 1-2 of the police reports"], two(n1=[_fid(1)]))
    sha = hashlib.sha256(seat.sb.blobs[f"https://s3/{_fid(4)}"]).hexdigest()
    rec["items"][0]["files"].append({"id": _fid(4), "sha256": sha})
    rec["attach"].append({"id": _fid(4), "sha256": sha})
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "more than one file" in out["refused"] and seat.rows() == []


def test_an_over_limit_request_is_answered_naming_its_files_and_attaching_none(tmp_path, monkeypatch, capsys):
    """Review item 4 (2026-12-09): ``picks.settle`` keeps an over-limit item's files (to name them) and
    attaches none; the seat refused it as "attaches files but is not answered attached", so such a request
    could never be answered. FALSIFIER: refuse files on any outcome but ``attached``."""
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    for item in rec["items"]:
        item.update(outcome="over_limit", over="count")
    rec["attach"] = []
    code, out = seat.send(job, rec, capsys)
    assert code == DONE, out
    (row,) = seat.rows()
    assert row["batches"] == [] and "Tell me which to send." in row["text"]
    assert "Police Report.pdf" in row["text"] and out["attachments"] == 0


def test_an_over_limit_item_beside_an_attached_one_is_refused(tmp_path, monkeypatch, capsys):
    """Review of #4493, fault 3: an over-limit item next to an attached one printed only the over-limit
    sentence while the Police Report went attached and unmentioned. ``picks.settle`` makes every item with
    files over_limit at once and attaches nothing, so such a record is refused. FALSIFIER: accept it."""
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    rec["items"][1].update(outcome="over_limit", over="count")
    rec["attach"] = rec["attach"][:1]
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "over the limit" in out["refused"] and seat.rows() == []


def test_an_over_limit_item_attaches_nothing_whatever_the_record_says(tmp_path, monkeypatch, capsys):
    """Review item 4: only an ``attached`` item's files are attached."""
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    for item in rec["items"]:
        item.update(outcome="over_limit", over="count")
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "nothing is attached" in out["refused"] and seat.rows() == []


def test_a_confirm_after_more_spend_is_the_same_plan_and_the_spend_recorded_stays(tmp_path, monkeypatch, capsys):
    """Review item 6 (2026-12-09): the plan carried the record's cents, so a confirm sent after more spend
    was "changed" though the workspace decided nothing new; and the send's record overwrote the spend the
    take's progress had recorded. FALSIFIER: put ``cents`` back in the plan or the report."""
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    wj.progress(seat.lane, job, by="workrunner", marker="find", cents=12)
    code, dry = seat.dry(job, {**rec, "cents": 5}, capsys)
    assert code == DONE, dry
    code, out = seat.send(job, {**rec, "cents": 9}, capsys, dry=dry)
    assert code == DONE, out
    assert seat.row(job)["cents"] == 12 and len(seat.rows()) == 1


def _confirm_in_thread(seat: Seat, job: str, rec: dict, dry: dict, codes: list[int]):
    import threading

    from jobs.records import send_by_workspace as sbw

    def go() -> None:
        codes.append(sbw.workspace_write.run(seat.lane, job, rec, sbw.WRITER, dry_run=False, confirm=dry["digest"],
                                             by="workrunner", plan_seen=dry["plan"]))  # fmt: skip

    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t


def test_two_confirms_at_once_never_both_write_and_the_daemon_waits_for_the_one_running(tmp_path, monkeypatch, capsys):
    """Review item 7 (2026-12-09): nothing stopped two confirms of one job running together (two rows, a
    misrecorded failure) or the daemon's read-modify-write of the job's state racing a confirm. One lock per
    job is held for a whole confirm and by the daemon's ``_write_state``. FALSIFIER: take no lock and the
    second confirm writes, and the daemon's write lands mid-confirm."""
    import threading

    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, dry = seat.dry(job, rec, capsys)
    entered, go, real = threading.Event(), threading.Event(), send_files.prepare

    def slow(*a, **k):
        if not entered.is_set():
            entered.set()
            go.wait(10)
        return real(*a, **k)

    monkeypatch.setattr(send_files, "prepare", slow)
    first: list[int] = []
    t = _confirm_in_thread(seat, job, rec, dry, first)
    assert entered.wait(10)
    from jobs.records import send_by_workspace as sbw

    second = sbw.workspace_write.run(seat.lane, job, rec, sbw.WRITER, dry_run=False, confirm=dry["digest"],
                                     by="workrunner", plan_seen=dry["plan"])  # fmt: skip
    assert second == PARTWAY and seat.rows() == []
    daemon = threading.Thread(target=seat.lane._write_state, args=(job,), kwargs={"noted": 1}, daemon=True)
    daemon.start()
    daemon.join(0.5)
    assert daemon.is_alive()  # the daemon's write waits for the confirm running
    go.set()
    t.join(10)
    daemon.join(10)
    assert first == [DONE] and len(seat.rows()) == 1
    st = seat.lane._daemon_state(job)
    assert st.get("noted") == 1 and st.get("written") == dry["digest"]
    capsys.readouterr()


def _held_in_prepare(seat: Seat, monkeypatch, capsys):
    """A confirm started in a thread and held inside its planning (``send_files.prepare``): the job's lock
    is taken. Returns the thread, the release event and the confirm's exit list."""
    import threading

    job, _plan, rec = _both(seat, capsys)
    code, dry = seat.dry(job, rec, capsys)
    entered, go, real = threading.Event(), threading.Event(), send_files.prepare

    def slow(*a, **k):
        if not entered.is_set():
            entered.set()
            go.wait(10)
        return real(*a, **k)

    monkeypatch.setattr(send_files, "prepare", slow)
    codes: list[int] = []
    t = _confirm_in_thread(seat, job, rec, dry, codes)
    assert entered.wait(10)
    return job, t, go, codes


@pytest.mark.parametrize("act", ["end", "release", "progress"])
def test_the_workspace_cannot_end_release_or_note_a_job_while_its_confirm_runs(tmp_path, monkeypatch, capsys, act):
    """Review of #4493, fault 1: an ``end`` during a confirm's planning left the ledger failed while the
    reply still went; a ``release`` deleted the lock and left the job queued with no queue file. Each verb
    now takes the job's lock and is refused while a confirm holds it. FALSIFIER: take no lock in the verb."""
    seat = _seat(tmp_path, monkeypatch)
    job, t, go, codes = _held_in_prepare(seat, monkeypatch, capsys)
    verb = {
        "end": lambda: wj.end(seat.lane, job, by="workrunner", code="work_failed"),
        "release": lambda: wj.release(seat.lane, job, by="workrunner"),
        "progress": lambda: wj.progress(seat.lane, job, by="workrunner", marker="find", cents=5),
    }[act]
    try:
        with pytest.raises(wj.Refused, match="confirm"):
            verb()
        assert seat.row(job)["state"] == "running" and (seat.lane.job_dir(job) / ".job.lock").exists()
    finally:
        go.set()
        t.join(10)
    assert codes == [DONE] and len(seat.rows()) == 1 and seat.row(job)["state"] == "review"
    capsys.readouterr()


def test_smds_stop_during_a_confirm_waits_for_it_and_the_confirm_sends_nothing(tmp_path, monkeypatch, capsys):
    """Review of #4493, fault 1: SMD's stop sweep records the job failed and closes its state as one step;
    it never interleaves with a confirm (busy: the sweep tries again next second), and a confirm that finds
    SMD's stop sends nothing. FALSIFIER: sweep without the lock, or confirm without reading the stop."""
    from jobs import smd_stop

    seat = _seat(tmp_path, monkeypatch)
    job, t, go, codes = _held_in_prepare(seat, monkeypatch, capsys)
    try:
        smd_stop.request(seat.lane.job_dir(job), by="smd", why="asked twice", at=1.0)
        assert smd_stop.take_unclaimed(seat.lane) == [] and seat.row(job)["state"] == "running"
    finally:
        go.set()
        t.join(10)
    assert codes == [REFUSED] and seat.rows() == [] and seat.decisions_written() == []
    assert smd_stop.take_unclaimed(seat.lane) == [job]
    assert seat.row(job)["state"] == "failed" and seat.row(job)["reason"].startswith("stopped_by_smd")
    capsys.readouterr()


def test_a_release_spares_the_jobs_lock_file(tmp_path, monkeypatch, capsys):
    """Review of #4493, fault 1: ``keep_only`` deleted ``.job.lock``, so a confirm holding it no longer
    excluded the next opener. FALSIFIER: remove every file the binding does not keep."""
    from jobs import job_lock

    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(ASK)
    seat.take(job)
    (seat.lane.job_dir(job) / job_lock.NAME).touch()
    wj.release(seat.lane, job, by="workrunner")
    assert (seat.lane.job_dir(job) / job_lock.NAME).exists()


def test_the_attachments_are_exactly_the_items_files(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    rec["attach"] = rec["attach"][:1]
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "exactly the items' files" in out["refused"]


def test_a_write_that_fails_partway_is_finished_by_the_same_confirm(tmp_path, monkeypatch, capsys):
    """A full volume or a down broker mid-send: exit 3, and the same confirm finishes it, once."""
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, dry = seat.dry(job, rec, capsys)
    seat.client.record_errors.append("the broker's socket is down")
    assert seat.send(job, rec, capsys, dry=dry)[0] == PARTWAY and len(seat.rows()) == 1
    assert seat.send(job, rec, capsys, dry=dry)[0] == DONE
    assert len(seat.rows()) == 1 and seat.row(job)["state"] == "review" and seat.client.puts == 2


def test_a_cut_is_the_same_bytes_every_time(tmp_path):
    """The dry run's plan and the confirm's agree only if a cut is deterministic."""
    src = tmp_path / "a.pdf"
    src.write_bytes(pdf(5))
    assert send_files._blob(src, (2, 3)) == send_files._blob(src, (2, 3))


def test_pages_the_file_does_not_have_are_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    text = f"Matter {NUMBER}: pages 2-3 of the Police Report"
    job, plan = _ready(seat, capsys, text)
    rec = seat.record(job, plan, ["pages 2-3 of the Police Report"], two(n1=[_fid(1)]))
    env_path = seat.lane.job_dir(job) / "envelope.json"
    env = json.loads(env_path.read_text())
    env_path.write_text(json.dumps({**env, "request_text": f"Matter {NUMBER}: pages 7-9 of the Police Report"}))
    rec["items"][0]["asked"] = "pages 7-9 of the Police Report"
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "are not in it" in out["refused"] and seat.rows() == []


def test_a_send_cut_short_after_its_record_is_finished_without_a_second_record(tmp_path, monkeypatch, capsys):
    """Killed after the broker took the record and before the confirm was saved. Review item 5 (2026-12-09):
    the queue copy is set aside FIRST, so in that window the daemon's own route never sees the job (a false
    lane_unproven page, or a claim that never records the delivery). The same confirm then records nothing
    again (a second record would move a sent job back to review). FALSIFIER: set the queue copy aside after
    the record and it is still queued when the Machine stops."""
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, dry = seat.dry(job, rec, capsys)
    real, calls = deliver.report, {"n": 0}

    def killed(*a, **k):
        got = real(*a, **k)
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("the Machine stopped after the record")
        return got

    monkeypatch.setattr(deliver, "report", killed)
    assert seat.send(job, rec, capsys, dry=dry)[0] == PARTWAY
    assert not (seat.queue / f"{job}.json").exists() and seat.row(job)["state"] == "review"
    seat.swept()
    assert seat.row(job)["state"] == "delivered"
    code, out = seat.send(job, rec, capsys, dry=dry)
    assert code == DONE, out
    assert seat.row(job)["state"] == "delivered" and len(seat.rows()) == 1 and calls["n"] == 1


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"items": [{"n": 2, "asked": "x", "outcome": "not_found"}]}, "numbered 1, 2, 3"),
        ({"items": [{"n": 1, "asked": "x", "outcome": "sent_anyway"}]}, "one outcome"),
        ({"attach": [{"id": "../../etc", "sha256": "0" * 64}]}, "listed id"),
        ({"attach": [{"id": "f1", "sha256": "0" * 64, "to": "someone@else.example"}]}, "exactly"),
        ({"attach": [{"id": "f1", "sha256": "0" * 64, "pages": "40-60"}]}, "exactly"),
        ({"to": "someone@else.example"}, "carries only"),
        ({"whole": "send_it_all"}, "whole-request code"),
    ],
    ids=["numbering", "outcome", "id", "extra-file-key", "pages", "a-recipient", "whole"],
)
def test_the_record_carries_ids_hashes_and_tokens_only(change, why):
    from jobs.records import send_record

    rec = {"job": "J1", "matter": NUMBER, "items": [], "attach": [], **change}
    with pytest.raises(send_record.Refused, match=why):
        send_record.parse(rec, "J1", {})


def test_a_job_whose_requester_is_not_the_requests_is_refused(tmp_path, monkeypatch, capsys):
    """The reply goes to the ledger row's requester only when it is the request's own sender."""
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    env_path = seat.lane.job_dir(job) / "envelope.json"
    env = json.loads(env_path.read_text())
    env_path.write_text(json.dumps({**env, "requester": "someone.else@example-firm.test"}))
    code, out = seat.send(job, rec, capsys)
    assert code == REFUSED and "requester is not the request's" in out["refused"] and seat.rows() == []


def test_files_for_a_request_the_seat_reads_as_naming_no_matter_are_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, ["the Police Report"], two(n1=[_fid(1)]))
    env_path = seat.lane.job_dir(job) / "envelope.json"
    env = json.loads(env_path.read_text())
    env_path.write_text(json.dumps({**env, "request_text": "Please send the Police Report."}))
    code, out = seat.send(job, {**rec, "matter": None, "whole": "no_matter"}, capsys)
    assert code == REFUSED and "reads the request as no_matter" in out["refused"] and seat.rows() == []


def test_a_whole_answer_on_a_request_naming_one_open_matter_is_refused(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, out = seat.send(job, {"job": job, "matter": NUMBER, "whole": "one_matter", "items": [], "attach": []}, capsys)
    assert code == REFUSED and "as if it did not" in out["refused"] and seat.rows() == []


def test_killed_between_the_row_and_its_record_writes_no_second_row(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, dry = seat.dry(job, rec, capsys)
    real, calls = deliver.report, {"n": 0}

    def killed(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("the Machine stopped between the row and its record")
        return real(*a, **k)

    monkeypatch.setattr(deliver, "report", killed)
    assert seat.send(job, rec, capsys, dry=dry)[0] == PARTWAY and len(seat.rows()) == 1
    assert seat.send(job, rec, capsys, dry=dry)[0] == DONE
    assert len(seat.rows()) == 1 and seat.client.puts == 2 and seat.row(job)["state"] == "review"


def test_a_request_naming_one_matter_carries_its_items_or_its_not_told_answer(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    job, _plan, rec = _both(seat, capsys)
    code, out = seat.send(job, {"job": job, "matter": NUMBER, "items": [], "attach": []}, capsys)
    assert code == REFUSED and "carries its items" in out["refused"] and seat.rows() == []
    code, out = seat.send(job, {"job": job, "matter": NUMBER, "whole": "not_told", "items": [], "attach": []}, capsys)
    assert code == DONE, out
    (row,) = seat.rows()
    assert row["text"].splitlines()[1].startswith("I could not tell which documents")

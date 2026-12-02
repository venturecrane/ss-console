"""SMD's redo of a delivered chronology in the current form (2026-12-02,
``medchron_redo``). Root only; the redo names a delivered, not superseded row
for the same matter and client; it is not charged to the firm's page allowance;
its delivery supersedes the old row, which no update reader then reads; its
reply is one fixed sentence with both measured page counts. Synthetic values."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workspace_broker import delivered_matter, fixed_wording, reply_text
from workspace_broker.medchron_update import cited_block, delivered_cited, delivered_files

from test_medchron_identity import AGENT_UID, ROOT, call, run_envelope, update_envelope, verbs  # noqa: F401 - verbs is a pytest fixture, used by name

SHA_OLD = "a" * 64
SHA_NEW = "b" * 64
SHA_SRC = "c" * 64
SENTENCE = (
    "We've redone this chronology so each visit is written once: 41 pages before, 19 now."
    " Administrative pages (consent, registration and similar forms) are still included in this one so "
    "nothing had to be read again; chronologies from here on leave them out."
)


def _deliver(v, job_id, *, sha, pages=300, extra=None):
    call(v, "medchron_job_record", peer_uid=ROOT, job_id=job_id, state="running", fields={})
    delivery = {
        "files": [{"name": "Dana Sample - Medical Chronology 09-01-26.docx", "file_id": f"f-{sha[0]}", "sha256": sha}],
        "cited_sources": {"sample": {f"d-{sha[0]}": SHA_SRC}},
        **(extra or {}),
    }
    return call(
        v,
        "medchron_job_record",
        peer_uid=ROOT,
        job_id=job_id,
        state="delivered",
        fields={
            "pages": pages,
            "documents": 3,
            "cents": 1234,
            "covered": {"covered": ["d-1"], "uncovered": [], "pulled": 1},
            "delivery": delivery,
        },
    )["job"]


def _delivered(v):
    first = call(v, "medchron_job_submit", envelope=run_envelope(request_ref="msg-original"))
    assert first["accepted"], first
    _deliver(v, first["job_id"], sha=SHA_OLD)
    return first["job_id"]


def _redo(old, **over):
    block = {"of": old, "by": "Sam SMD", "why": "the new form", "pages_before": 41, "old_sha256": SHA_OLD}
    block.update(over)
    return block


def _submit_redo(v, old, peer_uid=ROOT, envelope=None, **over):
    return call(
        v, "medchron_job_submit", peer_uid=peer_uid, envelope=envelope or {"cap_usd": 150}, redo=_redo(old, **over)
    )


def test_a_redo_from_root_queues_the_delivered_jobs_envelope_in_its_thread(verbs):
    v, _db, queue = verbs
    old = _delivered(v)
    got = _submit_redo(v, old)
    assert got["accepted"], got
    queued = json.loads((queue / f"{got['job_id']}.json").read_text())
    assert queued["redo_of"] == old and queued["redo_pages_before"] == 41
    assert queued["request_ref"] == "msg-original" and queued["requested_by"] == "admin@example.test"
    assert queued["incident"] == {"date": "2026-02-01", "source": "administrator_request"}
    assert queued["units"][0]["dob"] == "03/04/1975" and queued["cap_usd"] == 150.0
    assert v._db.read(got["job_id"])["redo_of"] == old


def test_a_redo_is_refused_from_the_gateway_and_the_agent(verbs):
    v, _db, queue = verbs
    old = _delivered(v)
    for env in ({"cap_usd": 150}, {"redo_of": old}):
        got = call(v, "medchron_job_submit", peer_uid=AGENT_UID, envelope=env, redo=_redo(old))
        assert got["accepted"] is False and got["reason"].startswith("redo_refused:not_root: "), got
    got = call(v, "medchron_job_submit", peer_uid=AGENT_UID, envelope={**run_envelope(), "redo_of": old})
    assert got["accepted"] is False and "SMD's act" in got["reason"], got
    assert not [p for p in queue.glob("*.json") if p.stem != old]


def test_a_plain_run_on_the_delivered_matter_is_still_refused(verbs):
    v, _db, _queue = verbs
    _delivered(v)
    got = call(v, "medchron_job_submit", peer_uid=ROOT, envelope=run_envelope())
    assert got["accepted"] is False and "update" in got["reason"]


def test_a_redo_must_name_a_delivered_row_for_the_same_matter_and_client(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    other = call(
        v,
        "medchron_job_submit",
        envelope=run_envelope(matter={"id": "m-8", "number": "2026-PI-888", "title": "Other v. Other"}),
    )["job_id"]
    call(v, "medchron_job_record", peer_uid=ROOT, job_id=other, state="running", fields={})
    call(v, "medchron_job_record", peer_uid=ROOT, job_id=other, state="failed", fields={"reason": "x"})
    # Not delivered.
    assert _submit_redo(v, other)["reason"].startswith("redo_refused:not_delivered: ")
    # A document the delivered job did not file.
    assert _submit_redo(v, old, old_sha256="d" * 64)["reason"].startswith("redo_refused:not_delivered: ")
    # Another matter named by the envelope given.
    env = {"matter": {"id": "m-9", "number": "x"}}
    assert _submit_redo(v, old, envelope=env)["reason"].startswith("redo_refused:other_client: ")
    # No such job, and a malformed id.
    assert _submit_redo(v, "01ARZ3NDEKTSV4RRFFQ69G5FAV")["reason"].startswith("redo_refused:not_delivered: ")
    assert _submit_redo(v, "not-a-job")["reason"].startswith("redo_refused:bad_request: redo.of")


def test_a_redo_of_another_clients_row_is_refused(verbs):
    v, db, _queue = verbs
    old = _delivered(v)
    conn = v._db._connect()
    conn.execute("UPDATE medchron_jobs SET client_keys=? WHERE id=?", (json.dumps(["someone else"]), old))
    conn.commit()
    conn.close()
    got = _submit_redo(v, old)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:other_client: "), got


def test_a_redo_is_not_charged_to_the_cycle_allowance_but_its_cents_count(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    before = v._db.allowance(1000)
    redo = _submit_redo(v, old)["job_id"]
    # Nothing is credited at submit; the metering read gives the delivered
    # job's pages as headroom while the redo runs.
    assert v._db.list_credits() == []
    assert v._db.allowance(1000, exclude_job_id=redo)["remaining"] == 1000 - before["used"] + 300
    _deliver(v, redo, sha=SHA_NEW, pages=320, extra={"redo": {"of": old, "pages_before": 41, "pages_after": 19}})
    after = v._db.allowance(1000)
    assert after["used"] == before["used"]  # 320 debited, 320 credited at delivery
    assert after["cents_used"] == before["cents_used"] + 1234
    assert [c["pages"] for c in v._db.list_credits()] == [320]


def test_a_redo_is_written_with_redo_of_before_its_queue_file(verbs, monkeypatch):
    """A crash between the row and the queue file never leaves a redo row
    without ``redo_of`` (the daemon stamps the allowance from that row)."""
    v, _db, _queue = verbs
    old = _delivered(v)

    def crash(_job_id, _queued):
        raise OSError("disk")

    monkeypatch.setattr(v._db, "_write_queue", crash)
    try:
        _submit_redo(v, old)
    except OSError:
        pass
    conn = v._db._connect()
    rows = conn.execute("SELECT id, redo_of FROM medchron_jobs WHERE id != ?", (old,)).fetchall()
    conn.close()
    assert [r["redo_of"] for r in rows] == [old]


def test_a_retried_redo_of_the_same_work_is_credited_once(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    first = _submit_redo(v, old)["job_id"]
    call(v, "medchron_job_record", peer_uid=ROOT, job_id=first, state="running", fields={})
    call(v, "medchron_job_record", peer_uid=ROOT, job_id=first, state="failed", fields={"reason": "x", "pages": 320})
    second = _submit_redo(v, old)["job_id"]
    assert second != first
    block = {"redo": {"of": old, "pages_before": 41, "pages_after": 19}}
    _deliver(v, second, sha=SHA_NEW, pages=320, extra=block)
    call(v, "medchron_job_record", peer_uid=ROOT, job_id=second, state="delivered", fields={"pages": 320})
    assert [c["pages"] for c in v._db.list_credits()] == [320]


def test_a_spent_allowance_does_not_refuse_a_redo(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    conn = v._db._connect()
    conn.execute("UPDATE medchron_jobs SET pages=5000 WHERE id=?", (old,))
    conn.commit()
    conn.close()
    assert v._db.allowance(1000)["remaining"] == 0
    got = _submit_redo(v, old)
    assert got["accepted"]
    assert v._db.allowance(1000, exclude_job_id=got["job_id"])["remaining"] == 5000


def test_a_redo_names_the_newest_whole_chronology_only(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    # An update delivered after it: the run is no longer the newest, and the
    # update is not a whole chronology.
    upd = call(v, "medchron_job_submit", envelope=update_envelope(ids=("d-3",)))["job_id"]
    _deliver(v, upd, sha="e" * 64)
    assert _submit_redo(v, old)["reason"].startswith("redo_refused:not_newest: ")
    got = _submit_redo(v, upd, old_sha256="e" * 64)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:update_row: "), got


def test_a_run_on_named_files_is_not_redone(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    conn = v._db._connect()
    conn.execute(
        "UPDATE medchron_job_work SET work_json=? WHERE job_id=?",
        (
            json.dumps(
                {
                    "incident": {"date": "2026-02-01", "source": "administrator_request"},
                    "selection": {"include_file_ids": ["d-1"]},
                    "title": "Sample v. Sample",
                }
            ),
            old,
        ),
    )
    conn.commit()
    conn.close()
    got = _submit_redo(v, old)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:update_row: "), got


def test_the_redos_delivery_supersedes_every_live_row_for_those_clients(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    # An older live delivered row for the same clients (a delivery recorded before).
    other = call(v, "medchron_job_submit", envelope=run_envelope(matter={"id": "m-8", "number": "x", "title": "x"}))[
        "job_id"
    ]
    _deliver(v, other, sha="f" * 64)
    conn = v._db._connect()
    conn.execute("UPDATE medchron_jobs SET matter_id='m-7', created_at='2026-01-01T00:00:00Z' WHERE id=?", (other,))
    conn.commit()
    conn.close()
    redo = _submit_redo(v, old)["job_id"]
    _deliver(v, redo, sha=SHA_NEW, extra={"redo": {"of": old, "pages_before": 41, "pages_after": 19}})
    assert v._db.read(old)["superseded_by"] == redo
    assert v._db.read(other)["superseded_by"] == redo
    assert delivered_files(v._db, "m-7") == {"f-b": SHA_NEW}


def test_the_redos_delivery_supersedes_the_old_row_for_every_update_reader(verbs):
    v, _db, queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["job_id"]
    _deliver(v, redo, sha=SHA_NEW, extra={"redo": {"of": old, "pages_before": 41, "pages_after": 19}})
    assert v._db.read(old)["superseded_by"] == redo
    assert delivered_files(v._db, "m-7") == {"f-b": SHA_NEW}
    assert delivered_cited(v._db, "m-7") == {"sample": {"d-b": SHA_SRC}}
    upd = call(v, "medchron_job_submit", envelope=update_envelope(ids=("d-3",)))
    assert upd["accepted"], upd
    queued = json.loads((queue / f"{upd['job_id']}.json").read_text())
    assert queued["delivered_files"] == {"f-b": SHA_NEW}
    assert cited_block(v._db, queued)["delivered_files"] == {"f-b": SHA_NEW}
    # Superseded: a second redo of the old row is refused, naming the redo.
    got = _submit_redo(v, old)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:superseded: ") and redo in got["reason"]


def test_a_second_delivered_record_supersedes_once_and_credits_once(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["job_id"]
    block = {"redo": {"of": old, "pages_before": 41, "pages_after": 19}}
    _deliver(v, redo, sha=SHA_NEW, pages=320, extra=block)
    call(v, "medchron_job_record", peer_uid=ROOT, job_id=redo, state="delivered", fields={"pages": 320})
    assert v._db.job_credited_pages(redo) == 320
    assert len(v._db.list_credits()) == 1
    assert v._db.read(old)["superseded_by"] == redo


def test_the_status_read_names_a_redo_for_the_seat(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["job_id"]
    assert call(v, "medchron_job_status", job_id=redo)["job"]["redo_of"] == old
    assert "redo_of" not in call(v, "medchron_job_status", job_id=old)["job"]


def test_the_redo_reply_is_one_fixed_sentence_with_both_counts(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["job_id"]
    _deliver(v, redo, sha=SHA_NEW, extra={"redo": {"of": old, "pages_before": 41, "pages_after": 19}})
    row = v._db.read(redo)
    assert delivered_matter.medchron(row, {}) == SENTENCE
    assert fixed_wording.render("medchron_job", row, {}) == [SENTENCE]
    assert "?" not in SENTENCE
    # Sent in code on every seat, whatever the seat's switch says.
    assert reply_text.code_sent("medchron_job", row)
    assert not reply_text.code_sent("medchron_job", v._db.read(old))


def test_a_redo_row_without_both_counts_says_nothing_rather_than_the_first_delivery_words(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["job_id"]
    _deliver(v, redo, sha=SHA_NEW, extra={"redo": {"of": old, "pages_before": 41}})
    assert delivered_matter.medchron(v._db.read(redo), {}) == ""
    # A delivery block naming another job is not this redo's.
    row = {**v._db.read(redo), "delivery_json": json.dumps({"redo": {"of": "X", "pages_before": 1, "pages_after": 1}})}
    assert delivered_matter.medchron(row, {}) == ""


def test_an_ordinary_delivery_reply_is_unchanged(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    text = delivered_matter.medchron(v._db.read(old), {})
    assert text.startswith("The medical chronology for matter 2026-PI-777 is filed on the matter")


def test_an_update_reads_the_form_of_the_redo_not_the_row_it_superseded(verbs):
    """The redo's delivered row is the one the firm holds; the superseded
    row's form is never read for an update (``delivered_forms``)."""
    from workspace_broker.medchron_update import delivered_forms

    v, _db, _queue = verbs
    old = _delivered(v)
    conn = v._db._connect()
    row = json.loads(conn.execute("SELECT delivery_json FROM medchron_jobs WHERE id=?", (old,)).fetchone()[0])
    row["admin_pages"] = {"sample": "omit"}
    conn.execute("UPDATE medchron_jobs SET delivery_json=? WHERE id=?", (json.dumps(row), old))
    conn.commit()
    conn.close()
    assert delivered_forms(v._db, "m-7") == {"sample": "omit"}
    redo = _submit_redo(v, old)["job_id"]
    _deliver(
        v,
        redo,
        sha=SHA_NEW,
        extra={"redo": {"of": old, "pages_before": 41, "pages_after": 19}, "admin_pages": {"sample": "include"}},
    )
    assert v._db.read(old)["superseded_by"] == redo
    assert delivered_forms(v._db, "m-7") == {"sample": "include"}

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
LEAD = "We've redone this chronology so each visit is written once: 41 pages before, 19 now."
KEPT = (
    "Administrative pages (consent, registration and similar forms) are still included in this one so "
    "nothing had to be read again"
)
SENTENCE = f"{LEAD} {KEPT}; chronologies from here on leave them out."


def _block(old, **over):
    """The runner's redo block (``tasks.medchron.redo.delivery_block``)."""
    got = {"of": old, "pages_before": 41, "pages_after": 19, "admin_pages": "include", "firm_admin_pages": "omit"}
    got.update(over)
    return {"redo": got}


def _deliver(v, task_id, *, sha, pages=300, extra=None):
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=task_id, state="running", fields={})
    delivery = {
        "files": [{"name": "Dana Sample - Medical Chronology 09-01-26.docx", "file_id": f"f-{sha[0]}", "sha256": sha}],
        "cited_sources": {"sample": {f"d-{sha[0]}": SHA_SRC}},
        **(extra or {}),
    }
    return call(
        v,
        "medchron_task_record",
        peer_uid=ROOT,
        task_id=task_id,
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
    first = call(v, "medchron_task_submit", envelope=run_envelope(request_ref="msg-original"))
    assert first["accepted"], first
    _deliver(v, first["task_id"], sha=SHA_OLD)
    return first["task_id"]


def _redo(old, **over):
    block = {
        "of": old,
        "by": "Sam SMD",
        "why": "the new form",
        "pages_before": 41,
        "old_sha256": SHA_OLD,
        "staging": f"{old}-0001",
    }
    block.update(over)
    return block


def _submit_redo(v, old, peer_uid=ROOT, envelope=None, **over):
    return call(
        v, "medchron_task_submit", peer_uid=peer_uid, envelope=envelope or {"cap_usd": 150}, redo=_redo(old, **over)
    )


def test_a_redo_runs_for_a_requester_recorded_as_a_name_and_address(verbs):
    """An older row holds who asked as the agent once wrote it. FALSIFIER: matched whole, root could not redo it."""
    v, _db, _queue = verbs
    old = _delivered(v)
    conn = v._db._connect()
    with conn:
        conn.execute("UPDATE medchron_tasks SET requester=? WHERE id=?", ("Ada Admin <admin@example.test>", old))
    conn.close()
    assert _submit_redo(v, old)["accepted"] is True


def test_a_redo_from_root_queues_the_delivered_tasks_envelope_in_its_thread(verbs):
    v, _db, queue = verbs
    old = _delivered(v)
    got = _submit_redo(v, old)
    assert got["accepted"], got
    queued = json.loads((queue / f"{got['task_id']}.json").read_text())
    assert queued["redo_of"] == old and queued["redo_pages_before"] == 41
    assert queued["redo_staging"] == f"{old}-0001"
    assert queued["request_ref"] == "msg-original" and queued["requested_by"] == "admin@example.test"
    assert queued["incident"] == {"date": "2026-02-01", "source": "administrator_request"}
    assert queued["units"][0]["dob"] == "03/04/1975" and queued["cap_usd"] == 150.0
    assert v._db.read(got["task_id"])["redo_of"] == old


def test_a_redo_is_refused_from_the_gateway_and_the_agent(verbs):
    v, _db, queue = verbs
    old = _delivered(v)
    for env in ({"cap_usd": 150}, {"redo_of": old}):
        got = call(v, "medchron_task_submit", peer_uid=AGENT_UID, envelope=env, redo=_redo(old))
        assert got["accepted"] is False and got["reason"].startswith("redo_refused:not_root: "), got
    got = call(v, "medchron_task_submit", peer_uid=AGENT_UID, envelope={**run_envelope(), "redo_of": old})
    assert got["accepted"] is False and "SMD's act" in got["reason"], got
    assert not [p for p in queue.glob("*.json") if p.stem != old]


def test_a_plain_run_on_the_delivered_matter_is_still_refused(verbs):
    v, _db, _queue = verbs
    _delivered(v)
    got = call(v, "medchron_task_submit", peer_uid=ROOT, envelope=run_envelope())
    assert got["accepted"] is False and "update" in got["reason"]


def test_a_redo_must_name_a_delivered_row_for_the_same_matter_and_client(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    other = call(
        v,
        "medchron_task_submit",
        envelope=run_envelope(matter={"id": "m-8", "number": "2026-PI-888", "title": "Other v. Other"}),
    )["task_id"]
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=other, state="running", fields={})
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=other, state="failed", fields={"reason": "x"})
    # Not delivered.
    assert _submit_redo(v, other)["reason"].startswith("redo_refused:not_delivered: ")
    # A document the delivered task did not file.
    assert _submit_redo(v, old, old_sha256="d" * 64)["reason"].startswith("redo_refused:not_delivered: ")
    # Another matter named by the envelope given.
    env = {"matter": {"id": "m-9", "number": "x"}}
    assert _submit_redo(v, old, envelope=env)["reason"].startswith("redo_refused:other_client: ")
    # No such task, and a malformed id.
    assert _submit_redo(v, "01ARZ3NDEKTSV4RRFFQ69G5FAV")["reason"].startswith("redo_refused:not_delivered: ")
    assert _submit_redo(v, "not-a-job")["reason"].startswith("redo_refused:bad_request: redo.of")


def test_a_redo_of_another_clients_row_is_refused(verbs):
    v, db, _queue = verbs
    old = _delivered(v)
    conn = v._db._connect()
    conn.execute("UPDATE medchron_tasks SET client_keys=? WHERE id=?", (json.dumps(["someone else"]), old))
    conn.commit()
    conn.close()
    got = _submit_redo(v, old)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:other_client: "), got


def test_a_redo_is_not_charged_to_the_cycle_allowance_but_its_cents_count(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    before = v._db.allowance(1000)
    redo = _submit_redo(v, old)["task_id"]
    # The metering read gives the delivered task's pages as headroom while the
    # redo runs; nothing is written.
    assert v._db.allowance(1000, exclude_task_id=redo)["remaining"] == 1000 - before["used"] + 300
    _deliver(v, redo, sha=SHA_NEW, pages=320, extra=_block(old))
    after = v._db.allowance(1000)
    assert after["used"] == before["used"]  # the redo's 320 pages are never debited
    assert after["cents_used"] == before["cents_used"] + 1234
    assert v._db.list_credits() == []  # one mechanism: no credit is written


def test_a_redo_that_holds_or_fails_never_debits_the_firms_pages(verbs):
    """Its pages are left out of the debit from its submit on, whatever its
    ending; only its cents count (SMD's spend)."""
    v, _db, _queue = verbs
    old = _delivered(v)
    before = v._db.allowance(1000)
    handled: list[str] = []
    for ending in ("held", "failed"):
        got = _submit_redo(v, old, handled=handled)
        assert got.get("accepted"), got
        redo = got["task_id"]
        call(v, "medchron_task_record", peer_uid=ROOT, task_id=redo, state="running", fields={})
        fields = {"reason": "stopped", "pages": 320, "documents": 3, "cents": 500}
        call(v, "medchron_task_record", peer_uid=ROOT, task_id=redo, state=ending, fields=fields)
        conn = v._db._connect()
        conn.execute("UPDATE medchron_tasks SET state='failed' WHERE id=?", (redo,))
        conn.commit()
        conn.close()
        handled = [redo]  # SMD marks the failed one handled, freeing the next attempt
    after = v._db.allowance(1000)
    assert after["used"] == before["used"]
    assert after["documents_used"] == before["documents_used"]
    assert after["cents_used"] == before["cents_used"] + 1000


def test_a_redo_is_written_with_redo_of_before_its_queue_file(verbs, monkeypatch):
    """A crash between the row and the queue file never leaves a redo row
    without ``redo_of`` (the daemon stamps the allowance from that row)."""
    v, _db, _queue = verbs
    old = _delivered(v)

    def crash(_task_id, _queued):
        raise OSError("disk")

    monkeypatch.setattr(v._db, "_write_queue", crash)
    try:
        _submit_redo(v, old)
    except OSError:
        pass
    conn = v._db._connect()
    rows = conn.execute("SELECT id, redo_of FROM medchron_tasks WHERE id != ?", (old,)).fetchall()
    conn.close()
    assert [r["redo_of"] for r in rows] == [old]


def test_a_second_redo_of_a_task_is_refused_while_one_is_live(verbs):
    """One redo of a delivered task at a time: a second ``redo_form`` never
    queues beside a queued, running or held one (``in_flight``)."""
    from workspace_broker import medchron_redo

    v, _db, _queue = verbs
    old = _delivered(v)
    first = _submit_redo(v, old)["task_id"]
    got = _submit_redo(v, old, staging=f"{old}-0002")
    assert got["accepted"] is False and first in got["reason"], got
    assert medchron_redo.in_flight(v._db, old) == first
    # A held redo whose hold no longer blocks a twin is still in flight.
    conn = v._db._connect()
    conn.execute("UPDATE medchron_tasks SET state='held', updated_at='2020-01-01T00:00:00Z' WHERE id=?", (first,))
    conn.commit()
    conn.close()
    got = _submit_redo(v, old, staging=f"{old}-0003")
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:in_flight: "), got
    # A failed one still blocks (2026-12-03) until SMD marks it handled.
    conn = v._db._connect()
    conn.execute("UPDATE medchron_tasks SET state='failed' WHERE id=?", (first,))
    conn.commit()
    conn.close()
    assert medchron_redo.in_flight(v._db, old) == first
    got = _submit_redo(v, old, staging=f"{old}-0004")
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:in_flight: "), got
    assert _submit_redo(v, old, staging=f"{old}-0005", handled=[first])["accepted"]
    assert medchron_redo.in_flight(v._db, old) != first  # the mark is kept


def test_a_redo_needs_a_staging_token_never_a_path(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    for bad in ("", "../x", "a/b-0000001", "short"):
        got = _submit_redo(v, old, staging=bad)
        assert got["accepted"] is False and got["reason"].startswith("redo_refused:bad_request: redo.staging"), got


def test_a_spent_allowance_does_not_refuse_a_redo(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    conn = v._db._connect()
    conn.execute("UPDATE medchron_tasks SET pages=5000 WHERE id=?", (old,))
    conn.commit()
    conn.close()
    assert v._db.allowance(1000)["remaining"] == 0
    got = _submit_redo(v, old)
    assert got["accepted"]
    assert v._db.allowance(1000, exclude_task_id=got["task_id"])["remaining"] == 5000


def test_a_redo_names_the_newest_whole_chronology_only(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    # An update delivered after it: the run is no longer the newest, and the
    # update is not a whole chronology.
    upd = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-3",)))["task_id"]
    _deliver(v, upd, sha="e" * 64)
    assert _submit_redo(v, old)["reason"].startswith("redo_refused:not_newest: ")
    got = _submit_redo(v, upd, old_sha256="e" * 64)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:update_row: "), got


def test_a_run_on_named_files_is_not_redone(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    conn = v._db._connect()
    conn.execute(
        "UPDATE medchron_task_work SET work_json=? WHERE task_id=?",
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
    other = call(v, "medchron_task_submit", envelope=run_envelope(matter={"id": "m-8", "number": "x", "title": "x"}))[
        "task_id"
    ]
    _deliver(v, other, sha="f" * 64)
    conn = v._db._connect()
    conn.execute("UPDATE medchron_tasks SET matter_id='m-7', created_at='2026-01-01T00:00:00Z' WHERE id=?", (other,))
    conn.commit()
    conn.close()
    redo = _submit_redo(v, old)["task_id"]
    _deliver(v, redo, sha=SHA_NEW, extra=_block(old))
    assert v._db.read(old)["superseded_by"] == redo
    assert v._db.read(other)["superseded_by"] == redo
    assert delivered_files(v._db, "m-7") == {"f-b": SHA_NEW}


def test_a_chronology_delivered_after_the_redone_one_is_never_superseded(verbs):
    """A row delivered after the redo was queued is what the firm holds: the
    status read names it (the runner then holds the redo, ``not_newest``),
    and a redo delivered anyway leaves it live."""
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["task_id"]
    assert call(v, "medchron_task_status", task_id=redo)["job"]["redo_newer"] is None
    newer = call(v, "medchron_task_submit", envelope=run_envelope(matter={"id": "m-8", "number": "x", "title": "x"}))[
        "task_id"
    ]
    _deliver(v, newer, sha="f" * 64)
    conn = v._db._connect()
    conn.execute("UPDATE medchron_tasks SET matter_id='m-7', created_at='2099-01-01T00:00:00Z' WHERE id=?", (newer,))
    conn.commit()
    conn.close()
    assert call(v, "medchron_task_status", task_id=redo)["job"]["redo_newer"] == newer
    _deliver(v, redo, sha=SHA_NEW, extra=_block(old))
    assert v._db.read(old)["superseded_by"] == redo
    assert v._db.read(newer)["superseded_by"] is None


def test_the_redos_delivery_supersedes_the_old_row_for_every_update_reader(verbs):
    v, _db, queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["task_id"]
    _deliver(v, redo, sha=SHA_NEW, extra=_block(old))
    assert v._db.read(old)["superseded_by"] == redo
    assert delivered_files(v._db, "m-7") == {"f-b": SHA_NEW}
    assert delivered_cited(v._db, "m-7") == {"sample": {"d-b": SHA_SRC}}
    upd = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-3",)))
    assert upd["accepted"], upd
    queued = json.loads((queue / f"{upd['task_id']}.json").read_text())
    assert queued["delivered_files"] == {"f-b": SHA_NEW}
    assert cited_block(v._db, queued)["delivered_files"] == {"f-b": SHA_NEW}
    # Superseded: a second redo of the old row is refused, naming the redo.
    got = _submit_redo(v, old)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:superseded: ") and redo in got["reason"]


def test_a_second_delivered_record_supersedes_once_and_writes_no_credit(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    before = v._db.allowance(1000)["used"]
    redo = _submit_redo(v, old)["task_id"]
    _deliver(v, redo, sha=SHA_NEW, pages=320, extra=_block(old))
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=redo, state="delivered", fields={"pages": 320})
    assert v._db.list_credits() == []
    assert v._db.allowance(1000)["used"] == before
    assert v._db.read(old)["superseded_by"] == redo


def test_the_status_read_names_a_redo_for_the_seat(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["task_id"]
    assert call(v, "medchron_task_status", task_id=redo)["job"]["redo_of"] == old
    assert not call(v, "medchron_task_status", task_id=old)["job"].get("redo_of")


def test_the_redo_reply_is_one_fixed_sentence_with_both_counts(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["task_id"]
    _deliver(v, redo, sha=SHA_NEW, extra=_block(old))
    row = v._db.read(redo)
    assert delivered_matter.medchron(row, {}) == SENTENCE
    assert fixed_wording.render("medchron_task", row, {}) == [SENTENCE]
    assert "?" not in SENTENCE
    # Sent in code on every seat, whatever the seat's switch says.
    assert reply_text.code_sent("medchron_task", row)
    assert not reply_text.code_sent("medchron_task", v._db.read(old))


def test_the_redos_second_sentence_follows_what_the_task_recorded():
    """Kept include, firm now omit: the approved sentence. The delivered task
    was already omit: no second sentence. The firm's setting is include (or
    not recorded): no word about chronologies from here on."""

    def reply(**over):
        row = {"redo_of": "OLD", "delivery_json": json.dumps(_block("OLD", **over))}
        return delivered_matter.medchron(row, {})

    assert reply() == SENTENCE
    assert reply(admin_pages="omit") == LEAD
    assert reply(admin_pages="omit", firm_admin_pages="include") == LEAD
    assert reply(firm_admin_pages="include") == f"{LEAD} {KEPT}."
    assert reply(firm_admin_pages=None) == f"{LEAD} {KEPT}."
    assert reply(admin_pages=None) == SENTENCE  # no record of the form: the include rule


def test_a_redo_row_without_both_counts_says_nothing_rather_than_the_first_delivery_words(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["task_id"]
    _deliver(v, redo, sha=SHA_NEW, extra={"redo": {"of": old, "pages_before": 41, "admin_pages": "include"}})
    assert delivered_matter.medchron(v._db.read(redo), {}) == ""
    # A delivery block naming another task is not this redo's.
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
    row = json.loads(conn.execute("SELECT delivery_json FROM medchron_tasks WHERE id=?", (old,)).fetchone()[0])
    row["admin_pages"] = {"sample": "omit"}
    conn.execute("UPDATE medchron_tasks SET delivery_json=? WHERE id=?", (json.dumps(row), old))
    conn.commit()
    conn.close()
    assert delivered_forms(v._db, "m-7") == {"sample": "omit"}
    redo = _submit_redo(v, old)["task_id"]
    _deliver(
        v,
        redo,
        sha=SHA_NEW,
        extra={**_block(old), "admin_pages": {"sample": "include"}},
    )
    assert v._db.read(old)["superseded_by"] == redo
    assert delivered_forms(v._db, "m-7") == {"sample": "include"}


# -- what the redo rebuilds from, and one live chronology per client (2026-12-02) ----


def _state(v, task_id, state):
    conn = v._db._connect()
    conn.execute("UPDATE medchron_tasks SET state=? WHERE id=?", (state, task_id))
    conn.commit()
    conn.close()


def test_pages_before_must_be_the_delivered_chronology_not_another_filed_file(verbs):
    """S3: the hash a redo names is the delivered chronology's own, never the
    records review's or the billing worksheet's that the same task filed."""
    v, _db, _queue = verbs
    first = call(v, "medchron_task_submit", envelope=run_envelope(request_ref="msg-original"))["task_id"]
    review = {"name": "Dana Sample - Records Review 09-01-26.docx", "file_id": "f-r", "sha256": SHA_NEW}
    _deliver(v, first, sha=SHA_OLD, extra={"files": [
        {"name": "Dana Sample - Medical Chronology 09-01-26.docx", "file_id": "f-a", "sha256": SHA_OLD}, review,
    ]})  # fmt: skip
    got = _submit_redo(v, first, old_sha256=SHA_NEW)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:not_delivered: "), got
    assert _submit_redo(v, first)["accepted"]


def test_a_redo_waits_while_an_update_on_the_matter_is_unfinished_and_the_other_way(verbs):
    """F8: one live chronology per client. A redo is refused while an update
    on the matter is queued, running or held; an update is refused while a
    redo of the matter is."""
    v, _db, _queue = verbs
    old = _delivered(v)
    update = call(v, "medchron_task_submit", envelope=update_envelope())
    assert update["accepted"], update
    got = _submit_redo(v, old)
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:update_active: "), got
    assert update["task_id"] in got["reason"]
    _state(v, update["task_id"], "held")
    assert _submit_redo(v, old)["reason"].startswith("redo_refused:update_active: ")
    _state(v, update["task_id"], "failed")
    redo = _submit_redo(v, old)
    assert redo["accepted"], redo
    again = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-10",)))
    assert again["accepted"] is False and redo["task_id"] in again["reason"] and "redoing" in again["reason"], again
    _state(v, redo["task_id"], "failed")
    assert call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-11",)))["accepted"]


def test_an_update_naming_the_replaced_chronology_is_refused(verbs):
    """F9: a chronology named by id must be one a live delivered row filed: a
    redo's delivery replaced the old one, so the old file id is refused."""
    v, _db, _queue = verbs
    old = _delivered(v)
    redo = _submit_redo(v, old)["task_id"]
    _deliver(v, redo, sha=SHA_NEW, extra=_block(old))
    assert v._db.read(old)["superseded_by"] == redo

    def update(fid, ids):
        env = update_envelope(ids=ids)
        env["update"]["chronology_file_id"] = fid
        return call(v, "medchron_task_submit", envelope=env)

    stale = update("f-a", ("d-12",))
    assert stale["accepted"] is False and "f-a" in stale["reason"] and "not the one the firm holds" in stale["reason"]
    assert update("f-b", ("d-13",))["accepted"]


def test_the_redo_says_who_at_smd_asked_and_never_reads_as_the_attorneys_request(verbs):
    """F11: the queued work and the SUBMITTED audit carry redo.by and
    redo.why; the audit's requester is SMD, never the attorney whose thread
    the reply lands in."""
    from test_medchron_identity import _audit_rows

    v, db, queue = verbs
    old = _delivered(v)
    got = _submit_redo(v, old)
    queued = json.loads((queue / f"{got['task_id']}.json").read_text())
    assert (queued["redo_by"], queued["redo_why"]) == ("Sam SMD", "the new form")
    rows = [json.loads(m) for m in _audit_rows(db, "MEDCHRON_TASK_SUBMITTED")]
    meta = next(r for r in rows if r.get("task_id") == got["task_id"])
    assert (
        meta["requested_by"] == "SMD (Sam SMD)" and meta["redo_by"] == "Sam SMD" and meta["redo_why"] == "the new form"
    )
    assert meta["redo_of"] == old and "admin@example.test" not in json.dumps(meta)


def test_the_base_record_is_root_only_and_says_when_smd_filed_by_hand(verbs):
    """S4 and the hand-delivered rule: root reads what the delivered task filed
    (the chronology's file id and hash, the clients, the documents read, what
    it cited); a hand delivery says so on its record."""
    v, _db, _queue = verbs
    old = _delivered(v)
    base = call(v, "medchron_task_status", peer_uid=ROOT, task_id=old, redo_base=True)["job"]["redo_base"]
    assert base["file_id"] == "f-a" and base["sha256"] == SHA_OLD and base["matter_id"] == "m-7"
    assert base["client_keys"] == ["dana sample"] and base["document_ids"] == ["d-1"]
    assert base["hand_delivered"] is False and base["cited_sources"] == {"sample": {"d-a": SHA_SRC}}
    assert "redo_base" not in call(v, "medchron_task_status", peer_uid=AGENT_UID, task_id=old, redo_base=True)["job"]
    hand = call(v, "medchron_task_submit", envelope=run_envelope(matter={"id": "m-8", "number": "2026-PI-888"}))[
        "task_id"
    ]
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=hand, state="running", fields={})
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=hand, state="delivered", fields={
        "delivery": {"files": [{"name": "Dana Sample - Medical Chronology 09-02-26.docx", "file_id": "f-h", "sha256": SHA_NEW}]},
        "run": {"v": 1, "event": "hand_delivery", "by": "smd"},
    })  # fmt: skip
    got = call(v, "medchron_task_status", peer_uid=ROOT, task_id=hand, redo_base=True)["job"]["redo_base"]
    assert got["hand_delivered"] is True


def test_a_redos_incident_dates_join_the_delivered_tasks_incident(verbs):
    """``redo_form --incident-date``: root's other incident dates join the
    delivered task's incident on the queued envelope (job.incident.dates)."""
    v, _db, queue = verbs
    old = _delivered(v)
    got = _submit_redo(v, old, incident_dates=["2025-11-03", "2026-03-09", "2025-11-03"])
    assert got["accepted"], got
    queued = json.loads((queue / f"{got['task_id']}.json").read_text())
    assert queued["incident"] == {
        "date": "2026-02-01",
        "source": "administrator_request",
        "dates": ["2025-11-03", "2026-03-09"],
    }


def test_a_redo_with_no_incident_dates_keeps_the_delivered_incident(verbs):
    v, _db, queue = verbs
    old = _delivered(v)
    got = _submit_redo(v, old)
    assert "dates" not in json.loads((queue / f"{got['task_id']}.json").read_text())["incident"]


def test_a_redos_incident_dates_must_be_dates(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    for bad in (["03/09/2026"], "2026-03-09", [20260309]):
        got = _submit_redo(v, old, incident_dates=bad)
        assert got["accepted"] is False and "incident_dates" in got["reason"], got


def test_an_envelope_keeps_its_other_incident_dates_and_refuses_a_bad_one(verbs):
    v, _db, queue = verbs
    env = run_envelope()
    env["incident"] = {**env["incident"], "dates": ["2025-06-30"]}
    got = call(v, "medchron_task_submit", envelope=env)
    assert got["accepted"], got
    assert json.loads((queue / f"{got['task_id']}.json").read_text())["incident"]["dates"] == ["2025-06-30"]
    env = run_envelope(matter={"id": "m-9", "number": "2026-PI-999"})
    env["incident"] = {**env["incident"], "dates": ["June 30"]}
    got = call(v, "medchron_task_submit", envelope=env)
    assert got["accepted"] is False and "incident.dates" in got["reason"], got

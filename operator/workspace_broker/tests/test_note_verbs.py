"""SMD notes (note_verbs.py): each record check has a test that fails without it.

A note puts words SMD approved in a firm colleague's own thread. The broker
decides what the root command could get wrong: the email is a recent received
message from someone the seat may answer, the words carry no em dash and no
identifier the email does not carry, a person approved them, the live record is
exactly the dry run SMD read (the digest), and the same words go once.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
from workspace_broker import msgraph_lookup, note_filed, note_identifiers
from workspace_broker.msgraph_ops import MsGraphTransportError
from workspace_broker.note_ledger import NoteLedger

ROOT_PID = 7777
COLLEAGUE = "colleague@firm.example"
OFFICE = "office@firm.example"
OUTSIDE = "opposing@counsel.example"
SUBJECT = "Vasic Matter 900417 rep letter"
BODY_HTML = "<html><body><p>Please file the rep letter for matter 900417 dated 10/12/26.</p></body></html>"
TEXT = "Hi,\n\nThe rep letter for matter 900417 is filed on the matter.\n"


def _message(**over) -> dict:
    return {
        "from": {"emailAddress": {"address": COLLEAGUE}},
        "subject": SUBJECT,
        "body": {"contentType": "html", "content": BODY_HTML},
        "toRecipients": [{"emailAddress": {"address": rb.MAILBOX}}, {"emailAddress": {"address": OFFICE}}],
        "ccRecipients": [{"emailAddress": {"address": OUTSIDE}}],
        **over,
    }


class _Box(rb.FakeMailbox):
    """The fake mailbox, also holding each filing job's request email
    (``requests``), found by its Graph id or its RFC id the way Graph answers
    them; ``requests_fail`` makes those reads fail the way a mailbox outage does."""

    def __init__(self, **over) -> None:
        super().__init__(**over)
        self.requests: list[dict] = []
        self.requests_fail = False

    def __call__(self, request, timeout=None):
        url = request.full_url
        decoded = urllib.parse.unquote(url)
        hit = None
        if request.method == "GET" and "internetMessageId eq" in decoded:
            asked = decoded.split("internetMessageId eq '", 1)[1].split("'", 1)[0]
            hit = [m for m in self.requests if m["internetMessageId"] == asked] or None
        elif request.method == "GET" and "/messages/" in url and rb.GRAPH_ID not in url:
            asked = urllib.parse.unquote(url.split("/messages/", 1)[1].split("?", 1)[0])
            hit = [m for m in self.requests if m["id"] == asked]
            if not hit:  # Graph answers an id the mailbox does not hold with 404
                self.calls.append((request.method, url))
                raise urllib.error.HTTPError(url, 404, "nf", {}, None)  # type: ignore[arg-type]
        if hit is None:
            return super().__call__(request, timeout)
        self.calls.append((request.method, url))
        if self.requests_fail:
            raise urllib.error.HTTPError(url, 503, "busy", {}, None)  # type: ignore[arg-type]
        body = {"value": hit} if "internetMessageId eq" in decoded else hit[0]
        return rb._Response(json.dumps(body))


#: Each test broker's mailbox, so a job's request email can be put in it.
_BOXES: dict[str, _Box] = {}


def _seat(tmp_path: Path, **over) -> tuple[rb.Broker, rb.FakeMailbox]:
    box = _Box(**_message(**over))
    broker = rb._broker(tmp_path, box)
    _BOXES[broker.audit_db_path] = box
    return broker, box


def _call(broker, action: str, uid: int | None = 0, pid: int = ROOT_PID, **req) -> dict:
    return broker.handle({"action": action, **req}, peer_pid=pid, peer_uid=uid)


def _preview(broker, text: str = TEXT, **extra) -> dict:
    req = {"graph_message_id": rb.GRAPH_ID, "text": text, "approved_by": "scott@smd.services", **extra}
    return _call(broker, "note_preview", **req)


def _record(broker, text: str = TEXT, confirm: str | None = None, **extra) -> dict:
    if confirm is None:
        confirm = _preview(broker, text, **extra)["digest"]
    req = {"graph_message_id": rb.GRAPH_ID, "text": text, "approved_by": "scott@smd.services", "confirm": confirm}
    return _call(broker, "note_record", **{**req, **extra})


def _notes(broker) -> list[dict]:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM note_jobs")]
        except sqlite3.OperationalError:
            return []
    finally:
        conn.close()


# -- the happy paths (a refusal means nothing if nothing passes) ---------------


def test_preview_shows_the_anchor_the_exact_cc_and_writes_nothing(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    out = _preview(broker)
    assert out["accepted"] is True
    assert (out["subject"], out["sender"]) == (SUBJECT, COLLEAGUE)
    # The firm's own participant is copied; the outside party and this mailbox are not.
    assert out["cc"] == [OFFICE]
    assert len(out["digest"]) == 64 and out["text"] == TEXT
    assert _notes(broker) == []
    assert rb._rows(broker, "NOTE_JOB_RECORDED") == []
    assert box.replies() == []


def test_record_writes_one_note_and_an_audit_row_without_the_text(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    out = _record(broker)
    assert out["accepted"] is True and out["state"] == "delivered"
    notes = _notes(broker)
    assert [(n["id"], n["text"], n["requester"], n["request_ref"]) for n in notes] == [
        (out["job_id"], TEXT, COLLEAGUE, rb.GRAPH_ID)
    ]
    rows = rb._rows(broker, "NOTE_JOB_RECORDED")
    assert len(rows) == 1 and rows[0]["job_id"] == out["job_id"]
    assert rows[0]["approved_by"] == "scott@smd.services" and rows[0]["requester_key"]
    assert "900417" not in json.dumps(rows) and "rep letter" not in json.dumps(rows)


def test_status_reads_the_words_back_for_the_deliver_turn(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    job = _record(broker)["job_id"]
    out = _call(broker, "note_job_status", uid=rb.AGENT_UID, pid=rb.GATEWAY_PID, job_id=job)
    assert out["job"] == {"job_id": job, "state": "delivered", "text": TEXT}


# -- who may call ---------------------------------------------------------------


@pytest.mark.parametrize("action", ["note_preview", "note_record"])
def test_preview_and_record_are_root_only(tmp_path: Path, action: str) -> None:
    broker, _ = _seat(tmp_path)
    with pytest.raises(PermissionError):
        _call(broker, action, uid=rb.AGENT_UID, pid=rb.GATEWAY_PID, graph_message_id=rb.GRAPH_ID, text=TEXT)


def test_status_is_not_for_an_agent_uid_off_the_gateway(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    with pytest.raises(PermissionError):
        _call(broker, "note_job_status", uid=rb.AGENT_UID, pid=ROOT_PID, job_id="0" * 26)


# -- the digest: the live record is the dry run SMD read -------------------------


def test_a_confirm_that_does_not_match_records_nothing(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    out = _record(broker, confirm="0" * 64)
    assert out["accepted"] is False and "confirm" in out["reason"]
    assert _notes(broker) == []


def test_a_copy_list_that_changed_since_the_dry_run_is_refused(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    digest = _preview(broker)["digest"]
    box.message["ccRecipients"] = [{"emailAddress": {"address": "partner@firm.example"}}]
    out = _record(broker, confirm=digest)
    assert out["accepted"] is False
    assert _notes(broker) == []


def test_another_approver_needs_a_new_dry_run(tmp_path: Path) -> None:
    """The digest binds who approved the words, so --confirm cannot carry one
    person's approval onto another name. FALSIFIER: drop approved_by from it."""
    broker, _ = _seat(tmp_path)
    digest = _preview(broker)["digest"]
    out = _record(broker, confirm=digest, approved_by="someone.else@smd.services")
    assert out["accepted"] is False and _notes(broker) == []


def test_changed_words_need_a_new_dry_run(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    digest = _preview(broker)["digest"]
    out = _record(broker, text=TEXT + "Thanks again.\n", confirm=digest)
    assert out["accepted"] is False and _notes(broker) == []


def test_the_same_words_on_the_same_email_go_once(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    first = _record(broker)
    assert _preview(broker)["accepted"] is False
    again = _record(broker, confirm=first["digest"])
    assert again["accepted"] is False and again["job_id"] == first["job_id"]
    assert len(_notes(broker)) == 1


# -- the anchor ----------------------------------------------------------------


@pytest.mark.parametrize("folder", ["SENTITEMS", "JUNK", "DRAFTS"])
def test_an_email_outside_the_inbox_is_refused(tmp_path: Path, folder: str) -> None:
    broker, _ = _seat(tmp_path, parentFolderId=folder)
    assert _preview(broker)["accepted"] is False
    assert _record(broker, confirm="x" * 64)["accepted"] is False and _notes(broker) == []


def test_an_email_not_in_the_mailbox_is_refused(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    box.present = False
    assert _preview(broker)["accepted"] is False


def test_a_sender_this_seat_may_not_answer_is_refused(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, **{"from": {"emailAddress": {"address": rb.STRANGER}}})
    out = _preview(broker)
    assert out["accepted"] is False and "inbound_allow_from" in out["reason"]


def test_a_stale_anchor_is_refused(tmp_path: Path) -> None:
    old = rb._iso(datetime.now(timezone.utc) - timedelta(days=15))
    broker, _ = _seat(tmp_path, receivedDateTime=old)
    out = _preview(broker)
    assert out["accepted"] is False and "older than 14 days" in out["reason"]


def test_a_graph_id_with_path_characters_is_refused(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    out = _call(broker, "note_preview", graph_message_id="../inbox/x", text=TEXT, approved_by="scott@smd.services")
    assert out["accepted"] is False and box.calls == []


# -- the words -----------------------------------------------------------------


def test_a_missing_approver_is_refused(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    out = _call(broker, "note_record", graph_message_id=rb.GRAPH_ID, text=TEXT, confirm="x" * 64)
    assert out["accepted"] is False and "approved_by" in out["reason"]
    assert _notes(broker) == []


@pytest.mark.parametrize(
    ("text", "why"),
    [("", "no text"), ("   \n", "no text"), ("x" * 2001, "at most 2000"), ("Filed — done.", "em dash")],
)
def test_bad_words_are_refused(tmp_path: Path, text: str, why: str) -> None:
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text=text)
    assert out["accepted"] is False and why in out["reason"]


# -- identifier corroboration ---------------------------------------------------


def test_a_matter_number_the_email_never_names_is_refused(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text="The rep letter for matter 900418 is filed.")
    assert out["accepted"] is False and "900418" in out["reason"]


def test_a_number_in_the_body_only_corroborates(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, subject="Rep letter")
    assert _preview(broker)["accepted"] is True


def test_a_number_split_by_markup_does_not_corroborate(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, subject="Rep letter", body={"contentType": "html", "content": "<p>9004<b>17</b></p>"})
    assert _preview(broker)["accepted"] is False


def test_a_date_written_another_way_corroborates(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    assert _preview(broker, text="Matter 900417: the letter dated October 12, 2026 is filed.")["accepted"] is True


def test_a_date_the_email_never_names_is_refused(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text="Matter 900417: the hearing is on March 3, 2027.")
    assert out["accepted"] is False and "March 3, 2027" in out["reason"]


def test_today_needs_no_corroboration(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    today = datetime.now(timezone.utc).strftime("%m/%d/%Y")
    assert _preview(broker, text=f"Matter 900417 was filed {today}.")["accepted"] is True


def test_a_shaped_case_number_must_corroborate(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    assert _preview(broker, text="Case 2:24-cv-01234 is filed.")["accepted"] is False


# -- the documents filed with the note (2026-12-02) -------------------------------
# Three of five real delivery notes in one evening were refused for true facts
# their filed documents state: a prior accident's dates, a statute number, a page
# cite. Every value below is invented.

SHA_A = "a" * 64
SHA_B = "b" * 64
FILED_BODY = (
    "PLAINTIFF'S RESPONSES. Under Civil Code section 4127 the claim is timely. The prior collision on "
    "03/03/2021 is described at page 318 of the deposition."
)
FILED = [{"sha256": SHA_A, "text": FILED_BODY}]
NOTE_FACTS = (
    "Hi,\n\nThe responses for matter 900417 are filed. They rely on section 4127, the prior collision of "
    "March 3, 2021, and page 318.\n"
)


HERE_JOB = "01JOBAAAAAAAAAAAAAAAAAAAAA"
_JOB_SQL = {
    "drafting": (
        "CREATE TABLE IF NOT EXISTS drafting_jobs (id TEXT PRIMARY KEY, request_ref TEXT)",
        "INSERT OR REPLACE INTO drafting_jobs VALUES (?, ?)",
    ),
    "medchron": (
        "CREATE TABLE IF NOT EXISTS medchron_jobs (id TEXT PRIMARY KEY, request_ref TEXT)",
        "INSERT OR REPLACE INTO medchron_jobs VALUES (?, ?)",
    ),
    "records": (
        "CREATE TABLE IF NOT EXISTS records_jobs (job_id TEXT PRIMARY KEY, request_ref TEXT)",
        "INSERT OR REPLACE INTO records_jobs VALUES (?, ?)",
    ),
}


def _place(broker, lane: str, job_id: str, request_ref: str, thread: str) -> None:
    """A job of ``lane`` whose request email is in ``thread``: its row in the
    audit db's job table, and the request email in the seat's mailbox, found by
    the job's request_ref (its RFC id, else its Graph id)."""
    create, insert = _JOB_SQL[lane]
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute(create)
        conn.execute(insert, (job_id, request_ref))
        conn.commit()
    finally:
        conn.close()
    rfc = request_ref if request_ref.startswith("<") else f"<req-{job_id}@firm.example>"
    graph = f"AAMkREQ{job_id}=" if request_ref.startswith("<") else request_ref
    _BOXES[broker.audit_db_path].requests.append(
        {
            "id": graph,
            "from": {"emailAddress": {"address": COLLEAGUE}},
            "replyTo": [],
            "conversationId": thread,
            "receivedDateTime": rb.RECEIVED,
            "isDraft": False,
            "internetMessageId": rfc,
            "parentFolderId": rb.INBOX,
        }
    )


def _prove(broker, *shas: str, lane: str = "drafting", job_id: str = HERE_JOB, thread: str = "CONV-1") -> None:
    """A DELIVERY_PROVEN row carrying these shas, as a lane or deliver_by_smd
    writes it, for a job whose request email is in ``thread`` (the answered
    email's conversation is CONV-1)."""
    _place(broker, lane, job_id, rb.IMID if lane == "drafting" else f"AAMkREQ{job_id}=", thread)
    files = [{"file_id": f"F{i}", "size": 10, "sha256": s} for i, s in enumerate(shas)]
    broker.ledger.append(
        {
            "action_type": "DELIVERY_PROVEN",
            "actor": "workspace-broker",
            "metadata": json.dumps({"lane": lane, "job_id": job_id, "files": files}),
        }
    )


def test_a_statute_number_date_and_page_in_the_filed_body_pass(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text=NOTE_FACTS, filed=FILED)
    assert out["accepted"] is True and out["filed"] == [SHA_A]


def test_without_the_filed_body_the_same_note_is_refused(tmp_path: Path) -> None:
    """FALSIFIER: the filed text is what vouches. Drop it and every fact the
    email does not carry is refused, as before."""
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text=NOTE_FACTS)
    assert out["accepted"] is False
    assert all(v in out["reason"] for v in ("4127", "March 3, 2021", "318"))


def test_an_invented_id_present_nowhere_is_refused_even_with_filed_documents(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text="Matter 900417 is filed under reference 7310.", filed=FILED)
    assert out["accepted"] is False and "7310" in out["reason"]


def test_a_year_in_the_email_alone_passes_as_today(tmp_path: Path) -> None:
    body = {"contentType": "html", "content": "<p>Matter 900417: she has been treated since 2019.</p>"}
    broker, _ = _seat(tmp_path, body=body)
    assert _preview(broker, text="Matter 900417: treated since 2019.")["accepted"] is True


def test_a_year_in_neither_is_refused(tmp_path: Path) -> None:
    """FALSIFIER for the year: the email above minus its year."""
    body = {"contentType": "html", "content": "<p>Matter 900417: she has been treated for years.</p>"}
    broker, _ = _seat(tmp_path, body=body)
    out = _preview(broker, text="Matter 900417: treated since 2019.", filed=FILED)
    assert out["accepted"] is False and "2019" in out["reason"]


def test_two_filed_documents_are_never_joined_into_one_number(tmp_path: Path) -> None:
    """FALSIFIER: joining the texts would make 4127 out of one ending in 41
    and the next starting with 27."""
    broker, _ = _seat(tmp_path)
    split = [{"sha256": SHA_A, "text": "page 41"}, {"sha256": SHA_B, "text": "27 pages"}]
    out = _preview(broker, text="Matter 900417 cites section 4127.", filed=split)
    assert out["accepted"] is False and "4127" in out["reason"]


# A filed fillable court form, as note_by_smd.filed_documents reads it: the
# page's printed text, then each field's value (2026-12-03). Invented values.
FORM_TEXT = "CASE MANAGEMENT STATEMENT\nCIV-010 [Rev. January 1, 2024]\nPage 1 of 6\n25CV01234\n"
FORM = [{"sha256": SHA_A, "text": FORM_TEXT}]


def test_a_filed_form_vouches_for_its_printed_number_and_revision(tmp_path: Path) -> None:
    """A reply naming the form number and revision date printed on the form it
    files, and the case number typed into it, passes."""
    broker, _ = _seat(tmp_path)
    note = "Hi,\n\nMatter 900417: the statement on form CIV-010 (rev. January 1, 2024) is filed in 25CV01234.\n"
    out = _preview(broker, text=note, filed=FORM)
    assert out["accepted"] is True, out.get("reason")


def test_a_form_numbers_digits_do_not_vouch_for_a_matter_number(tmp_path: Path) -> None:
    """FALSIFIER: 010 is a digit run inside CIV-010. A filed form vouches only
    for its whole tokens, so a matter number 010 is still refused."""
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text="Matter 900417 and matter 010 are filed.", filed=FORM)
    assert out["accepted"] is False and "010" in out["reason"]


def test_a_revision_dates_year_does_not_vouch_for_a_bare_year(tmp_path: Path) -> None:
    """FALSIFIER: 2024 is a piece of the form's revision date, not a token of
    its own; the same year said elsewhere in the note is refused."""
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text="Matter 900417: she has been treated since 2024.", filed=FORM)
    assert out["accepted"] is False and "2024" in out["reason"]


def test_a_number_inside_a_case_number_does_not_vouch_from_a_filed_form(tmp_path: Path) -> None:
    """FALSIFIER: 01234 is a run inside the typed case number 25CV01234."""
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text="Matter 900417 cites page 01234.", filed=FORM)
    assert out["accepted"] is False and "01234" in out["reason"]


@pytest.mark.parametrize(
    ("filed_text", "note"),
    [
        ("Policy limits $100,000.00 per person.", "Matter 900417: limits of $100,000."),
        ("Records at pp. 318-320.", "Matter 900417: see page 318."),
        ("Civ. Code §4127(a) applies.", "Matter 900417: section 4127 applies."),
        ("Claim 0012345-01 was opened.", "Matter 900417: claim 0012345 was opened."),
        ("Provider NPI:12345678.", "Matter 900417: provider NPI 12345678."),
        ("See page 318 and page 319.", "Matter 900417: see pages 318-319."),
        ("CIV-010 [Rev. January 1, 2024]", "Matter 900417: form civ-010 is filed."),
    ],
)
def test_a_filed_documents_true_numbers_still_vouch(tmp_path: Path, filed_text: str, note: str) -> None:
    """The whole-token rule for codes must not refuse true numbers the filed
    document states in another shape (the 2026-12-02 failure class)."""
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text=note, filed=[{"sha256": SHA_A, "text": filed_text}])
    assert out["accepted"] is True, out.get("reason")


def test_a_long_note_is_refused_with_filed_documents_too(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    out = _preview(broker, text="x" * 2001, filed=FILED)
    assert out["accepted"] is False and "at most 2000" in out["reason"]


def test_the_digest_binds_the_filed_documents(tmp_path: Path) -> None:
    """FALSIFIER: a dry run read without the documents cannot record a note
    sent with them, and a note with none keeps the digest it always had."""
    broker, _ = _seat(tmp_path)
    plain = _preview(broker)["digest"]
    with_docs = _preview(broker, filed=FILED)["digest"]
    assert plain != with_docs
    _prove(broker, SHA_A)
    out = _record(broker, confirm=plain, filed=FILED)
    assert out["accepted"] is False and "confirm does not match" in out["reason"]


def test_the_live_record_needs_every_filed_document_recorded_as_filed(tmp_path: Path) -> None:
    """FALSIFIER: the preview judges the texts before anything is filed; the
    record refuses until each one is on a delivery proof, so only a document
    actually filed ever vouches for a number."""
    broker, _ = _seat(tmp_path)
    confirm = _preview(broker, text=NOTE_FACTS, filed=FILED)["digest"]
    out = _record(broker, text=NOTE_FACTS, confirm=confirm, filed=FILED)
    assert out["accepted"] is False and "not recorded as filed" in out["reason"]
    assert _notes(broker) == []
    _prove(broker, SHA_B)  # another document's proof vouches for nothing here
    assert _record(broker, text=NOTE_FACTS, confirm=confirm, filed=FILED)["accepted"] is False
    _prove(broker, SHA_A)
    assert _record(broker, text=NOTE_FACTS, confirm=confirm, filed=FILED)["accepted"] is True


def _record_facts(broker) -> dict:
    confirm = _preview(broker, text=NOTE_FACTS, filed=FILED)["digest"]
    return _record(broker, text=NOTE_FACTS, confirm=confirm, filed=FILED)


def test_a_proof_of_a_job_in_another_thread_vouches_for_nothing(tmp_path: Path) -> None:
    """FALSIFIER (review r39, P2): the document's sha on another matter's
    delivery is no evidence for this note; the same sha on a job in this
    email's thread is."""
    broker, _ = _seat(tmp_path)
    _prove(broker, SHA_A, lane="medchron", job_id="01OTHERMATTERJOBAAAAAAAAAA", thread="CONV-OTHER")
    out = _record_facts(broker)
    assert out["accepted"] is False and "this email's thread" in out["reason"]
    assert _notes(broker) == []
    _prove(broker, SHA_A, lane="records", job_id="01HEREJOBRECORDSAAAAAAAAAA")
    assert _record_facts(broker)["accepted"] is True


@pytest.mark.parametrize("why", ["no job row", "request not in the mailbox", "unknown lane"])
def test_a_proof_whose_thread_cannot_be_placed_vouches_for_nothing(tmp_path: Path, why: str) -> None:
    broker, _ = _seat(tmp_path)
    if why == "request not in the mailbox":  # a Graph-id request, not the answered email itself
        _prove(broker, SHA_A, lane="records", job_id="01HEREJOBRECORDSAAAAAAAAAA")
    else:
        _prove(broker, SHA_A)
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        if why == "no job row":
            conn.execute("DELETE FROM drafting_jobs")
        elif why == "unknown lane":
            conn.execute("UPDATE audit_log SET metadata=replace(metadata,'\"drafting\"','\"elsewhere\"')")
        conn.commit()
    finally:
        conn.close()
    if why == "request not in the mailbox":
        _BOXES[broker.audit_db_path].requests.clear()
    out = _record_facts(broker)
    assert out["accepted"] is False and "not recorded as filed" in out["reason"]
    assert _notes(broker) == []


def test_a_mailbox_that_cannot_be_read_is_its_own_refusal(tmp_path: Path) -> None:
    """FALSIFIER (2026-12-04, A&P): the broker could not open the agent's
    request index, and every hand-filed note was refused as "not recorded as
    filed" although its proof row existed. A read failure now says so, and
    nothing is recorded; the same note passes once the mailbox answers."""
    broker, box = _seat(tmp_path)
    _prove(broker, SHA_A)
    box.requests_fail = True
    out = _record_facts(broker)
    assert out["accepted"] is False and "mailbox could not say" in out["reason"]
    assert "not recorded as filed" not in out["reason"]
    assert _notes(broker) == []
    box.requests_fail = False
    assert _record_facts(broker)["accepted"] is True


def test_the_check_never_opens_the_agents_request_index(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: on a seat the broker's uid cannot read /opt/data/requests.db.
    The proof is placed from the mailbox alone, so a sqlite open of any path
    but the audit db would fail this test."""
    broker, _ = _seat(tmp_path)
    _prove(broker, SHA_A)
    real = sqlite3.connect

    def only_audit(target, *a, **k):
        assert "requests.db" not in str(target)
        return real(target, *a, **k)

    monkeypatch.setattr(note_filed.sqlite3, "connect", only_audit)
    assert _record_facts(broker)["accepted"] is True


@pytest.mark.parametrize("bad", ["not json {", json.dumps({"lane": "drafting", "files": ["x", 3]})])
def test_one_unreadable_proof_row_refuses_no_other_note(tmp_path: Path, bad: str) -> None:
    """FALSIFIER (r39, P3b): a row whose metadata is not JSON, or whose files
    are not objects, carries no sha and stops nothing else."""
    broker, _ = _seat(tmp_path)
    broker.ledger.append({"action_type": "DELIVERY_PROVEN", "actor": "x", "metadata": bad})
    _prove(broker, SHA_A)
    assert _record_facts(broker)["accepted"] is True


# -- the firm's other messages in the thread (2026-12-02) -------------------------
# A note answering an attorney's follow-up was refused the request's own matter
# number: the follow-up did not repeat it. Every value below is invented.

FOLLOW_UP = {"subject": "RE: responses", "body": {"contentType": "html", "content": "<p>Any update on these?</p>"}}


def _earlier(**over) -> dict:
    return {
        "id": "AAMkEARLIERREQUESTMESSAGE01=",
        "from": {"emailAddress": {"address": COLLEAGUE}},
        "conversationId": "CONV-1",
        "parentFolderId": rb.INBOX,
        "isDraft": False,
        "subject": "Vasic responses",
        "body": {"contentType": "html", "content": "<p>Please prepare responses for matter 900417.</p>"},
        **over,
    }


def _follow_up_seat(tmp_path: Path, *earlier: dict) -> rb.Broker:
    broker, box = _seat(tmp_path, **FOLLOW_UP)
    box.thread = list(earlier)
    return broker


def test_a_matter_number_from_the_firms_earlier_message_in_the_thread_passes(tmp_path: Path) -> None:
    assert _preview(_follow_up_seat(tmp_path, _earlier()))["accepted"] is True


def test_without_the_earlier_message_the_follow_up_alone_refuses_it(tmp_path: Path) -> None:
    """FALSIFIER: the thread is what vouches; the follow-up alone does not
    carry the matter number."""
    out = _preview(_follow_up_seat(tmp_path))
    assert out["accepted"] is False and "900417" in out["reason"]


def test_a_thread_the_mailbox_cannot_read_is_a_stated_refusal(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (r39, P3b): a transport failure reading the thread is said
    to SMD as a refusal, never an internal error."""
    broker = _follow_up_seat(tmp_path, _earlier())

    def down(*_a, **_k):
        raise MsGraphTransportError("the mailbox did not answer")

    monkeypatch.setattr(msgraph_lookup, "received_in_conversation", down)
    out = _preview(broker)
    assert out["accepted"] is False and "could not be read for that email's thread" in out["reason"]


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"conversationId": "CONV-OTHER"}, "another conversation"),
        ({"from": {"emailAddress": {"address": OUTSIDE}}}, "a sender the seat may not answer"),
        ({"from": {"emailAddress": {"address": rb.MAILBOX}}}, "the Operator's own message"),
        ({"isDraft": True}, "a draft"),
        ({"parentFolderId": "SENTITEMSFOLDER"}, "not received into the Inbox"),
    ],
)
def test_a_message_that_is_not_the_firms_in_this_thread_vouches_for_nothing(tmp_path: Path, over, why) -> None:
    out = _preview(_follow_up_seat(tmp_path, _earlier(**over)))
    assert out["accepted"] is False and "900417" in out["reason"], why


def test_a_number_found_nowhere_in_the_thread_or_filed_is_still_refused(tmp_path: Path) -> None:
    out = _preview(
        _follow_up_seat(tmp_path, _earlier()), text="Matter 900417 is filed under reference 7310.", filed=FILED
    )
    assert out["accepted"] is False and "7310" in out["reason"] and "900417" not in out["reason"]


@pytest.mark.parametrize(
    "filed",
    [{"sha256": SHA_A}, [{"sha256": "nothex", "text": "x"}], [{"sha256": SHA_A, "text": 5}], [1], FILED * 21],
)
def test_a_malformed_filed_list_is_refused(tmp_path: Path, filed) -> None:
    broker, _ = _seat(tmp_path)
    out = _preview(broker, filed=filed)
    assert out["accepted"] is False and "filed" in out["reason"]


# -- parity with the overlay gate's shapes ---------------------------------------

_CORPUS = [
    "A123456789 and A-12345678 and A#123-456-789",
    "Receipt EAC2190012345 arrived",
    "SSN 123-45-6789",
    "Case 1:24-cv-01234, No. 24-12345, 2026-PI-101, PI-2026-0001",
    "Dated 6/8/26, 06-08-2026, 2026-06-08T09:00:00Z, June 8, 2026, 8 June 2026, Jun. 8 2026",
    "Due August 5th, 2026 and 5th August 2026, then Sept. 1st 2026",
]


@pytest.mark.parametrize("text", _CORPUS)
def test_the_structured_shapes_match_the_identifier_filter(text: str) -> None:
    """FALSIFIER: drift a pattern here (or there) and this goes red. Compared
    against shared.identifier_filter, the module the overlay gate runs, so the
    ordinal day suffixes are in the corpus too."""
    from shared import identifier_filter as source

    ours = sorted((h.kind, h.canonical) for h in note_identifiers.structured(text))
    theirs = sorted((h.kind.value, h.canonical) for h in source._extract(text, include_names=False))
    assert ours == theirs and ours


def test_ordinal_dates_fold_like_the_overlay_does() -> None:
    hits = note_identifiers.structured("August 5th, 2026 and 5th August 2026")
    assert {h.canonical for h in hits} == {"2026-08-05"}


def test_status_never_carries_the_request_or_approver(tmp_path: Path) -> None:
    """The DELIVER turn gets the words and the state, nothing about who asked
    for them or who approved them."""
    ledger = NoteLedger(str(tmp_path / "audit.db"))
    job = ledger.create(requester=COLLEAGUE, request_ref=rb.GRAPH_ID, text=TEXT, approved_by="a", recorded_by="root")
    broker, _ = _seat(tmp_path)
    out = _call(broker, "note_job_status", job_id=job)
    assert set(out["job"]) == {"job_id", "state", "text"}


# -- the new-message note (2026-10-16): no request email of hers, so the
# recipient is an authored admin and every number is a matter or declared plain.

NEW_TEXT = "Hi,\n\nThe demand format for matter 900417 is live. 140 cases moved in 2026.\n"
MATTERS = [{"number": "900417", "name": "Vasic v. Doe"}]
PLAIN = ["140", "2026"]


def _new_seat(tmp_path: Path, yaml_text: str | None = None) -> tuple[rb.Broker, rb.FakeMailbox]:
    box = rb.FakeMailbox()
    return rb._broker(tmp_path, box, yaml_text or rb.NOTE_YAML), box


def _new_req(**over) -> dict:
    return {
        "to": rb.ADMIN,
        "subject": "The demand format is live",
        "text": NEW_TEXT,
        "approved_by": "scott@smd.services",
        "matters": MATTERS,
        "plain_numbers": PLAIN,
        **over,
    }


def _new_preview(broker, **over) -> dict:
    return _call(broker, "note_preview", **_new_req(**over))


def _new_record(broker, confirm: str | None = None, **over) -> dict:
    if confirm is None:
        confirm = _new_preview(broker, **over)["digest"]
    return _call(broker, "note_record", **_new_req(**over), confirm=confirm)


def test_a_new_message_preview_shows_recipient_subject_matters_and_writes_nothing(tmp_path: Path) -> None:
    broker, box = _new_seat(tmp_path)
    out = _new_preview(broker)
    assert out["accepted"] is True and out["mode"] == "new_message"
    assert (out["sender"], out["subject"], out["cc"]) == (rb.ADMIN, "The demand format is live", [])
    assert out["matters"] == MATTERS and out["plain_numbers"] == PLAIN
    assert len(out["digest"]) == 64
    assert _notes(broker) == [] and rb._rows(broker, "NOTE_JOB_RECORDED") == []
    assert box.calls == []  # no mailbox read: there is no request email


def test_a_new_message_record_writes_a_scheduled_row_with_its_subject(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    out = _new_record(broker)
    assert out["accepted"] is True and out["mode"] == "new_message"
    [n] = _notes(broker)
    assert (n["trigger"], n["subject"], n["requester"]) == ("scheduled", "The demand format is live", rb.ADMIN)
    assert n["request_ref"].startswith("new:") and "@" not in n["request_ref"]
    [row] = rb._rows(broker, "NOTE_JOB_RECORDED")
    assert row["mode"] == "new_message" and row["matter_numbers"] == ["900417"]
    assert "Vasic" not in json.dumps(row) and rb.ADMIN not in json.dumps(row)


def test_a_new_message_note_binds_as_one_new_email(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    job = _new_record(broker)["job_id"]
    bound = rb._call(broker, "msgraph_reply_bind", {"kind": "note_job", "job_id": job})
    assert bound["bound"] is True and bound["mode"] == "new_message"
    assert bound["subject"] == "The demand format is live"


def test_the_same_subject_and_words_to_the_same_person_are_recorded_once(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    first = _new_record(broker)
    again = _new_preview(broker)
    assert again["accepted"] is False and first["job_id"] in again["reason"]
    assert len(_notes(broker)) == 1
    # A different subject is a different note.
    assert _new_record(broker, subject="Another subject")["accepted"] is True


def test_a_recipient_who_is_not_an_admin_is_refused(tmp_path: Path) -> None:
    yaml_text = rb.NOTE_YAML.replace(
        f"scheduled_recipients: '{rb.ADMIN}'", f"scheduled_recipients: '{rb.ADMIN},paralegal@firm.example'"
    )
    broker, _ = _new_seat(tmp_path, yaml_text)
    out = _new_preview(broker, to="paralegal@firm.example")
    assert out["accepted"] is False and "Named Administrator" in out["reason"]


def test_an_admin_the_skill_does_not_author_is_refused(tmp_path: Path) -> None:
    yaml_text = rb.NOTE_YAML.replace(f"scheduled_recipients: '{rb.ADMIN}'", "scheduled_recipients: ''")
    broker, _ = _new_seat(tmp_path, yaml_text)
    out = _new_preview(broker)
    assert out["accepted"] is False and "scheduled_recipients" in out["reason"]


def test_a_seat_without_the_skill_authors_no_one(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path, rb.YAML)
    out = _new_preview(broker)
    assert out["accepted"] is False and "scheduled_recipients" in out["reason"]


@pytest.mark.parametrize("subject", ["", "  ", "two\nlines", "a" * 201, "Live — now"])
def test_a_bad_subject_is_refused(tmp_path: Path, subject: str) -> None:
    broker, _ = _new_seat(tmp_path)
    out = _new_preview(broker, subject=subject)
    assert out["accepted"] is False and "subject" in out["reason"]


def test_a_number_that_is_neither_a_matter_nor_plain_is_refused(tmp_path: Path) -> None:
    """FALSIFIER: drop the run check and a mistyped matter number goes out."""
    broker, _ = _new_seat(tmp_path)
    out = _new_preview(broker, plain_numbers=["2026"])
    assert out["accepted"] is False and "140" in out["reason"]
    out = _new_preview(broker, matters=[])
    assert out["accepted"] is False and "900417" in out["reason"]


def test_a_new_message_note_takes_no_filed_documents(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    out = _new_preview(broker, filed=[{"sha256": "a" * 64, "text": "2026"}])
    assert out["accepted"] is False and "reply note" in out["reason"]


def test_a_number_passed_but_not_in_the_words_is_refused(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    out = _new_preview(broker, plain_numbers=PLAIN + ["555"])
    assert out["accepted"] is False and "555" in out["reason"]


def test_a_note_with_no_numbers_needs_no_matters(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    out = _new_preview(broker, text="Hi,\n\nThe new demand format is live.\n", matters=[], plain_numbers=[])
    assert out["accepted"] is True and out["matters"] == []


def test_dates_and_case_numbers_are_listed_and_bound_into_the_digest(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    text = "Hi,\n\nThe hearing on 3/4/27 in No. 24-1234 is calendared.\n"
    out = _new_preview(broker, text=text, matters=[], plain_numbers=[])
    assert out["accepted"] is True
    assert "date: 2027-03-04" in out["identifiers"] and any(i.startswith("case_number") for i in out["identifiers"])
    other = _new_preview(broker, text=text.replace("3/4/27", "3/5/27"), matters=[], plain_numbers=[])
    assert other["digest"] != out["digest"]


def test_a_matter_whose_name_changed_since_the_dry_run_is_refused(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    confirm = _new_preview(broker)["digest"]
    out = _new_record(broker, confirm=confirm, matters=[{"number": "900417", "name": "Somebody Else"}])
    assert out["accepted"] is False and "confirm" in out["reason"]
    assert _notes(broker) == []


def test_a_note_cannot_both_answer_an_email_and_be_new(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    out = _new_preview(broker, graph_message_id=rb.GRAPH_ID)
    assert out["accepted"] is False and "not both" in out["reason"]


def test_scan_numbers_returns_the_runs_the_broker_refuses_on(tmp_path: Path) -> None:
    broker, _ = _new_seat(tmp_path)
    out = _call(broker, "note_preview", scan_numbers=True, text=NEW_TEXT, approved_by="scott@smd.services")
    assert out["accepted"] is True and out["numbers"] == ["900417", "140", "2026"]


def test_a_v1_table_gains_the_new_columns_and_keeps_its_rows(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE note_jobs (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, requester TEXT NOT NULL, "
        "request_ref TEXT NOT NULL, text TEXT NOT NULL, text_digest TEXT NOT NULL, approved_by TEXT NOT NULL, "
        "recorded_by TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'delivered', attempt INTEGER NOT NULL DEFAULT 1, "
        "reply_sent_at TEXT, reply_key TEXT, UNIQUE(request_ref, text_digest))"
    )
    conn.execute(
        "INSERT INTO note_jobs (id, created_at, requester, request_ref, text, text_digest, approved_by, recorded_by)"
        " VALUES ('OLD', 't', 'a@b', 'ref', 'x', 'd', 's', 'root')"
    )
    conn.commit()
    conn.close()
    led = NoteLedger(str(db))
    NoteLedger(str(db))  # a second construction finds the columns present
    row = led.read("OLD")
    assert row["trigger"] == "request" and row["subject"] is None and row["text"] == "x"

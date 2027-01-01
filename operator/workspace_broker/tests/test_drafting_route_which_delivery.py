"""A change asked in a NEW email, on a matter whose discovery was answered in several requests
(several delivery threads), is never drafted afresh (2026-12-08).

The fault: an attorney wrote a new email asking to "revise the responses to form interrogatories set 2,
based on the amended RFA responses". The matter held deliveries of the class from more than one request,
so the broker filed the email as a FRESH discovery_response and the workspace began drafting new
responses to papers already answered. Now the one request whose filed documents the email names is
revised; when none or several are named, SMD makes the change (``prior_which_delivery``). Every case is
made up; the matter, the people and the papers are invented.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_drafting_revise_route import _queued, _seat
from test_drafting_verbs import _envelope, call

RESPONSE = "discovery_response"
FORM = "<form@mail.firm.example>"
RFA = "<rfa@mail.firm.example>"
NEW = "<new@mail.firm.example>"
THREADS = {FORM: "conv-form", RFA: "conv-rfa", NEW: "conv-new"}


def _deliver(broker, writer, ref: str, names: list[str], *, klass: str = RESPONSE, tag: str = "x") -> str:
    """A delivered task of ``klass`` filing one document per name, proven by file id."""
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=ref, document_class=klass))
    jid = out["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    files = [{"name": n, "size": 1000 + i, "role": "draft"} for i, n in enumerate(names)]
    rows = [{"set": n[:-5], "status": "filed", "document": n} for n in names]
    delivery = {"files": files, "cents": 300, "served_sets": rows}
    fields = {"cents": 300, "folder_id": f"folder-{tag}", "delivery": delivery}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="delivered", fields=fields)
    meta = {
        "work_kind": "drafting",
        "task_id": jid,
        "files": [{"file_id": f"{tag}-{i}", "size": 1000 + i, "sha256": "0" * 64} for i in range(len(names))],
    }
    row = {"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker"}
    writer.append({**row, "metadata": json.dumps(meta)})
    return jid


def _two_requests(tmp_path, klass: str = RESPONSE):
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    kind = "Responses to" if klass == RESPONSE else "Plaintiff's"
    form = _deliver(broker, writer, FORM, [f"{kind} Form Interrogatories, Set Two.docx"], klass=klass, tag="form")
    rfa = _deliver(broker, writer, RFA, [f"{kind} Requests for Admission, Set One.docx"], klass=klass, tag="rfa")
    return broker, queue, form, rfa


def _ask(broker, text: str, klass: str = RESPONSE) -> dict:
    return call(
        broker, "drafting_task_submit", envelope=_envelope(request_ref=NEW, request_text=text, document_class=klass)
    )


def test_two_requests_and_the_email_names_one_revises_that_one(tmp_path) -> None:
    """The live ask's shape: "set 2" against a file named "Set Two", and the other request's
    papers (the RFA responses) named too, as the reason for the change. FALSIFIERS: compare set
    numbers raw and "2" is a set never delivered (new paper, a fresh draft); revise only a matter
    with one thread and it drafts afresh; match on the kind of set alone and both requests tie."""
    broker, queue, form, _rfa = _two_requests(tmp_path)
    text = "Please revise the responses to form interrogatories set 2, based on the amended RFA responses."
    out = _ask(broker, text)
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == form, out
    assert [u["file_id"] for u in _queued(queue, out["task_id"])["revise"]["units"]] == ["form-0"]


HAND = "<hand@mail.firm.example>"
NOMAIL = "<nomail@mail.firm.example>"
SETS_REF = "<sets@mail.firm.example>"


def test_the_live_shape_revises_the_delivery_holding_the_named_set(tmp_path) -> None:
    """The live case's shape, invented throughout: the Operator's delivery holds the form
    interrogatory set two responses; SMD recorded the RFA set two responses by hand in another
    thread, and a third delivery whose request email the mailbox cannot find (no thread, ""); a
    propounded-sets delivery too. The ask names the form set as "2nd set" and the RFA set as the
    reason for the change. FALSIFIERS: read the RFA mention as the document to change and the two
    deliveries tie (SMD's); read no "2nd set" and the kind alone ties them as well."""
    threads = {FORM: "conv-form", HAND: "conv-hand", NOMAIL: "", SETS_REF: "conv-sets", NEW: "conv-new"}
    broker, _db, queue, writer = _seat(tmp_path, threads.__getitem__)
    names = ["Responses to Form Interrogatories, Set Two.docx", "Responses to Special Interrogatories, Set One.docx"]
    form = _deliver(broker, writer, FORM, names, tag="form")
    _deliver(broker, writer, HAND, ["Responses to Requests for Admission, Set Two.docx"], tag="hand")
    _deliver(broker, writer, NOMAIL, ["Responses to Requests for Production, Set One.docx"], tag="nomail")
    _deliver(
        broker, writer, SETS_REF, ["Plaintiff's Special Interrogatories, Set One.docx"], klass="discovery_set", tag="s"
    )
    text = (
        "Please revise the responses to the form interrogatories, 2nd set, based on the amended responses "
        "to the requests for admission, set two."
    )
    out = _ask(broker, text)
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == form, out
    assert "form-0" in [u["file_id"] for u in _queued(queue, out["task_id"])["revise"]["units"]]


def test_a_set_named_by_its_ordinal_picks_that_set(tmp_path) -> None:
    """Two requests answered the same kind of set, one each. "2nd set" and "second set" name
    the second. FALSIFIER: read only "set two" / "set 2" and both tie on the kind (SMD's)."""
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _deliver(broker, writer, FORM, ["Responses to Form Interrogatories, Set One.docx"], tag="one")
    second = _deliver(broker, writer, RFA, ["Responses to Form Interrogatories, Set Two.docx"], tag="two")
    for said in ("2nd set", "second set"):
        out = _ask(broker, f"Please revise the form interrogatory responses, {said}: fix the caption.")
        assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == second, (said, out)
        call(broker, "drafting_task_record", pid=1, uid=0, task_id=out["task_id"], state="failed", fields={})


def test_two_requests_and_the_email_names_neither_is_refused_to_smd_never_queued_fresh(tmp_path) -> None:
    """FALSIFIER: let a change ask with no named delivery fall through and it queues a fresh draft."""
    broker, queue, _form, _rfa = _two_requests(tmp_path)
    before = sorted(queue.glob("*.json"))
    out = _ask(broker, "Please revise the discovery responses to fix the caption.")
    assert out["accepted"] is False and out["code"] == "prior_which_delivery" and out["smd_told"], out
    assert sorted(queue.glob("*.json")) == before


def test_two_requests_and_the_email_names_both_alike_is_refused_to_smd(tmp_path) -> None:
    """Named alike (no kind, no number, words of both): SMD's, never a guess."""
    broker, _queue, _form, _rfa = _two_requests(tmp_path)
    out = _ask(broker, "Please revise both sets of responses we filed.")
    assert out["accepted"] is False and out["code"] == "prior_which_delivery", out


def test_one_request_delivered_is_revised_as_before(tmp_path) -> None:
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    form = _deliver(broker, writer, FORM, ["Responses to Form Interrogatories, Set Two.docx"], tag="form")
    out = _ask(broker, "Please revise the responses: fix the caption.")
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == form, out


def test_new_paper_served_is_still_a_fresh_draft(tmp_path) -> None:
    broker, queue, _form, _rfa = _two_requests(tmp_path)
    out = _ask(broker, "Defendant served special interrogatories, set one; please prepare responses.")
    assert out["accepted"] and out["mode"] == "draft" and "revise" not in _queued(queue, out["task_id"]), out


def test_more_documents_asked_for_stay_a_new_task_not_a_refusal(tmp_path) -> None:
    """A change word in one sentence, new documents asked for in another: the new documents are a
    new task, as before. FALSIFIER: return the refusal before the new-documents check and this
    request for new work goes to SMD instead of being drafted."""
    broker, queue, _form, _rfa = _two_requests(tmp_path)
    text = "Please revise the caption. Also prepare special interrogatories to the school district."
    out = _ask(broker, text)
    assert out["accepted"] and out["mode"] == "draft" and "revise" not in _queued(queue, out["task_id"]), out


def test_a_redraft_of_filed_propounded_sets_revises_the_set_it_names(tmp_path) -> None:
    """The second live case's shape, invented: an attorney asks in a new email to REDRAFT the
    special interrogatories the Operator propounded, on a matter whose propounded sets came in
    two requests. FALSIFIER: leave "redraft" out of the change words and it drafts afresh."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    names = ["Plaintiff's Special Interrogatories, Set One.docx"]
    special = _deliver(broker, writer, FORM, names, klass="discovery_set", tag="special")
    rfp = ["Plaintiff's Requests for Production, Set One.docx"]
    _deliver(broker, writer, RFA, rfp, klass="discovery_set", tag="rfp")
    out = _ask(
        broker, "Please redraft the special interrogatories we served: tighten the definitions.", "discovery_set"
    )
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == special, out
    assert [u["file_id"] for u in _queued(queue, out["task_id"])["revise"]["units"]] == ["special-0"]
    out = _ask(broker, "Please redraft the discovery we sent.", "discovery_set")
    assert out["accepted"] is False and out["code"] == "prior_which_delivery", out


def _reply_in_form_thread(broker, text: str) -> dict:
    env = _envelope(request_ref="<form-reply@mail.firm.example>", request_text=text, document_class="discovery_set")
    return call(broker, "drafting_task_submit", envelope=env)


def test_a_change_naming_kinds_of_paper_reaches_every_filed_paper_of_them_on_the_matter(tmp_path) -> None:
    """The third live case's shape, invented: a reply IN one request's thread asks to correct all
    the RFP, RFA and SROG; the RFA and RFP were filed by another request, in another thread (here
    recorded by SMD by hand). Every one is a unit, by file id. A reply naming no kind, or naming the
    RFA only as what the change rests on, keeps today's units: its own thread's. FALSIFIER: take the
    thread's delivery alone and the RFA and RFP are left out."""
    threads = {**THREADS, "<form-reply@mail.firm.example>": "conv-form"}
    broker, _db, queue, writer = _seat(tmp_path, threads.__getitem__)
    srog = ["Plaintiff's Special Interrogatories, Set One.docx", "Plaintiff's Special Interrogatories, Set Two.docx"]
    _deliver(broker, writer, FORM, srog, klass="discovery_set", tag="srog")
    others = ["Plaintiff's Requests for Admission, Set One.docx", "Plaintiff's Requests for Production, Set One.docx"]
    _deliver(broker, writer, RFA, others, klass="discovery_set", tag="hand")
    out = _reply_in_form_thread(broker, "Please correct all RFP, RFA and SROG: the caption has the wrong court.")
    assert out["accepted"] and out["mode"] == "revise", out
    units = [u["file_id"] for u in _queued(queue, out["task_id"])["revise"]["units"]]
    assert sorted(units) == ["hand-0", "hand-1", "srog-0", "srog-1"], units
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=out["task_id"], state="failed", fields={})
    for text in ("Please fix the caption.", "Please correct the SROG based on the RFA we served."):
        out = _reply_in_form_thread(broker, text)
        assert out["accepted"] and out["mode"] == "revise", (text, out)
        units = [u["file_id"] for u in _queued(queue, out["task_id"])["revise"]["units"]]
        assert sorted(units) == ["srog-0", "srog-1"], (text, units)
        call(broker, "drafting_task_record", pid=1, uid=0, task_id=out["task_id"], state="failed", fields={})


def test_the_propounded_sets_class_routes_by_the_same_rule(tmp_path) -> None:
    """discovery_set is revised whole by the same route: the same two cases hold."""
    broker, queue, form, _rfa = _two_requests(tmp_path, klass="discovery_set")
    out = _ask(broker, "Please revise our form interrogatories, set two: add the witness question.", "discovery_set")
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == form, out
    out = _ask(broker, "Please revise the discovery we sent: fix the caption.", "discovery_set")
    assert out["accepted"] is False and out["code"] == "prior_which_delivery", out

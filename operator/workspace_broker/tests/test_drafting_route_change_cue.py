"""A change email with an "also" in it revises the filed documents (2026-12-02).

An attorney replied in the thread of delivered discovery responses asking for
changes. One sentence of thirteen had "also" a few words before "interrogatory"
and no change word of its own, so ``drafting_new_ask`` read the email as a new
ask and a fresh first draft ran instead of the revision; SMD finished it by
hand. These tests pin the class: a thread-matched email that asks for a change
revises, a plainly new ask beside the change holds the email for SMD whole, and
a new request with no change in it drafts as before. Every email, name and id is
invented.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_drafting_filed_by_smd import ASKED, MORE_SETS, OTHER, _add, _failed, _sets
from test_drafting_filed_by_smd import _seat as _sets_seat
from test_drafting_revise_route import ELSEWHERE, FIRST, REPLY, RESPONSE, THREADS, _deliver_set, _queued, _seat
from test_drafting_verbs import _envelope, call

from workspace_broker import smd_owed
from workspace_broker.drafting_new_ask import reasons

#: The incident's shape: a change asked in one sentence, a cue with no change
#: word in another ("Also, the interrogatory ...").
CHANGE_WITH_CUE = (
    "Thank you for these. Please revise the objections in the form interrogatory responses to cite the "
    "privilege. Also, the interrogatory answers about the dates of the visits are off. "
    "Keep the verifications as they are."
)
#: The lead's wording: "correct" is a change word in its own sentence.
CORRECT_ALSO = "Please also correct the interrogatory answers. Revise the dates in the production responses."


def _reply(text: str, ref: str = REPLY) -> dict:
    return _envelope(request_ref=ref, document_class=RESPONSE, request_text=text)


def _interrogatory_responses(broker, writer) -> str:
    """Delivered responses to form and special interrogatories, no admissions."""
    return _deliver_set(broker, writer, FIRST, [0, 1])


def test_the_cue_sentence_reads_as_new_on_its_own() -> None:
    """The premise the route must weigh: the cue alone reads as a new ask."""
    assert bool(reasons(CHANGE_WITH_CUE, [])) is True


@pytest.mark.parametrize("text", [CHANGE_WITH_CUE, CORRECT_ALSO])
def test_a_change_email_in_the_thread_revises_even_with_a_cue_sentence(tmp_path, text) -> None:
    """FALSIFIER: return a fresh draft whenever ``drafting_new_ask`` reads a cue
    (the route before 2026-12-02) and the change email drafts afresh."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _interrogatory_responses(broker, writer)
    out = call(broker, "drafting_job_submit", envelope=_reply(text))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    assert _queued(queue, out["job_id"])["revise"]["prior_job_id"] == prior


#: New paper beside a change (review r37, 2026-12-02: each was revised and its
#: new ask lost), then the earlier rows: drafting, a kind never filed, another,
#: a new party, paper served.
HOLD = (
    "Please revise the objections to No. 4. Also, their second set of special interrogatories came in this morning.",
    "Please fix the objection to No. 4. Also, they sent new special interrogatories today; please respond to them.",
    "Please revise the objections. Please also respond to the special interrogatories they mailed on Friday.",
    "Please change the verification date. We will also want answers to the new form interrogatories, set 2.",
    "Please edit the definitions section. Also, we got new interrogatories from co-defendant Baker today.",
    "Please revise response 3. Also, more interrogatories arrived from the defense today.",
    "Please revise the objections. Also, Set No. 2 of the special interrogatories is in the file.",
    "Please revise the objections. Also, new special interrogatories came from the other defendant, can you get "
    "responses going",
    "Please revise the objections. Also prepare responses to the new set of requests for admission.",
    "Please revise the objections. Also, the new requests for admission arrived today.",
    "Please revise the objections. Also, another set of special interrogatories arrived today.",
    "Please revise the objections. We also need special interrogatories to the hospital.",
    "Please revise the objections. Also, they served new interrogatories today.",
    # A new party is never a fault in the filed answers.
    "Please revise the objections. The answers to the interrogatories for Baker are wrong.",
)


@pytest.mark.parametrize("text", HOLD)
def test_a_change_beside_new_paper_is_held_for_smd_whole(tmp_path, text) -> None:
    """Neither a revision that drops the new ask nor a draft that drops the
    change: holding is the safe failure. FALSIFIER: revise whenever the email
    asks for a change (the first fix, 2026-12-02) and the r37 rows lose their
    new paper; drop any one word family from ``_MORE_PAPER`` and its row does."""
    broker, db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _interrogatory_responses(broker, writer)
    out = call(broker, "drafting_job_submit", envelope=_reply(text))
    assert out["accepted"] is False and out["code"] == "change_beside_new_ask" and out["smd_told"] is True
    assert prior in out["reason"]
    assert len(smd_owed.open_items(db)["owed"]) == 1


@pytest.mark.parametrize(
    "text",
    [
        "Please cut the special interrogatory responses down and remove the boilerplate. Also, the interrogatory "
        "answers about the visits run long.",
        "Please update the verification. Also, the interrogatory answers about the dates are off.",
        "Please revise No. 4. Also, the special interrogatory responses are missing the date of the visit.",
    ],
)
def test_a_cue_sentence_that_only_finds_fault_with_the_answers_revises(tmp_path, text) -> None:
    """With or without a change verb (r37's P2: a cut or update drafted afresh).
    FALSIFIER: require ``_change_words`` for the exception and the first two
    draft afresh; drop ``_FAULT`` and every row is held."""
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _interrogatory_responses(broker, writer)
    out = call(broker, "drafting_job_submit", envelope=_reply(text))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior


@pytest.mark.parametrize(
    "sentence,faulty",
    [
        ("Also, the interrogatory answers about the dates are off.", True),
        ("Also, the special interrogatory responses run long.", True),
        ("Also, the interrogatory answers on damages are thin.", False),  # not a listed fault word
        ("Also, the interrogatories run long.", False),  # names no answers or responses
        ("Also, the new interrogatory answers are wrong.", False),
        ("Also, the second set of interrogatory answers is wrong.", False),
        ("Also, the interrogatory answers they sent are wrong.", False),
        ("Also, the interrogatory responses they served are wrong.", False),
        ("Also, the interrogatory answers in Set No. 2 are wrong.", False),
        ("Also, please respond to the interrogatories; the old answers are wrong.", False),
        ("Also, please draft interrogatory answers; the old ones are wrong.", False),
    ],
)
def test_the_fault_exception_is_a_closed_list(sentence, faulty) -> None:
    from workspace_broker.drafting_route import _faulty_existing

    assert _faulty_existing(sentence) is faulty


@pytest.mark.parametrize("ref", [REPLY, ELSEWHERE])
def test_a_new_ask_with_no_change_still_drafts_afresh(tmp_path, ref) -> None:
    """In the thread or outside it, more paper with no change drafts as before."""
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _interrogatory_responses(broker, writer)
    text = "Please also prepare responses to the new set of requests for admission."
    out = call(broker, "drafting_job_submit", envelope=_reply(text, ref))
    assert out["accepted"] and out["mode"] == "draft"


def test_a_plain_request_outside_any_delivered_thread_drafts_afresh(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _interrogatory_responses(broker, writer)
    out = call(broker, "drafting_job_submit", envelope=_reply("Prepare responses to the RFAs.", ELSEWHERE))
    assert out["accepted"] and out["mode"] == "draft"


COMMENT = "<follow-up@mail.firm.example>"


def test_a_change_with_a_cue_after_smds_hand_filing_is_smds_never_a_redraft(tmp_path) -> None:
    """The same class in the thread of sets SMD filed by hand. FALSIFIER: the
    route before 2026-12-02 drafts the sets afresh."""
    broker, _db, _queue, _writer = _sets_seat(tmp_path)
    _failed(broker)
    text = "Please revise the definitions. Also, the interrogatory responses run long."
    out = call(broker, "drafting_job_submit", envelope=_sets(COMMENT, text))
    assert out["accepted"] is False and out["code"] == "prior_filed_by_smd"


def test_more_sets_beside_a_change_after_smds_hand_filing_hold_whole(tmp_path) -> None:
    broker, _db, _queue, _writer = _sets_seat(tmp_path)
    failed = _failed(broker)
    text = "Please revise the definitions. Please also prepare sets of discovery to the Hillcrest middle school."
    out = call(broker, "drafting_job_submit", envelope=_sets(COMMENT, text))
    assert out["accepted"] is False and out["code"] == "change_beside_new_ask" and failed in out["reason"]


def test_a_change_with_a_cue_reaches_a_running_draft_as_its_words(tmp_path) -> None:
    """The same reading for an email carried to a running draft
    (``drafting_additions``). FALSIFIER: read ``drafting_new_ask`` alone there
    and the change is refused ``new_ask``, a request of its own."""
    broker, _db, _queue, _writer = _sets_seat(tmp_path)
    broker.drafting.add_wait_seconds = 0.2  # no daemon here: past the checks it is not_confirmed
    _failed(broker)
    running = call(broker, "drafting_job_submit", envelope=_sets(OTHER))["job_id"]
    words = "Please revise the definitions. Also, the interrogatory responses run long."
    got = _add(broker, running, COMMENT, [ASKED, COMMENT], about_filed=True, words=words)
    assert got["result"] == "not_confirmed"  # every check passed; it asked the runner
    more = _add(broker, running, COMMENT, [ASKED, COMMENT], about_filed=True, words=f"Please revise them. {MORE_SETS}")
    assert more["result"] == "new_ask"

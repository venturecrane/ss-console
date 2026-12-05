"""A reply to firm staff never contradicts them and never denies filed work
(relay step 5c, ``shared.filed_claims``, 2026-12-03).

The replay, invented values: an attorney quoted a joint demand SMD had filed by
hand into matters 900417 and 900418. The reply said "the demand job did not
complete and no document was filed" on 900418, and that his quote "did not come
from my reply in this thread". Both sentences are held now; a neutral "not
filed yet" goes only when the broker's record of the matter shows nothing.
"""

from __future__ import annotations

import sys
from typing import Any

import pytest

from shared import filed_claims, reply_could_not, thread_recent
from shared.reply_hold_reasons import REPLY_HOLD_REASONS
from tests.test_relay_steps import SENDER, _Cfg, _held, mod  # noqa: F401 - the fixture

#: The reply that went, in invented words.
THE_REPLY = (
    "Hi Dana,\n\nThe demand job for matter 900418 did not complete and no document was filed on that matter. "
    "The text you quoted did not come from my reply in this thread.\n\nThanks"
)

#: Each contradicts the person or denies our work, and is never sent.
CONTRADICTIONS = [
    THE_REPLY,
    "The demand job did not complete.",
    "The demand job didn’t complete on matter 900418.",
    "That quote did not come from us.",
    "That wording is not from my reply.",
    "You are mistaken about the letter.",
    "That is not what we sent you.",
    "We never sent that letter.",
    "No document was filed on matter 900418.",
    "No demand letter has been filed.",
    "Nothing was filed on matter 900418.",
    "The letter was never filed.",
    "The draft was not filed on that matter.",
    "The demand job failed.",
]

#: Statements that share the words and go.
STATEMENTS = [
    "The joint demand is filed on matters 900417 and 900418, in each matter's dated demand folder.",
    "As you wrote, the letter is in the demand folder on matter 900418.",
    'You wrote "the demand did not come from your office"; the filed copy is on matter 900418.',
    "If the job did not complete, we will file the letter by hand.",
    "Defendant has not produced the MRI films.",
    "The MRI report is not in the file.",
    "Defendant never filed an answer, and no opposition was filed.",
    "The opposition was never filed.",
    reply_could_not.LOOK_INTO,
]

#: A not-filed sentence: allowed only when the filed record backs it.
NEUTRAL = "The demand for matter 900419 is not filed yet; it goes into the dated demand folder when it is."

#: Every way a reply says something is not filed yet.
NEGATIVES = [
    NEUTRAL,
    "We have not filed it yet.",
    "We haven’t filed the revised brief yet.",
    "I have not sent the letter yet.",
    "The revised brief has not been filed yet.",
    "The brief is still being drafted.",
    "We're still working on the responses for matter 900419.",
    "The letter is not yet uploaded.",
    "We are not done with it yet.",
]


@pytest.mark.parametrize("text", CONTRADICTIONS)
def test_a_contradiction_or_a_denial_of_filed_work_is_found(text: str) -> None:
    assert filed_claims.contradiction_in(text)


@pytest.mark.parametrize("text", STATEMENTS)
def test_a_statement_with_the_same_words_is_not(text: str) -> None:
    assert filed_claims.contradiction_in(text) == ""
    assert filed_claims.unproven_negative(text, "", _never) == ""


@pytest.mark.parametrize("text", NEGATIVES)
def test_every_voice_of_not_filed_is_read(text: str) -> None:
    """FALSIFIER (review): "we have not filed it yet" went out unread."""
    assert filed_claims.negatives_in(text, "")


def _never() -> dict[str, Any]:
    raise AssertionError("no read for a reply with no negative")


def _job(document: str, matter: str = "900419") -> dict[str, Any]:
    return {"at": "2026-12-04T16:00:00.000Z", "document": document, "matter": matter, "files": []}


def _answer(
    filed: list | None = None, unfiled: list | None = None, sent: list | None = None
) -> dict:
    return {
        "ok": True,
        "accepted": True,
        "sent": sent or [],
        "filed": filed or [],
        "unfiled": unfiled or [],
    }


def test_a_job_smd_filed_by_hand_backs_no_negative() -> None:
    """FALSIFIER (12-03): the demand's job had stopped and SMD filed it by
    hand; the record lists it filed and nothing in flight, so "not filed"
    is held."""
    assert filed_claims.unproven_negative(NEUTRAL, "", lambda: _answer(filed=[_job("demand")]))


def test_a_job_in_flight_backs_a_true_negative_beside_a_filed_first_version() -> None:
    """FALSIFIER (review): the first version filed in the thread held the
    true "the revision is not filed yet"."""
    first = {**_job("mediation brief", "900417"), "files": ["Brief.docx"]}
    revision = _job("mediation brief", "900417")
    text = "The revised brief is not filed yet."
    assert (
        filed_claims.unproven_negative(text, "", lambda: _answer(filed=[first], unfiled=[revision]))
        == ""
    )
    assert (
        filed_claims.unproven_negative(
            "We have not filed it yet.", "", lambda: _answer(unfiled=[revision])
        )
        == ""
    )


def test_a_named_matter_must_be_the_one_in_flight() -> None:
    running = _job("demand", "900417")
    assert filed_claims.unproven_negative(NEUTRAL, "", lambda: _answer(unfiled=[running]))
    assert (
        filed_claims.unproven_negative(NEUTRAL, "", lambda: _answer(unfiled=[_job("demand")])) == ""
    )


def test_a_thread_with_no_job_backs_no_negative() -> None:
    """An attachment sent, or nothing at all: neither says what is not filed."""
    sent = [{"at": "x", "to": [SENDER], "text": "Filed.", "files": ["Joint Demand.pdf"]}]
    assert filed_claims.unproven_negative(
        "We have not filed it yet.", "", lambda: _answer(sent=sent)
    )
    assert filed_claims.unproven_negative("We have not filed it yet.", "", lambda: _answer())


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": True, "accepted": False},
        {
            **_answer(unfiled=[_job("demand")]),
            "filed_error": "OperationalError",
            "filed": None,
            "unfiled": None,
        },
        {
            "ok": True,
            "accepted": True,
            "sent": [],
            "filed": [],
        },  # an older broker: no unfiled section
    ],
)
def test_could_not_look_never_backs_a_negative(answer: dict) -> None:
    assert filed_claims.unproven_negative(NEUTRAL, "", lambda: answer)

    def down() -> dict:
        raise OSError("down")

    assert filed_claims.unproven_negative(NEUTRAL, "", down)


def test_matters_named_reads_a_list() -> None:
    assert filed_claims.matters_named(["Filed on matters 900417 and 900418."]) == [
        "900417",
        "900418",
    ]


def test_the_status_tools_say_a_failed_state_is_not_a_filing() -> None:
    assert filed_claims.with_state_note({}, [{"state": "delivered"}]) == {}
    out = filed_claims.with_state_note({}, {"state": "failed"})
    assert out["filed_note"] == filed_claims.STATE_IS_NOT_FILING
    assert reply_could_not.LOOK_INTO in filed_claims.STATE_IS_NOT_FILING


# -- the relay step ------------------------------------------------------------------


@pytest.fixture
def relay(mod: Any) -> Any:  # noqa: F811 - the relay-steps fixture
    return mod


class _Origin:
    message_id = "AAMkNEGATION="
    sender_address = SENDER


def _firm() -> Any:
    cfg = _Cfg()
    cfg.vertical = "law-firm"
    return cfg


class _Broker:
    def __init__(self, answer: dict) -> None:
        self.answer = answer
        self.asked: list[str] = []

    def thread_recent(self, graph_id: str) -> dict:
        self.asked.append(graph_id)
        return self.answer


def _step(relay: Any, monkeypatch: pytest.MonkeyPatch, answer: dict) -> _Broker:
    broker = _Broker(answer)
    step = sys.modules[f"{relay.__name__}.negation_check"]
    monkeypatch.setattr(step, "_broker", lambda: broker)
    return broker


def test_the_real_reply_is_held_and_told_to_redraft_from_the_thread(
    relay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker = _step(relay, monkeypatch, _answer())
    assert relay.relay_checks.negation_held(_firm(), _Origin(), None, SENDER, THE_REPLY, "") is True
    assert _held(relay) == ["filed_negation"]
    detail = [c[2] for c in relay.calls if c[0] == "_held"][0]["_detail"]
    assert "did not complete" in detail and reply_could_not.LOOK_INTO in detail
    assert "filed by hand" in detail
    # A contradiction is refused on its words: no read was needed.
    assert broker.asked == []


def test_a_quote_from_the_attorney_is_never_contradicted(
    relay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever the record holds, a reply saying his quote is not ours is held."""
    _step(relay, monkeypatch, _answer(unfiled=[_job("demand")]))
    text = "The text you quoted did not come from my reply in this thread."
    assert relay.relay_checks.negation_held(_firm(), _Origin(), None, SENDER, text, "") is True


def test_todays_normal_status_reply_goes_unchanged(
    relay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker = _step(relay, monkeypatch, _answer())
    text = (
        "Hi Dana,\n\nThe joint demand for matters 900417 and 900418 is filed in each matter's dated demand "
        "folder, ready for attorney review.\n\nThanks"
    )
    assert relay.relay_checks.negation_held(_firm(), _Origin(), None, SENDER, text, "") is False
    assert _held(relay) == [] and broker.asked == []


def test_a_negative_reads_the_record_and_goes_only_while_the_job_is_in_flight(
    relay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker = _step(relay, monkeypatch, _answer(unfiled=[_job("demand")]))
    assert relay.relay_checks.negation_held(_firm(), _Origin(), None, SENDER, NEUTRAL, "") is False
    assert broker.asked == ["AAMkNEGATION="]
    # SMD filed it by hand: the record lists it filed, nothing in flight.
    broker.answer = _answer(filed=[_job("demand")])
    assert relay.relay_checks.negation_held(_firm(), _Origin(), None, SENDER, NEUTRAL, "") is True
    # The review's case: the active voice is read too.
    assert (
        relay.relay_checks.negation_held(
            _firm(), _Origin(), None, SENDER, "We have not filed it yet.", ""
        )
        is True
    )


def test_past_the_cap_the_model_is_told_to_send_the_look_into_line(
    relay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _step(relay, monkeypatch, _answer())
    for _ in range(filed_claims.MAX_REDRAFTS + 1):
        relay.relay_checks.negation_held(_firm(), _Origin(), None, SENDER, THE_REPLY, "")
    last = [c[2] for c in relay.calls if c[0] == "_held"][-1]
    assert last["rule"] == "filed_negation_cap" and last["_detail"] == filed_claims.AT_CAP


@pytest.mark.parametrize("vertical", ["", "real-estate"])
def test_other_seats_bound_replies_and_smd_are_not_checked(
    relay: Any, monkeypatch: pytest.MonkeyPatch, vertical: str
) -> None:
    _step(relay, monkeypatch, _answer())
    cfg = _Cfg()
    cfg.vertical = vertical
    assert relay.relay_checks.negation_held(cfg, _Origin(), None, SENDER, THE_REPLY, "") is False
    assert (
        relay.relay_checks.negation_held(_firm(), _Origin(), object(), SENDER, THE_REPLY, "")
        is False
    )
    assert (
        relay.relay_checks.negation_held(
            _firm(), _Origin(), None, "scott@smd.services", THE_REPLY, ""
        )
        is False
    )


def test_the_hold_reason_rides_the_wire() -> None:
    assert "filed_negation" in REPLY_HOLD_REASONS


def test_the_thread_context_shows_a_hand_filing_as_filed_and_the_job_in_flight() -> None:
    block = thread_recent.render(
        _answer(filed=[_job("demand")], unfiled=[_job("mediation brief", "900417")])
    )
    assert "demand, matter 900419: " + thread_recent.FILED_NO_NAMES in block
    assert thread_recent.NOT_FILED in block and "mediation brief, matter 900417" in block

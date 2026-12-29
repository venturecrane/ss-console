"""The signer's own sentences in any message of theirs in a request's thread kept as preferences, and nobody else's
(result_preferences.py). Every name, address and sentence here is invented."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from workrunner_adapters import firm_rules, result_preferences as rp

SIGNER = "Avery Quill"
ME = "avery@firm.example"
SAYS = "Put the verification on its own page in every response we serve."
SAYS_TOO = "Number the general objections and refer to them by number afterwards!"
KIND = "discovery_response"


def _home(
    tmp_path: Path,
    request: str,
    *,
    who: str = ME,
    signer: str = SIGNER,
    subject: str = "RE: Responses",
    laid: bool = True,
) -> Path:
    home = tmp_path / "row"
    (home / "inputs" / "request").mkdir(parents=True)
    (home / "inputs" / "request" / "request.txt").write_text(
        f"From: {who}\nReceived: 2026-12-01T10:00:00Z\nSubject: {subject}\n\n{request}"
    )
    (home / "requester").write_text(who)
    if not laid:
        return home
    lib = home / "library"
    (lib / f"{KIND}.1" / "examples").mkdir(parents=True)
    (lib / f"{KIND}.1" / "examples" / "choice.json").write_text(json.dumps({"attorney": {"name": signer}}))
    people = [
        {"name": "Avery  Quill", "marks": [["email address", ME]]},
        {"name": "Morgan Vale", "marks": [["email address", "morgan@firm.example"]]},
    ]
    (lib / "attorney-marks.json").write_text(json.dumps(people))
    return home


def _check(home: Path, *quotes: str | list[str], form: str = "revision", kind: str = KIND) -> tuple[list, list]:
    notes = rp.checked(home, {"form": form, "preferences": [{"quote": q, "kind": kind} for q in quotes]})
    return json.loads((home / rp.KEPT).read_text()), notes


def test_the_signers_own_sentence_is_kept(tmp_path: Path) -> None:
    home = _home(tmp_path, f"Hi,\n\nFix the date please. {SAYS}\n\nThanks")
    kept, notes = _check(home, SAYS)
    assert kept == [{"quote": SAYS, "kind": KIND, "about": "wording", "signer": SIGNER}] and notes == []


def test_a_message_after_the_claim_counts_and_two_that_disagree_are_both_kept(tmp_path: Path) -> None:
    home = _home(tmp_path, f"Hi,\n\n{SAYS}")
    (home / "thread").mkdir()
    later = {"messages": [{"sender": f"Avery <{ME}>", "text": f"{SAYS_TOO}\n\nOn Monday someone wrote:\n> old"}]}
    (home / "thread" / "after-claim.json").write_text(json.dumps(later))
    kept, notes = _check(home, SAYS, SAYS_TOO)
    assert [k["quote"] for k in kept] == [SAYS, SAYS_TOO] and notes == []


@pytest.mark.parametrize(
    "request_text",
    [
        "Hi,\n\nFix the date please.",  # not there at all
        f"Fix the date please.\n\nOn Monday, Morgan Vale wrote:\n{SAYS}",  # only in the quoted history
        f"Fix the date please.\n\n> {SAYS}",  # only on a quoted line
        "Put the verifications on its own page in every response we serve.",  # another word
    ],
)
def test_words_they_did_not_write_are_dropped(tmp_path: Path, request_text: str) -> None:
    kept, notes = _check(_home(tmp_path, request_text), SAYS)
    assert kept == [] and [n["what"] for n in notes] == [rp.NOT_THEIR_WORDS]


LISTED = "Hi,\n\nIn responses, never:\n- use Latin\n- bold the headings\n\nThanks"


@pytest.mark.parametrize(
    "quote",
    [
        ["In responses, never:", "bold the headings"],
        ["In responses, never:", "use  Latin", "bold the headings"],
        "In responses, never: use Latin",
    ],
)
def test_the_pieces_of_a_rule_are_kept_in_their_order(tmp_path: Path, quote: str | list[str]) -> None:
    """FALSIFIER: only one text was taken, so a list's item could not be given with the "never" it stands under."""
    kept, notes = _check(_home(tmp_path, LISTED), quote)
    want = [" ".join(q.split()) for q in quote] if isinstance(quote, list) else quote
    assert [k["quote"] for k in kept] == [want] and notes == []
    calls: list = []
    rp.after_delivery(lambda verb, body: calls.append(body) or {"ok": True, "accepted": True}, tmp_path / "row", "o-1")
    assert [body["quote"] for body in calls] == [want]


@pytest.mark.parametrize(
    "quote",
    [
        ["bold the headings", "In responses, never:"],
        ["In responses, never:", "use italics"],
        ["In responses, never:", "old the headings"],
        ["bold the headings", "bold the headings"],
        ["In responses, never:", " "],
        [],
    ],
)
def test_pieces_out_of_order_or_not_theirs_are_dropped(tmp_path: Path, quote: list[str]) -> None:
    kept, notes = _check(_home(tmp_path, LISTED), quote)
    assert kept == [] and [n["what"] for n in notes] == [rp.NOT_THEIR_WORDS]


def test_pieces_of_two_messages_are_not_one_rule(tmp_path: Path) -> None:
    home = _home(tmp_path, "In responses, never:")
    (home / "thread").mkdir()
    later = {"messages": [{"sender": ME, "text": "bold the headings"}]}
    (home / "thread" / "after-claim.json").write_text(json.dumps(later))
    assert _check(home, ["In responses, never:", "bold the headings"])[0] == []


def test_the_runbooks_example_is_kept_as_it_stands(tmp_path: Path) -> None:
    """What finisher.md shows whoever finishes by hand is what the check takes."""
    page = (Path(__file__).resolve().parents[3] / "docs/runbooks/operator/finisher.md").read_text(encoding="utf-8")
    section = page.split("#### Which words a rule needs\n")[1].split("\n#")[0]
    email, result = (
        block.split("\n```")[0] for block in (section.split("```text\n")[1], section.split("```json\n")[1])
    )
    home, asked = _home(tmp_path, email), json.loads(result)
    assert rp.checked(home, asked) == []
    kept = json.loads((home / rp.KEPT).read_text())
    assert [k["quote"] for k in kept] == [p["quote"] for p in asked["preferences"]]


def test_a_later_message_counts_only_for_its_own_words(tmp_path: Path) -> None:
    """A reply after the claim that quotes another's sentence below its own: the quoted one is not theirs."""
    home = _home(tmp_path, "Hi,\n\nFix the date please.")
    (home / "thread").mkdir()
    later = {"messages": [{"sender": ME, "text": f"See below.\n\nOn Monday, Morgan Vale wrote:\n{SAYS}"}]}
    (home / "thread" / "after-claim.json").write_text(json.dumps(later))
    kept, notes = _check(home, SAYS)
    assert kept == [] and [n["what"] for n in notes] == [rp.NOT_THEIR_WORDS]


@pytest.mark.parametrize("rule", ["No em dashes.", "Use Times New Roman.", "1. Please put the date on the right."])
def test_a_short_or_numbered_rule_is_kept(tmp_path: Path, rule: str) -> None:
    """FALSIFIER: under 20 characters, a rule was dropped however plainly it was said."""
    kept, notes = _check(_home(tmp_path, f"Please draft it.\n\n{rule}\n\nThanks"), rule)
    assert [k["quote"] for k in kept] == [rule] and notes == []


FORWARDED = [
    "---------- Forwarded message ---------\nFrom: Morgan Vale <morgan@firm.example>\n\n",
    "Begin forwarded message:\n\n**From:** Morgan Vale\n\n",
    "From: Morgan Vale\nSent: Monday\nTo: Avery Quill\n\n",
]


FORMS = ("new_document", "revision", "answer")


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(
    ("who", "signer"),
    [("assist@firm.example", SIGNER), (ME, "Robin Ledger"), (ME, "Morgan Vale"), ("morgan@firm.example", SIGNER)],
)
def test_only_the_attorney_who_signs_it(tmp_path: Path, who: str, signer: str, form: str) -> None:
    """A paralegal, a staff signer's document, another attorney's document, another attorney asking: whatever the
    result's form."""
    kept, notes = _check(_home(tmp_path, SAYS, who=who, signer=signer), SAYS, form=form)
    assert kept == [] and [n["what"] for n in notes] == [rp.NOT_SIGNER]


@pytest.mark.parametrize("form", FORMS)
def test_the_signers_standing_rule_is_kept_from_any_request(tmp_path: Path, form: str) -> None:
    """A new document, a revision and an answer alike: the signer's own sentence in their own message is kept.

    FALSIFIER: only a revision's were kept, so an attorney's standing rule stated in a new request or a question on a
    matter was dropped, and a later draft of that kind broke it."""
    kept, notes = _check(_home(tmp_path, f"Hi,\n\nPlease draft it. {SAYS}"), SAYS, form=form)
    assert kept == [{"quote": SAYS, "kind": KIND, "about": "wording", "signer": SIGNER}] and notes == []


def test_a_question_with_no_library_laid_keeps_the_attorneys_rule_with_the_seats_name_for_them(tmp_path: Path) -> None:
    """VARIATION: an answer, no document, nothing laid, so neither a signer nor a roster in the row. The quote is kept
    for the seat to name its requester (seat_handover ``attorney_of``), and the seat is sent that roster name as the
    signer, the one preference_record accepts: the roster attorney of the requester's email. Nothing is listed."""
    home = _home(tmp_path, SAYS, laid=False)
    kept, notes = _check(home, SAYS, form="answer")
    assert notes == [] and kept == [{"quote": SAYS, "kind": KIND, "about": "wording", "signer": rp.ASK_SEAT,
                                     "requester": ME}]  # fmt: skip
    calls: list = []
    rp.after_delivery(_seat([{"ok": True, "attorney": SIGNER}, {"ok": True, "accepted": True}], calls), home, "owed-1")
    assert calls == [("attorney_of", {"email": ME}), ("handover_prefer", {"owed_id": "owed-1", "quote": SAYS,
                     "kind": KIND, "signer": SIGNER, "about": "wording"})]  # fmt: skip
    assert rp.listed(tmp_path) == ["PREFERENCESLISTED"]


def test_a_question_whose_row_kept_the_roster_names_the_requester_from_it(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS)
    for choice in (home / "library").glob("*/examples/choice.json"):
        choice.unlink()  # a roster kept, nobody settled on
    kept, notes = _check(home, SAYS, form="answer")
    assert notes == [] and [k["signer"] for k in kept] == ["Avery  Quill"]


def test_a_paralegals_question_with_nothing_laid_is_dropped_and_never_listed(tmp_path: Path) -> None:
    """No alarm for a paralegal's question: by the row's kept roster at the check, by the seat's after delivery."""
    other = _home(tmp_path / "b", SAYS, who="assist@firm.example")
    for choice in (other / "library").glob("*/examples/choice.json"):
        choice.unlink()
    assert [n["what"] for n in _check(other, SAYS, form="answer")[1]] == [rp.NOT_SIGNER]
    assert rp.listed(tmp_path / "b") == ["PREFERENCESLISTED"]
    home = _home(tmp_path, SAYS, who="assist@firm.example", laid=False)
    assert _check(home, SAYS, form="answer") == ([{"quote": SAYS, "kind": KIND, "about": "wording",
                                                   "signer": rp.ASK_SEAT, "requester": "assist@firm.example"}], [])  # fmt: skip
    calls: list = []
    rp.after_delivery(_seat([{"ok": True, "attorney": ""}], calls), home, "owed-1")
    rp.after_delivery(_seat([], calls), home, "owed-1")
    assert [v for v, _ in calls] == ["attorney_of"]  # never asked to keep it, and never asked again
    assert json.loads((home / rp.RECORDED).read_text())[0]["state"] == rp.NOT_THEIRS_STATE
    assert rp.listed(tmp_path) == ["PREFERENCESLISTED"]


def test_a_seat_that_cannot_name_the_requester_is_asked_again_and_listed_after_its_tries(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS, laid=False)
    _check(home, SAYS, form="answer")
    calls: list = []
    for answer in [OSError("unreached"), {"ok": False, "error": "roster_missing"}] * (rp.MAX_TRIES // 2):
        rp.after_delivery(_seat([answer], calls), home, "owed-1")
    assert [v for v, _ in calls] == ["attorney_of"] * rp.MAX_TRIES
    assert [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == [[home.name, rp.SEAT_UNANSWERED]]


def test_the_seats_roster_read_names_an_attorney_by_email_only(tmp_path: Path) -> None:
    from workrunner_adapters import seat_calls, seat_handover
    from workrunner_adapters.tests.test_firm_rules import ROSTER

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[3], log=lambda _line: None)
    bounds: list = []

    def read(_path: str, timeout_s: int = 0, data: bytes | None = json.dumps(ROSTER).encode()) -> bytes | None:
        bounds.append(timeout_s)
        return data

    seat._read_file = read  # type: ignore[method-assign]
    assert seat.op_attorney_of(" PAT@firm.example ") == {"ok": True, "attorney": "Pat Asker"}
    assert seat.op_attorney_of("assist@firm.example") == {"ok": True, "attorney": ""}  # read, and names nobody
    assert set(bounds) == {seat_handover.PREFER_TIMEOUT_S} and "attorney_of" not in seat_calls.READS
    # FALSIFIER: a roster that could not be read was answered "", and a real attorney's rule ended as a paralegal's.
    for data, error in ((None, "roster_missing"), (b"  ", "roster_missing"), (b"\xff\xfe", "roster_unusable"),
                        (b"{not json", "roster_unusable"), (b'{"attorneys": 7}', "roster_unusable")):  # fmt: skip
        seat._read_file = lambda _p, timeout_s=0, d=data: d  # type: ignore[method-assign]
        assert seat.op_attorney_of("pat@firm.example") == {"ok": False, "error": error}, data


def test_a_write_that_fails_leaves_the_old_record_and_no_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / rp.DROPPED
    path.write_text("[]")
    monkeypatch.setattr(rp.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        rp._whole(path, [{"answer": 1, "code": "too_many"}])
    assert path.read_text() == "[]" and not list(tmp_path.glob(".*.tmp"))


def test_a_record_whose_time_cannot_be_read_is_listed_as_of_now(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: listed at epoch 0, the triage read it as two days old and dropped it unseen."""
    home = _home(tmp_path, SAYS)
    _check(home, SAYS, kind="x" * 81)
    real = Path.stat

    def stat(self: Path, *a: object, **k: object):
        if self.name == rp.DROPPED:
            raise PermissionError("denied")
        return real(self, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "stat", stat)
    (line,) = rp.listed(tmp_path)[:-1]
    assert line.split()[3] == rp.UNREADABLE and abs(int(line.split()[1]) - time.time()) < 60


def test_a_rule_for_another_kind_is_kept_without_laying_its_library_and_the_rows_checks_are_untouched(
    tmp_path: Path,
) -> None:
    """VARIATION: discovery responses being drafted, and the attorney also states a rule for demand letters. It is
    kept under the store's kind for demand letters with the row's own signer, and the row's library (its asked.json
    and its signer's choice) is exactly as laid: nothing laid another kind's papers to keep it."""
    from workrunner_adapters import result_format

    home = _home(tmp_path, f"Please draft the responses. {SAYS}\n\n{SAYS_TOO}")
    asked = home / "library" / result_format.ASKED
    asked.write_text(json.dumps([[KIND, ""]]))
    before = {p: p.read_bytes() for p in (home / "library").rglob("*") if p.is_file()}
    notes = rp.checked(home, {"form": "new_document", "preferences": [
        {"quote": SAYS, "kind": KIND}, {"quote": SAYS_TOO, "kind": "demand_letter.pre_suit"}]})  # fmt: skip
    kept = json.loads((home / rp.KEPT).read_text())
    assert notes == [] and [(k["kind"], k["signer"]) for k in kept] == [(KIND, SIGNER), ("demand_letter", SIGNER)]
    assert {p: p.read_bytes() for p in (home / "library").rglob("*") if p.is_file()} == before
    assert not (home / "library" / "demand_letter").exists()


@pytest.mark.parametrize("name", [rp.DROPPED, rp.RECORDED])
def test_a_record_cut_off_is_listed_unreadable_never_clean(tmp_path: Path, name: str) -> None:
    """FALSIFIER: a truncated record read as an empty list, so the listing printed its sentinel and nothing else."""
    home = _home(tmp_path, SAYS)
    (home / name).parent.mkdir(parents=True, exist_ok=True)
    (home / name).write_text('[{"answer": 1, "co')
    assert [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == [[home.name, rp.UNREADABLE]]


def test_one_the_document_deliverables_system_did_not_get_kept_is_listed(tmp_path: Path) -> None:
    """It leaves the same record with a code of its own (eight/finish.py), which the hourly listing prints."""
    home = _home(tmp_path, SAYS)
    (home / rp.DROPPED).write_text(json.dumps([{"answer": 2, "code": rp.NOT_KEPT}]))
    assert [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == [[home.name, "not_kept"]]


def test_a_check_that_breaks_is_listed_beside_what_was_dropped_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path, SAYS)
    _check(home, SAYS, kind="x" * 81)
    monkeypatch.setattr(rp, "_their_texts", lambda *_: (_ for _ in ()).throw(LookupError("broken")))
    rp.checked(home, {"form": "revision", "preferences": [{"quote": SAYS_TOO, "kind": KIND}]})
    assert [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == [[home.name, "not_kept"], [home.name, "not_checked"]]
    assert not list(home.glob(".*.tmp"))


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("top", FORWARDED)
def test_above_a_forwarded_message_counts_and_inside_it_never_does(tmp_path: Path, top: str, form: str) -> None:
    """FALSIFIER: a "Fwd:" subject dropped what the signer wrote above the forwarded message too."""
    home = _home(tmp_path, f"{SAYS}\n\n{top}{SAYS_TOO}", subject="Fwd: Responses")
    kept, notes = _check(home, SAYS, SAYS_TOO, form=form)
    assert [k["quote"] for k in kept] == [SAYS] and [n["what"] for n in notes] == [rp.NOT_THEIR_WORDS]


@pytest.mark.parametrize("top", FORWARDED)
@pytest.mark.parametrize("subject", ["Fwd: Responses", "FW: Responses"])
def test_a_forward_with_no_words_of_their_own_keeps_nothing(tmp_path: Path, top: str, subject: str) -> None:
    kept, notes = _check(_home(tmp_path, f"{top}{SAYS}", subject=subject), SAYS)
    assert kept == [] and [n["what"] for n in notes] == [rp.NOT_THEIR_WORDS]


def test_too_long_is_dropped_and_another_store_kind_is_kept(tmp_path: Path) -> None:
    long = "Use the long form for every caption. " * 9
    more = "Write rule number one the way the firm writes it."
    home = _home(tmp_path, "\n\n".join([long, more]))
    assert [n["what"] for n in _check(home, long.strip(), "")[1]] == [rp.SIZE, rp.NOT_THEIR_WORDS]
    assert _check(home, more, kind="letter") == ([{"quote": more, "kind": "letter", "about": "wording",
                                                   "signer": SIGNER}], [])  # a kind the row never laid: kept  # fmt: skip
    codes = [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]]
    assert codes == [[home.name, "not_kept"]] * 2  # whether the lead put them right or took them out, nobody else says


def test_five_are_kept_and_a_sixth_is_dropped_and_listed(tmp_path: Path) -> None:
    more = [f"Write rule number {n} the way the firm writes it." for n in range(rp.MAX_KEPT + 1)]
    home = _home(tmp_path, "\n\n".join(more), subject="New request")
    kept, notes = _check(home, *more, form="new_document")
    assert len(kept) == rp.MAX_KEPT == 5 and [n["what"] for n in notes] == [rp.TOO_MANY]
    (line, end) = rp.listed(tmp_path)
    assert (
        line.split()[0] == "PREFERENCE" and line.split()[2:] == [home.name, "too_many"] and end == "PREFERENCESLISTED"
    )


def test_a_sentence_dropped_stays_listed_when_it_is_taken_out_of_the_result(tmp_path: Path) -> None:
    """FALSIFIER (2026-12-23): the sentence was dropped, taken out of the result and the result checked again, and the
    record of it was replaced with an empty one, so nobody knew it had not been kept."""
    home = _home(tmp_path, SAYS)
    kept, notes = _check(home, SAYS, "Words they never wrote.", kind="x" * 81, form="new_document")
    assert kept == [] and [n["what"] for n in notes] == [rp.NOT_KIND, rp.NOT_KIND]
    want = [[home.name, "not_kept"], [home.name, "not_kept"]]
    assert [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == want
    record = home / rp.DROPPED
    before = record.stat().st_mtime_ns
    for result in ({"form": "new_document"}, {"form": "new_document", "preferences": []}):
        assert rp.checked(home, result) == [] and [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == want
    assert record.stat().st_mtime_ns == before  # its time is when it was dropped: the triage ages it by that
    assert SAYS not in record.read_text() and "x" * 81 not in record.read_text()  # places, codes and a mark only
    _check(home, SAYS)  # the same sentence, kept now, is no longer one that was not
    assert [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == [[home.name, "not_kept"]]


def test_a_record_of_an_older_release_is_kept_beside_a_new_drop(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS)
    (home / rp.DROPPED).write_text(json.dumps([{"answer": 1, "code": "not_kept"}]))
    _check(home, SAYS, kind="")
    assert len(json.loads((home / rp.DROPPED).read_text())) == 2


def test_a_sentence_for_this_matter_alone_is_not_kept_and_is_listed(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS)
    entry = {"quote": SAYS, "kind": KIND, "one_matter": True}
    notes = rp.checked(home, {"form": "revision", "preferences": [entry]})
    assert [n["what"] for n in notes] == [rp.ONE_MATTER] and json.loads((home / rp.KEPT).read_text()) == []
    assert [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == [[home.name, "not_kept"]]


def test_the_most_kept_matches_the_seats_rules_per_attorney_and_kind() -> None:
    from workspace_broker import preference_record

    assert rp.MAX_KEPT == preference_record.PER_ATTORNEY_KIND


def test_a_dropped_one_never_refuses_and_notes_use_only_check_keys(tmp_path: Path) -> None:
    from workrunner_adapters.result_check import _KEYS

    _, notes = _check(_home(tmp_path, "Hi"), SAYS)
    assert notes and all(set(n) <= set(_KEYS) for n in notes)


class Clock:
    """A clock the test moves: each seat call takes ``step`` seconds."""

    def __init__(self, step: float = 0.0) -> None:
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        return self.now


def _seat(answers: list, calls: list, clock: Clock | None = None):
    def seat(verb: str, body: dict) -> dict:
        calls.append((verb, body))
        if clock is not None:
            clock.now += clock.step
        got = answers.pop(0) if answers else {"ok": True, "accepted": True}
        if isinstance(got, BaseException):
            raise got
        return got

    return seat


def test_after_the_reply_each_kept_one_is_asked_once_with_its_about(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS)
    _check(home, SAYS)
    calls: list = []
    out = rp.after_delivery(_seat([{"ok": True, "accepted": True, "proposal_id": "p1"}], calls), home, "owed-1")
    assert calls == [
        ("handover_prefer", {"owed_id": "owed-1", "quote": SAYS, "kind": KIND, "signer": SIGNER, "about": "wording"})
    ]
    assert out == [
        {
            "kind": KIND,
            "owed_id": "owed-1",
            "ok": True,
            "accepted": True,
            "proposal_id": "p1",
            "state": "kept",
            "tries": 1,
        }
    ]
    assert json.loads((home / rp.RECORDED).read_text()) == out
    rp.after_delivery(_seat([], calls), home, "owed-1")
    assert len(calls) == 1  # kept for good: never asked again


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": False, "error": "usage"},  # a seat still on the release before the verb
        {"ok": False, "error": "no_payload"},
        OSError("unreached"),
        {"ok": True, "accepted": False, "reason": "the installed rules cannot be read now", "technical": True},
    ],
)
def test_one_the_seat_never_answered_is_asked_again_at_the_next_delivery_of_another_row(
    tmp_path: Path, answer: object
) -> None:
    home = _home(tmp_path, SAYS)
    _check(home, SAYS)
    calls: list = []
    rp.after_delivery(_seat([answer], calls), home, "owed-1")
    assert json.loads((home / rp.RECORDED).read_text())[0]["state"] == "retry"
    other = tmp_path / "another-row"
    other.mkdir()
    rp.after_delivery(_seat([{"ok": True, "accepted": True}], calls), other, "owed-2")
    assert [b["owed_id"] for _, b in calls] == ["owed-1", "owed-1"]  # the first row's, asked again with its own id
    assert json.loads((home / rp.RECORDED).read_text())[0] == {
        "kind": KIND, "owed_id": "owed-1", "ok": True, "accepted": True, "state": "kept", "tries": 2
    }  # fmt: skip


def test_the_retries_stop_after_max_tries_and_a_refusal_is_never_asked_again(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS)
    _check(home, SAYS)
    calls: list = []
    for _ in range(rp.MAX_TRIES + 2):
        rp.after_delivery(_seat([{"ok": False, "error": "usage"}], calls), home, "owed-1")
    assert len(calls) == rp.MAX_TRIES
    refused = _home(tmp_path / "b", SAYS)
    _check(refused, SAYS)
    more: list = []
    for _ in range(3):
        rp.after_delivery(
            _seat([{"ok": True, "accepted": False, "reason": "not theirs", "technical": False}], more),
            refused,
            "owed-3",
        )
    assert len(more) == 1 and json.loads((refused / rp.RECORDED).read_text())[0]["state"] == "refused"
    codes = sorted(ln.split()[2:] for ln in rp.listed(tmp_path)[:-1])
    assert codes == [["row", rp.SEAT_UNANSWERED]] and sorted(
        ln.split()[2:] for ln in rp.listed(tmp_path / "b")[:-1]
    ) == [["row", rp.SEAT_REFUSED]]


def test_the_pass_stops_asking_at_its_budget_and_keeps_the_rest_for_later(tmp_path: Path) -> None:
    home = _home(tmp_path, f"{SAYS}\n\n{SAYS_TOO}")
    _check(home, SAYS, SAYS_TOO)
    clock, calls = Clock(step=200.0), []
    rp.after_delivery(_seat([], calls, clock), home, "owed-1", budget_s=150.0, clock=clock)
    assert len(calls) == 1
    assert [r["state"] for r in json.loads((home / rp.RECORDED).read_text())] == ["kept", "retry"]
    rp.after_delivery(_seat([], calls), home, "owed-1", budget_s=0.0, clock=Clock())
    assert len(calls) == 1, "a pass with no time left asks nothing, a retry included"
    rp.after_delivery(_seat([], calls), home, "owed-1")
    assert [b["quote"] for _, b in calls] == [SAYS, SAYS_TOO]


def test_a_seat_that_answers_nothing_usable_never_raises(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS)
    _check(home, SAYS)
    assert rp.after_delivery(lambda *_: None, home, "owed-1")[0]["error"] == "no_answer"  # type: ignore[arg-type,return-value]
    (home / rp.RECORDED).write_text("{not json")
    assert rp.after_delivery(_seat([RuntimeError("odd")], []), home, "owed-1")[0]["error"] == "RuntimeError"
    (home / rp.KEPT).write_text('[{"quote": ["not text"]}]')
    rp.after_delivery(_seat([TypeError("bad")], []), home, "owed-1")  # whatever the file holds: no raise


@pytest.mark.parametrize(
    "entry",
    [
        {"quote": SAYS, "kind": [KIND]},
        {"quote": SAYS, "kind": {"k": KIND}},
        {"quote": [SAYS, 7], "kind": KIND},
        {"quote": SAYS, "kind": KIND, "about": "tone"},
        SAYS,
        7,
    ],
)
def test_a_preference_of_the_wrong_shape_is_a_note_and_never_raises(tmp_path: Path, entry: object) -> None:
    home = _home(tmp_path, SAYS)
    notes = rp.checked(home, {"form": "revision", "preferences": [entry]})
    assert [n["what"] for n in notes] == [rp.NOT_SHAPE]
    assert json.loads((home / rp.KEPT).read_text()) == []


def test_a_check_that_breaks_keeps_none_and_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path, SAYS)
    monkeypatch.setattr(rp, "_their_texts", lambda *_: (_ for _ in ()).throw(LookupError("broken")))
    notes = rp.checked(home, {"form": "revision", "preferences": [{"quote": SAYS, "kind": KIND}]})
    assert [n["what"] for n in notes] == [rp.NOT_CHECKED]
    assert json.loads((home / rp.KEPT).read_text()) == []
    assert rp.checked(home, None) == [] and json.loads((home / rp.KEPT).read_text()) == []  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("slot", "named", "kept_as"),
    [
        ("discovery_response.2", "discovery_responses", "discovery_response"),  # the pack's name for the class
        ("memo", "legal_memo", "memo"),
        ("demand_letter.pre_suit", "demand_letter.pre_suit", "demand_letter"),  # a variant slot: its kind
        ("osc_response", "OSC response", "osc_response"),
    ],
)
def test_a_kind_is_kept_as_the_stores_kind(tmp_path: Path, slot: str, named: str, kept_as: str) -> None:
    home = _home(tmp_path, SAYS)
    (home / "library" / slot / "examples").mkdir(parents=True, exist_ok=True)
    kept, notes = _check(home, SAYS, kind=named)
    assert notes == [] and [k["kind"] for k in kept] == [kept_as]


@pytest.mark.parametrize(
    ("named", "kept_as"),
    [
        ("salvage  claims\nand their amendments", "salvage claims and their amendments"),
        ("Letters to Harbor Authority", "Letters to Harbor Authority"),
        ("medical_chronology", "medical chronology"),
        ("w" * 80, "w" * 80),
    ],
)
def test_words_for_which_documents_go_to_the_seat_as_given(tmp_path: Path, named: str, kept_as: str) -> None:
    """FALSIFIER (2026-12-23): any documents but the store's ten kinds were refused, and the sentence with them."""
    home = _home(tmp_path, SAYS)
    kept, notes = _check(home, SAYS, kind=named)
    assert notes == [] and [k["kind"] for k in kept] == [kept_as]
    calls: list = []
    rp.after_delivery(_seat([], calls), home, "owed-1")
    assert [body["kind"] for _, body in calls] == [kept_as]


@pytest.mark.parametrize("kind", ["", "  ", "_", "w" * 81])
def test_no_words_or_too_many_for_which_documents_are_a_note(tmp_path: Path, kind: str) -> None:
    kept, notes = _check(_home(tmp_path, SAYS), SAYS, kind=kind)
    assert kept == [] and [n["what"] for n in notes] == [rp.NOT_KIND]


def test_every_library_slot_a_row_can_lay_is_kept_as_a_kind_of_the_root_store() -> None:
    from jobs import wording_rules_store
    from workrunner_adapters.seat_job import KIND_OF

    assert {rp.canonical(c) for c in [*KIND_OF, *KIND_OF.values()]} <= set(wording_rules_store.KINDS)


@pytest.mark.parametrize(
    ("name", "kept_as"),
    [("legal_memo", "memo"), ("Discovery Responses", "discovery_response"), ("demand_letter.pre_suit", "demand_letter"),
     ("discovery_response.1", "discovery_response"), ("legal_memo.2.3", "memo")],
)  # fmt: skip
def test_a_kind_is_kept_only_as_the_kind_its_rules_are_read_by(name: str, kept_as: str) -> None:
    """FALSIFIER (rev-4): two maps; a folder's suffixed name was kept under a kind its rules were never read by."""
    assert rp.canonical(name) == kept_as
    assert firm_rules.kind_of("_".join(name.lower().split()))[0] == kept_as


def test_a_layout_sentence_carries_its_about(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS)
    rp.checked(home, {"form": "revision", "preferences": [{"quote": SAYS, "kind": KIND, "about": "layout"}]})
    assert json.loads((home / rp.KEPT).read_text())[0]["about"] == "layout"


def test_the_seats_call_for_a_preference_is_bounded_short_and_carries_its_about(tmp_path: Path) -> None:
    """FALSIFIER: the call ran under the seat's 900 s bound like a filing's."""
    from workrunner_adapters import seat_calls, seat_handover

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[3], log=lambda _line: None)
    bounds: list = []
    placed: list = []

    def root(argv: list, stdin: bytes = b"", timeout_s: int = seat_calls.TIMEOUT_S):
        bounds.append(timeout_s)
        placed.append(stdin)
        import subprocess

        return subprocess.CompletedProcess(argv, 0, stdout=b'@@SEAT@@{"ok": true, "accepted": true}\n')

    seat._root = root  # type: ignore[method-assign]
    seat.broker_env = lambda: "SOCK=/x"  # type: ignore[method-assign]
    owed = "01J" + "0" * 23
    out = seat.op_handover_prefer(owed, SAYS, KIND, SIGNER, about="layout")
    assert out == {"ok": True, "accepted": True}
    assert (
        bounds
        and set(bounds) == {seat_handover.PREFER_TIMEOUT_S}
        and seat_handover.PREFER_TIMEOUT_S < seat_calls.TIMEOUT_S
    )
    assert json.loads(placed[0])["about"] == "layout"


def test_a_new_documents_preference_goes_through_the_real_check_and_reaches_the_seat_after_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real path, no model: a new document's result staged through handover_from_worker and result_check, then
    after_delivery against a fake seat. FALSIFIER: the check kept nothing from a request that was not a revision."""
    from workrunner_adapters import handover_staged
    from workrunner_adapters.tests import test_result_check as rc

    home = rc._home(tmp_path)
    (home / "inputs" / "request").mkdir(parents=True)
    (home / "inputs" / "request" / "request.txt").write_text(
        f"From: {ME}\nReceived: 2026-12-01T10:00:00Z\nSubject: New brief\n\nPlease draft the brief. {SAYS}"
    )
    (home / "requester").write_text(ME)
    lib = home / "library"
    (lib / "mediation_brief.1" / "examples").mkdir(parents=True)
    (lib / "mediation_brief.1" / "examples" / "choice.json").write_text(json.dumps({"attorney": {"name": SIGNER}}))
    (lib / "attorney-marks.json").write_text(json.dumps([{"name": SIGNER, "marks": [["email address", ME]]}]))
    result = rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS,
                     preferences=[{"quote": SAYS, "kind": "mediation_brief"}])  # fmt: skip
    end, _ = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
    assert end == handover_staged.ENDING, rc._check(home)
    assert json.loads((home / rp.KEPT).read_text()) == [
        {"quote": SAYS, "kind": "mediation_brief", "about": "wording", "signer": SIGNER}
    ]
    calls: list = []
    rp.after_delivery(_seat([], calls), home, "owed-1")
    assert calls == [("handover_prefer", {"owed_id": "owed-1", "quote": SAYS, "kind": "mediation_brief",
                                          "signer": SIGNER, "about": "wording"})]  # fmt: skip


def test_a_quote_with_a_broken_character_is_a_drop_and_stops_no_other(tmp_path: Path) -> None:
    home = _home(tmp_path, SAYS)
    kept, notes = _check(home, "bad \ud83d", SAYS)
    assert [k["quote"] for k in kept] == [SAYS] and [n["answer"] for n in notes] == [1]

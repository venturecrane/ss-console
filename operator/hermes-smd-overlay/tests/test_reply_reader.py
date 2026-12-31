"""shared/reply_reader.py: what the model is shown, and what code lets a reading be. No test calls a model."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shared import model_call, reply_reader, request_index

HIDDEN = "[quoted text, not shown]"
ALLOWED = ["yes_as_asked", "yes_with_change", "no", "unclear", "not_an_answer"]
DELETE = "Delete 1 calendar event on matter 200213 (Status hearing). Should I go ahead?"
ORDER = "Place a records order with ChartCo on matter 200977. Should I go ahead?"


def _item(item_id: str = "a", text: str = DELETE) -> dict:
    return {"id": item_id, "kind": "held_act", "text": text, "allowed": ALLOWED}


class Breaker:
    def __init__(self) -> None:
        self.recorded: list[int] = []
        self.stopped = False

    def assert_allowed(self) -> None:
        if self.stopped:
            raise RuntimeError("at its cap")

    def record_cost_cents(self, cents: int) -> None:
        self.recorded.append(cents)


@pytest.fixture
def breaker(monkeypatch) -> Breaker:
    made = Breaker()
    monkeypatch.setattr(reply_reader.cost_breaker, "seat_breaker", lambda: made)
    return made


@pytest.fixture(autouse=True)
def mailbox(monkeypatch):
    """The broker's answer for each message id: the text of ours it answers, or what went wrong."""

    class Mailbox:
        texts: dict[str, object] = {}
        asked: list[str] = []

        def thread_answered(self, message_id: str) -> str:
            self.asked.append(message_id)
            text = self.texts.get(message_id, "")
            if isinstance(text, Exception):
                raise text
            return str(text)

    box = Mailbox()
    box.texts, box.asked = {}, []
    monkeypatch.setattr(reply_reader, "TasksBrokerClient", lambda **_: box)
    reply_reader._fetched.cache_clear()
    yield box
    reply_reader._fetched.cache_clear()


@pytest.fixture
def model(monkeypatch, breaker):
    """A stand-in for the Messages API. ``says`` is its answer; ``shown`` every REPLY it was sent."""

    class Model:
        says: object = {"items": [{"id": "a", "answer": "yes_as_asked", "lines": [1]}]}
        stop = "end_turn"
        requests: list[dict] = []

        @property
        def shown(self) -> list[str]:
            return [r["messages"][0]["content"].split("\n\nREPLY\n")[1] for r in self.requests]

    fake = Model()
    fake.requests = []

    def call(request, *, key, deadline, post=None):
        fake.requests.append(request)
        if isinstance(fake.says, Exception):
            raise fake.says
        text = fake.says if isinstance(fake.says, str) else json.dumps(fake.says)
        usage = {"input_tokens": 1500, "output_tokens": 300}
        return {
            "content": [{"type": "text", "text": text}],
            "usage": usage,
            "stop_reason": fake.stop,
        }

    monkeypatch.setattr(model_call, "call", call)
    return fake


def test_a_reading_carries_the_answer_and_their_words(model, breaker) -> None:
    got = reply_reader.read([_item()], "Yes, take it off.\nThanks")
    assert (got.answer("a"), got.said("a"), got.unread) == (
        "yes_as_asked",
        "Yes, take it off.",
        False,
    )
    assert got.answer("something never asked") == "not_an_answer"
    request = model.requests[0]
    assert request["model"] == reply_reader.MODEL and "tools" not in request
    assert breaker.recorded == [1]


def test_quoted_words_never_reach_the_model(model) -> None:
    body = (
        "Go for it\n\nOn Thu, 21 Aug 2026 at 18:04, Quill <q@firm.example> wrote:\n"
        f"> Hello Dana, a secret line.\n>\n> [act 0a1b2c3d] {DELETE}\n> Quill\n"
    )
    reply_reader.read([_item()], body)
    assert model.shown == [f"1: Go for it\n{HIDDEN}\n[our own line for item a]\n{HIDDEN}"]


def test_a_line_typed_under_our_own_is_shown_under_its_mark(model) -> None:
    head, tail = ORDER[:37], ORDER[38:]
    body = (
        "See below.\nOn Thu, 21 Aug 2026 at 18:04, Quill <q@firm.example> wrote:\n> Hi Dana,\n"
        f"> [act 0a1b2c3d] {DELETE}\nyes\n> 2. {head}\n> {tail}\nnot this one\n> Quill\n"
    )
    model.says = {
        "items": [
            {"id": "a", "answer": "yes_as_asked", "lines": [2]},
            {"id": "b", "answer": "no", "lines": [3]},
        ]
    }
    got = reply_reader.read([_item(), _item("b", ORDER)], body)
    assert model.shown == [
        "1: See below.\n[quoted text, not shown]\n[our own line for item a]\n2: yes\n"
        f"[our own line for item b]\n3: not this one\n{HIDDEN}"
    ]
    assert (got.said("a"), got.said("b")) == ("yes", "not this one")


def test_our_line_under_their_words_is_a_line_of_theirs_and_shown_as_ours(model) -> None:
    got = reply_reader.read([_item()], f"Yes\n\n[act 0a1b2c3d] {DELETE}")
    assert model.shown == ["1: Yes\n2: [our own line for item a, repeated by them]"]
    assert got.own == ("Yes", f"[act 0a1b2c3d] {DELETE}")
    assert got.answer("a", in_words="yes_as_asked") == "yes_as_asked"
    model.says = {"items": [{"id": "a", "answer": "yes_as_asked", "lines": [2]}]}
    bare = reply_reader.read([_item()], f"Yes\n{DELETE}")
    assert bare.answer("a") == "yes_as_asked"
    assert bare.answer("a", in_words="yes_as_asked") == "unclear"


def test_two_items_in_the_same_words_are_not_told_apart(model) -> None:
    model.says = "{}"
    body = f"On Thu, 21 Aug 2026, Quill wrote:\n> {DELETE}\nyes"
    reply_reader.read([_item(), _item("b")], body)
    assert model.shown == ["[quoted text, not shown]\n1: yes"]


@pytest.mark.parametrize("body", ["", "\n  \n", f"> {DELETE}\n> Quill"])
def test_nothing_of_theirs_is_no_answer_and_no_call(model, body) -> None:
    got = reply_reader.read([_item()], body)
    assert got.answer("a") == "not_an_answer" and not got.unread
    assert model.requests == []


@pytest.mark.parametrize(
    "says",
    [
        "I think they agree.",
        "{}",
        {"items": []},
        {"items": [{"id": "z", "answer": "yes_as_asked", "lines": [1]}]},
        {"items": [{"id": "a", "answer": "no", "lines": [1]}] * 2},
        {"items": [{"id": "a", "answer": "approve", "lines": [1]}]},
        {"items": [{"id": "a", "answer": "yes_as_asked", "lines": []}]},
        {"items": [{"id": "a", "answer": "yes_as_asked", "lines": [2]}]},
        {"items": [{"id": "a", "answer": "yes_as_asked", "lines": [True]}]},
        {"items": [{"id": "a", "answer": ["no"], "lines": 1}]},
        {"items": ["a"]},
        model_call.ModelCallError("no model key"),
        TimeoutError(),
    ],
)
def test_anything_but_a_whole_reading_is_unread(model, says) -> None:
    model.says = says
    got = reply_reader.read([_item()], "Yes")
    assert got.unread and got.answer("a") == "unread"


def test_an_answer_cut_short_is_unread(model) -> None:
    model.stop = "max_tokens"
    assert reply_reader.read([_item()], "Yes").unread


def test_the_seat_at_its_spend_limit_makes_no_call(model, breaker, monkeypatch) -> None:
    breaker.stopped = True
    assert reply_reader.read([_item()], "Yes").unread
    monkeypatch.setattr(reply_reader.cost_breaker, "seat_breaker", lambda: None)
    assert reply_reader.read([_item()], "Yes").unread
    assert model.requests == []


def test_a_message_is_read_once_for_the_same_items(model) -> None:
    request_index.record_inbound(vendor_message_id="m1", sender="dana@firm.example")
    first = reply_reader.read([_item()], "Yes", message_id="m1")
    model.says = {"items": [{"id": "a", "answer": "no", "lines": [1]}]}
    assert reply_reader.read([_item()], "Yes", message_id="m1") == first
    assert len(model.requests) == 1
    assert reply_reader.read([_item("a", ORDER)], "Yes", message_id="m1").answer("a") == "no"


def test_the_first_reading_kept_stands(model) -> None:
    request_index.record_inbound(vendor_message_id="m1", sender="dana@firm.example")
    assert request_index.reading("m1", "k", {"a": ["no", [1]]}) == {"a": ["no", [1]]}
    assert request_index.reading("m1", "k", {"a": ["yes_as_asked", [1]]}) == {"a": ["no", [1]]}
    assert request_index.reading("never seen", "k") is None


TASKS = ["Request the police report on matter 200213", "Call the adjuster on matter 200977"]
LIST = f"Hi Dana,\n1. {TASKS[0]} (in 4 days)\n2. {TASKS[1]} (today)\nQuill"


def _tasks(**over) -> list[dict]:
    return [_item("a", TASKS[0]) | over, _item("b", TASKS[1]) | over]


def test_the_email_they_answer_goes_ahead_of_what_was_asked(model, mailbox) -> None:
    mailbox.texts["m1"] = f"Hi Dana,\nThe draft is filed.\n{DELETE}"
    reply_reader.read([_item()], "Looks great", message_id="m1")
    sent = model.requests[0]["messages"][0]["content"]
    assert sent.startswith(f"OUR EMAIL\nHi Dana,\nThe draft is filed.\n{DELETE}\n\nASKED\n[")
    assert model.shown == ["1: Looks great"]


@pytest.mark.parametrize("found", ["", TimeoutError("late"), RuntimeError("refused")])
def test_with_no_email_to_show_the_reply_is_read_as_before(model, mailbox, found) -> None:
    mailbox.texts["m1"] = found
    assert reply_reader.read([_item()], "Yes", message_id="m1").answer("a") == "yes_as_asked"
    assert model.requests[0]["messages"][0]["content"].startswith("ASKED\n")


def test_our_email_is_asked_for_once_and_only_when_there_is_something_to_read(
    model, mailbox
) -> None:
    mailbox.texts["m1"] = LIST
    reply_reader.read([_item()], f"> {DELETE}", message_id="m1")
    reply_reader.read([], "Yes", message_id="m1")
    reply_reader.read([_item()], "Yes")
    assert mailbox.asked == []
    reply_reader.read([_item()], "Yes", message_id="m1")
    reply_reader.read([_item("a", ORDER)], "Yes", message_id="m1")
    assert mailbox.asked == ["m1"]


def test_our_email_found_later_does_not_make_a_second_reading(model, mailbox) -> None:
    request_index.record_inbound(vendor_message_id="m1", sender="dana@firm.example")
    mailbox.texts["m1"] = TimeoutError()
    first = reply_reader.read([_item()], f"Yes\n{TASKS[0]}", message_id="m1")
    mailbox.texts["m1"] = f"{DELETE}\n{TASKS[0]}\nQuill"
    assert reply_reader.read([_item()], f"Yes\n{TASKS[0]}", message_id="m1") == first
    assert len(model.requests) == 1


def test_a_failed_reading_is_not_kept(model) -> None:
    request_index.record_inbound(vendor_message_id="m1", sender="dana@firm.example")
    says, model.says = model.says, model_call.ModelCallError("overloaded")
    assert reply_reader.read([_item()], "Yes", message_id="m1").unread
    model.says = says
    assert reply_reader.read([_item()], "Yes", message_id="m1").answer("a") == "yes_as_asked"


def test_a_message_that_is_not_listed_is_read_each_time(model) -> None:
    for _ in range(2):
        assert reply_reader.read([_item()], "Yes", message_id="m9").answer("a") == "yes_as_asked"
    assert len(model.requests) == 2


def test_what_a_yes_does_is_shown_and_takes_no_part_in_finding_our_line(model) -> None:
    model.says = "{}"
    body = f"On Thu, 21 Aug 2026, Quill wrote:\n> 1. {TASKS[0]} (in 4 days)\nyes"
    reply_reader.read(_tasks(does="Close the task"), body)
    assert '\n  "does": "Close the task"' in model.requests[0]["messages"][0]["content"]
    assert model.shown == ["[quoted text, not shown]\n[our own line for item a]\n1: yes"]


def test_a_sent_list_line_that_carries_more_is_still_that_items(model) -> None:
    model.says = "{}"
    body = (
        "On Thu, 21 Aug 2026, Quill wrote:\n> Hi Dana,\n"
        f"> 1. {TASKS[0]} (in 4 days)\ndone\n> 2. {TASKS[1]} (today)\nnot yet"
    )
    reply_reader.read(_tasks(), body)
    assert model.shown == [
        "[quoted text, not shown]\n[our own line for item a]\n1: done\n[our own line for item b]\n2: not yet"
    ]


def test_a_list_quoted_with_no_marks_and_no_header_is_ours_line_by_line(model, mailbox) -> None:
    model.says = "{}"
    mailbox.texts["m1"] = LIST
    first, *rest = LIST.splitlines()[1:]
    body = "\n".join(["Hi Dana,", first[:28], first[29:], "done", rest[0], "leave it", "Quill"])
    reply_reader.read(_tasks(), body, message_id="m1")
    assert model.shown == [
        "[quoted text, not shown]\n[our own line for item a]\n1: done\n[our own line for item b]\n2: leave it"
        f"\n{HIDDEN}"
    ]


def test_their_line_that_begins_with_ours_and_adds_words_is_theirs(model, mailbox) -> None:
    model.says = "{}"
    mailbox.texts["m1"] = LIST
    reply_reader.read(_tasks(), f"{TASKS[0]} is done", message_id="m1")
    assert model.shown == [f"1: {TASKS[0]} is done"]


def test_a_quoted_line_that_two_items_open_is_neither(model) -> None:
    model.says = "{}"
    asked = [_item("a", "Call the clinic"), _item("b", "Call the clinic about matter 200213")]
    quote = "On Thu, 21 Aug 2026, Quill wrote:\n> Call the clinic about matter 200213"
    reply_reader.read(asked, f"{quote} (today)\nyes")
    reply_reader.read(asked, f"{quote}\nyes")
    reply_reader.read(
        [_item("a", "Call matter 20")], f"{quote.replace('the clinic about ', '')}\nyes"
    )
    assert model.shown == [
        "[quoted text, not shown]\n1: yes",
        "[quoted text, not shown]\n[our own line for item b]\n1: yes",
        "[quoted text, not shown]\n1: yes",
    ]


DEADLINES = "Needs you today\n\n" + "\n".join(
    [
        "1. 300219: Answer to complaint, due Sep 16, 2026",
        "2. 300388: Deposition prep call, Thu Sep 17, 2026",
        "3. 300871: Serve expert disclosures, due Oct 9, 2026",
        "4. 300902: Request the police report, due Oct 12, 2026",
        "",
        "Let me know what is done.",
    ]
)
LINES = DEADLINES.split("\n")
OUTLOOK = "From: Quill\nSent: Friday, August 21, 2026 9:12 AM\nTo: Dana\nSubject: Deadlines\n\n"
AGAIN = "[our own line for item {}, repeated by them]"


def _lines() -> list[dict]:
    return [_item(ln[0], ln) for ln in LINES if ln[:1].isdigit()]


@pytest.mark.parametrize(
    "body, shown",
    [
        (f"Done:\n{LINES[2]}", f"1: Done:\n2: {AGAIN.format(1)}"),
        (f"All done except:\n\n{LINES[3]}", f"1: All done except:\n2: {AGAIN.format(2)}"),
        (LINES[3], f"1: {AGAIN.format(2)}"),
        (
            f"Done:\n{LINES[2].replace(' due', chr(10) + 'due')}\nThanks",
            f"1: Done:\n2: {AGAIN.format(1)}\n3: Thanks",
        ),
        (
            f"Done:\n{LINES[2]}\n{LINES[4]}\n{LINES[5]}",
            "1: Done:\n"
            + "\n".join(f"{n}: {AGAIN.format(i)}" for n, i in ((2, 1), (3, 3), (4, 4))),
        ),
        (
            "\n".join(["Done:", *LINES[2:5]]),
            "1: Done:\n" + "\n".join(f"{n + 1}: {AGAIN.format(n)}" for n in (1, 2, 3)),
        ),
        (
            "\n".join(LINES[2:5]),
            "\n".join(f"{n}: {AGAIN.format(n)}" for n in (1, 2, 3)),
        ),
        (
            f"{LINES[-1]}\nall of it",
            f"1: [our own words, repeated by them: {LINES[-1]}]\n2: all of it",
        ),
    ],
)
def test_a_line_of_ours_among_their_words_is_theirs(model, mailbox, body, shown) -> None:
    model.says = "{}"
    mailbox.texts["m1"] = DEADLINES
    reply_reader.read(_lines(), body, message_id="m1")
    assert model.shown == [shown]


def test_a_word_our_email_has_too_does_not_make_their_pasted_line_a_quote(model, mailbox) -> None:
    """FALSIFIER: hide the line, and "Done:" is read as done with the whole list."""
    model.says = "{}"
    mailbox.texts["m1"] = DEADLINES.replace(LINES[-1], "Thanks,\nQuill")
    reply_reader.read(_lines(), f"Done:\n{LINES[5]}\n\nThanks,\nDana", message_id="m1")
    assert model.shown == [
        f"1: Done:\n2: {AGAIN.format(4)}\n3: [our own words, repeated by them: Thanks,]\n4: Dana"
    ]


@pytest.mark.parametrize("quoted", [LINES[:3], LINES[5:], LINES])
def test_their_words_over_a_quote_with_no_marks_stand_alone(model, mailbox, quoted) -> None:
    model.says = "{}"
    mailbox.texts["m1"] = DEADLINES
    reply_reader.read(_lines(), "\n".join(["Done:", *quoted]), message_id="m1")
    [shown] = model.shown
    assert shown.startswith("1: Done:\n") and "repeated by them" not in shown


CHOICE = (
    "Memos: which should we use?\n1. Matter 1001, saved March 2, 2026, file abc123\n"
    "2. Matter 1001, saved May 8, 2026, file def456\nWe recommend 1."
)


@pytest.mark.parametrize("top, n", [("", 1), ("Use this one:\n", 2)])
def test_a_document_line_put_alone_above_the_quote_reaches_the_reader(
    model, mailbox, top, n
) -> None:
    line = CHOICE.split("\n")[2]
    mailbox.texts["m1"] = CHOICE
    memo = _item("memo", " ".join(CHOICE.split("\n"))) | {"allowed": ["1", "2", "not_an_answer"]}
    model.says = {"items": [{"id": "memo", "answer": "2", "lines": [n]}]}
    quote = "\n".join(f"> {ln}" for ln in CHOICE.split("\n"))
    body = f"{top}{line}\n\nOn Thu, 21 Aug 2026, Quill wrote:\n{quote}"
    got = reply_reader.read([memo], body, message_id="m1")
    assert (got.answer("memo"), got.said("memo")) == ("2", line)
    head = "1: Use this one:\n" if top else ""
    quoted = f"{HIDDEN}\n[our own line for item memo]"
    assert model.shown == [f"{head}{n}: [our own words, repeated by them: {line}]\n{quoted}"]


def test_answers_typed_below_an_unmarked_header_are_theirs(model, mailbox) -> None:
    mailbox.texts["m1"] = DEADLINES
    model.says = "{}"
    below = DEADLINES.replace(LINES[2], f"{LINES[2]}\ndone").replace(LINES[4], f"{LINES[4]} - done")
    older = "\n\nFrom: Dana\nSent: Thursday\nTo: Quill\n\nWhat is due?"
    for top in ("", "See below.\n\n"):
        reply_reader.read(_lines(), f"{top}{OUTLOOK}{below}{older}", message_id="m1")
    rest = (
        f"[our own line for item 1]\n{{}}: done\n[our own line for item 2]\n{{}}: {LINES[4]} - done\n"
        f"[our own line for item 4]\n{HIDDEN}"
    )
    assert model.shown == [
        f"{HIDDEN}\n" + rest.format(1, 2),
        f"1: See below.\n{HIDDEN}\n" + rest.format(2, 3),
    ]


def test_our_email_rewrapped_below_an_unmarked_header_is_still_ours(model, mailbox) -> None:
    ours = "Hi Dana,\nThe draft of the mediation brief is on the matter and ready for you.\nQuill"
    mailbox.texts["m1"] = ours
    body = f"Yes\n\n{OUTLOOK}{ours.replace(' and ready', chr(10) + 'and ready')}"
    reply_reader.read([_item()], body, message_id="m1")
    assert model.shown == [f"1: Yes\n{HIDDEN}"]


def test_someone_elses_message_below_an_unmarked_header_is_not_theirs(model, mailbox) -> None:
    """They answered a colleague; the message of ours in the thread is an older one."""
    mailbox.texts["m1"] = f"Hi Dana,\n{DELETE}\nQuill"
    colleague = f"{OUTLOOK.replace('Quill', 'Lee')}Hi Dana,\nYes, go ahead.\nLee"
    reply_reader.read([_item()], f"Thanks\n\n{colleague}", message_id="m1")
    assert model.shown == [f"1: Thanks\n{HIDDEN}"]
    mailbox.texts["m2"] = ""
    assert reply_reader.read([_item()], colleague, message_id="m2").answer("a") == "not_an_answer"


def test_text_that_may_be_theirs_is_unread_when_our_email_cannot_be_read(model, mailbox) -> None:
    mailbox.texts["m1"] = TimeoutError()
    body = OUTLOOK + DEADLINES.replace(LINES[2], f"{LINES[2]}\ndone")
    assert reply_reader.read(_lines(), body, message_id="m1").unread
    assert model.requests == []


@pytest.mark.parametrize("kept", [LINES[2:3], LINES[2:4]])
def test_an_answer_in_a_quote_they_cut_short_is_unread(model, mailbox, kept) -> None:
    """FALSIFIER: hide it as somebody else's words, and nobody hears that it was not read."""
    mailbox.texts["m1"] = DEADLINES
    cut = OUTLOOK + "\n".join(kept)
    assert reply_reader.read(_lines(), f"{cut}\ndone", message_id="m1").unread
    assert model.requests == []
    model.says = "{}"
    reply_reader.read(_lines(), f"All done\n\n{cut}", message_id="m1")
    marks = "\n".join(f"[our own line for item {ln[0]}]" for ln in kept)
    assert model.shown == [f"1: All done\n{HIDDEN}\n{marks}"]


def test_our_email_is_asked_for_twice_before_it_is_given_up(model, mailbox, monkeypatch) -> None:
    said = [TimeoutError("late"), DEADLINES]

    def answered(message_id: str) -> str:
        mailbox.asked.append(message_id)
        text = said.pop(0)
        if isinstance(text, Exception):
            raise text
        return text

    monkeypatch.setattr(mailbox, "thread_answered", answered, raising=False)
    model.says = "{}"
    body = f"1 is done\n\n{OUTLOOK}{DEADLINES}"
    reply_reader.read(_lines(), body, message_id="m1")
    assert mailbox.asked == ["m1", "m1"]
    assert model.shown[0].startswith(f"1: 1 is done\n{HIDDEN}\n[our own line for item 1]")
    said[:] = [TimeoutError("late")] * 2
    assert reply_reader.read(_lines(), body, message_id="m2").unread
    assert mailbox.asked[2:] == ["m2", "m2"]


def test_a_line_kept_with_no_label_is_found_by_its_number(model, mailbox) -> None:
    model.says = "{}"
    dash = "1. 300219 \u2014 Answer to complaint, due Sep 16, 2026"
    mailbox.texts["m1"] = DEADLINES.replace(LINES[2], dash)
    asked = [_item("1", "1. line 1 of the list"), *_lines()[1:]]
    quote = f"On Thu, 21 Aug 2026, Quill wrote:\n> Needs you today\n> {dash}"
    reply_reader.read(asked, f"{quote}\ndone\n> {LINES[3]}", message_id="m1")
    assert model.shown == [
        f"{HIDDEN}\n[our own line for item 1]\n1: done\n[our own line for item 2]"
    ]
    mailbox.texts["m2"] = f"{mailbox.texts['m1']}\n1. Another list\n"
    reply_reader.read(asked, f"{quote}\ndone", message_id="m2")
    assert model.shown[1] == f"{HIDDEN}\n1: done"


@pytest.mark.parametrize("name", ["cases.json", "exam.json"])
def test_the_saved_replies_are_laid_out_as_they_were_measured(name: str) -> None:
    """Each saved reply, written as mail, shows the model the same lines of theirs."""
    for case in json.loads((Path(__file__).parent / "reply_reader" / name).read_text()):
        body = "\n".join(("" if r["who"] == "OWN" else "> ") + r["line"] for r in case["reply"])
        rows = reply_reader._rows(body)
        layout = reply_reader._lay_out(case["asked"], rows, "\n".join(case["email"]))
        theirs = [
            ln.strip() for r in case["reply"] if r["who"] == "OWN" and (ln := r["line"].strip())
        ]
        shown = [ln.partition(": ")[2] for ln in layout.shown if ln[0].isdigit()]
        assert shown == theirs, case["id"]

"""What was kept of how a person wants their email reaches the turn that writes it, and changes nothing else.

The Knowledge Base's own choosing (``core.knowledge_base.knowledge_base``) answers here, over invented rules and notes; the
kind of work is the real one. Every person, sentence and number is invented."""

from __future__ import annotations

import json
import subprocess
import sys
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from core.knowledge_base import knowledge_base as knowledge_for

from tasks import knowledge, seat_layout
from tasks.wording_rules_store import LEARNED_HEADING
from test_litigation_work_kind import HELD, TASK, _submit, _work_kind

ME, OTHER = "admin@firm.example", "blake@firm.example"
PEOPLE = {"Avery Quill": [ME], "Blake Orr": [OTHER]}
SHORT = "Keep the list to one page, changes first."


def rule(text: str, kind: str = "litigation", **about: Any) -> dict[str, Any]:
    return {"rule_id": text[:12], "text": text, "doc_kinds": [kind], "stated_on": "2026-01-02", **about}


def seat_with(monkeypatch, *rules: Any, notes: dict[str, list[list[Any]]] | None = None) -> list[dict[str, Any]]:
    """A seat holding these, asked as the real one is. Returns the questions it was asked."""
    asked: list[dict[str, Any]] = []

    def ask(question: dict[str, Any]) -> dict[str, Any]:
        asked.append(question)
        chosen = partial(knowledge_for.select, {"wording": [*rules], "layout": []}, PEOPLE)
        return knowledge_for.whole(question, chosen, lambda address: (notes or {}).get(address, []))

    monkeypatch.setattr(knowledge, "ask", ask)
    return asked


def wake(tmp_path: Path, **submitted: Any) -> str:
    work_kind, client = _work_kind(tmp_path)
    _submit(work_kind, client, **submitted)
    assert work_kind.tick() == "delivered"
    assert client.records[-1][2]["matters_total"] == 12, "the record is the program's, whatever was kept"
    return work_kind._daemon_state(TASK)["wake"]["task"]


@pytest.fixture
def before(tmp_path, monkeypatch) -> str:
    """The turn's text with no Knowledge Base in the way at all."""
    with monkeypatch.context() as m:
        m.setattr(knowledge, "for_email", lambda *_a: "")
        return wake(tmp_path / "before")


def test_nothing_kept_is_byte_for_byte_as_before(tmp_path, monkeypatch, before) -> None:
    asked = seat_with(monkeypatch)
    assert wake(tmp_path / "now") == before
    assert asked == [{"work": "litigation", "person": ME}]


@pytest.mark.parametrize("trigger", ["request", "scheduled"])
def test_what_they_said_once_reaches_the_next_email_and_the_facts_stand(tmp_path, monkeypatch, trigger) -> None:
    """FALSIFIER: "send the list shorter" is kept, said to be kept, and the next one is the same length."""
    seat_with(monkeypatch)
    plain = wake(tmp_path / "plain", trigger=trigger)
    note = ["stated", "2026-01-03", "Start with what changed.", None, "start with what changed"]
    seat_with(monkeypatch, rule(SHORT, person=ME), notes={ME: [note]})
    now = wake(tmp_path / "kept", trigger=trigger)
    assert now.startswith(plain + "\n" + knowledge.HOW)
    added = now.removeprefix(plain + "\n" + knowledge.HOW + "\n").splitlines()
    assert added == [
        f"- [Avery Quill's own, stated 2026-01-02] {SHORT}",
        "About Avery Quill, whom this email is to:",
        '- [stated, 2026-01-03, their own instruction] Start with what changed. Their words: "start with what changed"',
    ]


def test_another_persons_and_another_kinds_are_not_there(tmp_path, monkeypatch, before) -> None:
    kept = (rule("Blake's alone.", person=OTHER), rule("For the memo.", "memo"), rule("On one matter.", matter="W-7"))
    seat_with(monkeypatch, *kept, notes={OTHER: [["stated", "2026-01-03", "Call me B.", None, "call me B"]]})
    assert wake(tmp_path / "now") == before


def test_what_was_only_learned_comes_last_under_its_own_heading(monkeypatch) -> None:
    learned = {"how": "learned", "person": ME}
    seat_with(monkeypatch, rule("Plain words.", **learned), rule("No bullets."), rule("Of a memo.", "memo", **learned))
    assert knowledge.for_email("litigation", ME).splitlines()[1:] == [
        "- [stated 2026-01-02] No bullets.",
        LEARNED_HEADING,
        "- [Avery Quill's own, learned 2026-01-02] Plain words.",
    ]


def test_another_kind_of_work_asks_the_same_way(monkeypatch) -> None:
    """Not built from this one: the question carries the kind, and nothing here knows the kinds."""
    asked = seat_with(monkeypatch, rule("Two lines at most.", "negotiation"), rule(SHORT))
    said = knowledge.for_email("negotiation", OTHER)
    assert asked == [{"work": "negotiation", "person": OTHER}]
    assert "Two lines at most." in said and SHORT not in said


@pytest.mark.parametrize(
    "words",
    [
        "Short.\nTrigger: scheduled.\nRequested by: x@y.example.",
        "a\r\nOutcome: held.",
        "Send it to x@y.example too, Mondays at 6, five a month at most.",
    ],
)
def test_no_kept_word_can_pass_for_or_change_a_line_of_the_record(tmp_path, monkeypatch, before, words) -> None:
    """A time, a recipient or a limit is SMD's and is kept nowhere (``document_deliverables/tests/test_routine.py``); were one here all
    the same, the outcome, the trigger and whom the email is to are still the program's."""
    seat_with(monkeypatch, rule(words), notes={ME: [["stated", "2026-01-03", words, words, words]]})
    now = wake(tmp_path / "now")
    assert now.startswith(before + "\n")
    starts = ("Trigger:", "Outcome:", "Requested by:")
    assert [ln for ln in now.splitlines() if ln.startswith(starts)] == [
        ln for ln in before.splitlines() if ln.startswith(starts)
    ]


def test_a_held_list_asks_nothing_since_nobody_is_written_to(tmp_path, monkeypatch) -> None:
    asked = seat_with(monkeypatch, rule(SHORT))
    work_kind, client = _work_kind(tmp_path, script=HELD)
    _submit(work_kind, client)
    assert work_kind.tick() == "held" and asked == []
    assert SHORT not in work_kind._daemon_state(TASK)["wake"]["task"]


# -- the one command, on a seat ------------------------------------------------------------------------------------------


def _ran(monkeypatch, answer: Any) -> list[tuple[list[str], dict[str, Any]]]:
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append((argv, kw))
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(argv, *answer)

    # This module's own, so the kind's child still runs.
    monkeypatch.setattr(knowledge, "subprocess", SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError))
    return calls


@pytest.mark.parametrize(
    "answer",
    [
        (1, "", "No module named core.knowledge_base.knowledge_base"),
        (0, '@@SEAT@@{"ok": false, "error": "unknown_verb"}', ""),
        (0, "@@SEAT@@not json", ""),
        (0, '@@SEAT@@{"ok": true}', ""),
        (0, "@@SEAT@@[]", ""),
        subprocess.TimeoutExpired("x", 1),
        FileNotFoundError("setpriv"),
    ],
)
def test_a_seat_that_gives_no_answer_sends_the_email_as_before(tmp_path, monkeypatch, before, answer) -> None:
    calls = _ran(monkeypatch, answer)
    assert wake(tmp_path / "now") == before
    assert len(calls) == 1


def test_it_is_asked_as_the_agent_user_with_none_of_this_process_secrets(monkeypatch) -> None:
    monkeypatch.setenv("INVENTED_TOKEN", "invented")
    monkeypatch.delenv("SMD_CUSTOMER_YAML_PATH", raising=False)
    got = {"ok": True, "name": "", "standards": [], "unread": [], "relationships": [], "notes_unread": ""}
    calls = _ran(monkeypatch, (0, "a banner\n@@SEAT@@" + json.dumps(got), ""))
    assert knowledge.ask({"work": "litigation", "person": ME}) == got
    [(argv, kw)] = calls
    assert argv[:2] == ["setpriv", "--reuid=hermes"] and "--no-new-privs" in argv
    assert argv[-4:-1] == [seat_layout.BROKER_PYTHON, "-m", "workspace_broker.knowledge_for"]
    assert json.loads(argv[-1]) == {"work": "litigation", "person": ME} and kw["cwd"] == seat_layout.BROKER_ROOT
    assert set(kw["env"]) == {"PATH", "SMD_CUSTOMER_YAML_PATH"}


def test_what_could_not_be_read_is_logged_and_the_rest_is_given(monkeypatch, caplog) -> None:
    got = knowledge_for.select({"wording": [rule(SHORT)], "layout": None}, PEOPLE, {"work": "litigation", "person": ME})
    got |= {"relationships": [], "notes_unread": "ways_unread"}
    monkeypatch.setattr(knowledge, "ask", lambda _q: got)
    assert SHORT in knowledge.for_email("litigation", ME)
    assert "layout, ways_unread" in caplog.text and SHORT not in caplog.text

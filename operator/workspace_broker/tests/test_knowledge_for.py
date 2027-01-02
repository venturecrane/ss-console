"""The Knowledge Base answers one question for any system: what applies to this piece of work, for this person?

Asked at the broker's own door on the real parts: rules stated, installed and vouched for as a seat has them. Every person,
kind and sentence is invented.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest
import test_reply_binding as rb
import test_rule_record_by_smd as smd
from document_deliverables.seat import reads
from operator_connector_sdk.library import roster as attorney_roster
from test_rule_retire_by_smd import _install, seat  # noqa: F401 - pytest finds the imported fixture by name
from test_staff_rules import ADMIN, ATTORNEY, PARALEGAL, SECOND, desk, roster  # noqa: F401 - fixtures too, found by name

from core.knowledge_base import knowledge_base as knowledge_for, rule_store_read
from workspace_broker import broker_socket, seat_layout

store = knowledge_for.store
AVERY, BLAKE, K = "Avery Quill", "Blake Orr", "stock_list"
PEOPLE = {AVERY: [ATTORNEY, "avery@home.example"], BLAKE: [SECOND]}
NOTE = ["stated", "2026-01-02", "Lead with the answer.", None, "lead with the answer"]


def rule(text: str, **about: Any) -> dict[str, Any]:
    return {"rule_id": text.split()[0].lower(), "text": text, "doc_kinds": [K], **about}


def words(got: dict[str, Any]) -> list[str]:
    return [" ".join(s["words"]) for s in got["standards"]]


def chosen(*rules: Any, layout: Any = (), **asked: str) -> list[str]:
    return words(knowledge_for.select({"wording": [*rules], "layout": [*layout]}, PEOPLE, {"work": K, **asked}))


@pytest.fixture
def ask(desk):
    """A plain client of the broker, of no system in particular."""
    return lambda **question: smd._agent(desk.broker, action="knowledge_for", **question)


# -- which rules ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("person", [ATTORNEY, ATTORNEY.upper(), "avery@home.example", AVERY, "avery  quill"])
@pytest.mark.parametrize("owner", [{"person": ATTORNEY}, {"attorney": AVERY}, {"person": ATTORNEY, "attorney": AVERY}])
def test_a_persons_own_rule_reaches_them_by_any_name_or_address_and_nobody_else(person: str, owner: dict) -> None:
    kept = (rule("Everyone gets this."), rule("Theirs alone.", **owner))
    assert chosen(*kept, person=person) == ["Everyone gets this.", "Theirs alone."]
    assert chosen(*kept, person=SECOND) == chosen(*kept, person="nobody@x.example") == ["Everyone gets this."]
    assert chosen(*kept) == ["Everyone gets this."]


@pytest.mark.parametrize("key", ["subject", "matter"])
def test_a_rule_of_one_piece_of_work_reaches_only_it(key: str) -> None:
    kept = rule("On the one.", **{key: "W-77"})
    assert chosen(kept, subject="W-77") == ["On the one."]
    assert chosen(kept, subject="W-78") == chosen(kept) == []


def test_a_rule_for_one_reader_reaches_that_reader_and_is_conditional_when_none_is_named() -> None:
    kept = rule("Be formal.", reader="vendor")
    assert chosen(kept, reader="vendor") == ["Be formal."] and chosen(kept, reader="owners") == []
    got = knowledge_for.select({"wording": [kept], "layout": []}, PEOPLE, {"work": K})
    assert [s["reader"] for s in got["standards"]] == ["vendor"]


@pytest.mark.parametrize("odd", [{"person": 7}, {"attorney": ["x"]}, {"subject": {"a": 1}}, {"reader": 3}])
def test_a_value_nobody_knows_skips_that_rule_and_never_the_answer(odd: dict) -> None:
    assert chosen(rule("Odd one.", **odd), rule("Plain one."), person=ATTORNEY, reader="vendor") == ["Plain one."]


def test_what_was_learned_never_binds_and_is_for_its_own_kind_alone() -> None:
    learned = {"person": ATTORNEY, "how": "learned"}
    kept = [
        rule("Learned here.", **learned), {**rule("Learned elsewhere.", **learned), "doc_kinds": ["gadget"]},
        {**rule("Stated elsewhere."), "doc_kinds": ["gadget"]}, rule("Stated here."),
    ]  # fmt: skip
    got = knowledge_for.select({"wording": kept, "layout": []}, PEOPLE, {"work": K, "person": ATTORNEY})
    assert [(s["words"][0], s["group"], s["how"], s["binds"]) for s in got["standards"]] == [
        ("Stated here.", "all", "stated", True),
        ("Stated elsewhere.", "other_work", "stated", False),
        ("Learned here.", "learned", "learned", False),
    ]


# -- asked at the broker's door --------------------------------------------------------------------------------------------


def test_any_client_is_given_what_the_document_deliverables_system_is(desk, ask, monkeypatch) -> None:
    """The same question, by a plain client of the broker and by the workspace reading a seat from before the verb.
    FALSIFIER: two ways of choosing, and the scheduled list and the letter follow different rules."""
    desk.recorded(ADMIN, "Keep the list to one page.", K)
    desk.recorded(ATTORNEY, "Put the oldest first.", K, imid="<CAown@mail.firm.example>", whose="sender")

    class Before:
        def connector(self, name: str, *_argv: str) -> dict[str, Any]:
            return {"ok": False, "error": "unknown_verb"} if name == "knowledge_for" else {"ok": True, "ways": [NOTE]}

    def files(_seat: Any, names: list[str]) -> dict[str, Any]:
        found = {n: rule_store_read.spec_dir() / n.removeprefix("specs/") for n in names}
        found[reads.ROSTER] = attorney_roster.roster_dir() / attorney_roster.FILE_NAME
        return {"ok": True, "files": {n: p.read_text() if p.is_file() else None for n, p in found.items()}}

    monkeypatch.setattr(reads, "firm_files", files)
    for who in (ATTORNEY, AVERY, SECOND, PARALEGAL, ""):
        asked = {"work": K, **({"person": who} if who else {})}
        mine = knowledge_for.whole(asked, lambda q: ask(**q), lambda _address: [NOTE])
        assert mine == reads.knowledge_for(Before(), **asked)  # type: ignore[arg-type]
        assert words(mine)[:1] == ["Keep the list to one page."]
        assert ("Put the oldest first." in words(mine)) is (who in (ATTORNEY, AVERY))
        assert [r["quote"] for r in mine["relationships"]] == ["lead with the answer"] * ("@" in who or who == AVERY)


@pytest.mark.parametrize("break_it", ["changed", "manifest"])
def test_a_store_that_is_not_vouched_for_is_said_unread_and_none_of_it_is_given(desk, ask, break_it: str) -> None:
    desk.recorded(ADMIN, "Keep the list to one page.", K)
    file = rule_store_read.spec_dir() / (store.WORDING_REL if break_it == "changed" else store.MANIFEST)
    file.write_text(file.read_text().replace("one page", "ten pages") if break_it == "changed" else "{")
    got = ask(work=K)
    assert got["ok"] and "wording" in got["unread"] and got["standards"] == []


def test_a_roster_that_cannot_be_read_gives_everybodys_rules_and_says_so(desk, ask, tmp_path) -> None:
    desk.recorded(ADMIN, "Keep the list to one page.", K)
    (tmp_path / "attorneys" / attorney_roster.FILE_NAME).write_text("{")
    got = ask(work=K, person=ATTORNEY)
    assert words(got) == ["Keep the list to one page."] and got["unread"] == ["people"]


@pytest.mark.parametrize(
    "wrong",
    [{}, {"work": ""}, {"work": 3}, {"work": K, "person": "x" * 500}, {"work": K, "who": "x"}, {"work": K, "scheduled": 1},
     {"work": K, "scheduled": True, "person": ATTORNEY}],
)  # fmt: skip
def test_a_question_that_is_not_one_is_refused(ask, wrong: dict) -> None:
    assert ask(**wrong) == {"ok": False, "error": "bad_question"}


@pytest.mark.parametrize(("work", "skill"), [("litigation", "litigation-status"), ("negotiation", "negotiation-watch")])
@pytest.mark.parametrize("on", [True, False])
def test_a_scheduled_run_is_answered_for_whom_the_seat_has_it_write_to(
    desk, ask, work: str, skill: str, on: bool
) -> None:
    held = {"name": skill, "enabled": on, "settings": {"scheduled_recipients": SECOND.upper()}}
    desk.broker.customer_path.write_text(json.dumps({"personas": [{"skills": [{"name": "another"}, held]}]}))
    assert ask(work=work, scheduled=True)["name"] == (BLAKE if on else "")
    assert ask(work="stock_list", scheduled=True)["name"] == ""


def _runs(desk, recipients: str) -> None:
    held = {"name": "litigation-status", "settings": {"scheduled_recipients": recipients}}
    desk.broker.customer_path.write_text(json.dumps({"personas": [{"skills": [held]}]}))


@pytest.mark.parametrize("order", [(ATTORNEY, SECOND), (SECOND, ATTORNEY, "team@firm.example")])
def test_a_run_for_several_people_follows_the_whole_clients_rules_and_nobodys_own(desk, ask, order) -> None:
    """FALSIFIER: the first of them was taken as the person, so everybody's list was written the first one's way."""
    desk.recorded(ADMIN, "Keep the list to one page.", "litigation")
    desk.recorded(ATTORNEY, "Group my list by county.", "litigation", whose="sender")
    _runs(desk, ", ".join(order))
    notes_read: list = []
    got = knowledge_for.whole(
        {"work": "litigation", "scheduled": True}, lambda q: ask(**q), lambda a: notes_read.append(a) or []
    )
    assert (got["name"], got["addresses"], got["several"]) == ("", [], len(order))
    assert words(got) == ["Keep the list to one page."] and got["relationships"] == notes_read == []


def test_one_person_written_to_twice_is_still_that_one_person(desk, ask) -> None:
    _runs(desk, f"{ATTORNEY}, {ATTORNEY.upper()}")
    got = ask(work="litigation", scheduled=True)
    assert got["name"] == AVERY and "several" not in got


def test_settings_that_cannot_be_read_still_give_the_clients_rules(desk, ask) -> None:
    desk.recorded(ADMIN, "Keep the list to one page.", "litigation")
    desk.broker.customer_path.write_text("personas: [")
    got = ask(work="litigation", scheduled=True)
    assert (got["name"], words(got)) == ("", ["Keep the list to one page."])


# -- the two halves, joined as the agent user --------------------------------------------------------------------------------


@pytest.mark.parametrize("failing", [OSError, subprocess.TimeoutExpired("x", 1), ValueError, IndexError, KeyError])
def test_notes_that_cannot_be_read_never_hide_the_rules(desk, ask, failing: Any) -> None:
    desk.recorded(ADMIN, "Keep the list to one page.", K)

    def broken(_address: str) -> list:
        raise failing

    got = knowledge_for.whole({"work": K, "person": ATTORNEY}, lambda q: ask(**q), broken)
    assert (words(got), got["relationships"], got["notes_unread"]) == (
        ["Keep the list to one page."],
        [],
        "ways_unread",
    )


@pytest.mark.parametrize("answer", [OSError(), ValueError()])
def test_a_broker_that_does_not_answer_is_said(answer: Exception) -> None:
    def broker(_question: dict) -> dict:
        raise answer

    assert knowledge_for.whole({"work": K}, broker) == {"ok": False, "error": "broker_unreachable"}


def test_the_command_asks_the_socket_for_one_half_and_the_agents_own_python_for_the_other(
    desk, monkeypatch, capsys
) -> None:
    desk.recorded(ADMIN, "Keep the list to one page.", K)
    asked, ran = [], []

    def send(path: str, frame: bytes, **_kw: Any) -> bytes:
        asked.append(path)
        return json.dumps(desk.broker.handle(json.loads(frame), peer_pid=9999, peer_uid=rb.AGENT_UID)).encode()

    def run(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess:
        ran.append(argv)
        return subprocess.CompletedProcess(
            argv, 0, "a warning\n@@SEAT@@" + json.dumps({"ok": True, "ways": [NOTE]}), ""
        )

    monkeypatch.setattr(broker_socket, "send_frame", send)
    monkeypatch.setattr(knowledge_for.subprocess, "run", run)
    assert knowledge_for.main([json.dumps({"work": K, "person": AVERY})]) == 0
    got = json.loads(capsys.readouterr().out.partition(knowledge_for.MARK)[2])
    assert words(got) == ["Keep the list to one page."]
    assert [(r["binds"], r["how"], r["quote"]) for r in got["relationships"]] == [
        (True, "stated", "lead with the answer")
    ]
    assert asked == [seat_layout.BROKER_SOCKET]
    assert ran == [[seat_layout.HERMES_PYTHON, "-I", "-m", "shared.person_notes", ATTORNEY]]

"""A standing rule about the Operator's own emails to everyone at the client: kept beside the document rules, said
back, followed in every email reply and in no document, and taken back in their own words.

End to end on the real parts (``test_staff_rules`` ``Desk``), then into what each reader is shown: the live turn's note,
and the very program the workspace runs on the seat. Every person and sentence is invented.
"""

from __future__ import annotations

import importlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_rule_record_by_smd as smd
from test_rule_retire_by_smd import seat  # noqa: F401 - pytest finds the imported fixture by name
from test_staff_rules import (  # noqa: F401 - pytest finds the imported fixtures by name
    ADMIN,
    ATTORNEY,
    ID2,
    NAMED,
    PARALEGAL,
    ROBIN,
    RULE,
    SCANNER,
    UNDO,
    _laid,
    desk,
    prefer,
    roster,
)

from workspace_broker import rule_said, rule_undo
from workspace_broker.rule_said import wording_rules_store as store

ABOUT, EMAILS = store.ABOUT_EMAILS, store.OPERATOR_EMAILS
TOPICS = "As a rule for the office, when you email us, start each new topic in a new paragraph."
#: Said another way, by somebody else, with no word of "email", "rule" or "us" in it.
UNSEEN = "From here on, please put the matter number first in anything you send the office."
SAID = 'Got it. From now on, in my emails to everyone here: "{}". ' + rule_said.CORRECT_ME


def spec_dir() -> Path:
    return Path(rule_undo.rule_store_read.spec_dir())


@pytest.fixture
def note(monkeypatch):
    """What the live turn is told, from the store on disk."""
    stated_rules = importlib.import_module("shared.stated_rules")

    def read() -> str:
        monkeypatch.setenv("SMD_SPEC_DIR", str(spec_dir()))
        return stated_rules.emails_note()

    return read


@pytest.fixture
def ways(tmp_path):
    """The workspace's read for one person: the seat's program itself, on this store and a database of notes."""
    from eight.plumbing.scripts import PROGRAMS

    notes = tmp_path / "agent-state.db"
    conn = sqlite3.connect(notes)
    with conn:
        conn.execute(
            "CREATE TABLE peer_preferences (peer_id, source, recorded_at, preference, how_to_apply, superseded_by,"
            " kind, space, from_web)"
        )
        own = (ROBIN, "stated", "2026-01-02", "One paragraph is enough for me.", None, None, "preference", "", 0)
        conn.execute("INSERT INTO peer_preferences VALUES (?,?,?,?,?,?,?,?,?)", own)
    conn.close()

    def run(who: str) -> list[list]:
        args = [str(notes), who, str(spec_dir() / store.WORDING_REL), EMAILS]
        done = subprocess.run(  # noqa: S603 - this interpreter, on the program text the repo itself ships
            [sys.executable, "-c", PROGRAMS["person_ways"], *args], capture_output=True, text=True, check=True
        )
        got = json.loads(done.stdout.partition("@@SEAT@@")[2])
        assert got["ok"] is True
        return got["ways"]

    return run


@pytest.mark.parametrize(
    ("sender", "words"), [(ADMIN, TOPICS), (PARALEGAL, TOPICS), (PARALEGAL, UNSEEN)], ids=["admin", "staff", "unseen"]
)
def test_it_is_kept_said_back_followed_by_both_readers_and_taken_back(desk, note, ways, sender, words) -> None:
    """FALSIFIER: "it is not about how the client's documents are written", and left for SMD."""
    assert note() == "" and ways(PARALEGAL) == []
    desk.email(sender, "Hi,", words)
    out = desk.state(words, about=ABOUT)
    assert out["accepted"] is True and out["say"] == SAID.format(words[:-1])
    desk.install()
    rule = desk.store()[out["proposal_id"]]
    assert (rule["doc_kinds"], rule["property"], rule["instructed_by"]) == ([EMAILS], "voice", sender)
    assert not rule.get("attorney") and not rule.get("reader")

    assert words in note() and "own stated preference wins" in note() and "never about a document" in note()
    for who in (PARALEGAL, ADMIN):  # everyone, whoever said it
        [[label, _on, text, _how]] = ways(who)
        assert text == words and "every email" in label and "person's own wins" in label
    listed = smd._agent(desk.broker, action="rule_undo_list", sender=sender)["rules"]
    assert [r["for"] for r in listed] == ["the Operator's emails to everyone here"]

    desk.email(sender, "Please go back to how your emails were.", imid=ID2)
    assert desk.undo(out["proposal_id"], "go back to how your emails were")["wait"] is True
    desk.install()
    assert desk.undo(out["proposal_id"], "go back to how your emails were")["say"].endswith("no longer applies.")
    assert desk.store() == {} and note() == "" and ways(PARALEGAL) == []


def test_a_persons_own_line_stands_beside_the_clients_rule_and_wins(desk, note, ways) -> None:
    desk.recorded(ADMIN, TOPICS, EMAILS, about=ABOUT)
    (clients, _on, text, _how), (source, *own) = ways(ROBIN)
    assert (text, source, own[1]) == (TOPICS, "stated", "One paragraph is enough for me.")
    assert "a line of the person's own wins" in clients and "own stated preference wins" in note()


def test_a_document_rule_and_an_email_rule_in_one_email_are_each_kept_in_their_place(
    desk, note, ways, tmp_path
) -> None:
    """FALSIFIER: the Worker's rules.txt lists the email rule under "for other kinds of document"."""
    desk.email(ADMIN, RULE, TOPICS)
    of_documents, of_emails = desk.state(RULE, "demand_letter"), desk.state(TOPICS, about=ABOUT)
    assert "for every demand letter, for everyone here" in of_documents["say"]
    desk.install()
    assert set(desk.store()) == {of_documents["proposal_id"], of_emails["proposal_id"]}
    for kind in ("demand_letter", "memo", "gadget_schedule"):
        laid = "".join(_laid(tmp_path, kind))
        assert RULE in laid and TOPICS not in laid
    assert TOPICS in note() and RULE not in note() and [w[2] for w in ways(ADMIN)] == [TOPICS]

    spec = (spec_dir() / "classes/work_product/voice.md").read_text().splitlines()
    [line] = [x for x in spec if TOPICS in x]  # read by a chat turn that drafts a document
    [other] = [x for x in spec if RULE in x]
    assert "never a document" in line and "never a document" not in other


def test_the_older_route_to_the_workspace_lists_no_email_rule(desk) -> None:
    from workrunner_adapters import firm_rules

    desk.email(ADMIN, RULE, TOPICS)
    desk.state(RULE, "demand_letter")
    desk.state(TOPICS, about=ABOUT)
    desk.install()
    wording = (spec_dir() / store.WORDING_REL).read_bytes()
    told, _said = firm_rules.for_lead("memo", {"wording": wording, "layout": None}, None, None)
    assert RULE in told and TOPICS not in told


@pytest.mark.parametrize("sender", ["someone@elsewhere.example", SCANNER])
def test_nobody_outside_the_staff_sets_one(desk, sender: str) -> None:
    desk.email(sender, TOPICS)
    assert desk.state(TOPICS, about=ABOUT)["accepted"] is False
    smd._nothing_written(desk.broker)


def test_an_outsiders_words_a_colleague_quotes_are_no_rule(desk) -> None:
    desk.email(PARALEGAL, "See what they want now.", quoted=TOPICS)
    assert desk.state(TOPICS, about=ABOUT)["accepted"] is False
    smd._nothing_written(desk.broker)


@pytest.mark.parametrize(
    "declared",
    [
        {"whose": "sender"},
        {"whose": "Avery Quill"},
        {"whose": ""},
        {"reader": "client"},
        {"doc_kinds": ["memo"]},
        {"doc_kinds": [EMAILS, "memo"]},
        {"doc_kinds": [NAMED]},
        {"about": "wording", "doc_kinds": [EMAILS]},
        {"about": "layout", "doc_kinds": [EMAILS]},
    ],
)
def test_it_is_for_everyone_and_for_no_document(desk, declared) -> None:
    desk.email(ADMIN, TOPICS)
    out = desk.state(TOPICS, **{"about": ABOUT, **declared})
    assert (out["accepted"], out["to_smd"]) == (False, True)
    smd._nothing_written(desk.broker)


def test_the_same_words_for_emails_and_for_documents_are_two_rules(desk, note) -> None:
    """FALSIFIER: taken for the document rule in the same words, so it is never followed in an email."""
    words = "Never use abbreviations in anything you write for us."
    of_documents = desk.recorded(ADMIN, words, NAMED)
    of_emails = desk.recorded(ADMIN, words, EMAILS, about=ABOUT)  # one sentence of one email, for both
    assert of_documents != of_emails and set(desk.store()) == {of_documents, of_emails}
    assert desk.state(words, NAMED)["proposal_id"] == of_documents  # said again, each is still the one rule
    assert desk.state(words, about=ABOUT)["proposal_id"] == of_emails
    desk.email(ADMIN, UNDO, imid=ID2)
    desk.undo(of_emails)
    desk.install()
    assert "no longer applies" in desk.undo(of_emails)["say"] and note() == "" and list(desk.store()) == [of_documents]


@pytest.mark.parametrize("kind", ["demand_letter", "memo", "gadget_schedule"])
def test_the_workspace_does_not_keep_it_again_as_a_document_rule(desk, prefer, kind: str) -> None:
    kept = desk.recorded(ATTORNEY, TOPICS, EMAILS, about=ABOUT)
    got = prefer(TOPICS, kind)
    assert (got["already_recorded"], got["proposal_id"]) == (True, kept) and len(desk.store()) == 1


@pytest.mark.parametrize("bad", ["{", '{"rules": [{"text": "No kinds."}]}', "[]"])
def test_rules_that_cannot_be_read_are_said_so_and_the_persons_notes_still_come(desk, note, ways, bad: str) -> None:
    desk.recorded(ADMIN, TOPICS, EMAILS, about=ABOUT)
    (spec_dir() / store.WORDING_REL).write_text(bad)
    unread, own = ways(ROBIN)
    assert unread[1] == "NOT READ" and "could not be read" in unread[2] and own[2].startswith("One paragraph")
    assert note() == ""  # nothing the store cannot vouch for is shown to the live turn

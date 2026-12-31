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

from workspace_broker import preference_record, rule_reach, rule_said, rule_undo
from workspace_broker.establishment_validation import EstablishmentValidationError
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
    from document_deliverables.plumbing.scripts import PROGRAMS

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
        assert text == words and "every email" in label and "the person's own over all" in label
    listed = smd._agent(desk.broker, action="rule_undo_list", sender=sender)["rules"]
    assert [r["for"] for r in listed] == ["the Operator's emails to everyone here"]

    desk.email(sender, "Please go back to how your emails were.", imid=ID2)
    assert desk.undo(out["proposal_id"], "go back to how your emails were")["wait"] is True
    desk.install()
    said = f'Done. "{words[:-1]}" no longer applies in my emails to everyone here.'
    assert desk.undo(out["proposal_id"], "go back to how your emails were")["say"] == said
    assert desk.store() == {} and note() == "" and ways(PARALEGAL) == []


def test_a_persons_own_line_stands_beside_the_clients_rule_and_wins(desk, note, ways) -> None:
    desk.recorded(ADMIN, TOPICS, EMAILS, about=ABOUT)
    (clients, _on, text, _how), (source, *own) = ways(ROBIN)
    assert (text, source, own[1]) == (TOPICS, "stated", "One paragraph is enough for me.")
    assert "the person's own over all" in clients and "own stated preference wins" in note()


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
    from document_deliverables.support import firm_rules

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
    assert desk.undo(of_emails)["say"] == f'Done. "{words[:-1]}" no longer applies in my emails to everyone here.'
    assert note() == "" and list(desk.store()) == [of_documents]


def test_the_document_half_taken_back_says_so_and_one_alone_says_what_it_always_did(desk) -> None:
    words = "Never use abbreviations in anything you write for us."
    of_documents = desk.recorded(ADMIN, words, NAMED)
    of_emails = desk.recorded(ADMIN, words, EMAILS, about=ABOUT)
    alone = desk.recorded(ADMIN, RULE, imid="<CAthird@mail.firm.example>")
    desk.email(ADMIN, UNDO, imid=ID2)
    said = {}
    for rule_id in (of_documents, of_emails, alone):  # all from one email, the document half first
        desk.undo(rule_id)
        desk.install()
        said[rule_id] = desk.undo(rule_id)["say"]
    assert said[of_documents] == f'Done. "{words[:-1]}" no longer applies for documents.'
    assert said[alone] == f'Done. "{RULE[:-1]}" no longer applies.'
    assert desk.undo(of_documents)["say"] == said[of_documents], "asked again, the words kept for the reply"


def test_somebody_elses_says_which_of_two_in_the_same_words_stays(desk) -> None:
    words = "Never use abbreviations in anything you write for us."
    of_documents = desk.recorded(ADMIN, words, NAMED)
    of_emails = desk.recorded(ADMIN, words, EMAILS, about=ABOUT)
    desk.email(ROBIN, UNDO, imid=ID2)
    left = "was set by someone else here, so I've left it in place."
    assert desk.undo(of_emails)["say"] == f'"{words[:-1]}" in my emails to everyone here {left}'
    assert desk.undo(of_documents)["say"] == f'"{words[:-1]}" for documents {left}'


@pytest.fixture
def worker(desk, prefer):
    """What the Worker lists, with what it says the sentence is about."""
    ask = {"action": "", "owed_id": "01J0000000000000000000000A", "signer": "Avery Quill"}
    return lambda quote, kind, about: preference_record.record_verb(
        desk.broker, "", {**ask, "quote": quote, "kind": kind, "about": about}, 0, 0
    )


@pytest.mark.parametrize("kind", ["memo", "the emails you send us"])
def test_a_sentence_the_worker_says_is_only_about_emails_is_the_turns(desk, worker, kind: str) -> None:
    kept = desk.recorded(ATTORNEY, TOPICS, EMAILS, about=ABOUT)
    got = worker(TOPICS, kind, "emails")
    assert (got["already_recorded"], got["proposal_id"]) == (True, kept) and len(desk.store()) == 1


def test_one_the_turn_did_not_keep_is_left_for_smd_and_never_made_a_document_rule(desk, worker) -> None:
    desk.email(ATTORNEY, TOPICS)
    assert worker(TOPICS, "our emails", "emails")["accepted"] is False
    smd._nothing_written(desk.broker)


BOTH = "Spell out every month in your emails to us and in my briefs."


@pytest.mark.parametrize("undone", [False, True])
@pytest.mark.parametrize("kind", ["mediation_brief", "gadget_schedule"])
def test_a_sentence_for_both_that_the_turn_kept_for_emails_is_kept_for_the_document_too(
    desk, worker, note, kind: str, undone: bool
) -> None:
    """FALSIFIER: "already recorded" for a brief no rule reaches; and once the email rule is taken back, "the sender
    took these words back"."""
    of_emails = desk.recorded(ATTORNEY, BOTH, EMAILS, about=ABOUT)
    if undone:
        desk.email(ATTORNEY, UNDO, imid=ID2)
        desk.undo(of_emails)
        desk.install()
        desk.email(ATTORNEY, BOTH)
    got = worker(BOTH, kind, "wording")
    assert (got["accepted"], got["already_recorded"]) == (True, False)
    desk.install()
    rule = desk.store()[got["proposal_id"]]
    assert rule["doc_kinds"] == [kind if kind == "mediation_brief" else NAMED] and rule["attorney"] == "Avery Quill"
    assert (BOTH in note()) is not undone
    assert worker(BOTH, kind, "wording")["already_recorded"] is True, "listed twice, one rule"


def day(n: int) -> dict:
    return {"receivedDateTime": f"2026-03-{n:02d}T10:00:00Z"}


OTHER = "Please leave a blank line under every greeting."


@pytest.mark.parametrize(
    ("first", "second", "how"),
    [
        (TOPICS, OTHER, {"kinds": (EMAILS,), "about": ABOUT}),
        (UNSEEN, TOPICS, {"kinds": (EMAILS,), "about": ABOUT}),
        (RULE, "Close with the policy limit.", {"kinds": ("demand_letter",), "about": "wording"}),
        ("Put the date at the right.", "Leave a gap below the date.", {"kinds": ("memo",), "about": "layout"}),
        ("Every brief should open with the issues list.", RULE, {"kinds": (NAMED,), "about": "wording"}),
    ],
    ids=["emails", "emails_unseen", "documents", "layout", "by_its_words"],
)
@pytest.mark.parametrize("again", [PARALEGAL, ROBIN], ids=["same_person", "colleague"])
def test_a_rule_said_again_after_another_holds_and_is_the_latest(desk, first, second, how, again) -> None:
    """A, then B, then A. FALSIFIER: "I haven't set this up as a standing rule", and SMD is paged, of a rule in force."""
    kinds, about = how["kinds"], how["about"]
    a = desk.recorded(PARALEGAL, first, *kinds, about=about, imid="<CA1@mail.firm.example>", over=day(1))
    b = desk.recorded(PARALEGAL, second, *kinds, about=about, imid="<CA2@mail.firm.example>", over=day(2))
    desk.email(again, first, imid="<CA3@mail.firm.example>", **day(3))
    out = desk.state(first, *kinds, about=about)
    assert out["accepted"] is True and out["say"].startswith("Got it. From now on, "), out
    desk.install()
    newest = max(desk.store().values(), key=lambda r: r["at"])
    assert newest["rule_id"] == out["proposal_id"] not in (a, b) and newest["text"] == first
    assert (a in desk.store()) is (again != PARALEGAL) and b in desk.store(), (
        "a person's own is replaced, never kept twice"
    )
    held = desk.state(first, *kinds, about=about)  # the same email read again
    assert (held["already_recorded"], held["proposal_id"], held["say"]) == (True, out["proposal_id"], out["say"])


def test_the_later_of_two_email_rules_is_listed_last_for_both_readers(desk, note, ways) -> None:
    for n, words in enumerate((TOPICS, OTHER, TOPICS), 1):
        kept = desk.recorded(ADMIN, words, EMAILS, about=ABOUT, imid=f"<CA{n}@mail.firm.example>", over=day(n))
        smd._root(
            desk.broker, action="rule_record_probe", proposal_id=kept
        )  # its install seen, as the seat's own turn does
    assert [w[2] for w in ways(ADMIN)] == [OTHER, TOPICS] and note().index(OTHER) < note().index(TOPICS)
    desk.email(ADMIN, UNDO, imid=ID2, **day(4))
    [again] = [i for i, r in desk.store().items() if r["text"] == TOPICS]
    desk.undo(again)
    desk.install()
    assert "no longer applies" in desk.undo(again)["say"] and TOPICS not in note()


@pytest.mark.parametrize("sender", [ROBIN, ADMIN])
def test_a_rule_two_people_stated_is_taken_back_by_what_each_may(desk, sender: str) -> None:
    """FALSIFIER: said to be gone, or left to SMD, while a colleague's own statement of it stands."""
    desk.recorded(PARALEGAL, TOPICS, EMAILS, about=ABOUT, imid="<CA1@mail.firm.example>", over=day(1))
    desk.recorded(PARALEGAL, OTHER, EMAILS, about=ABOUT, imid="<CA2@mail.firm.example>", over=day(2))
    second = desk.recorded(ROBIN, TOPICS, EMAILS, about=ABOUT, imid="<CA3@mail.firm.example>", over=day(3))
    desk.email(sender, UNDO, imid=ID2, **day(4))
    for _ in range(3):
        out = desk.undo(second)
        assert out["accepted"] is True, out
        if "say" in out:
            break
        desk.install()
    left = [r["text"] for r in desk.store().values()]
    if sender == ADMIN:
        assert out["say"].startswith("Done.") and left == [OTHER]
    else:
        assert "was set by someone else here" in out["say"] and sorted(left) == sorted([TOPICS, OTHER])


@pytest.mark.parametrize(
    ("more", "fine"),
    [
        ({}, True),
        ({"attorney": "Avery Quill"}, False),
        ({"reader": "client"}, False),
        ({"property": "format"}, False),
        ({"doc_kinds": [EMAILS, "memo"]}, False),
        ({"doc_kinds": [NAMED, EMAILS]}, False),
    ],
)
def test_smds_by_hand_route_takes_an_email_rule_alone(desk, more: dict, fine: bool) -> None:
    desk.email(ADMIN, TOPICS)
    subject = {"output_class": "work_product", "property": "voice", "doc_kinds": [EMAILS], **more}
    if fine:
        assert smd._record(desk.broker, text=TOPICS, subject=subject)["accepted"] is True
        return
    with pytest.raises(EstablishmentValidationError, match="operator_emails"):
        rule_reach.firm_subject(subject)
    out = smd._root(desk.broker, action="rule_record_by_smd", **smd_ask(subject))
    assert out.get("accepted") is not True and "operator_emails" in json.dumps(out)
    smd._nothing_written(desk.broker)


def smd_ask(subject: dict) -> dict:
    ask = {"sender": ADMIN, "message_id": "", "text": TOPICS, "reason": "They asked.", "recorded_by": "ops@smd.example"}
    return {**ask, "subject": subject, "dry_run": True}


@pytest.mark.parametrize("bad", ["{", '{"rules": [{"text": "No kinds."}]}', "[]"])
def test_rules_that_cannot_be_read_are_said_so_and_the_persons_notes_still_come(desk, note, ways, bad: str) -> None:
    desk.recorded(ADMIN, TOPICS, EMAILS, about=ABOUT)
    (spec_dir() / store.WORDING_REL).write_text(bad)
    unread, own = ways(ROBIN)
    assert unread[1] == "NOT READ" and "could not be read" in unread[2] and own[2].startswith("One paragraph")
    assert note() == ""  # nothing the store cannot vouch for is shown to the live turn

"""A lasting instruction an attorney gives in an ordinary email, kept as they said it for the documents they said it of.

The act end to end on the real parts: the workspace's own ask (``preference_record``), the real root intake and applier
into a store on disk, the reply (``handover_return.deliver``), and the rules as the workspace's Library lays them for a
document. Every person, matter, kind and sentence is invented.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as smd
from test_rule_retire_by_smd import seat  # noqa: F401 - pytest finds the imported fixture by name
from test_staff_rules import ATTORNEY, ID2, UNDO, Desk, roster  # noqa: F401 - the roster is an autouse fixture
from workspace_broker import preference_record, rule_said, rule_undo

NAME, OTHER = "Avery Quill", "Blake Orr"
VENUE = "In every salvage claim, plead venue before the parties."
WHERE = "salvage claims"
MEMO = "Memos to me should open with the short answer."
FROM_NOW = "Got it. From now on"


class Workspace:
    """The firm's workspace, asking the seat to keep what the signer of one request said."""

    def __init__(self, desk: Desk):
        self.desk = desk

    def request(self, *lines: str, imid: str = rb.IMID, kind: str = "pleading_draft") -> str:
        self.desk.email(ATTORNEY, "Hi,", *lines, "Thanks", imid=imid)
        owed = self.desk.hand(imid, kind)
        conn = sqlite3.connect(self.desk.db)
        with conn:
            claim = rb._iso(rb.NOW + timedelta(minutes=5))
            conn.execute("UPDATE smd_owed SET request_graph_id=?, claimed_at=? WHERE id=?", (rb.GRAPH_ID, claim, owed))
        conn.close()
        return owed

    def keep(self, owed: str, quote: str, kind: str, **over) -> dict:
        ask = {"action": "preference_record", "owed_id": owed, "quote": quote, "kind": kind, "signer": NAME, **over}
        return smd._root(self.desk.broker, **ask)

    def laid(self, tmp_path: Path, kind: str, name: str = NAME) -> str:
        """``rules.txt`` for a document of ``kind`` that ``name`` signs."""
        from eight.plumbing import library

        specs = rule_undo.rule_store_read.spec_dir()
        found = {r: specs / r.removeprefix(library.SPECS) for r in (library.WORDING, library.LAYOUT)}
        files = {r: path.read_text() if path.exists() else None for r, path in found.items()}
        dest = tmp_path / "rules.txt"
        library._rules(files, kind, library.Whose(library._fold(name), name), dest)
        return dest.read_text()


@pytest.fixture
def ws(seat):
    return Workspace(Desk(seat))


def test_two_instructions_in_one_email_are_kept_as_her_own_followed_and_said_once(ws, tmp_path) -> None:
    """The failure of 2026-12-23, in invented words: a rule for a kind outside the ten was refused, and promised."""
    owed = ws.request("Please draft the claim for the barge.", VENUE, MEMO, "Send it to me when it is ready.")
    first, second = ws.keep(owed, VENUE, WHERE), ws.keep(owed, MEMO, "memo")
    assert first["accepted"] is True and second["accepted"] is True, (first, second)
    ws.desk.install()
    rule = ws.desk.store()[first["proposal_id"]]
    assert (rule["doc_kinds"], rule["scope"], rule["attorney"], rule["text"]) == (["as_said"], WHERE, NAME, VENUE)
    text = ws.desk.deliver(owed)["text"]
    say = f'{FROM_NOW}, in your own documents, for {WHERE}: "{VENUE[:-1]}". {rule_said.CORRECT_ME}'
    assert text.count(say) == 1 and text.count(FROM_NOW) == 2 and "for your memos" in text, text
    ws.desk.deliver(owed)
    assert ws.desk.text(owed) == text
    for kind in ("a_claim_nobody_listed", "memo"):  # her next document of any kind: she is shown for which it was said
        mine = ws.laid(tmp_path, kind)
        assert f"({NAME}'s own, " in mine and f"(said for: {WHERE}; only those documents) {VENUE}" in mine
        assert VENUE not in ws.laid(tmp_path, kind, OTHER)
    later = ws.request("Now the one for the tug.", imid="<CAlater@mail.firm.example>")
    assert FROM_NOW not in ws.desk.deliver(later)["text"], "said once, on the reply to the email it was in"


def test_a_sentence_that_names_no_document_is_kept_for_those_the_thread_is_about(ws) -> None:
    says = "Going forward always spell out the vessel's full name."
    owed = ws.request("This claim is close.", says)
    assert ws.keep(owed, says, WHERE)["accepted"] is True
    ws.desk.install()
    assert f"for {WHERE}: " in ws.desk.deliver(owed)["text"], "she is told the words, and can correct them"


def test_a_layout_rule_for_other_documents_is_kept_and_code_lays_none_of_it(ws, tmp_path) -> None:
    """The variation the fix was not built from. FALSIFIER: "double spaced" compiled for a kind no code lays out."""
    says = "Motions to compel are double spaced with a table of contents."
    owed = ws.request(says)
    kept = ws.keep(owed, says, "motions to compel", about="layout")
    ws.desk.install()
    specs = rule_undo.rule_store_read.spec_dir()
    laid = json.loads((specs / "classes/work_product/layout.json").read_text())["rules"]
    [rule] = [r for r in laid if r["rule_id"] == kept["proposal_id"]]
    assert rule["compiled"] == [] and says in " ".join(c["text"] for c in rule["prose"])
    assert "(said for: motions to compel; " in ws.laid(tmp_path, "motion_to_compel")
    assert "for motions to compel: " in ws.desk.deliver(owed)["text"]


def test_a_rule_not_in_force_when_the_reply_goes_is_not_promised(ws) -> None:
    owed = ws.request(VENUE)
    assert ws.keep(owed, VENUE, WHERE)["accepted"] is True
    assert FROM_NOW not in ws.desk.deliver(owed)["text"]


def test_asked_twice_it_is_one_rule_said_once_and_a_lost_note_is_made_good(ws) -> None:
    """The Coordinator killed after the seat kept the rule asks again; or the seat itself died before the note."""
    owed = ws.request(VENUE)
    kept = ws.keep(owed, VENUE, WHERE)
    conn = sqlite3.connect(ws.desk.db)
    with conn:
        conn.execute("DELETE FROM rule_said")
    conn.close()
    again = ws.keep(owed, VENUE, WHERE)
    assert (again["already_recorded"], again["proposal_id"]) == (True, kept["proposal_id"])
    ws.desk.install()
    assert ws.keep(owed, VENUE, WHERE)["already_recorded"] is True and len(ws.desk.store()) == 1
    assert ws.desk.deliver(owed)["text"].count(FROM_NOW) == 1


def test_a_note_that_cannot_be_kept_loses_neither_the_rule_nor_the_answer(ws, monkeypatch) -> None:
    def broken(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    owed = ws.request(VENUE)
    monkeypatch.setattr(rule_said, "note", broken)
    assert ws.keep(owed, VENUE, WHERE)["accepted"] is True


@pytest.mark.parametrize("installed", [True, False])
@pytest.mark.parametrize("kind", ["every pleading", "memo", "demand_letter"])
def test_one_sentence_of_one_email_is_one_rule_under_whatever_words(ws, installed: bool, kind: str) -> None:
    """FALSIFIER: matched by its kind, the same sentence was a second rule beside the first, on its way or not."""
    owed = ws.request(VENUE)
    kept = ws.keep(owed, VENUE, WHERE)["proposal_id"]
    if installed:
        ws.desk.install()
    again = ws.keep(owed, VENUE, kind)
    assert (again["already_recorded"], again["proposal_id"]) == (True, kept)


@pytest.mark.parametrize("kind", [WHERE, "every pleading", "memo"])
def test_a_sentence_taken_back_cannot_return_under_other_words(ws, kind: str) -> None:
    owed = ws.request(VENUE)
    kept = ws.keep(owed, VENUE, WHERE)["proposal_id"]
    ws.desk.install()
    ws.desk.email(ATTORNEY, UNDO, imid=ID2)
    listed = smd._agent(ws.desk.broker, action="rule_undo_list", sender=ATTORNEY)["rules"]
    assert [(r["id"], r["for"], r["whose"]) for r in listed] == [(kept, WHERE, rule_undo.MINE)]
    ws.desk.undo(kept)
    ws.desk.install()
    assert ws.desk.store() == {} and ws.desk.undo(kept)["accepted"] is True
    ws.desk.email(ATTORNEY, "Hi,", VENUE, "Thanks")
    got = ws.keep(owed, VENUE, kind)
    assert got["accepted"] is False and "took these words back" in got["reason"], got
    assert FROM_NOW not in ws.desk.deliver(owed)["text"]


def test_the_same_words_said_again_for_other_documents_promise_nothing(ws) -> None:
    """The recorder keeps one person's words once (``rule_record_verbs._existing``): said again in a later email for
    other documents they are refused, so the reply is silent and the workspace records them as not kept."""
    assert rule_said.reach({"doc_kinds": ["as_said"], "scope": "Salvage  claims"}) == rule_said.reach(
        {"doc_kinds": ["as_said"], "scope": "salvage claims"}
    )
    ws.keep(ws.request(VENUE), VENUE, WHERE)
    ws.desk.install()
    with sqlite3.connect(ws.desk.db) as conn:
        conn.execute("UPDATE rule_said SET graph_id = 'earlier'")  # the fake mailbox holds one email, under one id
    conn.close()
    again = ws.request(VENUE, imid=ID2)
    assert ws.keep(again, VENUE, WHERE.upper())["already_recorded"] is True, "the same words for which documents"
    other = ws.request(VENUE, imid="<CAthird@mail.firm.example>")
    with sqlite3.connect(ws.desk.db) as conn:
        conn.execute("UPDATE rule_said SET graph_id = 'earlier'")
    conn.close()
    assert ws.keep(other, VENUE, "letters to a harbor master")["accepted"] is False
    assert FROM_NOW not in ws.desk.deliver(other)["text"]


def test_a_kind_the_store_names_is_kept_and_rendered_as_it_always_was(ws) -> None:
    """The ten kinds' stored form is the one before this: no key more."""
    owed = ws.request(MEMO)
    kept = ws.keep(owed, MEMO, "memo")["proposal_id"]
    ws.desk.install()
    keys = {"rule_id", "text", "wording", "doc_kinds", "attorney", "reader", "property", "at", "instructed_by"}
    rule = ws.desk.store()[kept]
    assert set(rule) - {"stated_on"} == keys | {"applied_by"} and rule["doc_kinds"] == ["memo"]
    specs = rule_undo.rule_store_read.spec_dir()
    assert "said for" not in (specs / "classes/work_product/voice.md").read_text()
    [row] = rb._rows(ws.desk.broker, "RULE_PROPOSED")
    assert set(json.loads(rb_subject(ws, kept))) == {"output_class", "property", "doc_kinds", "attorney"}, row


def rb_subject(ws: Workspace, rule_id: str) -> str:
    [row] = [r for r in smd._proposals(ws.desk.broker) if r["proposal_id"] == rule_id]
    return row["subject_json"]


def test_the_words_for_which_documents_are_in_no_audit_row(ws) -> None:
    """They are the attorney's own free words; ``scope`` in those rows says what kind of record the row is."""
    from workspace_broker import establishment_rules

    ws.keep(ws.request(VENUE), VENUE, WHERE)
    ws.desk.install()
    conn = sqlite3.connect(ws.desk.db)
    rows = [r[0] for r in conn.execute("SELECT metadata FROM audit_log")]
    conn.close()
    assert rows and not any(WHERE in r for r in rows)
    [proposed] = rb._rows(ws.desk.broker, "RULE_PROPOSED")
    assert proposed["scope"] == establishment_rules.RULE_SCOPE


def test_the_cap_is_counted_for_each_attorney_and_the_documents_said(ws, monkeypatch) -> None:
    monkeypatch.setattr(preference_record, "PER_ATTORNEY_KIND", 1)
    lines = [VENUE, "Number the paragraphs.", "Sign on the last page."]
    owed = ws.request(*lines)
    assert ws.keep(owed, lines[0], WHERE)["accepted"] is True
    full = ws.keep(owed, lines[1], WHERE.upper())
    assert full["accepted"] is False and "already kept" in full["reason"]
    assert ws.keep(owed, lines[2], "letters to a harbor master")["accepted"] is True


@pytest.mark.parametrize("kind", ["", "  ", "w" * 81, None, "_"])
def test_no_words_for_which_documents_or_too_many_keep_nothing(ws, kind) -> None:
    got = ws.keep(ws.request(VENUE), VENUE, kind)
    assert got["accepted"] is False and got["technical"] is False
    smd._nothing_written(ws.desk.broker)

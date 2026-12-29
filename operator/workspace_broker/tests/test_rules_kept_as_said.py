"""A lasting instruction an attorney gives in an ordinary email, kept as they said it for the documents they said it of.

The act end to end on the real parts: the workspace's own ask (``preference_record``), the real root intake and applier
into a store on disk, and the rules as the workspace's Library lays them for a document. Nothing here is said to the
attorney. Every person, matter, kind and sentence is invented.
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
from workspace_broker import preference_record, rule_record_verbs, rule_said, rule_undo

NAME, OTHER = "Avery Quill", "Blake Orr"
VENUE = "In every salvage claim, plead venue before the parties."
WHERE = "salvage claims"
MEMO = "Memos to me should open with the short answer."


class Workspace:
    """The firm's workspace, asking the seat to keep what the signer of one request said."""

    def __init__(self, desk: Desk):
        self.desk = desk

    def request(self, *lines: str, imid: str = rb.IMID, kind: str = "pleading_draft") -> str:
        self.first = lines
        self.desk.email(ATTORNEY, "Hi,", *lines, "Thanks", imid=imid)
        return self.handed(imid, rb.GRAPH_ID, kind)

    def handed(self, imid: str, graph_id: str, kind: str = "pleading_draft") -> str:
        owed = self.desk.hand(imid, kind)
        conn = sqlite3.connect(self.desk.db)
        with conn:
            claim = rb._iso(rb.NOW + timedelta(minutes=5))
            conn.execute("UPDATE smd_owed SET request_graph_id=?, claimed_at=? WHERE id=?", (graph_id, claim, owed))
        conn.close()
        return owed

    def keep(self, owed: str, quote: str, kind: str, **over) -> dict:
        ask = {"action": "preference_record", "owed_id": owed, "quote": quote, "kind": kind, "signer": NAME, **over}
        return smd._root(self.desk.broker, **ask)

    def later(self, monkeypatch, *lines: str) -> str:
        """The request of a third email in the thread, after the first (``request``) and the one that took it back:
        each email is read by its own id."""
        if rule_said.undone(self.desk.db):  # the second email's own id: the fake mailbox holds one
            with sqlite3.connect(self.desk.db) as conn:
                conn.execute("UPDATE rule_said SET graph_id = 'G2' WHERE what = 'undone'")
            conn.close()
        real, first = rule_record_verbs._evidence, "\n".join(self.first)
        bodies = {rb.GRAPH_ID: (rb.IMID, first), "G3": ("<CAthird@mail.firm.example>", "\n".join(lines))}

        def evidence(broker, sender, message_id):
            email, _own = real(broker, sender, rb.GRAPH_ID)
            return {**email, "internet_message_id": bodies[message_id][0], "graph_message_id": message_id}, bodies[
                message_id
            ][1]

        monkeypatch.setattr(rule_record_verbs, "_evidence", evidence)
        monkeypatch.setattr(preference_record, "_theirs", lambda *_: (ATTORNEY, ["G3", rb.GRAPH_ID]))
        return self.handed("<CAthird@mail.firm.example>", "G3")

    def take_back(self, rule_id: str) -> None:
        self.desk.email(ATTORNEY, UNDO, imid=ID2)
        assert self.desk.undo(rule_id)["accepted"] is True
        self.desk.install()
        assert rule_id not in self.desk.store()

    def rules(self) -> list[tuple[list[str], str | None]]:
        return sorted((r["doc_kinds"], r.get("scope")) for r in self.desk.store().values())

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


def test_two_instructions_in_one_email_are_kept_as_her_own_and_followed(ws, tmp_path) -> None:
    """The failure of 2026-12-23, in invented words: a rule for a kind outside the ten was refused, and promised."""
    owed = ws.request("Please draft the claim for the barge.", VENUE, MEMO, "Send it to me when it is ready.")
    first, second = ws.keep(owed, VENUE, WHERE), ws.keep(owed, MEMO, "memo")
    assert first["accepted"] is True and second["accepted"] is True, (first, second)
    ws.desk.install()
    rule = ws.desk.store()[first["proposal_id"]]
    assert (rule["doc_kinds"], rule["scope"], rule["attorney"], rule["text"]) == (["as_said"], WHERE, NAME, VENUE)
    assert ws.desk.deliver(owed)["text"] == "Hi Pat,\n\nThe letter is filed.", "nothing of it is said"
    for kind in ("a_claim_nobody_listed", "memo"):  # her next document of any kind: she is shown for which it was said
        mine = ws.laid(tmp_path, kind)
        assert f"({NAME}'s own, " in mine and f"(said for: {WHERE}; only those documents) {VENUE}" in mine
        assert VENUE not in ws.laid(tmp_path, kind, OTHER)


def test_a_sentence_that_names_no_document_is_kept_for_those_the_thread_is_about(ws) -> None:
    says = "Going forward always spell out the vessel's full name."
    owed = ws.request("This claim is close.", says)
    assert ws.keep(owed, says, WHERE)["accepted"] is True
    ws.desk.install()
    assert ws.rules() == [(["as_said"], WHERE)]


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


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("Demand Letter", "demand_letter"),
        ("demand-letter", "demand_letter"),
        ("Mediation  Brief", "mediation_brief"),
        ("demand letters", None),
        ("our demand letter", None),
        ("memo. Only the long ones", None),
        ("memo.long ones", None),
        (".memo", None),
        ("letter.to the harbor master", None),
        ("letter.x", None),
    ],
)
def test_a_kind_spelled_another_way_is_that_kind_and_any_other_words_stay_as_said(ws, said, kept) -> None:
    """Spelling only: a plural, or a word more, is not the kind's name, and is never widened to it."""
    ws.keep(ws.request(VENUE), VENUE, said)
    ws.desk.install()
    assert ws.rules() == [([kept], None) if kept else (["as_said"], said)]


def test_asked_twice_it_is_one_rule(ws) -> None:
    owed = ws.request(VENUE)
    kept = ws.keep(owed, VENUE, WHERE)["proposal_id"]
    for _on_its_way_then_installed in range(2):
        again = ws.keep(owed, VENUE, WHERE.upper())
        assert (again["already_recorded"], again["proposal_id"]) == (True, kept)
        ws.desk.install()
    assert len(ws.desk.store()) == 1


@pytest.mark.parametrize("installed", [True, False])
@pytest.mark.parametrize("kind", ["every pleading", "letter.x"])
def test_a_sentence_already_kept_is_not_said_to_be_kept_for_other_documents(ws, installed: bool, kind: str) -> None:
    """One sentence of one email is one rule. FALSIFIER: it answered "kept", nothing changed, and nobody heard."""
    owed = ws.request(VENUE)
    kept = ws.keep(owed, VENUE, WHERE)["proposal_id"]
    if installed:
        ws.desk.install()
    got = ws.keep(owed, VENUE, kind)
    assert (got["accepted"], got["technical"]) == (False, False) and f"rule {kept} is already" in got["reason"], got
    ws.desk.install()
    assert ws.rules() == [(["as_said"], WHERE)]


@pytest.mark.parametrize(("kind", "kept"), [("memo", True), ("letter", True), (WHERE, False)])
def test_the_operators_own_rule_for_the_sentence_answers_for_the_documents_it_covers(ws, kind: str, kept: bool) -> None:
    owed = ws.request(VENUE)
    theirs = ws.desk.state(VENUE, "memo", "letter")["proposal_id"]
    ws.desk.install()
    got = ws.keep(owed, VENUE, kind)
    assert (got["accepted"], got.get("proposal_id")) == ((True, theirs) if kept else (False, None)), got
    assert list(ws.desk.store()) == [theirs]


TEN, OTHERS = "memo", "every pleading"


@pytest.mark.parametrize(("first", "second"), [(WHERE, WHERE), (TEN, WHERE), (WHERE, OTHERS)])
def test_words_taken_back_and_stated_again_in_a_later_email_are_kept(ws, monkeypatch, first, second) -> None:
    """FALSIFIER: every email of theirs in the thread was looked at, so "please bring that back" was refused."""
    old = ws.keep(ws.request(VENUE), VENUE, first)["proposal_id"]
    ws.desk.install()
    ws.take_back(old)
    owed = ws.later(monkeypatch, "Please bring that back.", VENUE)
    got = ws.keep(owed, VENUE, second)
    assert got["accepted"] is True and got["proposal_id"] != old, got
    ws.desk.install()
    assert ws.rules() == [(["as_said"], second)]
    assert ws.keep(owed, VENUE, second)["proposal_id"] == got["proposal_id"], "asked again: the same one"


@pytest.mark.parametrize("first", [TEN, WHERE])
def test_the_words_are_kept_for_what_they_were_said_for_when_only_the_documents_are_corrected(
    ws, monkeypatch, first
) -> None:
    """ "No, that is for all pleadings": the sentence stands in the first email only."""
    kept = ws.keep(ws.request(VENUE), VENUE, first)["proposal_id"]
    ws.desk.install()
    owed = ws.later(monkeypatch, "No, that is for all pleadings.")
    got = ws.keep(owed, VENUE, "all pleadings")
    assert (got["accepted"], got["technical"]) == (False, False) and kept in got["reason"], got
    assert list(ws.desk.store()) == [kept]


@pytest.mark.parametrize(("first", "second"), [(WHERE, OTHERS), (TEN, WHERE)])
def test_the_same_words_in_a_later_email_for_other_documents_are_a_second_rule(ws, monkeypatch, first, second) -> None:
    """FALSIFIER: the recorder kept one person's words once, whatever the documents, and refused the second."""
    kept = ws.keep(ws.request(VENUE), VENUE, first)["proposal_id"]
    ws.desk.install()
    owed = ws.later(monkeypatch, "For these too:", VENUE)
    got = ws.keep(owed, VENUE, second)
    assert got["accepted"] is True and got["proposal_id"] != kept, got
    ws.desk.install()
    assert len(ws.desk.store()) == 2


def test_words_said_again_while_their_rule_is_being_removed_are_not_called_kept(ws, monkeypatch, kind=WHERE) -> None:
    """FALSIFIER: "already recorded" was answered for the rule on its way out."""
    old = ws.keep(ws.request(VENUE), VENUE, kind)["proposal_id"]
    ws.desk.install()
    ws.desk.email(ATTORNEY, UNDO, imid=ID2)
    ws.desk.undo(old)
    owed = ws.later(monkeypatch, "Please bring that back.", VENUE)
    assert ws.keep(owed, VENUE, kind)["accepted"] is False


@pytest.mark.parametrize("kind", [WHERE, "every pleading"])
def test_an_email_handled_late_does_not_bring_back_what_was_taken_back_since(ws, kind: str) -> None:
    owed = ws.request(VENUE)
    kept = ws.keep(owed, VENUE, WHERE)["proposal_id"]
    ws.desk.install()
    ws.desk.email(ATTORNEY, UNDO, imid=ID2)
    listed = smd._agent(ws.desk.broker, action="rule_undo_list", sender=ATTORNEY)["rules"]
    assert [(r["id"], r["for"], r["whose"]) for r in listed] == [(kept, WHERE, rule_undo.MINE)]
    ws.take_back(kept)
    ws.desk.email(ATTORNEY, "Hi,", VENUE, "Thanks")
    got = ws.keep(owed, VENUE, kind)
    assert got["accepted"] is False and "took these words back" in got["reason"], got
    ws.desk.install()
    assert ws.desk.store() == {}


LONG = "Number every page, and put the vessel's name on each of them."
SHORT = "Number every page"


@pytest.mark.parametrize(
    ("first", "second", "both"),
    [
        (SHORT, LONG, True),
        (LONG, SHORT, False),
        (["Number every page,", "on each of them."], LONG, True),
        ([VENUE, SHORT], [VENUE, LONG], True),
    ],
)
def test_a_rule_that_says_more_than_the_one_kept_is_kept_too(ws, first, second, both: bool) -> None:
    """FALSIFIER: "Number every page" was kept, and the whole sentence was then answered "kept" and never stored."""
    owed = ws.request(VENUE, LONG)
    one, two = ws.keep(owed, first, WHERE), ws.keep(owed, second, WHERE)
    assert one["accepted"] is True and two["accepted"] is True, (one, two)
    assert (one["proposal_id"] != two["proposal_id"], not two.get("already_recorded")) == (both, both)
    ws.desk.install()
    assert len(ws.desk.store()) == 1 + both


def test_the_operators_own_shorter_rule_does_not_swallow_the_longer(ws) -> None:
    owed = ws.request(LONG)
    ws.desk.state(SHORT, "memo")
    ws.desk.install()
    got = ws.keep(owed, LONG, WHERE)
    assert got["accepted"] is True and not got.get("already_recorded"), got


@pytest.mark.parametrize(("first", "second"), [("wording", "layout"), ("layout", "wording")])
@pytest.mark.parametrize("installed", [True, False])
@pytest.mark.parametrize("narrower", [False, True])
def test_wording_and_layout_in_one_sentence_are_two_rules(ws, first, second, installed, narrower) -> None:
    """FALSIFIER: the second was answered "kept" for the first, and never stored."""
    says = "Open with the short answer and keep it double spaced."
    owed = ws.request(says)
    one = ws.keep(owed, says, WHERE, about=first)
    if installed:
        ws.desk.install()
    quote = "keep it double spaced." if narrower else says
    two = ws.keep(owed, quote, WHERE, about=second)
    assert two["accepted"] is True and not two.get("already_recorded"), two
    ws.desk.install()
    assert len(ws.desk.store()) == 2 and one["proposal_id"] != two["proposal_id"]
    assert ws.keep(owed, quote, WHERE, about=second)["proposal_id"] == two["proposal_id"], "asked again: the same one"


@pytest.mark.parametrize("days", [1, 8, 400])
@pytest.mark.parametrize("quote", [VENUE, "plead venue before the parties."])
@pytest.mark.parametrize("kind", [WHERE, "every pleading"])
def test_a_rule_taken_back_never_returns_from_the_email_it_was_in(ws, days: int, quote: str, kind: str) -> None:
    """FALSIFIER: what was taken back was read from a list that forgets after 7 days, and the rule came back."""
    owed = ws.request(VENUE)
    kept = ws.keep(owed, VENUE, WHERE)["proposal_id"]
    ws.desk.install()
    ws.take_back(kept)
    ws.desk.email(ATTORNEY, "Hi,", VENUE, "Thanks")
    with sqlite3.connect(ws.desk.db) as conn:
        conn.execute("UPDATE rule_said SET at = at - ?", (days * 86400,))
    conn.close()
    got = ws.keep(owed, quote, kind)
    assert (got["accepted"], got["technical"]) == (False, False) and "took these words back" in got["reason"], got
    ws.desk.install()
    assert ws.desk.store() == {}


def test_a_rule_smd_removed_is_not_one_they_took_back(ws) -> None:
    owed = ws.request(VENUE)
    old = ws.keep(owed, VENUE, WHERE)["proposal_id"]
    ws.desk.install()
    smd._root(ws.desk.broker, action="preference_purge", attorney=NAME, kind="as_said", confirm=True)
    ws.desk.install()
    assert ws.desk.store() == {}
    got = ws.keep(owed, VENUE, WHERE)
    assert got["accepted"] is True and got["proposal_id"] != old, got


def test_two_rules_in_the_same_words_are_told_apart_by_the_documents_said() -> None:
    """ "No longer applies" is said of the one taken back while the other stands. The words are compared in one case."""
    one, same, other = (
        {"doc_kinds": ["as_said"], "scope": w} for w in ("Salvage  claims", "salvage claims", "letters")
    )
    assert rule_said.reach(one) == rule_said.reach(same) != rule_said.reach(other)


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


BAD = ["", "  ", "w" * 81, None, "_", "\u200b", "?!", "a\x00b", "claims\x1b", "\u202eabc", "claims \ud83d"]


@pytest.mark.parametrize("kind", BAD)
def test_no_words_for_which_documents_or_too_many_keep_nothing(ws, kind) -> None:
    got = ws.keep(ws.request(VENUE), VENUE, kind)
    assert got["accepted"] is False and got["technical"] is False
    smd._nothing_written(ws.desk.broker)
